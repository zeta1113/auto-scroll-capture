# -*- coding: utf-8 -*-
"""
ScrollCapture 프로그래밍 API — CLI(sccap)와 앱 안 AI 어시스턴트가 함께 쓴다.

모든 함수는 JSON 으로 바꿀 수 있는 dict 를 돌려주고, 실패하면 ApiError(code, message)를 낸다.
  list_windows()                     열린 창 목록
  list_monitors()                    모니터 목록
  doctor()                           버전·권한·저장 폴더 점검
  shot(target, ...)                  스크롤 없이 한 장
  scroll(target, ...)                스크롤 캡처
  crop(path, box=..., trim=...)      이미지 자르기
  image_info(path)                   이미지 크기
target: {"window": "번호|제목 일부|프로그램명"} / {"monitor": N} / {"region": [x,y,w,h]} / {"all": True}
"""

import os
import sys
import time
import threading
from datetime import datetime

import numpy as np
import cv2

import scroll_capture as sc

IS_MAC = sc.IS_MAC
pm = sc.pm
if not IS_MAC:
    import ctypes
    from ctypes import wintypes
    import win32gui
    import win32process
    import win32api

# 오류 코드 → CLI 종료 코드
EXIT_CODES = {
    "bad_args": 2,
    "window_not_found": 3, "window_ambiguous": 3, "monitor_not_found": 3,
    "file_not_found": 3, "schedule_not_found": 3, "not_allowed": 9,
    "permission_denied": 4,
    "cancelled": 5,
    "busy": 6,
    "no_scroll": 7,
    "confirm_required": 8,
}


class ApiError(Exception):
    def __init__(self, code, message, hint=None, extra=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.extra = extra or {}

    def to_dict(self):
        d = {"ok": False, "error": {"code": self.code, "message": self.message}}
        if self.hint:
            d["error"]["hint"] = self.hint
        d["error"].update(self.extra)
        return d


# ------------------------------------------------------------------
# 창 / 모니터
# ------------------------------------------------------------------
def _proc_name(pid):
    """프로세스 실행 파일 이름(확장자 제외). 실패 시 ''."""
    try:
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, int(pid))   # QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(520)
            n = wintypes.DWORD(520)
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                return os.path.splitext(os.path.basename(buf.value))[0]
        finally:
            k32.CloseHandle(h)
    except Exception:
        pass
    return ""


def _cloaked(h):
    """숨겨진(Cloaked) UWP/가상 데스크톱 창인지."""
    try:
        v = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(h), 14, ctypes.byref(v), ctypes.sizeof(v))
        return v.value != 0
    except Exception:
        return False


_SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                 "Windows.UI.Core.CoreWindow"}


def _raw_windows():
    """[(handle, info dict)] 앞(위) → 뒤 순서."""
    out = []
    if IS_MAC:
        for w in pm.list_windows():
            ref = w["ref"]
            x, y, ww, hh = ref.rect
            out.append((ref, {"id": int(ref.wid), "title": w["title"],
                              "app": w["app"], "pid": w["pid"],
                              "x": x, "y": y, "w": ww, "h": hh,
                              "minimized": False}))
        return out
    own = os.getpid()

    def cb(h, _):
        try:
            if not win32gui.IsWindowVisible(h) or _cloaked(h):
                return True
            if win32gui.GetWindow(h, 4):          # GW_OWNER: 소유된 보조 창 제외
                return True
            ex = win32gui.GetWindowLong(h, -20)   # GWL_EXSTYLE
            if ex & 0x80:                          # WS_EX_TOOLWINDOW
                return True
            title = win32gui.GetWindowText(h)
            if not title or win32gui.GetClassName(h) in _SKIP_CLASSES:
                return True
            pid = win32process.GetWindowThreadProcessId(h)[1]
            if pid == own:
                return True
            mini = bool(win32gui.IsIconic(h))
            x, y, ww, hh = sc.get_window_rect(h)
            if not mini and (ww < 80 or hh < 60):
                return True
            out.append((h, {"id": int(h), "title": title, "app": _proc_name(pid),
                            "pid": int(pid), "x": x, "y": y, "w": ww, "h": hh,
                            "minimized": mini}))
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(cb, None)
    except Exception:
        pass
    return out


