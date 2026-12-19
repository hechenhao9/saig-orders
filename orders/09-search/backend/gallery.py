"""Local image gallery for #09: SQLite metadata + attributes, embeddings kept in memory, all under data/search09/."""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import ExifTags, Image

from saig import cnclip
from saig.db import DATA

import engine

ROOT_DIR = DATA / "search09"
_lock = threading.RLock()

RERANK = 30           # candidates re-ranked by garment type
GARMENT_WEIGHT = 0.5  # weight of each garment z-score (stable between 0.3 and 1.2 in the self-test)
GARMENT_PEOPLE = 4    # people per picture whose garment vectors are computed at import time


class Gallery:
    def __init__(self, root: Path = ROOT_DIR):
        self.root = root
        (root / "images").mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(root / "index.db", check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.execute("""CREATE TABLE IF NOT EXISTS images(id INTEGER PRIMARY KEY, sha TEXT UNIQUE, file TEXT, name TEXT,
            camera TEXT, ts REAL, w INT, h INT, objects TEXT, emb BLOB, source TEXT, added REAL)""")
        self.c.execute("CREATE TABLE IF NOT EXISTS garments(image INT, box TEXT, emb BLOB, PRIMARY KEY(image, box))")
        self.c.commit()
        self._load()

    def _load(self):
        with _lock:
            rows = self.c.execute("SELECT id, camera, ts, objects, emb FROM images ORDER BY id").fetchall()
            self.ids = np.array([r["id"] for r in rows], np.int64)
            self.meta = {r["id"]: {"camera": r["camera"], "ts": r["ts"], "objects": json.loads(r["objects"])} for r in rows}
            self.embs = {r["id"]: np.frombuffer(r["emb"], np.float32).reshape(-1, 512) for r in rows}
            self.full = np.stack([self.embs[i][0] for i in self.ids]) if len(rows) else np.zeros((0, 512), np.float32)

    def __len__(self):
        return len(self.ids)

    def cameras(self) -> list[str]:
        return sorted({m["camera"] for m in self.meta.values() if m["camera"]})

    def add(self, data: bytes, name: str, camera: str, ts: float | None = None, source: str = "导入") -> dict:
        sha = hashlib.sha256(data).hexdigest()[:20]
        with _lock:  # one SQLite connection is shared by the request threads and the import worker
            r = self.c.execute("SELECT id FROM images WHERE sha=?", (sha,)).fetchone()
        if r:
            return {"id": r["id"], "dup": True}
        img = Image.open(io.BytesIO(data))
        img.load()
        if ts is None:
            ts = exif_time(img)
        img = img.convert("RGB")
        if max(img.size) > 1920:
            img.thumbnail((1920, 1920))
        a = engine.analyze(img)
        objs = [{k: v for k, v in o.items()} for o in a["objects"]]
        ext = ".jpg"
        f = f"{sha}{ext}"
        img.save(self.root / "images" / f, quality=92)  # re-encoded: EXIF (GPS, device) is dropped
        with _lock:
            cur = self.c.execute("INSERT INTO images(sha,file,name,camera,ts,w,h,objects,emb,source,added) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                 (sha, f, name, camera, ts or time.time(), a["w"], a["h"], json.dumps(objs, ensure_ascii=False),
                                  a["emb"].astype(np.float32).tobytes(), source, time.time()))
            self.c.commit()
            i = cur.lastrowid
            self.meta[i] = {"camera": camera, "ts": ts or time.time(), "objects": objs}
            self.embs[i] = a["emb"].astype(np.float32)
            self.ids = np.append(self.ids, i)
            self.full = np.vstack([self.full, a["emb"][:1]])
        people = sorted((o for o in objs if o["kind"] == "人"), key=lambda o: o["box"][1] - o["box"][3])[:GARMENT_PEOPLE]
        for o in people:  # garment vectors of the tallest people now, so that queries stay fast
            self.garment(i, o["box"], img)
        return {"id": i, "dup": False, "ms": a["ms"], "objects": len(objs)}

    def garment(self, i: int, box, img: Image.Image | None = None) -> np.ndarray:
        """Upper/lower garment vectors of the person at `box` in image i (computed once, kept in the garments table)."""
        key = json.dumps([round(v) for v in box])
        with _lock:
            r = self.c.execute("SELECT emb FROM garments WHERE image=? AND box=?", (i, key)).fetchone()
        if r:
            return np.frombuffer(r["emb"], np.float32).reshape(2, -1)
        e = engine.garment_embeddings(img or Image.open(self.path(i)).convert("RGB"), box)
        with _lock:
            self.c.execute("INSERT OR REPLACE INTO garments VALUES(?,?,?)", (i, key, e.tobytes()))
            self.c.commit()
        return e

    def backfill_garments(self) -> int:
        """Garment vectors for pictures imported before this table existed (run once; search also fills them lazily)."""
        n = 0
        for i in [int(x) for x in self.ids]:
            objs = self.meta[i]["objects"]
            for o in sorted((o for o in objs if o["kind"] == "人"), key=lambda o: o["box"][1] - o["box"][3])[:GARMENT_PEOPLE]:
                self.garment(i, o["box"])
                n += 1
        return n

    def _rerank_garments(self, res: list[dict], cond: dict) -> None:
        """Second stage: among the best RERANK candidates, prefer the people whose garment *type* matches the words."""
        T = engine.garment_texts(cond)
        head = res[:RERANK]
        if not T or len(head) < 3:
            return
        sims = {k: [] for k in T}
        for r in head:
            objs = self.meta[r["id"]]["objects"]
            box = r["box"] if r["box"] and any(o["box"] == r["box"] and o["kind"] == "人" for o in objs) else max(
                (o["box"] for o in objs if o["kind"] == "人"), key=lambda b: b[3] - b[1], default=None)
            e = self.garment(r["id"], box) if box else None
            for k in T:
                sims[k].append(float(e[k] @ T[k]) if e is not None else np.nan)
        for k, v in sims.items():
            a = np.array(v)
            if np.isnan(a).all():
                continue
            z = np.nan_to_num((a - np.nanmean(a)) / (np.nanstd(a) + 1e-6), nan=-1.0)
            for r, zi, si in zip(head, z, a):
                r["score"] = round(r["score"] + GARMENT_WEIGHT * float(zi), 3)
                r.setdefault("garment", {})["上身" if k == 0 else "下身"] = None if np.isnan(si) else round(float(si), 3)
        res[:RERANK] = sorted(head, key=lambda r: -r["score"])

    def row(self, i: int) -> dict | None:
        with _lock:
            r = self.c.execute("SELECT id,file,name,camera,ts,w,h,source FROM images WHERE id=?", (i,)).fetchone()
        return dict(r) if r else None

    def path(self, i: int) -> Path | None:
        r = self.row(i)
        return self.root / "images" / r["file"] if r else None

    def delete(self, i: int):
        with _lock:
            p = self.path(i)
            self.c.execute("DELETE FROM images WHERE id=?", (i,))
            self.c.execute("DELETE FROM garments WHERE image=?", (i,))
            self.c.commit()
            if p and p.exists():
                p.unlink()
            self._load()

    def clear(self, source: str | None = None):
        with _lock:
            for r in self.c.execute("SELECT file FROM images" + (" WHERE source=?" if source else ""), (source,) if source else ()):
                (self.root / "images" / r["file"]).unlink(missing_ok=True)
            self.c.execute("DELETE FROM images" + (" WHERE source=?" if source else ""), (source,) if source else ())
            self.c.execute("DELETE FROM garments WHERE image NOT IN (SELECT id FROM images)")
            self.c.commit()
            self._load()

    # ---------------------------------------------------------------- search
    def recolor(self) -> int:
        """Re-derive all colour histograms from the stored pictures (run once after engine colour rules change)."""
        n = 0
        with _lock:
            rows = self.c.execute("SELECT id, file, objects FROM images").fetchall()
        for r in rows:
            objs = engine.recolor(Image.open(self.root / "images" / r["file"]).convert("RGB"), json.loads(r["objects"]))
            with _lock:
                self.c.execute("UPDATE images SET objects=? WHERE id=?", (json.dumps(objs, ensure_ascii=False), r["id"]))
                self.meta[r["id"]]["objects"] = objs
            n += 1
        with _lock:
            self.c.commit()
        return n

    def search(self, q: str, top: int = 20, camera: str = "", t_from: float | None = None, t_to: float | None = None,
               use_parse: bool = True, ai: bool = False) -> dict:
        t0 = time.perf_counter()
        cams = self.cameras()
        cond = engine.parse(q, cams) if use_parse else {"text": q, "clip_text": q, "person": {}, "bag": None,
                                                          "vehicle": None, "hours": None, "day": None, "camera": None, "notes": []}
        if ai and use_parse:
            cond = engine.llm_refine(q, cond, cams)
        if camera:
            cond["camera"] = camera
        texts = [cond["clip_text"], "一张监控照片：" + cond["clip_text"], q]
        T = cnclip.embed_texts(texts)
        tq = T.mean(0)
        tq /= np.linalg.norm(tq)
        with _lock:
            ids = self.ids.copy()
        keep, why_filtered = [], {"time": 0, "camera": 0}
        for i in ids:
            m = self.meta[int(i)]
            if cond.get("camera") and not _cam_match(m["camera"], cond["camera"]):
                why_filtered["camera"] += 1
                continue
            if not engine.in_hours(m["ts"], cond.get("hours"), cond.get("day")):
                why_filtered["time"] += 1
                continue
            if t_from and m["ts"] < t_from or t_to and m["ts"] > t_to:
                why_filtered["time"] += 1
                continue
            keep.append(int(i))
        if not keep:
            return {"cond": cond, "conditions": engine.describe(cond), "results": [], "filtered": why_filtered,
                    "total": len(ids), "ms": round((time.perf_counter() - t0) * 1000)}
        full = np.array([float(self.embs[i][0] @ tq) for i in keep])
        crop = np.array([float((self.embs[i][1:] @ tq).max()) if len(self.embs[i]) > 1 else -1 for i in keep])
        clip_s = np.maximum(full, crop - 0.01)
        # z-score within the candidate set so the attribute bonus has a stable scale
        z = (clip_s - clip_s.mean()) / (clip_s.std() + 1e-6) if len(keep) > 2 else clip_s * 0
        n_attr = len([k for k in ("upper", "lower") if cond["person"].get(k)]) + bool(cond.get("bag")) + bool(cond.get("vehicle"))
        res = []
        for j, i in enumerate(keep):
            objs = self.meta[i]["objects"]
            a, oi, why = engine.attr_score(objs, cond)
            has_person = any(o["kind"] == "人" for o in objs)
            s = z[j] + (1.6 * a if n_attr else 0) - (0.8 if cond.get("want_person") and not has_person else 0)
            # which crop CLIP liked best, for the highlight box when attributes are silent
            if oi is None and len(self.embs[i]) > 1 and crop[j] > full[j]:
                k = int(np.argmax(self.embs[i][1:] @ tq)) + 1
                oi = next((x for x, o in enumerate(objs) if o.get("emb_row") == k), None)
            res.append({"id": i, "score": round(float(s), 3), "clip": round(float(clip_s[j]), 3), "attr": round(a, 2),
                        "why": why, "box": objs[oi]["box"] if oi is not None else None,
                        "camera": self.meta[i]["camera"], "ts": self.meta[i]["ts"]})
        res.sort(key=lambda r: -r["score"])
        if use_parse:
            self._rerank_garments(res, cond)
        top_res = res[:top]
        for r in top_res:
            r["match"] = "高" if r["score"] > 2.2 else ("中" if r["score"] > 1.2 else "低")
        return {"cond": cond, "conditions": engine.describe(cond), "results": top_res, "filtered": why_filtered,
                "total": len(ids), "candidates": len(keep), "ms": round((time.perf_counter() - t0) * 1000)}


