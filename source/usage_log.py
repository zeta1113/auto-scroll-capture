# -*- coding: utf-8 -*-
"""
사용 기록(CLI 명령·AI API 요청·채팅에서 실행한 도구) — JSON 한 줄씩.

  Windows: %APPDATA%\\ScrollCapture\\usage_log.jsonl
  macOS  : ~/Library/Application Support/ScrollCapture/usage_log.jsonl
파일이 50MB 를 넘으면 오래된 기록부터 지워 약 40MB 로 줄인다.
API 키·비밀 값은 기록하지 않는다.
"""

import os
import sys
import json
import time
import threading
from datetime import datetime

MAX_BYTES = 50 * 1024 * 1024
KEEP_BYTES = 40 * 1024 * 1024
_lock = threading.Lock()
_SECRET_KEYS = {"api_key", "key", "token", "password", "secret"}


def log_path():
    p = os.environ.get("SC_USAGE_LOG")
    if p:
        return p
    if sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "ScrollCapture")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    return os.path.join(d, "usage_log.jsonl")


def _limits():
    try:
        mx = int(os.environ.get("SC_USAGE_LOG_MAX") or MAX_BYTES)
    except ValueError:
        mx = MAX_BYTES
    return mx, int(mx * KEEP_BYTES / MAX_BYTES)


def _clean(v, depth=0):
    if depth > 4:
        return str(v)[:200]
    if isinstance(v, dict):
        return {k: ("***" if str(k).lower() in _SECRET_KEYS else _clean(x, depth + 1))
                for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x, depth + 1) for x in list(v)[:50]]
    if isinstance(v, str):
        return v[:500]
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    return str(v)[:200]


def _trim(path):
    """50MB 초과 → 앞(오래된 기록)을 잘라 약 40MB 만 남긴다(줄 단위)."""
    mx, keep = _limits()
    try:
        size = os.path.getsize(path)
    except OSError:
        return
    if size <= mx:
        return
    with open(path, "rb") as f:
        f.seek(max(0, size - keep))
        f.readline()                       # 잘린 첫 줄 버림
        rest = f.read()
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(rest)
    os.replace(tmp, path)


def log(source, event, **data):
    """source: cli / ai / chat. 실패해도 조용히 넘어간다(기능에 영향 없음)."""
    rec = {"ts": datetime.now().isoformat(timespec="seconds"), "source": source,
           "event": event, "pid": os.getpid()}
    rec.update(_clean(data))
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    try:
        path = log_path()
        with _lock:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
            _trim(path)
    except Exception:
        pass


def tail(n=20):
    """최근 n 개 기록(dict 목록)."""
    path = log_path()
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            back = min(size, max(4096, n * 2048))
            f.seek(size - back)
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    out = []
    for ln in data.splitlines()[-n:]:
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


class Timer:
    def __init__(self):
        self.t0 = time.time()

    def s(self):
        return round(time.time() - self.t0, 2)