def monitors_sorted():
    """모니터 사각형 목록 — 왼쪽→오른쪽(같으면 위→아래) 순서. 번호는 이 순서로 1, 2, ..."""
    return sorted((tuple(m) for m in sc.get_monitors()), key=lambda m: (m[0], m[1]))


def _monitor_of(x, y, w, h, mons=None):
    mons = mons or monitors_sorted()
    cx, cy = x + w // 2, y + h // 2
    for i, (mx, my, mw, mh) in enumerate(mons, start=1):
        if mx <= cx < mx + mw and my <= cy < my + mh:
            return i
    best, area = None, 0                    # 가운데가 화면 밖이면 가장 많이 겹치는 모니터
    for i, (mx, my, mw, mh) in enumerate(mons, start=1):
        a = max(0, min(x + w, mx + mw) - max(x, mx)) * max(0, min(y + h, my + mh) - max(y, my))
        if a > area:
            best, area = i, a
    return best


def list_windows():
    mons = monitors_sorted()
    wins = []
    for _h, info in _raw_windows():
        info = dict(info)
        info["monitor"] = (None if info.get("minimized")
                           else _monitor_of(info["x"], info["y"], info["w"], info["h"], mons))
        wins.append(info)
    return {"ok": True, "windows": wins}


def list_monitors():
    prim = tuple(sc.primary_screen())
    mons = []
    for i, (x, y, w, h) in enumerate(monitors_sorted(), start=1):
        mons.append({"index": i, "x": x, "y": y, "w": w, "h": h,
                     "primary": (x, y, w, h) == prim})
    return {"ok": True, "monitors": mons}


def find_windows(spec):
    """창 지정에 맞는 창 전부 [(handle, info)] — 번호면 하나, 글자면 일치하는 것 모두(앞 창 먼저)."""
    spec = str(spec or "").strip()
    if not spec:
        return []
    if spec.lstrip("#").isdigit():
        try:
            return [find_window(spec)]
        except ApiError:
            return []
    wins = _raw_windows()
    low = spec.lower()
    for test in (lambda i: i["app"].lower() == low,
                 lambda i: low in i["title"].lower(),
                 lambda i: low in i["app"].lower()):
        hit = [(h, i) for h, i in wins if test(i)]
        if hit:
            return hit
    return []


def find_window(spec):
    """창 지정(번호 / 제목 일부 / 프로그램명) → (handle, info). 여러 개면 맨 앞 창."""
    spec = str(spec or "").strip()
    if not spec:
        raise ApiError("bad_args", "window is empty")
    wins = _raw_windows()
    if spec.lstrip("#").isdigit():
        n = int(spec.lstrip("#"))
        for h, info in wins:
            if info["id"] == n:
                return h, info
        if IS_MAC:
            ref = pm.window_by_id(n)
            if ref:
                x, y, w, hh = ref.rect
                return ref, {"id": n, "title": "", "app": "", "pid": ref.pid,
                             "x": x, "y": y, "w": w, "h": hh, "minimized": False}
        elif win32gui.IsWindow(n):
            x, y, w, hh = sc.get_window_rect(n)
            return n, {"id": n, "title": win32gui.GetWindowText(n), "app": "",
                       "pid": 0, "x": x, "y": y, "w": w, "h": hh,
                       "minimized": bool(win32gui.IsIconic(n))}
    low = spec.lower()
    # 1) 프로그램명 정확히 일치 2) 제목 포함 3) 프로그램명 포함
    for test in (lambda i: i["app"].lower() == low,
                 lambda i: low in i["title"].lower(),
                 lambda i: low in i["app"].lower()):
        hit = [(h, i) for h, i in wins if test(i)]
        if hit:
            return hit[0]               # Z 순서상 가장 앞의 창
    raise ApiError("window_not_found", f"no window matches '{spec}'",
                   hint="run `sccap windows` to see window ids and titles")


def _clamp_to_screen(region):
    vx, vy, vw, vh = sc.virtual_screen()
    x, y, w, h = [int(v) for v in region]
    x0, y0 = max(x, vx), max(y, vy)
    x1, y1 = min(x + w, vx + vw), min(y + h, vy + vh)
    if x1 - x0 < 10 or y1 - y0 < 10:
        raise ApiError("bad_args", f"region {region} is off screen")
    return (x0, y0, x1 - x0, y1 - y0)