def _cam_match(have: str, want: str) -> bool:
    if not have:
        return False
    if want.endswith("号") and want[:-1].isdigit():
        import re
        m = re.search(r"(\d+)\s*号", have) or re.search(r"(\d+)", have)
        return bool(m) and m.group(1).lstrip("0") == want[:-1].lstrip("0")
    return want in have


NAME_RE = __import__("re").compile(r"(?:(CAM|cam|Cam|C)[-_ ]?(\d{1,3})[-_ ])?(\d{8})[-_ T]?(\d{6})")


def name_meta(name: str) -> tuple[str | None, float | None]:
    """CAM-01_20261219_163021.jpg -> ("01号摄像头", ts). Either part may be missing."""
    m = NAME_RE.search(name)
    if not m:
        return None, None
    cam = f"{int(m.group(2)):02d}号摄像头" if m.group(2) else None
    try:
        ts = datetime.strptime(m.group(3) + m.group(4), "%Y%m%d%H%M%S").timestamp()
    except ValueError:
        ts = None
    return cam, ts


def read_metadata_csv(text: str) -> dict[str, dict]:
    """metadata.csv: file/文件, camera/摄像头, time/时间 (YYYY-MM-DD HH:MM:SS) — any subset of columns."""
    import csv
    import io as _io
    out = {}
    for r in csv.DictReader(_io.StringIO(text.lstrip("\ufeff"))):
        f = r.get("file") or r.get("文件") or r.get("filename") or r.get("文件名")
        if not f:
            continue
        t = r.get("time") or r.get("时间") or r.get("拍摄时间")
        ts = None
        if t:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
                try:
                    ts = datetime.strptime(t.strip(), fmt).timestamp()
                    break
                except ValueError:
                    pass
        out[Path(f).name] = {"camera": (r.get("camera") or r.get("摄像头") or "").strip() or None, "ts": ts}
    return out


def exif_time(img: Image.Image) -> float | None:
    try:
        ex = img.getexif()
        tags = {ExifTags.TAGS.get(k, k): v for k, v in ex.items()}
        ifd = ex.get_ifd(0x8769)
        tags.update({ExifTags.TAGS.get(k, k): v for k, v in ifd.items()})
        s = tags.get("DateTimeOriginal") or tags.get("DateTime")
        return datetime.strptime(str(s), "%Y:%m:%d %H:%M:%S").timestamp() if s else None
    except Exception:
        return None
