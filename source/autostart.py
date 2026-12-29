# -*- coding: utf-8 -*-
"""
컴퓨터 시작(로그인) 시 자동 실행 — 현재 사용자 범위만(관리자 권한 불필요).
  Windows: HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run  "ScrollCapture"
  macOS  : ~/Library/LaunchAgents/com.zeta1113.scrollcapture.plist (RunAtLoad)
트레이로 조용히 시작하도록 --tray 인자를 붙인다.
"""

import os
import sys

NAME = "ScrollCapture"
MAC_LABEL = "com.zeta1113.scrollcapture"
IS_MAC = sys.platform == "darwin"


def launch_command():
    """[실행 파일, 인자...] — 설치본이면 그 exe/앱, 개발 중이면 python + 스크립트."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--tray"]
    here = os.path.dirname(os.path.abspath(__file__))
    py = sys.executable
    if not IS_MAC:
        pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
        if os.path.isfile(pyw):
            py = pyw
    return [py, os.path.join(here, "scroll_capture.py"), "--tray"]


def _plist_path():
    return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents",
                        MAC_LABEL + ".plist")


def is_enabled():
    try:
        if IS_MAC:
            return os.path.isfile(_plist_path())
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
            winreg.QueryValueEx(k, NAME)
            return True
    except OSError:
        return False


def set_enabled(on):
    """켜기/끄기. 성공하면 True."""
    cmd = launch_command()
    try:
        if IS_MAC:
            p = _plist_path()
            if not on:
                if os.path.isfile(p):
                    os.remove(p)
                return True
            import plistlib
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                plistlib.dump({"Label": MAC_LABEL, "ProgramArguments": cmd,
                               "RunAtLoad": True, "ProcessType": "Interactive"}, f)
            return True
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,      # 없으면 만든다(새 사용자)
                                r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                                winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ,
                                  " ".join(f'"{c}"' if " " in c or c.endswith(".exe")
                                           else c for c in cmd))
            else:
                try:
                    winreg.DeleteValue(k, NAME)
                except OSError:
                    pass
        return True
    except OSError:
        return False