def content_rect(h):
    """브라우저 창의 '웹 페이지' 영역(탭·주소창 제외). 모르면 None.
    Windows: Chrome/Edge/Whale/Opera 등 Chromium 계열의 페이지 자식 창(Chrome_RenderWidgetHostHWND).
    가려진 창은 그 자식 창 위치가 (0,0)으로 나오므로 크기만 쓰고 창 아래쪽에 맞춘다."""
    if IS_MAC:
        return None
    vis, hid = [], []

    def cb(c, _):
        try:
            if win32gui.GetClassName(c) == "Chrome_RenderWidgetHostHWND":
                l, t_, r, b = win32gui.GetWindowRect(c)
                if r - l > 100 and b - t_ > 100:
                    (vis if win32gui.IsWindowVisible(c) else hid).append(
                        ((r - l) * (b - t_), (l, t_, r - l, b - t_)))
        except Exception:
            pass
        return True

    try:
        win32gui.EnumChildWindows(h, cb, None)
    except Exception:
        return None
    if vis:
        return max(vis)[1]
    if hid:
        _a, (_l, _t, cw, ch) = max(hid)
        wx, wy, ww, wh = sc.get_window_rect(h)
        if cw <= ww and ch < wh:
            return (wx + (ww - cw) // 2, wy + wh - ch, cw, ch)
    return None


def window_image(h):
    """가려진 창도 그 창 내용만 직접 캡처(BGR). 실패하거나 빈 화면이면 None.
    Windows: PrintWindow(PW_RENDERFULLCONTENT), macOS: 창 단독 캡처."""
    if IS_MAC:
        return pm.grab_window(h)
    try:
        import win32ui
        if win32gui.IsIconic(h):
            return None
        l, t_, r, b = win32gui.GetWindowRect(h)
        w, hh = r - l, b - t_
        if w < 10 or hh < 10:
            return None
        hdc = win32gui.GetWindowDC(h)
        mdc = win32ui.CreateDCFromHandle(hdc)
        sdc = mdc.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(mdc, w, hh)
        sdc.SelectObject(bmp)
        try:
            ok = ctypes.windll.user32.PrintWindow(h, sdc.GetSafeHdc(), 2)
            bits = bmp.GetBitmapBits(True)
        finally:
            win32gui.DeleteObject(bmp.GetHandle())
            sdc.DeleteDC()
            mdc.DeleteDC()
            win32gui.ReleaseDC(h, hdc)
        if not ok:
            return None
        img = np.frombuffer(bits, np.uint8).reshape(hh, w, 4)[:, :, :3].copy()
        # 보이지 않는 창 테두리(그림자 영역) 잘라 '보이는' 사각형만
        vx, vy, vw, vh = sc.get_window_rect(h)
        x0, y0 = max(0, vx - l), max(0, vy - t_)
        img = img[y0:y0 + vh, x0:x0 + vw]
        if img.size == 0 or float(img.mean()) < 2.0 or float(img.std()) < 1.0:
            return None                    # 검은/빈 화면(하드웨어 가속 창 등) → 앞으로 가져와 캡처
        return img
    except Exception:
        return None


def _screen_image(region):
    # sc.grab 은 가로 스크롤 캡처 중이면 가로세로를 바꾸므로 원래 방향으로 직접 찍는다
    with sc.screen_grabber() as sct:
        return sc._grab_real(sct, region)


def window_image_fresh(h, raise_ok=True):
    """window_image 와 같지만, 가려져서 그리기를 멈춘 창(Chrome 등)도 '지금' 화면으로.
    → (이미지 | None, 옛 화면일 수 있는지)"""
    try:
        import fresh_grab
        img, stale = fresh_grab.grab(h, window_image, _screen_image, raise_ok)
        if img is not None:
            return img, stale
    except Exception:
        pass
    return window_image(h), True


def capture_busy():
    """다른 캡처(sccap·앱의 AI)가 진행 중인지."""
    lk = _Lock()
    try:
        with open(lk.path) as f:
            return lk._alive(int(f.read().strip() or 0))
    except (OSError, ValueError):
        return False


def window_thumbnail(h, max_w=160, max_h=110):
    img = window_image(h)
    if img is None:
        return None
    H, W = img.shape[:2]
    k = max(1, int(max(W / max_w, H / max_h)))
    return img[::k, ::k]


def resolve_target(target, raise_window=True):
    """target dict → (region, handle|None, 설명 dict).
    content_only: 브라우저 창이면 웹 페이지 영역만."""
    t = target or {}
    if t.get("window") not in (None, ""):
        h, info = find_window(t["window"])
        if raise_window:
            sc.ensure_foreground(h)                 # 앞으로(최소화면 복원)
            time.sleep(0.5)
        region = sc.get_window_rect(h)
        if t.get("content_only"):
            cr = content_rect(h)
            if cr:
                region = cr
                info = dict(info, content_only=True)
        info = dict(info, x=region[0], y=region[1], w=region[2], h=region[3],
                    minimized=False)
        return _clamp_to_screen(region), h, {"window": info}
    if t.get("monitor") not in (None, ""):
        mons = monitors_sorted()
        try:
            n = int(t["monitor"])
        except (TypeError, ValueError):
            raise ApiError("bad_args", "monitor must be a number (1, 2, ...)")
        if not 1 <= n <= len(mons):
            raise ApiError("monitor_not_found", f"monitor {n} not found "
                           f"(there are {len(mons)})",
                           hint="run `sccap monitors`")
        return tuple(mons[n - 1]), None, {"monitor": n}
    if t.get("region") not in (None, ""):
        r = t["region"]
        if isinstance(r, str):
            r = [p for p in r.replace(" ", "").split(",") if p]
        try:
            r = [int(float(v)) for v in r]
        except (TypeError, ValueError):
            r = []
        if len(r) != 4 or r[2] < 10 or r[3] < 10:
            raise ApiError("bad_args", "region must be x,y,w,h (w,h >= 10)")
        return _clamp_to_screen(r), None, {"region": list(r)}
    if t.get("all"):
        return tuple(sc.virtual_screen()), None, {"all": True}
    raise ApiError("bad_args", "no target: give window, monitor, region or all")


# ------------------------------------------------------------------
# 저장
# ------------------------------------------------------------------
def default_out_dir():
    cfg = sc.load_cfg()
    return cfg.get("save_dir") or sc.default_save_dir()


def _encode(img, fmt):
    if fmt == "jpg":
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    else:
        ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise ApiError("io_error", "image encoding failed")
    return buf


def save_image(img, out=None, fmt=None, split=0, prefix="capture"):
    """이미지 저장 → 파일 경로 목록. out 이 파일 이름(.png/.jpg)이면 그 이름, 폴더면 자동 이름."""
    fmt = (fmt or "").lower().replace("jpeg", "jpg")
    path = None
    if out:
        out = os.path.abspath(os.path.expanduser(str(out)))
        ext = os.path.splitext(out)[1].lower()
        if ext in (".png", ".jpg", ".jpeg"):
            path = out
            fmt = fmt or ("jpg" if ext in (".jpg", ".jpeg") else "png")
            d = os.path.dirname(out)
        else:
            d = out
    else:
        d = default_out_dir()
    fmt = fmt or "png"
    if fmt not in ("png", "jpg"):
        raise ApiError("bad_args", "format must be png or jpg")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError as e:
        raise ApiError("io_error", f"cannot create folder: {e}")
    H, W = img.shape[:2]
    if not path:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(d, f"{prefix}_{ts}_{W}x{H}.{fmt}")
        k = 2
        while os.path.exists(path):
            path = os.path.join(d, f"{prefix}_{ts}_{W}x{H}_{k}.{fmt}")
            k += 1
    split = int(split or 0)
    paths = []
    try:
        if split and H > split:
            n = (H + split - 1) // split
            digits = max(2, len(str(n)))
            base, ext = os.path.splitext(path)
            for i in range(n):
                p = f"{base}_{str(i + 1).zfill(digits)}{ext}"
                _encode(img[i * split:(i + 1) * split], fmt).tofile(p)
                paths.append(p)
        else:
            _encode(img, fmt).tofile(path)       # 한글 경로 대응
            paths.append(path)
    except ApiError:
        raise
    except Exception as e:
        raise ApiError("io_error", f"save failed: {e}")
    return paths


def _read_image(path):
    path = os.path.abspath(os.path.expanduser(str(path)))
    if not os.path.isfile(path):
        raise ApiError("file_not_found", f"file not found: {path}")
    img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ApiError("bad_args", f"not an image: {path}")
    return path, img


def _result(cmd, img, paths, t0, extra=None, warnings=None):
    H, W = img.shape[:2]
    d = {"ok": True, "command": cmd, "files": paths, "width": int(W),
         "height": int(H), "elapsed": round(time.time() - t0, 1),
         "warnings": warnings or []}
    if extra:
        d.update(extra)
    return d


def _check_permission():
    if IS_MAC:
        screen, _ax = pm.permissions_status()
        if not screen:
            raise ApiError("permission_denied",
                           "Screen Recording permission is not granted",
                           hint="System Settings > Privacy & Security > Screen "
                                "Recording: allow the app that runs this command "
                                "(Terminal, iTerm, your agent app ...)")


# ------------------------------------------------------------------
# 동시 실행 막기(CLI 끼리)
# ------------------------------------------------------------------
class _Lock:
    def __init__(self):
        import tempfile
        self.path = os.path.join(tempfile.gettempdir(), "scrollcapture_cli.lock")
        self.fd = None

    def _alive(self, pid):
        if pid <= 0:
            return False
        if IS_MAC:
            try:
                os.kill(pid, 0)
                return True
            except OSError:
                return False
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = wintypes.DWORD()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259     # STILL_ACTIVE

    def __enter__(self):
        for _ in range(2):
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, str(os.getpid()).encode())
                return self
            except FileExistsError:
                try:
                    with open(self.path) as f:
                        pid = int(f.read().strip() or 0)
                except (OSError, ValueError):
                    pid = 0
                if self._alive(pid):
                    raise ApiError("busy", "another capture is running",
                                   hint="wait for it to finish, then retry")
                try:
                    os.remove(self.path)
                except OSError:
                    pass
        raise ApiError("busy", "cannot take capture lock")

    def __exit__(self, *a):
        try:
            os.close(self.fd)
            os.remove(self.path)
        except Exception:
            pass


