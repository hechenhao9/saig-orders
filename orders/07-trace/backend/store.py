"""#07 local index: snapshots per camera, detected targets with appearance vectors, camera floor-plan positions."""
from __future__ import annotations

import functools
import hashlib
import io
import json
import sqlite3
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

from saig.db import DATA

import engine

ROOT_DIR = DATA / "trace07"
_lock = threading.RLock()


def locked(fn):
    """One SQLite connection is shared by the request threads and the import worker: serialise every access."""
    @functools.wraps(fn)
    def wrap(*a, **k):
        with _lock:
            return fn(*a, **k)
    return wrap
DEFAULT_CAMS = [("A1 地铁B口闸机", 140, 470), ("A2 换乘通道", 380, 330), ("A3 商场中庭", 640, 220), ("A4 步行街北口", 860, 120),
                ("A5 公交站", 860, 470), ("A6 江滩入口", 600, 560)]


class Store:
    def __init__(self, root: Path = ROOT_DIR):
        self.root = root
        (root / "images").mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(root / "index.db", check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.executescript("""
        CREATE TABLE IF NOT EXISTS images(id INTEGER PRIMARY KEY, sha TEXT UNIQUE, file TEXT, name TEXT, camera TEXT,
            ts REAL, w INT, h INT, source TEXT);
        CREATE TABLE IF NOT EXISTS targets(id INTEGER PRIMARY KEY, image INT, kind TEXT, box TEXT, conf REAL, emb BLOB, hist BLOB);
        CREATE TABLE IF NOT EXISTS cameras(name TEXT PRIMARY KEY, x REAL, y REAL);""")
        if not self.c.execute("SELECT COUNT(*) FROM cameras").fetchone()[0]:
            self.c.executemany("INSERT INTO cameras VALUES(?,?,?)", DEFAULT_CAMS)
        self.c.commit()
        self._load()

    def _load(self):
        with _lock:
            rows = self.c.execute("SELECT t.id,t.image,t.kind,t.box,t.emb,t.hist,i.camera,i.ts FROM targets t "
                                  "JOIN images i ON i.id=t.image ORDER BY t.id").fetchall()
            self.T = {}
            for k in engine.KINDS:
                rs = [r for r in rows if r["kind"] == k]
                if not rs:
                    continue
                self.T[k] = {"id": np.array([r["id"] for r in rs]), "image": np.array([r["image"] for r in rs]),
                             "camera": [r["camera"] for r in rs], "ts": np.array([r["ts"] for r in rs]),
                             "box": [json.loads(r["box"]) for r in rs],
                             "emb": np.stack([np.frombuffer(r["emb"], np.float32) for r in rs]),
                             "hist": np.stack([np.frombuffer(r["hist"], np.float32) for r in rs])}

    @locked
    def cameras(self) -> list[dict]:
        cams = {r["name"]: dict(r) for r in self.c.execute("SELECT * FROM cameras")}
        for r in self.c.execute("SELECT camera, COUNT(*) n FROM images GROUP BY camera"):
            if r["camera"] not in cams:  # new camera name from an import: park it, user drags it into place
                k = len(cams)
                cams[r["camera"]] = {"name": r["camera"], "x": 80 + (k % 8) * 110, "y": 610}
                self.c.execute("INSERT OR IGNORE INTO cameras VALUES(?,?,?)", (r["camera"], cams[r["camera"]]["x"], 610))
            cams[r["camera"]]["n"] = r["n"]
        self.c.commit()
        return list(cams.values())

    @locked
    def move_camera(self, name, x, y):
        self.c.execute("INSERT INTO cameras VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET x=excluded.x, y=excluded.y",
                       (name, x, y))
        self.c.commit()

    def add(self, data: bytes, name: str, camera: str, ts: float, source: str = "导入") -> dict:
        sha = hashlib.sha256(data).hexdigest()[:20]
        with _lock:
            r = self.c.execute("SELECT id FROM images WHERE sha=?", (sha,)).fetchone()
        if r:
            return {"id": r["id"], "dup": True}
        img = Image.open(io.BytesIO(data)).convert("RGB")
        if max(img.size) > 1600:
            img.thumbnail((1600, 1600))
        a = engine.analyze(img)
        f = f"{sha}.jpg"
        img.save(self.root / "images" / f, quality=90)  # re-encoded: no EXIF
        with _lock:
            cur = self.c.execute("INSERT INTO images(sha,file,name,camera,ts,w,h,source) VALUES(?,?,?,?,?,?,?,?)",
                                 (sha, f, name, camera, ts, img.width, img.height, source))
            iid = cur.lastrowid
            for t in a["targets"]:
                self.c.execute("INSERT INTO targets(image,kind,box,conf,emb,hist) VALUES(?,?,?,?,?,?)",
                               (iid, t["kind"], json.dumps(t["box"]), t["conf"], t["emb"].astype(np.float32).tobytes(),
                                t["hist"].astype(np.float32).tobytes()))
            self.c.commit()
        self._load()
        return {"id": iid, "dup": False, "ms": a["ms"], "targets": len(a["targets"])}

    @locked
    def image(self, i: int) -> dict | None:
        r = self.c.execute("SELECT * FROM images WHERE id=?", (i,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["targets"] = [{"id": t["id"], "kind": t["kind"], "box": json.loads(t["box"]), "conf": t["conf"]}
                        for t in self.c.execute("SELECT id,kind,box,conf FROM targets WHERE image=?", (i,))]
        return d

    @locked
    def images(self, camera: str = "") -> list[dict]:
        q = "SELECT i.id,i.name,i.camera,i.ts,i.w,i.h,(SELECT COUNT(*) FROM targets t WHERE t.image=i.id) n FROM images i"
        rows = self.c.execute(q + (" WHERE camera=?" if camera else "") + " ORDER BY ts", (camera,) if camera else ())
        return [dict(r) for r in rows]

    @locked
    def path(self, i: int) -> Path:
        return self.root / "images" / self.c.execute("SELECT file FROM images WHERE id=?", (i,)).fetchone()["file"]

    @locked
    def target(self, tid: int) -> dict | None:
        for k, T in self.T.items():
            w = np.where(T["id"] == tid)[0]
            if len(w):
                j = int(w[0])
                return {"kind": k, "emb": T["emb"][j], "hist": T["hist"][j], "image": int(T["image"][j]),
                        "camera": T["camera"][j], "ts": float(T["ts"][j]), "box": T["box"][j]}
        return None

    def clear(self):
        with _lock:
            for r in self.c.execute("SELECT file FROM images"):
                (self.root / "images" / r["file"]).unlink(missing_ok=True)
            self.c.executescript("DELETE FROM targets; DELETE FROM images;")
            self.c.commit()
        self._load()

    def search(self, q: dict, per_cam: int = 3, threshold: float = 0.55, exclude: set | None = None,
               t_from: float | None = None, t_to: float | None = None, confirmed: list[int] | None = None) -> dict:
        """q = {"kind","emb","hist", "image"?}. Returns per-camera candidates and the auto trajectory."""
        t0 = time.perf_counter()
        T = self.T.get(q["kind"])
        if T is None:
            return {"cameras": {}, "trajectory": [], "ms": 0, "searched": 0}
        if confirmed:  # query expansion with what the officer confirmed
            vs = [q["emb"]] + [self.target(t)["emb"] for t in confirmed if self.target(t)]
            e = np.mean(vs, 0)
            q = {**q, "emb": e / np.linalg.norm(e)}
        s = engine.similarity(q, T["emb"], T["hist"])
        exclude = exclude or set()
        by_cam: dict[str, list] = {}
        for j in np.argsort(-s):
            tid = int(T["id"][j])
            if tid in exclude or int(T["image"][j]) == q.get("image"):
                continue
            ts = float(T["ts"][j])
            if t_from and ts < t_from or t_to and ts > t_to:
                continue
            cam = T["camera"][j]
            lst = by_cam.setdefault(cam, [])
            if len(lst) >= per_cam or any(x["image"] == int(T["image"][j]) for x in lst):
                continue
            lst.append({"target": tid, "image": int(T["image"][j]), "camera": cam, "ts": ts, "sim": round(float(s[j]), 3),
                        "box": T["box"][j]})
        hits = [x for lst in by_cam.values() for x in lst if x["sim"] >= threshold]
        if q.get("ts") is not None:
            hits.append({"target": q.get("target"), "image": q.get("image"), "camera": q.get("camera"), "ts": q["ts"],
                         "sim": 1.0, "box": q.get("box"), "query": True})
        traj = engine.trajectory([h for h in hits if h["camera"]])
        return {"cameras": by_cam, "trajectory": traj, "ms": round((time.perf_counter() - t0) * 1000, 1),
                "searched": int(len(T["id"]))}
