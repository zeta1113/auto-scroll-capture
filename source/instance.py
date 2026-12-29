# -*- coding: utf-8 -*-
"""
앱 하나만 실행 — 아이콘을 다시 누르면 새로 띄우지 않고 실행 중인(트레이에 숨은) 앱을 띄운다.

  app.lock : 실행 중인 '주' 앱이 쥐고 있는 잠금(프로세스가 끝나면 운영체제가 자동으로 풀어 줌)
  app.show : "창을 띄워 달라"는 요청 파일. 주 앱이 보고 지우면 요청이 전달된 것

  handoff(argv)   : 이미 실행 중이면 그 앱을 띄우고 True(호출한 쪽은 바로 종료)
  --new-window    : 실행 중이어도 새로 띄움(작업 표시줄 우클릭 → 새 창(N))
무거운 모듈을 쓰지 않으므로 프로그램 시작 맨 앞에서 부를 수 있다.
"""

import os
import sys
import time

IS_MAC = sys.platform == "darwin"
NEW_WINDOW = "--new-window"
_held = None            # 이 프로세스가 쥔 주 앱 잠금


def data_dir():
    """설정 폴더(settings.json 이 있는 곳)."""
    if IS_MAC:
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "ScrollCapture")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    return d


class FileLock:
    """프로세스 사이의 잠금. 프로세스가 죽어도 남지 않는다."""

    def __init__(self, path):
        self.path = path
        self.f = None

    def _try(self):
        f = open(self.path, "a+b")
        try:
            if IS_MAC:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            f.close()
            return False
        self.f = f
        return True

    def acquire(self, timeout=0.0):
        t0 = time.time()
        while True:
            try:
                if self._try():
                    return True
            except OSError:              # 폴더에 쓸 수 없음 등
                return False
            if time.time() - t0 >= timeout:
                return False
            time.sleep(0.02)

    def release(self):
        f, self.f = self.f, None
        if f is None:
            return
        try:
            if IS_MAC:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            else:
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        f.close()

    def __enter__(self):
        self.acquire(3.0)
        return self

    def __exit__(self, *a):
        self.release()
        return False


def _lock_path():
    return os.path.join(data_dir(), "app.lock")


def _show_path():
    return os.path.join(data_dir(), "app.show")


def become_primary():
    """주 앱이 되면(또는 이미 주 앱이면) True."""
    global _held
    if _held is not None:
        return True
    lk = FileLock(_lock_path())
    if not lk.acquire(0.15):             # (sccap 이 실행 여부를 잠깐 확인하는 중일 수 있음)
        return False
    _held = lk
    try:                                 # 지난번에 처리하지 못한 요청은 버림
        os.remove(_show_path())
    except OSError:
        pass
    return True


def resign():
    """주 앱 역할을 놓는다(종료할 때)."""
    global _held
    lk, _held = _held, None
    if lk is not None:
        lk.release()


def app_running():
    """앱이 (트레이 포함) 실행 중인지."""
    if _held is not None:
        return True
    lk = FileLock(_lock_path())
    if lk.acquire():
        lk.release()
        return False
    return os.path.isfile(_lock_path())


def request_show(timeout=15.0):
    """실행 중인 앱에 창을 띄워 달라고 요청. 앱이 받으면 True."""
    if not IS_MAC:
        try:                             # 실행 중인 앱이 맨 앞으로 나올 수 있게 허용
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        except Exception:
            pass
    p = _show_path()
    try:
        with open(p, "w", encoding="ascii") as f:
            f.write(str(os.getpid()))
    except OSError:
        return False
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not os.path.exists(p):
            return True
        time.sleep(0.05)
    try:
        os.remove(p)
    except OSError:
        return True
    return False


def take_show_request():
    """(주 앱) 창을 띄워 달라는 요청이 있으면 지우고 True."""
    p = _show_path()
    if not os.path.exists(p):
        return False
    try:
        os.remove(p)
    except OSError:
        return False                     # 아직 쓰는 중 → 다음에
    return True


