# -*- coding: utf-8 -*-
"""
스케줄 캡처 — 정해 둔 시간에 모니터/창을 캡처해 지정한 폴더에 저장.

저장: 설정 폴더\\schedules.json   {"seq": 마지막 번호, "items": [스케줄...]}
앱(화면)·sccap·AI 가 같은 함수를 쓴다. 실제 캡처는 실행 중인 앱의 Engine 이 한다.

주기(period):
  {"kind": "day|hour|minute|second", "every": N, "time": "HH:MM:SS"}   N일/시간/분/초마다
      (hour 는 MM:SS, minute 는 SS 만 쓴다)
  {"kind": "week", "days": [0=월 .. 6=일], "time": "HH:MM:SS"}
  {"kind": "once", "at": "YYYY-MM-DD HH:MM:SS"}
"""

import os
import re
import sys
import json
import time
import threading
from datetime import datetime, date, time as dtime, timedelta

import instance
import applog
import capture_api as api
from capture_api import ApiError

IS_MAC = sys.platform == "darwin"
DEFAULT_PATTERN = "{id}_{yyyymmdd}_{HHiiss}.png"
KINDS = ("day", "hour", "minute", "second", "week", "once")
GRACE = 60                # 이보다 늦으면(절전·앱 꺼짐) 놓친 것으로 본다(초)
FMT = "%Y-%m-%d %H:%M:%S"
_mem_lock = threading.RLock()


# ------------------------------------------------------------------
# 저장
# ------------------------------------------------------------------
def store_path():
    return os.path.join(instance.data_dir(), "schedules.json")


def stamp():
    """바뀌었는지 비교용(수정 시각·크기)."""
    try:
        st = os.stat(store_path())
        return st.st_mtime_ns, st.st_size
    except OSError:
        return 0, 0


def _load():
    p = store_path()
    for i in range(5):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            return {"seq": int(d.get("seq", 0)), "items": list(d.get("items", []))}
        except FileNotFoundError:
            return {"seq": 0, "items": []}
        except OSError:                      # 다른 프로세스가 바꾸는 순간(Windows)
            time.sleep(0.03)
        except ValueError as e:
            raise ApiError("io_error", f"schedules.json is damaged: {e}")
    raise ApiError("io_error", "cannot read schedules.json")


def _save(d):
    p = store_path()
    tmp = f"{p}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    for i in range(20):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:              # 읽는 중이면 잠깐 뒤 다시
            time.sleep(0.03)
    os.remove(tmp)
    raise ApiError("io_error", "cannot write schedules.json")


class _Edit:
    """잠그고 읽기 → 고치기 → 저장(앱과 sccap 이 동시에 바꿔도 안전)."""

    def __enter__(self):
        _mem_lock.acquire()
        self.lock = instance.FileLock(store_path() + ".lock")
        try:
            if not self.lock.acquire(5.0):
                raise ApiError("busy", "schedules are being changed by another program")
            self.d = _load()
        except BaseException:
            self.lock.release()
            _mem_lock.release()
            raise
        return self.d

    def __exit__(self, et, ev, tb):
        try:
            if et is None:
                _save(self.d)
        finally:
            self.lock.release()
            _mem_lock.release()
        return False


def _find(d, sid):
    sid = norm_id(sid)
    for it in d["items"]:
        if it["id"] == sid:
            return it
    raise ApiError("schedule_not_found", f"no schedule {sid}",
                   hint="run `sccap schedule list`")


def norm_id(sid):
    """'1' / 's1' / 'S00001' → 'S00001'"""
    m = re.fullmatch(r"\s*[sS]?0*(\d+)\s*", str(sid or ""))
    if not m:
        raise ApiError("bad_args", f"'{sid}' is not a schedule number (S00001)")
    return f"S{int(m.group(1)):05d}"


def items():
    return _load()["items"]


def get(sid):
    return _find(_load(), sid)


