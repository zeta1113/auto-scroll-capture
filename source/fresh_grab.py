# -*- coding: utf-8 -*-
"""
가려진 창의 '지금' 화면 찍기.

Chrome 등은 창이 다른 창에 완전히 가려지면 그리기를 멈춘다 → 그대로 찍으면 옛 화면이 나온다.
 Windows: 그 자리에 지금 화면과 똑같은 그림(가림막)을 덮고, 그 아래에서 창을 활성화하지 않고
          잠깐 올려 다시 그리게 한 뒤 찍고 제자리로 돌린다(보기에는 바뀌지 않음, 포커스 유지).
          가림막은 반투명 창(254/255)이라 Chrome 이 '가려짐'으로 치지 않는다.
 macOS  : 다른 앱의 창만 올리는 방법이 없어, 입력이 잠깐 멈췄을 때 앞으로 가져와 찍고
          쓰던 앱으로 바로 되돌린다.
"""

import sys
import time

IS_MAC = sys.platform == "darwin"
WAIT = (0.6, 1.4)               # 다시 그릴 때까지: 최소, 바뀐 화면이 안 보일 때 최대(초)
GRID = 24


def _grid(rect):
    x, y, w, h = rect
    return [(int(x + (i + 0.5) * w / GRID), int(y + (j + 0.5) * h / GRID))
            for j in range(GRID) for i in range(GRID)]


def _wait_redraw(before, grab_now, wait):
    """새로 그려진 화면이 나올 때까지 기다려 그 이미지를. (내용이 그대로인 창은 최대 시간까지)"""
    t0 = time.time()
    wait(WAIT[0])
    while True:
        img = grab_now()
        if img is None or before is None or img.shape != before.shape \
                or (img != before).any() or time.time() - t0 > WAIT[1]:
            return img
        wait(0.15)


# ------------------------------------------------------------------
# Windows
# ------------------------------------------------------------------
def _cloaked(h):
    """다른 가상 데스크톱 등에 있어 화면에 나오지 않는 창."""
    import ctypes
    v = ctypes.c_int(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(h), 14, ctypes.byref(v), 4)
    return bool(v.value)


def _covered_win(h, rect):
    import win32api
    import win32gui
    seen = 0
    for p in _grid(rect):
        if not win32api.MonitorFromPoint(p, 0):
            continue
        seen += 1
        if win32gui.GetAncestor(win32gui.WindowFromPoint(p), 2) == h:
            return False
    return seen > 0


def _exclusive_fullscreen():
    """전체 화면 게임(전용 모드) 중이면 창을 올리지 않는다."""
    import ctypes
    s = ctypes.c_int(0)
    try:
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(s))
    except Exception:
        return False
    return s.value == 3


class _Curtain:
    """화면의 한 영역을 지금 모습 그대로 덮는 창(활성화되지 않음). 만든 스레드에서만 쓴다."""

    def __init__(self, rect, img):
        import ctypes
        import win32api
        import win32gui
        import win32ui
        import numpy as np
        x, y, w, h = rect
        ex = 0x80000 | 0x8 | 0x80 | 0x08000000   # LAYERED | TOPMOST | TOOLWINDOW | NOACTIVATE
        self.bmp = None
        self.hwnd = win32gui.CreateWindowEx(          # WS_POPUP | SS_BITMAP | SS_NOTIFY
            ex, "Static", "ScrollCapture Curtain", 0x80000000 | 0xE | 0x100,
            x, y, w, h, 0, 0, win32api.GetModuleHandle(None), None)
        try:
            bgra = np.dstack([img, np.full(img.shape[:2], 255, np.uint8)]).tobytes()
            sdc = win32gui.GetDC(0)
            try:
                self.bmp = win32ui.CreateBitmap()
                self.bmp.CreateCompatibleBitmap(win32ui.CreateDCFromHandle(sdc), w, h)
                if not ctypes.windll.gdi32.SetBitmapBits(
                        ctypes.c_void_p(self.bmp.GetHandle()), len(bgra), bgra):
                    raise OSError("SetBitmapBits")
            finally:
                win32gui.ReleaseDC(0, sdc)
            win32gui.SendMessage(self.hwnd, 0x172, 0, self.bmp.GetHandle())   # STM_SETIMAGE
            # 254/255: 눈에는 불투명하지만 Chrome 은 '가리는 창'으로 치지 않는다
            # (UpdateLayeredWindow 로 그린 창은 불투명으로 치므로 쓰지 않음)
            win32gui.SetLayeredWindowAttributes(self.hwnd, 0, 254, 2)
            win32gui.SetWindowPos(self.hwnd, -1, x, y, w, h, 0x10 | 0x40)
            win32gui.UpdateWindow(self.hwnd)
        except Exception:
            self.close()
            raise

    def wait(self, sec):
        import win32gui
        t0 = time.time()
        while time.time() - t0 < sec:
            win32gui.PumpWaitingMessages()
            time.sleep(0.02)

    def close(self):
        import win32gui
        h, self.hwnd = self.hwnd, None
        if h:
            win32gui.DestroyWindow(h)
            win32gui.PumpWaitingMessages()
        if self.bmp is not None:
            win32gui.DeleteObject(self.bmp.GetHandle())
            self.bmp = None


