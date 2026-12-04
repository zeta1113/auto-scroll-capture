# -*- coding: utf-8 -*-
"""
알림 영역(트레이 / macOS 메뉴 막대) 아이콘 — 창을 닫아도 계속 실행.

  t = Tray(tooltip, icon_path, items, on_open, post)
      items  : 함수 → [(라벨, 콜백) 또는 None(구분선)]  (메뉴를 열 때마다 새로 만든다)
      on_open: 아이콘 클릭/더블클릭
      post   : 콜백을 Tk 주 스레드에서 실행하도록 넘기는 함수
  t.start() / t.stop() / t.notify(제목, 내용)
Windows: pywin32(Shell_NotifyIcon, 별도 스레드의 메시지 창)
macOS  : NSStatusItem(주 스레드, Tk 의 Cocoa 이벤트 루프 사용)
"""

import os
import sys
import threading

IS_MAC = sys.platform == "darwin"


class _Base:
    def __init__(self, tooltip, icon_path, items, on_open, post):
        self.tooltip = tooltip
        self.icon_path = icon_path
        self.items = items
        self.on_open = on_open
        self.post = post
        self.running = False

    def _call(self, cb):
        if cb:
            self.post(cb)


if not IS_MAC:
    import win32api
    import win32con
    import win32gui

    WM_TRAY = win32con.WM_USER + 20

    class Tray(_Base):
        def start(self):
            if self.running:
                return True
            self._ready = threading.Event()
            self._ok = False
            threading.Thread(target=self._run, daemon=True).start()
            self._ready.wait(5)
            return self._ok

        def _run(self):
            try:
                wc = win32gui.WNDCLASS()
                wc.hInstance = win32api.GetModuleHandle(None)
                wc.lpszClassName = f"ScrollCaptureTray{os.getpid()}"
                self._taskbar_msg = win32gui.RegisterWindowMessage("TaskbarCreated")
                wc.lpfnWndProc = {WM_TRAY: self._on_tray,
                                  win32con.WM_COMMAND: self._on_cmd,
                                  win32con.WM_DESTROY: self._on_destroy,
                                  self._taskbar_msg: self._on_taskbar}
                cls = win32gui.RegisterClass(wc)
                self.hwnd = win32gui.CreateWindow(cls, "ScrollCaptureTray", 0, 0, 0, 0, 0,
                                                  0, 0, wc.hInstance, None)
                try:
                    self.hicon = win32gui.LoadImage(
                        0, self.icon_path, win32con.IMAGE_ICON, 0, 0,
                        win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE)
                except Exception:
                    self.hicon = win32gui.LoadIcon(0, win32con.IDI_APPLICATION)
                self._add()
                self.running = True
                self._ok = True
            except Exception:
                self._ok = False
            finally:
                self._ready.set()
            if self._ok:
                win32gui.PumpMessages()

        def _nid(self, flags):
            return (self.hwnd, 0, flags, WM_TRAY, self.hicon, self.tooltip[:120])

        def _add(self):
            win32gui.Shell_NotifyIcon(
                win32gui.NIM_ADD,
                self._nid(win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP))

        def _on_taskbar(self, hwnd, msg, wp, lp):       # 탐색기가 다시 시작되면 다시 등록
            try:
                self._add()
            except Exception:
                pass
            return 0

        def _on_tray(self, hwnd, msg, wp, lp):
            if lp in (win32con.WM_LBUTTONUP, win32con.WM_LBUTTONDBLCLK):
                self._call(self.on_open)
            elif lp == win32con.WM_RBUTTONUP:
                self._menu()
            return 0

        def _menu(self):
            self._cbs = {}
            m = win32gui.CreatePopupMenu()
            n = 1000
            for it in self.items():
                if it is None:
                    win32gui.AppendMenu(m, win32con.MF_SEPARATOR, 0, "")
                    continue
                label, cb = it
                self._cbs[n] = cb
                win32gui.AppendMenu(m, win32con.MF_STRING, n, label)
                n += 1
            pos = win32gui.GetCursorPos()
            win32gui.SetForegroundWindow(self.hwnd)
            win32gui.TrackPopupMenu(m, win32con.TPM_LEFTALIGN | win32con.TPM_BOTTOMALIGN,
                                    pos[0], pos[1], 0, self.hwnd, None)
            win32gui.PostMessage(self.hwnd, win32con.WM_NULL, 0, 0)
            win32gui.DestroyMenu(m)

        def _on_cmd(self, hwnd, msg, wp, lp):
            cb = getattr(self, "_cbs", {}).get(win32api.LOWORD(wp))
            self._call(cb)
            return 0

        def _on_destroy(self, hwnd, msg, wp, lp):
            try:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self.hwnd, 0))
            except Exception:
                pass
            win32gui.PostQuitMessage(0)
            return 0

        def notify(self, title, text):
            if not self.running:
                return
            try:
                win32gui.Shell_NotifyIcon(
                    win32gui.NIM_MODIFY,
                    (self.hwnd, 0, win32gui.NIF_INFO, WM_TRAY, self.hicon, self.tooltip[:120],
                     text[:250], 5000, title[:60], win32gui.NIIF_INFO))
            except Exception:
                pass

        def stop(self):
            if not self.running:
                return
            self.running = False
            try:
                win32gui.PostMessage(self.hwnd, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass

else:
    from AppKit import (NSStatusBar, NSMenu, NSMenuItem, NSImage, NSObject,
                        NSUserNotification, NSUserNotificationCenter)

    _HANDLERS = {}

    class _TrayTarget(NSObject):
        def menuWillOpen_(self, menu):
            t = _HANDLERS.get("tray")
            if t is not None:
                t._rebuild(menu)

        def act_(self, sender):
            t = _HANDLERS.get("tray")
            if t is not None:
                t._call(t._cbs.get(int(sender.tag())))

    class Tray(_Base):
        def start(self):
            if self.running:
                return True
            try:
                self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(-1)
                img = None
                png = os.path.splitext(self.icon_path)[0] + "_tray.png"
                for p in (png, self.icon_path):
                    if os.path.isfile(p):
                        img = NSImage.alloc().initWithContentsOfFile_(p)
                        if img is not None:
                            img.setSize_((18, 18))
                            break
                btn = self.item.button() if hasattr(self.item, "button") else None
                if img is not None and btn is not None:
                    btn.setImage_(img)
                elif btn is not None:
                    btn.setTitle_("SC")
                if btn is not None:
                    btn.setToolTip_(self.tooltip)
                self.target = _TrayTarget.alloc().init()
                _HANDLERS["tray"] = self
                self.menu = NSMenu.alloc().init()
                self.menu.setDelegate_(self.target)
                self.item.setMenu_(self.menu)
                self._rebuild(self.menu)
                self.running = True
                return True
            except Exception:
                return False

        def _rebuild(self, menu):
            menu.removeAllItems()
            self._cbs = {}
            n = 1
            for it in self.items():
                if it is None:
                    menu.addItem_(NSMenuItem.separatorItem())
                    continue
                label, cb = it
                mi = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    label, "act:", "")
                mi.setTarget_(self.target)
                mi.setTag_(n)
                self._cbs[n] = cb
                menu.addItem_(mi)
                n += 1

        def notify(self, title, text):
            try:
                n = NSUserNotification.alloc().init()
                n.setTitle_(title)
                n.setInformativeText_(text)
                NSUserNotificationCenter.defaultUserNotificationCenter().deliverNotification_(n)
            except Exception:
                pass

        def stop(self):
            if not self.running:
                return
            self.running = False
            try:
                NSStatusBar.systemStatusBar().removeStatusItem_(self.item)
            except Exception:
                pass
            _HANDLERS.pop("tray", None)