def next_id():
    return f"S{_load()['seq'] + 1:05d}"


# ------------------------------------------------------------------
# 주기
# ------------------------------------------------------------------
_UNITS = {"day": ("day", "days", "d", "일"), "hour": ("hour", "hours", "h", "hr", "시간"),
          "minute": ("minute", "minutes", "min", "mins", "m", "분"),
          "second": ("second", "seconds", "sec", "secs", "s", "초")}
_DAYS = (("mon", "월"), ("tue", "화"), ("wed", "수"), ("thu", "목"), ("fri", "금"),
         ("sat", "토"), ("sun", "일"))


def _hms(text, kind="day"):
    """시각 글자 → 'HH:MM:SS'. hour 는 'MM[:SS]', minute 는 'SS' 로 읽는다."""
    t = str(text if text is not None else "").strip()
    if not t:
        return "00:00:00"
    try:
        v = [int(x) for x in t.split(":")]
    except ValueError:
        v = None
    if v and len(v) <= 3:
        if kind == "hour":
            v = [0] + v + [0] if len(v) == 1 else [0] + v if len(v) == 2 else [0] + v[1:]
        elif kind == "minute":
            v = [0, 0, v[-1]]
        else:
            v = v + [0] * (3 - len(v))
        if 0 <= v[0] < 24 and 0 <= v[1] < 60 and 0 <= v[2] < 60:
            return "%02d:%02d:%02d" % tuple(v)
    raise ApiError("bad_args", f"'{text}' is not a time "
                   + {"hour": "(MM:SS)", "minute": "(SS)"}.get(kind, "(HH:MM:SS)"))


def _when(text):
    try:
        w = applog.parse_when(text)
        if w is None or len(str(text).strip()) < 12:
            raise ValueError
        return w
    except ValueError:
        raise ApiError("bad_args", f"'{text}' is not a date and time (YYYY-MM-DD HH:MM:SS)")


def _weekdays(v):
    out = set()
    parts = v if isinstance(v, (list, tuple)) else re.split(r"[,\s]+", str(v).strip())
    for p in parts:
        if isinstance(p, int) and 0 <= p <= 6:
            out.add(p)
            continue
        w = str(p).strip().lower()
        if not w:
            continue
        if w in ("weekday", "weekdays", "평일"):
            out |= {0, 1, 2, 3, 4}
        elif w in ("weekend", "weekends", "주말"):
            out |= {5, 6}
        else:
            k = next((i for i, (en, ko) in enumerate(_DAYS)
                      if w[:3] == en or w in (ko, ko + "요일")), None)
            if k is None:
                raise ApiError("bad_args", f"'{p}' is not a weekday (mon,tue,wed,thu,fri,sat,sun)")
            out.add(k)
    if not out:
        raise ApiError("bad_args", "choose at least one weekday")
    return sorted(out)


def parse_period(every=None, at=None, weekdays=None, once=None):
    """CLI·AI 의 글자 값 → period. every='10 minutes', at='09:00:00', weekdays='mon,wed',
    once='2026-12-31 18:00:00' (every / weekdays / once 중 하나)."""
    given = [k for k, v in (("every", every), ("weekdays", weekdays), ("once", once))
             if v not in (None, "", [])]
    if len(given) != 1:
        raise ApiError("bad_args", "give exactly one of every, weekdays, once")
    if given[0] == "once":
        if at and len(str(once).strip()) <= 10:      # 날짜와 시각을 따로 준 경우
            once = f"{str(once).strip()} {_hms(at)}"
        return {"kind": "once", "at": _when(once).strftime(FMT)}
    if given[0] == "weekdays":
        return {"kind": "week", "days": _weekdays(weekdays), "time": _hms(at)}
    m = re.fullmatch(r"\s*매?\s*(\d*)\s*([A-Za-z가-힣]+?)\s*(?:마다)?\s*", str(every))
    kind = next((k for k, names in _UNITS.items()
                 if m and m.group(2).lower() in names), None)
    if kind is None:
        raise ApiError("bad_args", f"'{every}' is not an interval "
                       "(e.g. '1 day', '2 hours', '10 minutes', '30 seconds')")
    return check_period({"kind": kind, "every": int(m.group(1) or 1),
                         "time": _hms(at, kind)})


