"""Talks to anc_engine: line-JSON control socket + binary telemetry stream.

The service never sits in the audio path. If the engine is not running, calls raise EngineUnavailable;
if the service dies, the engine keeps running (it only drops telemetry).
"""
from __future__ import annotations

import json
import socket
import struct
import threading
import time
from collections import deque
from dataclasses import dataclass

import numpy as np

HDR = struct.Struct("<IIIIBBBB6fIIf2I")
assert HDR.size == 64
SOURCES = {0: "simulation", 1: "hardware", 2: "file"}
STATES = {0: "idle", 1: "measuring_baseline", 2: "anc_on", 3: "calibrating"}


class EngineUnavailable(RuntimeError):
    pass


@dataclass
class Frame:
    seq: int
    block: int
    fs: int
    source: str
    state: str
    tripped: bool
    muted: bool
    ref_rms: float
    err_rms: float
    out_rms: float
    proc_us: float
    nr_db: float
    base_rms: float
    xruns: int
    periods: int
    period_us: float
    dropped: int
    ref: np.ndarray
    err: np.ndarray
    out: np.ndarray


class ControlClient:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._sock: socket.socket | None = None

    def _connect(self):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(20)
        try:
            s.connect(self.path)
        except OSError as e:
            raise EngineUnavailable(f"cannot connect to engine at {self.path}: {e}")
        self._sock = s

    def call(self, **req) -> dict:
        with self._lock:
            for attempt in (0, 1):
                try:
                    if self._sock is None:
                        self._connect()
                    self._sock.sendall((json.dumps(req) + "\n").encode())
                    buf = b""
                    while not buf.endswith(b"\n"):
                        chunk = self._sock.recv(1 << 16)
                        if not chunk:
                            raise ConnectionError("closed")
                        buf += chunk
                    return json.loads(buf)
                except (OSError, ConnectionError):
                    self._sock = None
                    if attempt:
                        raise EngineUnavailable("engine connection lost")
        raise EngineUnavailable("unreachable")


class TelemetryReader(threading.Thread):
    """Reads frames, keeps the last `keep_s` seconds of waveforms, and a list of frame metrics for experiments."""

    def __init__(self, path: str, keep_s: float = 4.0):
        super().__init__(daemon=True)
        self.path, self.keep_s = path, keep_s
        self.connected = False
        self.last: Frame | None = None
        self.last_time = 0.0
        self._lock = threading.Lock()
        self._wave = {"ref": deque(), "err": deque(), "out": deque()}
        self._n = 0
        self._listeners: list = []          # callables(frame)
        self._stop = threading.Event()

    def add_listener(self, fn):
        self._listeners.append(fn)

    def remove_listener(self, fn):
        if fn in self._listeners:
            self._listeners.remove(fn)

    def run(self):
        while not self._stop.is_set():
            s = socket.socket(socket.AF_UNIX)
            try:
                s.connect(self.path)
            except OSError:
                self.connected = False
                time.sleep(0.5)
                continue
            self.connected = True
            buf = bytearray()
            try:
                while not self._stop.is_set():
                    chunk = s.recv(1 << 16)
                    if not chunk:
                        break
                    buf += chunk
                    while len(buf) >= HDR.size:
                        h = HDR.unpack_from(buf)
                        n = HDR.size + 12 * h[2]
                        if h[0] != 0x31434E41:
                            raise ValueError("bad frame magic")
                        if len(buf) < n:
                            break
                        data = np.frombuffer(bytes(buf[HDR.size:n]), dtype="<f4")
                        del buf[:n]
                        self._on_frame(h, data)
            except (OSError, ValueError):
                pass
            finally:
                self.connected = False
                s.close()

    def _on_frame(self, h, data):
        B = h[2]
        f = Frame(seq=h[1], block=B, fs=h[3], source=SOURCES.get(h[4], "unknown"), state=STATES.get(h[5], "?"),
                  tripped=bool(h[6]), muted=bool(h[7]), ref_rms=h[8], err_rms=h[9], out_rms=h[10], proc_us=h[11],
                  nr_db=h[12], base_rms=h[13], xruns=h[14], periods=h[15], period_us=h[16], dropped=h[17],
                  ref=data[:B], err=data[B:2 * B], out=data[2 * B:])
        with self._lock:
            self.last, self.last_time = f, time.time()
            for k in ("ref", "err", "out"):
                self._wave[k].append(getattr(f, k))
            self._n += B
            maxn = int(self.keep_s * f.fs / B)
            for k in self._wave:
                while len(self._wave[k]) > maxn:
                    self._wave[k].popleft()
        for fn in list(self._listeners):
            try:
                fn(f)
            except Exception:
                pass

    def waveform(self, seconds: float):
        """Last `seconds` of (ref, err, out) as float arrays, and fs. None if no data."""
        with self._lock:
            if self.last is None or not self._wave["ref"]:
                return None
            B, fs = self.last.block, self.last.fs
            k = max(1, int(seconds * fs / B))
            return fs, {n: np.concatenate(list(self._wave[n])[-k:]) for n in self._wave}

    def stale(self) -> bool:
        return (time.time() - self.last_time) > 1.0