def _behind_curtain(h, rect, grab_direct, grab_screen):
    import win32gui as g
    import ctypes

    def notify():      # 창 순서만 바꾸면 Chrome 이 모르므로 '위치 바뀜'을 알려 다시 확인하게 함
        ctypes.windll.user32.NotifyWinEvent(0x800B, ctypes.c_void_p(h), 0, 0)
    keep = 0x1 | 0x2 | 0x10                      # NOSIZE | NOMOVE | NOACTIVATE
    was_top = bool(g.GetWindowLong(h, -20) & 0x8)
    above = g.GetWindow(h, 3)                    # GW_HWNDPREV: 바로 위의 창
    before = grab_direct(h)
    cur = _Curtain(rect, grab_screen(rect))
    try:
        cur.wait(0.05)
        for _ in range(6):
            g.SetWindowPos(h, cur.hwnd, 0, 0, 0, 0, keep)  # 가림막 바로 아래
            cur.wait(0.03)
            if g.GetWindowLong(h, -20) & 0x8:
                break
            g.SetWindowPos(h, -2, 0, 0, 0, 0, keep)        # 첫 요청은 무시될 때가 있다 → 다시
        up = bool(g.GetWindowLong(h, -20) & 0x8)
        notify()
        img = _wait_redraw(before, lambda: grab_direct(h), cur.wait)
        if img is None:                          # 직접 캡처가 안 되는 창: 가림막을 걷고 화면을 찍음
            if up:
                g.ShowWindow(cur.hwnd, 0)
                cur.wait(0.2)
                img = grab_screen(rect)
        return img, not up
    finally:
        try:
            if not was_top:
                g.SetWindowPos(h, -2, 0, 0, 0, 0, keep)
            if above and g.IsWindow(above) \
                    and bool(g.GetWindowLong(above, -20) & 0x8) == was_top:
                g.SetWindowPos(h, above, 0, 0, 0, 0, keep)
            notify()
        except Exception:
            pass
        cur.wait(0.05)
        cur.close()


# ------------------------------------------------------------------
# 공용
# ------------------------------------------------------------------
def grab(h, grab_direct, grab_screen=None, raise_ok=True):
    """h 창의 지금 화면. → (이미지 | None, 최신이 아닐 수 있는지)
    grab_direct(h): 창만 직접 캡처, grab_screen(rect): 화면 영역 캡처(Windows)."""
    if IS_MAC:
        import platform_mac as pm
        if not pm.window_covered(h):
            return grab_direct(h), False
        if raise_ok and pm.wait_input_idle(1.0, 8.0):
            before = grab_direct(h)
            with pm.brought_forward(h):          # (항상 위 창에 가려지면 여전히 못 그림)
                img = _wait_redraw(before, lambda: grab_direct(h), time.sleep)
                return img, pm.window_covered(h)
        return grab_direct(h), True
    import scroll_capture as sc
    import capture_api as api
    if _cloaked(h):
        return grab_direct(h), True
    rect = api._clamp_to_screen(sc.get_window_rect(h))
    if not _covered_win(h, rect):
        img = grab_direct(h)
        if img is not None or not raise_ok:
            return img, False
    if raise_ok and not _exclusive_fullscreen():
        return _behind_curtain(h, rect, grab_direct, grab_screen)
    return grab_direct(h), True