def check_period(p):
    """period 검사·정리."""
    kind = (p or {}).get("kind")
    if kind not in KINDS:
        raise ApiError("bad_args", "unknown period")
    if kind == "once":
        return {"kind": kind, "at": _when(p.get("at")).strftime(FMT)}
    if kind == "week":
        return {"kind": kind, "days": _weekdays(p.get("days") or []),
                "time": _hms(p.get("time"))}
    try:
        n = int(p.get("every", 1))
    except (TypeError, ValueError):
        n = 0
    if not 1 <= n <= 9999:
        raise ApiError("bad_args", "the interval must be 1 to 9999")
    h, m, s = _hms(p.get("time")).split(":")
    t = {"day": f"{h}:{m}:{s}", "hour": f"00:{m}:{s}", "minute": f"00:00:{s}",
         "second": "00:00:00"}[kind]
    return {"kind": kind, "every": n, "time": t}


def next_run(p, after, anchor=None):
    """after 다음에 실행할 시각(없으면 None). anchor: N일마다 등을 세기 시작하는 날."""
    if p["kind"] == "once":
        at = datetime.strptime(p["at"], FMT)
        return at if at > after else None
    h, m, s = (int(x) for x in p["time"].split(":"))
    if p["kind"] == "week":
        for i in range(8):
            d = after.date() + timedelta(days=i)
            c = datetime.combine(d, dtime(h, m, s))
            if d.weekday() in p["days"] and c > after:
                return c
        return None
    base = datetime.combine(anchor or after.date(), dtime(h, m, s))
    step = timedelta(**{p["kind"] + "s": p["every"]})
    if after < base:
        return base
    return base + ((after - base) // step + 1) * step


def describe(p, lang="ko"):
    """주기를 사람이 읽는 글로."""
    ko = lang == "ko"
    k = p["kind"]
    if k == "once":
        return p["at"]
    if k == "week":
        d = p["days"]
        if ko:
            names = ("매일" if len(d) == 7 else "평일" if d == [0, 1, 2, 3, 4] else
                     "주말" if d == [5, 6] else "매주 " + "·".join(_DAYS[i][1] for i in d))
        else:
            names = "Every day" if len(d) == 7 else ", ".join(
                _DAYS[i][0].capitalize() for i in d)
        return f"{names} {p['time']}"
    n, t = p["every"], p["time"]
    tail = {"day": t, "hour": t[3:], "minute": t[6:], "second": ""}[k]
    if ko:
        u = {"day": "일", "hour": "시간", "minute": "분", "second": "초"}[k]
        head = f"매{u}" if n == 1 else f"{n}{u}마다"
        tail = {"day": tail, "hour": f"{t[3:5]}분 {t[6:]}초", "minute": f"{t[6:]}초",
                "second": ""}[k]
    else:
        head = f"Every {k}" if n == 1 else f"Every {n} {k}s"
        tail = {"day": tail, "hour": f"at {tail}", "minute": f"at :{tail}", "second": ""}[k]
    return f"{head} {tail}".strip()


# ------------------------------------------------------------------
# 이름 · 폴더 · 파일 이름 형식
# ------------------------------------------------------------------
_BAD = '\\/:*?"<>|'
_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$")


def check_name(name):
    n = " ".join(str(name or "").split())
    if not n:
        raise ApiError("bad_args", "the schedule name is empty")
    if any(c in _BAD or ord(c) < 32 for c in n) or n.endswith(".") or _RESERVED.match(n):
        raise ApiError("bad_args", f"the name is used as a folder name and cannot contain "
                       f"{' '.join(_BAD)}")
    if len(n) > 80:
        raise ApiError("bad_args", "the name is too long (80 characters)")
    return n


def default_dir(name):
    return os.path.join(api.default_out_dir(), name)


def folder(it):
    """저장 폴더(dir 이 비어 있으면 기본 저장 폴더 > 스케줄명)."""
    return it.get("dir") or default_dir(it["name"])


_TIME_VARS = (("yyyy", "%Y"), ("yy", "%y"), ("mm", "%m"), ("dd", "%d"),
              ("hh", "%H"), ("ii", "%M"), ("ss", "%S"))
_TIME_ONLY = re.compile(r"(?i)(?:yyyy|yy|mm|dd|hh|ii|ss|[-_. ])+")


def _var(name, it, now, size):
    low = name.lower()
    if low == "id":
        return it["id"]
    if low == "name":
        return it["name"]
    if low == "target":
        t = it["target"]
        return (f"monitor{t['monitor']}" if t["type"] == "monitor"
                else t.get("app") or t.get("title") or "window")
    if low in ("w", "h"):
        return str(size[0 if low == "w" else 1])
    if _TIME_ONLY.fullmatch(name) and re.search(r"[A-Za-z]", name):
        for k, f in _TIME_VARS:
            low = low.replace(k, now.strftime(f))
        return low
    raise ApiError("bad_args", f"unknown variable {{{name}}} in the file name",
                   hint="variables: {id} {name} {target} {yyyymmdd} {HHiiss} {w} {h}")


def file_name(pattern, it, now, size=(1920, 1080)):
    """파일 이름 형식 → 실제 파일 이름(확장자 .png/.jpg, 없으면 .png)."""
    out = re.sub(r"\{([^{}]*)\}", lambda m: _var(m.group(1), it, now, size), pattern)
    if "{" in out or "}" in out:
        raise ApiError("bad_args", "unmatched { } in the file name")
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", out)


def check_pattern(p):
    p = str(p or "").strip() or DEFAULT_PATTERN
    ext = os.path.splitext(re.sub(r"\{[^{}]*\}", "x", p))[1].lower()
    if ext not in (".png", ".jpg", ".jpeg"):
        p += ".png"
    if any(c in _BAD for c in p):
        raise ApiError("bad_args", f"the file name cannot contain {' '.join(_BAD)}")
    file_name(p, {"id": "S00001", "name": "n",
                  "target": {"type": "monitor", "monitor": 1}}, datetime.now())
    if not re.sub(r"(?i)(\.(png|jpe?g))+$", "", p).strip(" ."):
        raise ApiError("bad_args", "the file name is empty")
    return p


# ------------------------------------------------------------------
# 대상
# ------------------------------------------------------------------
def make_target(window=None, monitor=None):
    """창(번호·제목 일부·프로그램명) 또는 모니터 번호 → target."""
    if (window in (None, "")) == (monitor in (None, "")):
        raise ApiError("bad_args", "give exactly one of window, monitor")
    if monitor not in (None, ""):
        try:
            n = int(monitor)
        except (TypeError, ValueError):
            raise ApiError("bad_args", f"'{monitor}' is not a monitor number")
        if not 1 <= n <= len(api.monitors_sorted()):
            raise ApiError("monitor_not_found", f"there is no monitor {n}",
                           hint="run `sccap monitors`")
        return {"type": "monitor", "monitor": n}
    _h, i = api.find_window(window)
    return window_target(i)


def window_target(info):
    app = info.get("app") or (api._proc_name(info.get("pid")) if not IS_MAC else "")
    return {"type": "window", "id": int(info["id"]), "app": app,
            "title": info.get("title") or ""}


def check_target(t):
    if (t or {}).get("type") == "monitor" and int(t.get("monitor") or 0) >= 1:
        return {"type": "monitor", "monitor": int(t["monitor"])}
    if (t or {}).get("type") == "window" and (t.get("app") or t.get("title")):
        return {"type": "window", "id": int(t.get("id") or 0), "app": t.get("app") or "",
                "title": t.get("title") or ""}
    raise ApiError("bad_args", "choose a monitor or a window")


def describe_target(t, lang="ko"):
    if t["type"] == "monitor":
        return f"{'모니터' if lang == 'ko' else 'Monitor'} {t['monitor']}"
    return " — ".join(x for x in (t.get("app"), t.get("title")) if x)


def _all_windows():
    wins = api._raw_windows()
    if IS_MAC:                               # 최소화·다른 데스크톱의 창도 뒤에 덧붙임
        seen = {i["id"] for _h, i in wins}
        for w in api.pm.list_windows(on_screen=False):
            x, y, ww, hh = w["ref"].rect
            if int(w["ref"].wid) not in seen:
                wins.append((w["ref"], {"id": int(w["ref"].wid), "title": w["title"],
                                        "app": w["app"], "pid": w["pid"], "x": x, "y": y,
                                        "w": ww, "h": hh, "minimized": True}))
    return wins


def find_target_window(t):
    """저장해 둔 창 찾기: 같은 창 → 같은 프로그램·제목 → 제목 일부 → 그 프로그램의 유일한 창.
    엉뚱한 창을 찍지 않도록 여러 개가 남으면 못 찾은 것으로 한다."""
    app, title, wid = t.get("app") or "", t.get("title") or "", int(t.get("id") or 0)
    wins = [(h, i) for h, i in _all_windows()
            if not app or i["app"].lower() == app.lower()]
    for h, i in wins:
        if i["id"] == wid:
            return h
    if wid and not IS_MAC:                   # 다른 가상 데스크톱에 있는 같은 창
        g = api.win32gui
        if g.IsWindow(wid) and g.IsWindowVisible(wid) and app:
            pid = api.win32process.GetWindowThreadProcessId(wid)[1]
            if api._proc_name(pid).lower() == app.lower():
                return wid
    low = title.lower()
    for test in (lambda i: i["title"] == title,
                 lambda i: low and i["title"] and (low in i["title"].lower()
                                                   or i["title"].lower() in low)):
        hit = [h for h, i in wins if test(i)]
        if hit:
            return hit[0]
    if app and len(wins) == 1:
        return wins[0][0]
    raise ApiError("window_not_found",
                   f"창을 찾을 수 없음: {describe_target(t)}" if applog.lang() == "ko"
                   else f"window not found: {describe_target(t, 'en')}")


# ------------------------------------------------------------------
# 캡처(가려져 있어도, 최소화돼 있어도 — 포커스를 빼앗지 않음)
# ------------------------------------------------------------------
def grab_window(h, raise_ok=True):
    """→ (이미지, 옛 화면일 수 있는지). raise_ok=False: 다른 캡처 중 → 창을 건드리지 않음"""
    if IS_MAC:
        img, stale = None, False
        for k in range(2):                       # 최소화되는 도중이면 한 번 더
            if api.pm.window_minimized(h):
                with api.pm.unminimized(h) as ok:
                    img = api.pm.grab_window(h) if ok else None
            else:
                img, stale = api.window_image_fresh(h, raise_ok)
            if img is not None:
                break
            time.sleep(1.0)
        if img is None:
            raise ApiError("capture_failed", "창을 캡처하지 못함(최소화된 창은 '손쉬운 사용' 권한 필요)"
                           if applog.lang() == "ko" else "could not capture the window "
                           "(a minimized window needs the Accessibility permission)")
        return img, stale
    g = api.win32gui
    if api.ctypes.windll.user32.IsHungAppWindow(h):
        raise ApiError("not_responding", "창이 응답하지 않음" if applog.lang() == "ko"
                       else "the window is not responding")
    placed = None
    if g.IsIconic(h):                            # 최소화 → 활성화하지 않고 맨 뒤에 잠깐 복원
        placed = g.GetWindowPlacement(h)
        g.ShowWindow(h, 4)                       # SW_SHOWNOACTIVATE
        g.SetWindowPos(h, 1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        time.sleep(0.6)
    try:
        for _ in range(3):
            img, stale = api.window_image_fresh(h, raise_ok)
            if img is not None:
                return img, stale
            time.sleep(0.2)
        raise ApiError("capture_failed", "창을 캡처하지 못함" if applog.lang() == "ko"
                       else "could not capture the window")
    except ApiError:
        raise
    except Exception as e:
        raise ApiError("capture_failed", f"{type(e).__name__}: {e}")
    finally:
        if placed is not None:
            try:                                 # 원래 상태(최대화였는지 등)까지 되돌림
                g.SetWindowPlacement(h, (placed[0], 7) + tuple(placed[2:]))
            except Exception:
                pass


def grab_target(t, raise_ok=True):
    api._check_permission()
    if t["type"] == "window":
        try:
            h = find_target_window(t)
        except ApiError:
            if not IS_MAC:
                raise
            time.sleep(1.0)                      # 최소화되는 움직임 동안 목록에서 빠질 수 있음
            h = find_target_window(t)
        return grab_window(h, raise_ok)
    mons = api.monitors_sorted()
    if t["monitor"] > len(mons):
        raise ApiError("monitor_not_found",
                       f"모니터 {t['monitor']}이(가) 연결되어 있지 않음" if applog.lang() == "ko"
                       else f"monitor {t['monitor']} is not connected")
    try:
        return api._screen_image(mons[t["monitor"] - 1]), False
    except Exception as e:                       # 화면 잠금 등
        raise ApiError("capture_failed", f"{type(e).__name__}: {e}")


def capture(it, now=None, raise_ok=True):
    """스케줄의 대상을 지금 캡처해 저장 → (파일 경로, 옛 화면일 수 있는지)."""
    now = now or datetime.now()
    img, stale = grab_target(it["target"], raise_ok)
    d = folder(it)
    name = file_name(it["pattern"], it, now, (img.shape[1], img.shape[0]))
    path = os.path.join(d, name)
    base, ext = os.path.splitext(path)
    k = 2
    while os.path.exists(path):                  # 같은 이름이 있으면 _2, _3 …
        path = f"{base}_{k}{ext}"
        k += 1
    return api.save_image(img, out=path)[0], stale


# ------------------------------------------------------------------
# 등록 · 수정 · 시작 · 중지 · 삭제
# ------------------------------------------------------------------
_OPS = {"add": ("등록", "Added"), "edit": ("수정", "Edited"), "start": ("시작", "Started"),
        "stop": ("중지", "Stopped"), "capture": ("캡처", "Capture"),
        "delete": ("삭제", "Deleted"), "missed": ("캡처", "Capture")}


def _log(it, op, ok=True, detail=""):
    word = _OPS[op][0 if applog.lang() == "ko" else 1]
    applog.log("schedule", ok, f"[{it['id']}] {it['name']} {word} {detail}".rstrip())


def status(it):
    """running(진행중) / done(완료) / stopped(중지) / error(에러)"""
    if it.get("error"):
        return "error"
    if it.get("active"):
        return "running"
    return "done" if it.get("finished") else "stopped"


def _plan(it, now=None):
    """다음 실행 시각을 정한다. 특정 날짜 시간이 이미 지났으면 오류."""
    nx = next_run(it["period"], now or datetime.now(), date.fromisoformat(it["anchor"]))
    if nx is None:
        raise ApiError("bad_args", "이미 지난 날짜·시간입니다." if applog.lang() == "ko"
                       else "that date and time has already passed",
                       hint=it["period"].get("at"))
    it.update(active=True, finished=False, error=None, next=nx.strftime(FMT))


def _make_folder(it):
    try:
        os.makedirs(folder(it), exist_ok=True)
    except OSError as e:
        raise ApiError("io_error", f"cannot create folder: {e}")


def _fields(f):
    out = {}
    if "name" in f:
        out["name"] = check_name(f["name"])
    if "target" in f:
        out["target"] = check_target(f["target"])
    if "period" in f:
        out["period"] = check_period(f["period"])
    if "dir" in f:
        d = str(f["dir"] or "").strip()
        out["dir"] = os.path.abspath(os.path.expanduser(d)) if d else ""
    if "pattern" in f:
        out["pattern"] = check_pattern(f["pattern"])
    return out


def add(name, target, period, dir="", pattern=None, active=True):
    new = _fields({"name": name, "target": target, "period": period, "dir": dir,
                   "pattern": pattern})
    now = datetime.now()
    with _Edit() as d:
        d["seq"] += 1                            # 지운 번호는 다시 쓰지 않는다
        it = dict(new, id=f"S{d['seq']:05d}", anchor=now.date().isoformat(),
                  created=now.strftime(FMT), last=None, last_file=None, next=None,
                  active=False, finished=False, error=None)
        if active:
            _plan(it, now)
        _make_folder(it)
        d["items"].append(it)
    _log(it, "add")
    return it


def update(sid, **changes):
    """준 항목만 바꾼다(name·target·period·dir·pattern)."""
    new = _fields(changes)
    if not new:
        raise ApiError("bad_args", "nothing to change")
    with _Edit() as d:
        it = _find(d, sid)
        old_period, was = it["period"], status(it)
        it.update(new)
        if it["period"] != old_period:
            it["anchor"] = date.today().isoformat()
            if it.get("active") or was in ("done", "error"):   # 끝난 스케줄도 새 시간으로 다시
                _plan(it)
        _make_folder(it)
    _log(it, "edit")
    return it


def start(sid):
    with _Edit() as d:
        it = _find(d, sid)
        if it.get("active") and not it.get("error"):
            return it
        _plan(it)
    _log(it, "start")
    return it


def stop(sid):
    with _Edit() as d:
        it = _find(d, sid)
        if not it.get("active"):
            return it
        it.update(active=False, finished=False, error=None, next=None)
    _log(it, "stop")
    return it


def delete(sid):
    """스케줄 정보만 삭제(로그·폴더·파일은 그대로). 앱 화면에서만 쓴다(API·AI 제외)."""
    with _Edit() as d:
        it = _find(d, sid)
        d["items"].remove(it)
    _log(it, "delete")
    return it


def command(op, sid=None, a=None):
    """CLI·AI 의 글자 값으로 실행. op: add / update / start / stop (삭제는 앱 화면에서만).
    a: name, window|monitor, every|weekdays|once, at, dir, pattern"""
    a = {k: v for k, v in (a or {}).items() if v not in (None, "", [])}
    if op in ("start", "stop"):
        return (start if op == "start" else stop)(sid)
    if op == "delete":
        raise ApiError("not_allowed", "schedules can only be deleted in the app",
                       hint="the user can delete it in the schedule's edit window")
    if op not in ("add", "update"):
        raise ApiError("bad_args", f"unknown schedule command '{op}'")
    f = {k: a[k] for k in ("name", "dir", "pattern") if k in a}
    if "window" in a or "monitor" in a:
        f["target"] = make_target(a.get("window"), a.get("monitor"))
    when = {k: a.get(k) for k in ("every", "at", "weekdays", "once")}
    if any(when[k] for k in ("every", "weekdays", "once")):
        f["period"] = parse_period(**when)
    elif when["at"] and op == "update":          # 시각만 바꾸기
        p = dict(get(sid)["period"])
        if p["kind"] == "once":
            p["at"] = f"{p['at'][:10]} {_hms(when['at'])}"
        else:
            p["time"] = _hms(when["at"], p["kind"])
        f["period"] = p
    if op == "update":
        return update(sid, **f)
    miss = [k for k in ("name", "target", "period") if k not in f]
    if miss:
        raise ApiError("bad_args", "missing: " + ", ".join(
            {"target": "window or monitor", "period": "every, weekdays or once"}.get(m, m)
            for m in miss))
    return add(**f)


def public(it):
    """API 결과에 쓰는 모양."""
    return {"id": it["id"], "name": it["name"], "status": status(it),
            "active": bool(it.get("active")), "period": describe(it["period"], "en"),
            "period_detail": it["period"], "target": it["target"], "dir": folder(it),
            "pattern": it["pattern"], "next": it.get("next"), "last": it.get("last"),
            "last_file": it.get("last_file"), "error": it.get("error")}


# ------------------------------------------------------------------
# 실행기 — 앱에서 하나만 돌린다(주 앱)
# ------------------------------------------------------------------
class Engine:
    """0.1초마다 시간이 된 스케줄을 찾아 캡처. wait(): True 면 모니터 캡처를 잠깐 미룬다
    (영역 선택 화면이 떠 있는 동안 어두운 화면이 찍히지 않게)."""

    def __init__(self, hold=None):
        self.hold = hold or (lambda: False)
        self._stop = threading.Event()
        self._stamp = None
        self._items = []
        self.th = threading.Thread(target=self._run, daemon=True, name="schedule")

    def start(self):
        self.th.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as e:
                applog.log("schedule", False, f"{type(e).__name__}: {e}")
                self._stop.wait(5)
            self._stop.wait(0.1)

    def tick(self, now=None):
        st = stamp()
        if st != self._stamp:
            self._items, self._stamp = items(), st
        now = now or datetime.now()
        for it in self._items:
            nx = it.get("next")
            if not it.get("active") or not nx or self._stop.is_set():
                continue
            due = datetime.strptime(nx, FMT)
            if due > now:
                continue
            if self.hold() and (now - due).total_seconds() < GRACE / 2:
                continue
            self._fire(it, due, now)

    def _fire(self, it, due, now):
        late = (now - due).total_seconds() > GRACE
        path = code = msg = None
        stale = False
        if late:
            code = "missed"
            msg = (f"실행 시각({due:{FMT}})에 프로그램이 꺼져 있었거나 절전 상태였음"
                   if applog.lang() == "ko" else
                   f"the app was not running or the computer slept at {due:{FMT}}")
        else:
            try:
                path, stale = capture(it, due, not self.hold() and not api.capture_busy())
            except ApiError as e:
                code, msg = e.code, e.message
            except Exception as e:
                code, msg = "internal", f"{type(e).__name__}: {e}"
        try:
            with _Edit() as d:
                cur = next((x for x in d["items"] if x["id"] == it["id"]), None)
                if cur is not None:
                    self._after(cur, it, due, path, code, msg)
        finally:
            _log(it, "missed" if late else "capture", path is not None,
                 os.path.basename(path) + (("" if not stale else
                                            " (가려진 창: 이전 화면일 수 있음)" if applog.lang() == "ko"
                                            else " (covered window: may be an older picture)"))
                 if path else f"{code} {msg}")

    @staticmethod
    def _after(cur, it, due, path, code, msg):
        if path:
            cur["last"], cur["last_file"] = datetime.now().strftime(FMT), path
        if not cur.get("active") or cur.get("next") != it.get("next"):
            return                               # 찍는 사이 중지·수정됨 → 새 계획을 따름
        once = cur["period"]["kind"] == "once"
        if path:
            cur["error"] = None
        elif once or code != "missed":           # 반복 스케줄이 놓친 것은 기록만 하고 계속
            cur["error"] = {"code": code, "message": msg}
        if once:
            cur.update(active=False, finished=True, next=None)
        else:                                    # 밀린 시각은 건너뛰고 지금 이후로
            nx = next_run(cur["period"], max(due, datetime.now()),
                          date.fromisoformat(cur["anchor"]))
            cur["next"] = nx.strftime(FMT)
