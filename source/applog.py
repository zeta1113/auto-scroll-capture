# -*- coding: utf-8 -*-
"""
로그 — 한 줄에 하나: {yyyy-mm-dd HH:ii:ss} {구분} {결과} {내용}

  2026-12-29 10:15:00 스케줄 완료 [S00001] 대시보드 캡처 S00001_20261229_101500.png

파일: 설정 폴더\\logs\\ScrollCapture_YYYY-MM-DD.log (날짜별)
보관: 1달. 지난 파일은 앱을 시작할 때와 날짜가 바뀔 때 자동으로 지운다.
구분·결과는 앱 언어(한국어/영어)로 쓰고, 읽을 때는 둘 다 알아본다.
API 키·로그인 코드·채팅 내용은 기록하지 않는다.
"""

import os
import re
import json
import threading
from datetime import datetime, date, time as dtime, timedelta

import instance

CATEGORIES = {"program": ("프로그램", "Program"), "capture": ("캡처", "Capture"),
              "ai": ("AI", "AI"), "schedule": ("스케줄", "Schedule")}
RESULTS = {"ok": ("완료", "Done"), "error": ("에러", "Error")}
_CAT_ALIAS = {"캡쳐": "capture", "앱": "program", "app": "program", "스케쥴": "schedule"}
_RES_ALIAS = {"오류": "error", "실패": "error", "fail": "error", "failed": "error",
              "success": "ok", "완료됨": "ok"}
_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (\S+) (\S+) (.*)$")
_FILE = re.compile(r"^ScrollCapture_(\d{4}-\d\d-\d\d)\.log$")
_SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|AIza[A-Za-z0-9_\-]{10,}|"
                     r"(?i:bearer|api[_-]?key|token|password)[\"'=:\s]+[^\s\"',}]{6,})")
_lock = threading.Lock()
_last_clean = [None]
_lang = [None, 0]                 # [언어, settings.json 수정 시각]


def log_dir():
    d = os.path.join(instance.data_dir(), "logs")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    return d


def _path(day):
    return os.path.join(log_dir(), f"ScrollCapture_{day.isoformat()}.log")


def lang():
    """앱 언어(ko 가 아니면 영어로 기록). 앱·sccap 이 같은 값을 쓰도록 설정 파일에서 읽음."""
    p = os.path.join(instance.data_dir(), "settings.json")
    try:
        mt = os.path.getmtime(p)
        if mt != _lang[1]:
            with open(p, encoding="utf-8") as f:
                _lang[0] = json.load(f).get("lang") or "ko"
            _lang[1] = mt
    except (OSError, ValueError):
        pass
    return _lang[0] or "ko"


def label(table, key, lg=None):
    pair = table.get(key)
    if not pair:
        return key
    return pair[0 if (lg or lang()) == "ko" else 1]


def _key(table, alias, word):
    """구분·결과 낱말(한국어/영어/키) → 키. 모르면 None."""
    w = str(word or "").strip().lower()
    if w in table:
        return w
    for k, names in table.items():
        if w in (n.lower() for n in names):
            return k
    return alias.get(w)


def category_key(word):
    return _key(CATEGORIES, _CAT_ALIAS, word)


def result_key(word):
    return _key(RESULTS, _RES_ALIAS, word)


def _clean_text(s):
    s = " ".join(str(s).split())
    return _SECRET.sub("***", s)[:1000]


def log(category, ok, message):
    """기록. 실패해도 조용히 넘어간다(기능에 영향 없음)."""
    now = datetime.now()
    try:
        cleanup(now.date())
        lg = lang()
        line = (f"{now:%Y-%m-%d %H:%M:%S} {label(CATEGORIES, category, lg)} "
                f"{label(RESULTS, 'ok' if ok else 'error', lg)} {_clean_text(message)}\n")
        with _lock, instance.FileLock(os.path.join(log_dir(), ".lock")):
            with open(_path(now.date()), "a", encoding="utf-8", newline="\n") as f:
                f.write(line)
    except Exception:
        pass


def month_ago(day):
    """한 달 전 같은 날(없는 날이면 그 달의 마지막 날)."""
    y, m = (day.year, day.month - 1) if day.month > 1 else (day.year - 1, 12)
    d = day.day
    while True:
        try:
            return date(y, m, d)
        except ValueError:
            d -= 1


def _files():
    """[(날짜, 경로)] 최신 날짜 먼저."""
    out = []
    try:
        names = os.listdir(log_dir())
    except OSError:
        return []
    for n in names:
        m = _FILE.match(n)
        if m:
            try:
                out.append((date.fromisoformat(m.group(1)), os.path.join(log_dir(), n)))
            except ValueError:
                pass
    return sorted(out, reverse=True)