def handoff(argv):
    """이미 실행 중인 앱에 넘겼으면 True(이 프로세스는 끝내면 됨)."""
    if NEW_WINDOW in argv or (len(argv) > 1 and argv[1] == "cli") \
            or os.environ.get("SCROLLCAPTURE_SELFTEST"):
        return False
    if become_primary():
        return False
    if "--tray" in argv:                 # 시작 시 실행: 이미 떠 있으면 할 일 없음
        return True
    return request_show()


# ------------------------------------------------------------------
# 새 창(N): 작업 표시줄(Windows) 점프 목록 / Dock(macOS) 메뉴
# ------------------------------------------------------------------
def new_window_command():
    """[실행 파일, 인자...]"""
    if getattr(sys, "frozen", False):
        if IS_MAC:
            app = os.path.abspath(os.path.join(os.path.dirname(sys.executable), "..", ".."))
            if app.endswith(".app"):
                return ["open", "-n", "-a", app, "--args", NEW_WINDOW]
        return [sys.executable, NEW_WINDOW]
    here = os.path.dirname(os.path.abspath(__file__))
    return [sys.executable, os.path.join(here, "scroll_capture.py"), NEW_WINDOW]


def set_jump_list(label, hint="", app_id=None, icon=None):
    """작업 표시줄 아이콘 우클릭 메뉴에 '새 창(N)' 추가. 앱이 꺼져 있어도 고정된 아이콘에 남는다.
    app_id 를 주지 않으면 이 실행 파일의 기본 아이콘에 붙는다."""
    import pythoncom
    from win32com.shell import shell
    from win32com.propsys import propsys, pscon
    pythoncom.CoInitialize()
    cmd = new_window_command()
    dest = pythoncom.CoCreateInstance(shell.CLSID_DestinationList, None,
                                      pythoncom.CLSCTX_INPROC_SERVER,
                                      shell.IID_ICustomDestinationList)
    if app_id:
        dest.SetAppID(app_id)
    dest.BeginList()
    link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None,
                                      pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
    link.SetPath(cmd[0])
    link.SetArguments(" ".join(f'"{a}"' if " " in a else a for a in cmd[1:]))
    link.SetIconLocation(icon or cmd[0], 0)
    if hint:
        link.SetDescription(hint)
    store = link.QueryInterface(propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_Title, propsys.PROPVARIANTType(label))
    store.Commit()
    coll = pythoncom.CoCreateInstance(shell.CLSID_EnumerableObjectCollection, None,
                                      pythoncom.CLSCTX_INPROC_SERVER,
                                      shell.IID_IObjectCollection)
    coll.AddObject(link)
    dest.AddUserTasks(coll)
    dest.CommitList()
    return True


def delete_jump_list(app_id):
    import pythoncom
    from win32com.shell import shell
    dest = pythoncom.CoCreateInstance(shell.CLSID_DestinationList, None,
                                      pythoncom.CLSCTX_INPROC_SERVER,
                                      shell.IID_ICustomDestinationList)
    dest.DeleteList(app_id)


def set_dock_menu(label):
    """macOS: Dock 아이콘 우클릭 메뉴에 '새 창' 추가."""
    import objc
    import subprocess
    from AppKit import NSApplication, NSMenu, NSMenuItem
    app = NSApplication.sharedApplication()
    dele = app.delegate() or app
    _dock["label"] = label
    if _dock.get("installed"):
        return True

    def applicationDockMenu_(self, sender):
        m = NSMenu.alloc().init()
        it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            _dock["label"], "scNewWindow:", "")
        it.setTarget_(self)
        m.addItem_(it)
        _dock["menu"] = m
        return m

    def scNewWindow_(self, sender):
        subprocess.Popen(new_window_command())

    objc.classAddMethods(dele.__class__, [
        objc.selector(applicationDockMenu_, selector=b"applicationDockMenu:",
                      signature=b"@@:@"),
        objc.selector(scNewWindow_, selector=b"scNewWindow:", signature=b"v@:@")])
    _dock["installed"] = True
    return True


_dock = {"label": "New Window"}