def _esc_down():
    if IS_MAC:
        return pm.key_down(53)
    try:
        return bool(win32api.GetAsyncKeyState(0x1B) & 0x8000)
    except Exception:
        return False


def _watch_esc(ctl, done):
    """캡처 중 Esc → 취소."""
    while not done.is_set():
        if _esc_down():
            ctl.cancel.set()
            return
        time.sleep(0.05)


# ------------------------------------------------------------------
# 캡처
# ------------------------------------------------------------------
def shot(target, out=None, fmt=None, clipboard=False, split=0, lock=True):
    t0 = time.time()
    _check_permission()
    with (_Lock() if lock else _nolock()):
        img = None
        warns = []
        if (target or {}).get("window") not in (None, "") and not target.get("content_only"):
            # 가려진 창도 앞으로 가져오지 않고 그 창만 직접 캡처(안 되면 앞으로 가져와서)
            h0, _info = find_window(target["window"])
            img, _stale = window_image_fresh(h0)
            if img is not None:
                region = sc.get_window_rect(h0)
                desc = {"window": dict(_info, direct=True)}
        if img is None:
            region, h, desc = resolve_target(target)
        if img is None and IS_MAC and h is not None:   # macOS: 창만 직접(가려져도)
            img = pm.grab_window(h)
        if img is None:
            time.sleep(0.25)
            with sc.screen_grabber() as sct:
                img = sc.grab(sct, region)
        paths = save_image(img, out, fmt, split)
        if clipboard and not sc.copy_ndarray_to_clipboard(img):
            warns.append("clipboard copy failed")
        return _result("shot", img, paths, t0, {"target": desc,
                                                "region": list(region)}, warns)


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def scroll(target, out=None, fmt=None, clipboard=False, split=0, sticky=None,
           from_current=False, speed=None, point=None, max_height=0,
           timeout=300, log=None, status_cb=None, control=None, lock=True,
           horizontal=None):
    """스크롤 캡처. sticky/speed/horizontal 을 주지 않으면 앱 설정값을 따른다.
    horizontal=True 면 왼쪽→오른쪽으로 스크롤(max_height 는 결과 '너비' 제한)."""
    t0 = time.time()
    _check_permission()
    cfg = sc.load_cfg()
    if sticky is None:
        sticky = bool(cfg.get("sticky", False))
    if horizontal is None:
        horizontal = bool(cfg.get("horizontal", False))
    if speed is None:
        speed = sc.capture_speed(cfg)        # 속도 조절을 끄면 1x
    speed = max(0.5, min(3.0, float(speed)))
    if log:
        os.environ["SC_LOG"] = os.path.abspath(str(log))
    with (_Lock() if lock else _nolock()):
        region, h, desc = resolve_target(target)
        ctl = control or sc.CaptureControl()
        opts = {"auto_top": not from_current, "handle_sticky": bool(sticky),
                "hide_mouse": True, "speed": speed, "control": ctl,
                "horizontal": bool(horizontal)}
        if point:
            if isinstance(point, str):
                point = [int(float(v)) for v in point.split(",")]
            opts["point"] = (int(point[0]), int(point[1]))
        if max_height:
            opts["max_height"] = int(max_height)
        done = threading.Event()
        threading.Thread(target=_watch_esc, args=(ctl, done), daemon=True).start()
        timer = None
        if timeout:
            timer = threading.Timer(float(timeout), ctl.stop.set)
            timer.daemon = True
            timer.start()
        try:
            img = sc.capture_scrolling_region(region, status_cb or (lambda m: None),
                                              opts)
        except sc.CaptureCancelled:
            if ctl.stop.is_set() and not ctl.cancel.is_set():
                raise ApiError("timeout", "timed out before scrolling started")
            raise ApiError("cancelled", "capture was cancelled (Esc)")
        except RuntimeError as e:
            msg = str(e)
            raise ApiError("no_scroll", msg,
                           hint="target may not scroll; try --point inside the "
                                "scrolling area, or shot instead")
        finally:
            done.set()
            if timer:
                timer.cancel()
        warns = []
        if max_height and horizontal and img.shape[1] > int(max_height):
            img = img[:, :int(max_height)]
            warns.append("cut at max_height (width)")
        elif max_height and not horizontal and img.shape[0] > int(max_height):
            img = img[:int(max_height)]
            warns.append("cut at max_height")
        elif ctl.stopped:
            warns.append("stopped before the end (timeout)" if ctl.stop.is_set()
                         else "stopped before the end")
        paths = save_image(img, out, fmt, split)
        if clipboard and not sc.copy_ndarray_to_clipboard(img):
            warns.append("clipboard copy failed")
        return _result("scroll", img, paths, t0,
                       {"target": desc, "region": list(region),
                        "sticky": bool(sticky), "from_current": bool(from_current),
                        "direction": "horizontal" if horizontal else "vertical",
                        "methods": dict(getattr(sc, "METHOD_STATS", {}))}, warns)