def cleanup(today=None):
    """1달 지난 로그 파일 삭제(하루 한 번). 지운 개수를 돌려준다."""
    today = today or date.today()
    if _last_clean[0] == today:
        return 0
    _last_clean[0] = today
    limit, n = month_ago(today), 0
    for d, p in _files():
        if d < limit:
            try:
                os.remove(p)
                n += 1
            except OSError:
                pass
    return n


def parse_line(line):
    m = _LINE.match(line.rstrip("\r\n"))
    if not m:
        return None
    cat, res = category_key(m.group(2)), result_key(m.group(3))
    if cat is None or res is None:
        return None
    sid = re.match(r"\[(S\d{5,})\]", m.group(4))
    return {"time": m.group(1), "category": cat, "result": res, "message": m.group(4),
            "schedule": sid.group(1) if sid else None}


def parse_when(s, end=False):
    """'2026-12-29' / '2026-12-29 10:15[:00]' / today / yesterday → datetime.
    날짜만 주면 end=False 는 그날 0시, end=True 는 그날 끝."""
    if s is None or isinstance(s, datetime):
        return s
    t = str(s).strip()
    if not t:
        return None
    low = t.lower()
    if low in ("today", "오늘"):
        t = date.today().isoformat()
    elif low in ("yesterday", "어제"):
        t = (date.today() - timedelta(days=1)).isoformat()
    t = t.replace("T", " ").replace("/", "-").replace(".", "-")
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            v = datetime.strptime(t, f)
            return v.replace(second=59) if end and f.endswith("%M") else v
        except ValueError:
            pass
    for f in ("%Y-%m-%d", "%Y%m%d"):
        try:
            d = datetime.strptime(t, f).date()
            return datetime.combine(d, dtime(23, 59, 59) if end else dtime())
        except ValueError:
            pass
    raise ValueError(f"'{s}' is not a date (YYYY-MM-DD [HH:MM[:SS]])")


class Filter:
    """로그 조건: 날짜 범위 · 구분 · 결과 · 내용 · 스케줄 일련번호."""

    def __init__(self, date_from=None, date_to=None, category=None, result=None,
                 text=None, schedule=None):
        a, b = parse_when(date_from), parse_when(date_to, end=True)
        self.a = f"{a:%Y-%m-%d %H:%M:%S}" if a else ""
        self.b = f"{b:%Y-%m-%d %H:%M:%S}" if b else "9999"
        self.category = self._need(category, category_key, CATEGORIES, "category")
        self.result = self._need(result, result_key, RESULTS, "result")
        self.words = str(text or "").lower().replace("캡쳐", "캡처").split()
        self.schedule = str(schedule or "").strip().upper() or None

    @staticmethod
    def _need(v, fn, table, what):
        if v in (None, ""):
            return None
        k = fn(v)
        if k is None:
            raise ValueError(f"unknown {what} '{v}' ("
                             + ", ".join(f"{k}/{n[0]}" for k, n in table.items()) + ")")
        return k

    def day_ok(self, d):
        s = d.isoformat()
        return self.a[:10] <= s <= self.b[:10] if self.b != "9999" else self.a[:10] <= s

    def ok(self, e):
        if not (self.a <= e["time"] <= self.b):
            return False
        if self.category and e["category"] != self.category:
            return False
        if self.result and e["result"] != self.result:
            return False
        if self.schedule and e["schedule"] != self.schedule:
            return False
        if self.words:
            low = e["message"].lower().replace("캡쳐", "캡처")
            return all(w in low for w in self.words)
        return True


def search(flt=None, limit=200, **kw):
    """조건에 맞는 로그 — 최신순. 항목: time·category·result·message·schedule"""
    flt = flt or Filter(**kw)
    out = []
    for d, p in _files():
        if not flt.day_ok(d):
            continue
        try:
            with open(p, "rb") as f:
                lines = f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            continue
        for ln in reversed(lines):
            e = parse_line(ln)
            if e and flt.ok(e):
                out.append(e)
                if len(out) >= limit:
                    return out
    return out


class Follower:
    """새로 추가된 줄만 읽기(로그 창의 실시간 갱신)."""

    def __init__(self):
        self.path = _path(date.today())
        self.pos = self._size(self.path)

    @staticmethod
    def _size(p):
        try:
            return os.path.getsize(p)
        except OSError:
            return 0

    def _read(self):
        size = self._size(self.path)
        if size <= self.pos:
            return []
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read()
        cut = data.rfind(b"\n") + 1          # 쓰는 중인 마지막 줄은 다음에
        self.pos += cut
        return data[:cut].decode("utf-8", "replace").splitlines()

    def poll(self):
        """새 항목(오래된 것 → 최신 순서)."""
        try:
            lines = self._read()
            today = _path(date.today())
            if today != self.path:           # 날짜가 바뀜 → 새 파일
                self.path, self.pos = today, 0
                lines += self._read()
        except OSError:
            return []
        return [e for e in map(parse_line, lines) if e]
