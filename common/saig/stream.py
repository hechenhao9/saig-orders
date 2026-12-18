"""Frame sources for real deployments: USB camera, RTSP/HTTP stream, video file, or an image folder.

Each source grabs one still image every `interval` seconds and hands it to a handler, so the
analysis stays image-based. Streams reconnect automatically. Nothing is uploaded anywhere.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PIL import Image

IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


class Source:
    def __init__(self, name: str, url: str, interval: float, handler, max_frames: int | None = None):
        self.name, self.url, self.interval, self.handler = name, url, float(interval), handler
        self.max_frames = max_frames
        self.status = "starting"
        self.frames = 0
        self.last_error = ""
        self.last_ts = 0.0
        self._stop = threading.Event()
        self._seen: set[str] = set()
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def info(self) -> dict:
        return {"name": self.name, "url": self.url, "interval": self.interval, "status": self.status,
                "frames": self.frames, "last_error": self.last_error, "last_ts": self.last_ts}

    def stop(self):
        self._stop.set()

    def _emit(self, img: Image.Image, ts: float | None = None):
        self.frames += 1
        self.last_ts = ts if ts is not None else time.time()
        try:
            self.handler(self.name, img, self.last_ts)
        except Exception as e:  # keep the source alive if one frame fails
            self.last_error = f"分析出错：{e}"

    def _run(self):
        p = Path(self.url)
        if p.is_dir():
            return self._run_folder(p)
        return self._run_capture()

    def _run_folder(self, folder: Path):
        self.status = "监视文件夹中"
        while not self._stop.is_set():
            files = sorted(f for f in folder.iterdir() if f.suffix.lower() in IMG_EXT and f.name not in self._seen)
            for f in files:
                if self._stop.is_set():
                    break
                self._seen.add(f.name)
                try:
                    self._emit(Image.open(f).convert("RGB"))
                except OSError as e:
                    self.last_error = str(e)
                if self.max_frames and self.frames >= self.max_frames:
                    self.status = "已完成"
                    return
                self._stop.wait(self.interval)
            self._stop.wait(1.0)
        self.status = "已停止"

    def _run_capture(self):
        import cv2

        src = int(self.url) if self.url.strip().isdigit() else self.url
        is_file = isinstance(src, str) and Path(src).exists()
        while not self._stop.is_set():
            cap = cv2.VideoCapture(src)
            if not cap.isOpened():
                self.status = "连接失败，5 秒后重试"
                self.last_error = f"打不开 {self.url}"
                self._stop.wait(5)
                continue
            self.status = "运行中"
            t_start = time.time()
            next_t = 0.0
            pos = 0.0
            while not self._stop.is_set():
                if is_file:
                    # step through the file by its own clock, one still every `interval` seconds of video
                    cap.set(cv2.CAP_PROP_POS_MSEC, pos * 1000)
                    ok, frame = cap.read()
                    if not ok:
                        self.status = "已播放完"
                        cap.release()
                        return
                    self._emit(Image.fromarray(frame[:, :, ::-1]), ts=t_start + pos)  # video clock
                    pos += self.interval
                    self._stop.wait(0.05)
                    continue
                ok = cap.grab()
                if not ok:
                    self.status = "断线，重连中"
                    break
                now = time.time()
                if now >= next_t:
                    ok, frame = cap.retrieve()
                    if ok:
                        self._emit(Image.fromarray(frame[:, :, ::-1]))
                    next_t = now + self.interval
            cap.release()
            if not self._stop.is_set():
                self._stop.wait(3)
        self.status = "已停止"


class Registry:
    def __init__(self):
        self.sources: dict[str, Source] = {}

    def add(self, name, url, interval, handler, **kw) -> Source:
        self.remove(name)
        s = Source(name, url, interval, handler, **kw)
        self.sources[name] = s
        return s

    def remove(self, name):
        s = self.sources.pop(name, None)
        if s:
            s.stop()

    def list(self):
        return [s.info() for s in self.sources.values()]