# ------------------------------------------------------------------
# 편집
# ------------------------------------------------------------------
def image_info(path):
    path, img = _read_image(path)
    H, W = img.shape[:2]
    return {"ok": True, "command": "info", "file": path, "width": int(W),
            "height": int(H), "bytes": os.path.getsize(path)}


def crop(path, box=None, trim=None, out=None, fmt=None):
    """box=[x,y,w,h] 로 자르거나 trim={'top':N,'bottom':N,'left':N,'right':N} 만큼 잘라낸다.
    out 이 없으면 원본 옆에 '_crop' 을 붙여 새 파일로 저장(원본은 그대로)."""
    t0 = time.time()
    path, img = _read_image(path)
    H, W = img.shape[:2]
    if box:
        if isinstance(box, str):
            box = [p for p in box.replace(" ", "").split(",") if p]
        try:
            x, y, w, h = [int(float(v)) for v in box]
        except (TypeError, ValueError):
            raise ApiError("bad_args", "box must be x,y,w,h")
    elif trim:
        tt = {k: max(0, int(trim.get(k) or 0)) for k in ("top", "bottom", "left", "right")}
        x, y = tt["left"], tt["top"]
        w, h = W - tt["left"] - tt["right"], H - tt["top"] - tt["bottom"]
    else:
        raise ApiError("bad_args", "give box or trim (top/bottom/left/right)")
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x1 - x0 < 1 or y1 - y0 < 1:
        raise ApiError("bad_args", f"crop area is empty (image is {W}x{H})")
    part = img[y0:y1, x0:x1].copy()
    if not out:
        base, ext = os.path.splitext(path)
        fmt = fmt or ext.lstrip(".").lower().replace("jpeg", "jpg")
        out = f"{base}_crop.{fmt if fmt in ('png', 'jpg') else 'png'}"
        k = 2
        while os.path.exists(out):
            out = f"{base}_crop{k}.{fmt if fmt in ('png', 'jpg') else 'png'}"
            k += 1
    paths = save_image(part, out, fmt)
    return _result("crop", part, paths, t0, {"source": path,
                                             "box": [x0, y0, x1 - x0, y1 - y0]})


# ------------------------------------------------------------------
# 점검
# ------------------------------------------------------------------
def doctor():
    d = {"ok": True, "command": "doctor", "version": sc.APP_VERSION,
         "platform": sys.platform, "executable": sys.executable,
         "save_dir": default_out_dir(),
         "monitors": len(sc.get_monitors())}
    try:
        import usage_log
        d["usage_log"] = usage_log.log_path()
        import applog
        import instance
        d["log_dir"] = applog.log_dir()
        d["app_running"] = instance.app_running()
    except Exception:
        pass
    if IS_MAC:
        screen, ax = pm.permissions_status()
        d["screen_recording"] = bool(screen)
        d["accessibility"] = bool(ax)
        if not (screen and ax):
            d["hint"] = ("Allow the app that runs sccap (Terminal / agent app) in "
                         "System Settings > Privacy & Security > Screen Recording "
                         "and Accessibility")
    return d


# ------------------------------------------------------------------
# 앱 옵션(설정) — API 로 바꿀 수 있는 것만. API 키·AI 연결 등 비밀 값은 제외.
# 실행 중인 앱은 설정 파일이 바뀌면 2초 안에 반영한다.
# ------------------------------------------------------------------
OPTIONS = {
    # 이름: (설정 키, 종류, 설명)
    "scroll_top": ("scroll_top", "bool", "scroll to the top before a scrolling capture"),
    "sticky": ("sticky", "bool", "handle fixed (sticky) menus/headers"),
    "horizontal": ("horizontal", "bool", "scroll sideways (left -> right) instead of down"),
    "hide_app": ("hide_app", "bool", "hide the app window while capturing"),
    "hide_mouse": ("hide_mouse", "bool", "hide the mouse pointer while capturing"),
    "auto_copy": ("auto_copy", "bool", "copy each capture to the clipboard"),
    "split": ("split_enabled", "bool", "split tall results into several files"),
    "split_height": ("split_height", "int", "height (px) of each split file: 100..10000"),
    "multi_monitor": ("multi_monitor", "bool", "allow choosing among several monitors"),
    "on_top": ("on_top", "bool", "keep the app window above others"),
    "speed_enabled": ("speed_enabled", "speedon", "use the scroll speed setting (off = 1x)"),
    "speed": ("speed_idx", "speed", "scroll speed: 0.5, 1, 1.2, 1.5, 2, 3 (turns speed_enabled on)"),
    "save_dir": ("save_dir", "path", "folder where captures are saved"),
    "lang": ("lang", "lang", "language: ko, en, ja, zh"),
    "tray": ("tray", "bool", "keep running in the tray when the window is closed"),
    "auto_update": ("auto_update", "bool", "download new versions and ask to install"),
    "ai_enabled": ("ai.enabled", "bool", "show the AI Assistant chat panel"),
    "ai_model": ("ai.model", "model", "model of the AI connection in use (empty = its default)"),
    "autostart": (None, "autostart", "start the app when the user signs in"),
}


def _opt_value(cfg, name):
    key, kind, _d = OPTIONS[name]
    if kind == "autostart":
        import autostart
        return autostart.is_enabled()
    if key == "ai.enabled":
        return bool((cfg.get("ai") or {}).get("enabled"))
    if key == "ai.model":
        import ai_assist as A
        return A.active_model(cfg)
    if kind == "speedon":
        return sc.speed_enabled(cfg)
    v = cfg.get(key, sc.DEFAULT_CFG.get(key))
    if kind == "speed":
        try:
            return sc.SPEED_VALUES[int(v)]
        except (TypeError, ValueError, IndexError):
            return 1.0
    if kind == "path":
        return v or default_out_dir()
    return v


def config_list():
    cfg = sc.load_cfg()
    return {"ok": True, "command": "config",
            "options": {n: {"value": _opt_value(cfg, n), "help": OPTIONS[n][2]}
                        for n in OPTIONS}}


def config_get(name):
    if name not in OPTIONS:
        raise ApiError("bad_args", f"unknown option '{name}'",
                       hint="options: " + ", ".join(OPTIONS))
    return {"ok": True, "command": "config", "option": name,
            "value": _opt_value(sc.load_cfg(), name)}


def _parse(kind, value):
    v = str(value).strip()
    if kind in ("bool", "autostart", "speedon"):
        if v.lower() in ("1", "true", "on", "yes", "y", "켜기", "켬"):
            return True
        if v.lower() in ("0", "false", "off", "no", "n", "끄기", "끔"):
            return False
        raise ApiError("bad_args", f"'{value}' is not on/off")
    if kind == "int":
        try:
            n = int(float(v))
        except ValueError:
            raise ApiError("bad_args", f"'{value}' is not a number")
        if not sc.SPLIT_MIN <= n <= sc.SPLIT_MAX:
            raise ApiError("bad_args", f"split_height must be {sc.SPLIT_MIN}..{sc.SPLIT_MAX}")
        return n
    if kind == "speed":
        try:
            f = float(v.rstrip("xX"))
        except ValueError:
            raise ApiError("bad_args", f"'{value}' is not a speed")
        vals = sc.SPEED_VALUES
        return min(range(len(vals)), key=lambda i: abs(vals[i] - f))
    if kind == "model":
        import ai_assist as A
        if v and not A.valid_model(v):
            raise ApiError("bad_args", f"'{value}' is not a model name")
        return v
    if kind == "lang":
        if v not in ("ko", "en", "ja", "zh"):
            raise ApiError("bad_args", "lang must be ko, en, ja or zh")
        return v
    if kind == "path":
        p = os.path.abspath(os.path.expanduser(v))
        try:
            os.makedirs(p, exist_ok=True)
        except OSError as e:
            raise ApiError("io_error", f"cannot use folder: {e}")
        return p
    return v


def config_set(name, value):
    if name not in OPTIONS:
        raise ApiError("bad_args", f"unknown option '{name}'",
                       hint="options: " + ", ".join(OPTIONS))
    key, kind, _d = OPTIONS[name]
    val = _parse(kind, value)
    if kind == "autostart":
        import autostart
        if not autostart.set_enabled(val):
            raise ApiError("io_error", "could not change start-at-login")
    else:
        cfg = sc.load_cfg()
        if key == "ai.enabled":
            ai = dict(cfg.get("ai") or {})
            ai["enabled"] = val
            cfg["ai"] = ai
        elif key == "ai.model":
            import ai_assist as A
            try:
                A.set_active_model(cfg, val)
            except A.AIError as e:
                raise ApiError("bad_args", str(e), hint="add an AI connection in AI settings")
        else:
            cfg[key] = val
            if kind == "speed":              # 속도를 정하면 속도 조절도 켬
                cfg["speed_enabled"] = True
        sc.save_cfg(cfg)
    return config_get(name)


# ------------------------------------------------------------------
# 업데이트 — 확인/내려받기는 자유, 설치는 사용자 확인(yes) 필수.
# 설치는 Windows 의 관리자 승인 창을 거친다(사용자가 직접 승인, 몰래 권한을 얻지 않음).
# ------------------------------------------------------------------
def update_check():
    import updater
    repo = getattr(sc, "GITHUB_REPO", "")
    info = updater.check_latest(repo, sc.APP_VERSION)
    if info is None:
        raise ApiError("network", "could not check for updates",
                       hint=getattr(updater, "last_error", ""))
    return {"ok": True, "command": "update", "current": sc.APP_VERSION,
            "latest": (info.get("tag") or "").lstrip("vV"), "newer": bool(info["newer"]),
            "installer": info.get("asset_name"), "size": info.get("asset_size"),
            "release_url": info.get("html_url"),
            "notes": (info.get("notes") or "")[:600]}, info


def update(download=False, install=False, yes=False):
    res, info = update_check()
    if not (download or install) or not res["newer"]:
        return res
    if install and not yes:
        raise ApiError("confirm_required",
                       f"installing v{res['latest']} needs the user's confirmation",
                       hint="ask the user first, then run again with --yes")
    import updater
    try:
        path = updater.download(info)
    except Exception as e:
        raise ApiError("io_error", f"download failed: {e}")
    res["downloaded"] = path
    if install:
        try:
            updater.install(path)
        except Exception as e:
            raise ApiError("io_error", f"could not start installer: {e}")
        res["installing"] = True
        res["note"] = ("the installer runs now; the app closes and restarts after it "
                       "(Windows may ask the user for administrator approval)")
    return res
