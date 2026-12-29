# -*- coding: utf-8 -*-
"""
스크롤 자동 캡처 (Scroll Auto Capture) - Windows 11

브라우저뿐 아니라 Claude 데스크탑 같은 네이티브 앱의 대화 내용처럼
'스크롤되는 영역'을 지정해 전체를 자동 캡처하고 한 장의 PNG로 저장합니다.

특징
  - 드래그로 '대화 영역'만 선택 → 상단 헤더/하단 입력창 같은 고정 영역 제외
  - 매 스크롤마다 대상 창을 활성화하고, 휠이 안 먹히면 자동으로
    WM_MOUSEWHEEL 메시지 → PageDown 키로 전환하는 적응형 스크롤
  - 겹치는 구간을 자동으로 찾아 중복 없이 이어붙임(OpenCV 템플릿 매칭)
  - 캡처한 파일을 목록(썸네일)으로 확인 / 열기
"""

import os
import sys

if __name__ == "__main__":          # 이미 실행 중(트레이)이면 그 앱을 띄우고 바로 끝낸다
    import instance
    if instance.handoff(sys.argv):
        sys.exit(0)

import gc
import io
import math
import json
import time
import threading
import collections
import webbrowser
import ctypes
from datetime import datetime

import numpy as np
import cv2

IS_MAC = sys.platform == "darwin"
if IS_MAC:
    import contextlib
    import platform_mac as pm
else:
    import mss
    import win32api
    import win32con
    import win32gui
    import win32process
    import win32clipboard
    pm = None

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import tkinter.font as tkfont
from PIL import Image, ImageTk

try:
    from version import __version__ as APP_VERSION, APP_TITLE
except Exception:
    APP_VERSION, APP_TITLE = "dev", "스크롤 자동 캡처"

try:
    from version import GITHUB_REPO
except Exception:
    GITHUB_REPO = ""

try:
    import updater
except Exception:
    updater = None

import instance
import applog


def app_base_dir():
    """실행 파일(.exe) 또는 스크립트가 있는 폴더 — 캡처 저장 기준 경로."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def resource_path(name):
    """번들된 리소스(아이콘 등) 경로 — PyInstaller onefile 대응."""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)


# ------------------------------------------------------------------
# 설정 저장/불러오기
# ------------------------------------------------------------------
def default_save_dir():
    if IS_MAC:   # .app 번들 내부는 쓰기 불가 → 사진 폴더
        return os.path.join(os.path.expanduser("~"), "Pictures", "ScrollCapture")
    return os.path.join(app_base_dir(), "capture")


def open_path(path):
    """파일/폴더를 기본 앱으로 열기."""
    if IS_MAC:
        pm.open_path(path)
    else:
        os.startfile(path)


def config_path():
    if IS_MAC:
        base = os.path.join(os.path.expanduser("~"), "Library",
                            "Application Support")
    else:
        base = os.environ.get("APPDATA") or app_base_dir()
    d = os.path.join(base, "ScrollCapture")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        d = app_base_dir()
    return os.path.join(d, "settings.json")


DEFAULT_CFG = {
    "lang": "ko",
    "scroll_top": True,
    "multi_monitor": True,
    "hide_app": True,        # 캡처 중 프로그램 숨기기
    "on_top": False,         # 항상 위에 위치
    "sticky": False,         # 웹페이지 상단 고정 메뉴 처리
    "horizontal": False,     # 스크롤 방향: False = 세로(위→아래), True = 가로(왼쪽→오른쪽)
    "hide_mouse": True,      # 캡처 시 마우스 숨기기
    "auto_copy": True,       # 캡처 후 클립보드에 자동 복사
    "split_enabled": False,  # 높이 분할 자르기
    "split_height": 4000,    # 분할 높이(px)
    "speed_idx": 1,          # 1x
    "save_dir": "",
    "hotkeys": {},           # {mode: {"mods":int, "vk":int, "text":str}} (비면 기본값)
    "options_expanded": False,  # 옵션 영역 더보기 펼침 상태
    "tray": True,            # 창을 닫아도 트레이에서 계속 실행
    "auto_update": True,     # 새 버전 자동 내려받기 + 설치 여부 묻기
    "panel_pos": None,       # 캡처 중 떠 있는 패널 위치 [x, y] (끌어서 옮긴 위치 기억)
}

# 전역 단축키 기본값: mode -> (modifiers, virtual-key, 표시문자열)
#   MOD_ALT=0x0001, MOD_CONTROL=0x0002, MOD_SHIFT=0x0004, MOD_WIN=0x0008
ALT_SHIFT = 0x0001 | 0x0004
DEFAULT_HOTKEYS = {
    "shot_region":    (ALT_SHIFT, 0x31, "Alt + Shift + 1"),
    "shot_window":    (ALT_SHIFT, 0x32, "Alt + Shift + 2"),
    "shot_display":   (ALT_SHIFT, 0x33, "Alt + Shift + 3"),
    "shot_all":       (ALT_SHIFT, 0x34, "Alt + Shift + 4"),
    "scroll_region":  (ALT_SHIFT, 0x35, "Alt + Shift + 5"),
    "scroll_window":  (ALT_SHIFT, 0x36, "Alt + Shift + 6"),
    "scroll_display": (ALT_SHIFT, 0x37, "Alt + Shift + 7"),
}
if IS_MAC:
    # macOS: Option + Shift + 1~7  (Carbon 수정자 / macOS 가상 키코드)
    _OPT_SHIFT = pm.MOD_OPTION | pm.MOD_SHIFT
    DEFAULT_HOTKEYS = {
        "shot_region":    (_OPT_SHIFT, 18, "Option + Shift + 1"),
        "shot_window":    (_OPT_SHIFT, 19, "Option + Shift + 2"),
        "shot_display":   (_OPT_SHIFT, 20, "Option + Shift + 3"),
        "shot_all":       (_OPT_SHIFT, 21, "Option + Shift + 4"),
        "scroll_region":  (_OPT_SHIFT, 23, "Option + Shift + 5"),
        "scroll_window":  (_OPT_SHIFT, 22, "Option + Shift + 6"),
        "scroll_display": (_OPT_SHIFT, 26, "Option + Shift + 7"),
    }
HOTKEY_MODES = ["shot_region", "shot_window", "shot_display", "shot_all",
                "scroll_region", "scroll_window", "scroll_display"]

# 캡처 중 전역 '취소' 키(Esc): (수정자 없음, Windows VK_ESCAPE / macOS 키코드 53)
CANCEL_MODE = "__cancel"
ESC_HOTKEY = (0, 53) if IS_MAC else (0, 0x1B)
# 자체 점검(CI)용: 실제 키 입력(F19)이 단축키로 전달되는지 확인
SELFTEST_MODE = "__selftest"
SELFTEST_HOTKEY = (0, 80) if IS_MAC else (0, 0x82)

# 오버레이/툴팁 등 고정 폰트
UI_FONT = "Apple SD Gothic Neo" if IS_MAC else "맑은 고딕"


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(config_path(), encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_cfg(cfg):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# 스크롤 속도 슬라이더 값
SPEED_VALUES = [0.5, 1.0, 1.2, 1.5, 2.0, 3.0]
SPEED_DEFAULT_IDX = 1  # 1x

# 높이 분할 조절 막대: 눈금(가까이 가면 붙음)과 눈금 사이 미세 조정 단위
#   100~1,000: 100 단위 · 1,000~5,000: 500 단위 · 5,000~10,000: 1,000 단위
SPLIT_TICKS = [100, 500, 1000, 2000, 5000, 10000]
SPLIT_VALUES = (list(range(100, 1001, 100)) + list(range(1500, 5001, 500))
                + list(range(6000, 10001, 1000)))
SPLIT_MIN, SPLIT_MAX = SPLIT_VALUES[0], SPLIT_VALUES[-1]


def speed_enabled(cfg):
    """스크롤 속도 조절 사용 여부(끄면 1x). 예전 설정은 속도를 바꿔 두었으면 켜진 것으로."""
    if "speed_enabled" in cfg:
        return bool(cfg["speed_enabled"])
    try:
        return int(cfg.get("speed_idx", SPEED_DEFAULT_IDX)) != SPEED_DEFAULT_IDX
    except (TypeError, ValueError):
        return False


def capture_speed(cfg):
    if not speed_enabled(cfg):
        return 1.0
    try:
        return SPEED_VALUES[int(cfg.get("speed_idx", SPEED_DEFAULT_IDX))]
    except (TypeError, ValueError, IndexError):
        return 1.0


# ------------------------------------------------------------------
# 모니터 정보
# ------------------------------------------------------------------
def primary_screen():
    if IS_MAC:
        return pm.primary_screen()
    return (0, 0, win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1))


def virtual_screen():
    if IS_MAC:
        return pm.virtual_screen()
    return (win32api.GetSystemMetrics(76), win32api.GetSystemMetrics(77),
            win32api.GetSystemMetrics(78), win32api.GetSystemMetrics(79))


def get_monitors():
    """각 모니터의 (x, y, w, h) 목록."""
    if IS_MAC:
        return pm.get_monitors()
    mons = []
    try:
        for hMon, _hdc, _rect in win32api.EnumDisplayMonitors(None, None):
            info = win32api.GetMonitorInfo(hMon)
            l, t, r, b = info["Monitor"]
            mons.append((l, t, r - l, b - t))
    except Exception:
        pass
    if not mons:
        mons = [primary_screen()]
    return mons


def get_window_rect(hwnd):
    """창의 '보이는' 사각형 (x, y, w, h). DWM 확장 프레임 우선(불가 시 GetWindowRect)."""
    if IS_MAC:
        return pm.get_window_rect(hwnd)
    try:
        from ctypes import wintypes
        rect = wintypes.RECT()
        DWMWA_EXTENDED_FRAME_BOUNDS = 9
        res = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(rect), ctypes.sizeof(rect))
        if res == 0 and rect.right > rect.left and rect.bottom > rect.top:
            return (rect.left, rect.top,
                    rect.right - rect.left, rect.bottom - rect.top)
    except Exception:
        pass
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    return (l, t, r - l, b - t)


# ------------------------------------------------------------------
# 캡처 버튼 아이콘 (심플한 벡터 아이콘을 PIL 로 그려 생성)
# ------------------------------------------------------------------
CAPTURE_ICON_MODES = ["shot_region", "shot_window", "shot_display", "shot_all",
                      "scroll_region", "scroll_window", "scroll_display"]


# 캡처 버튼 아이콘(Lucide): 영역/창/디스플레이/전체 + 스크롤 캡처는 파란 ↓ 배지
CAPTURE_LUCIDE = {"region": "square-dashed", "window": "app-window",
                  "display": "monitor", "all": "fullscreen"}
ICON_DARK = "#263238"


def make_capture_icons(target_h=56):
    import lucide
    icons = {}
    for m in CAPTURE_ICON_MODES:
        kind, what = m.split("_", 1)
        name = CAPTURE_LUCIDE.get(what, "monitor")
        size = max(16, int(target_h * 0.78))
        try:
            if kind == "scroll":
                im = lucide.with_badge(name, size, ICON_DARK, "circle-arrow-down",
                                       MC["primary_hover"], stroke=1.8,
                                       bg=_hex_to_rgba(MC["card"]))
            else:
                im = lucide.icon(name, size, ICON_DARK, stroke=1.8)
            icons[m] = ImageTk.PhotoImage(im)
        except Exception:
            icons[m] = ImageTk.PhotoImage(Image.new("RGBA", (size, size), (0, 0, 0, 0)))
    return icons


def _hex_to_rgba(c):
    c = c.lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 255)


# ------------------------------------------------------------------
# 다국어 (i18n)
# ------------------------------------------------------------------
LANGS = [("en", "English"), ("ko", "한국어"), ("ja", "日本語"), ("zh", "中文")]

TR = {
    "ko": {
        "btn_capture_region": "🎯  캡처 시작 (영역 선택)",
        "btn_capture_full": "🖥  캡처 시작 (전체 영역)",
        "tip_scroll_display_t": "스크롤 캡처 (디스플레이)",
        "tip_scroll_display_h": "선택한 모니터를 자동 스크롤하며 전체를 캡처",
        "tip_scroll_window_t": "스크롤 캡처 (윈도우)",
        "tip_scroll_window_h": "선택한 창을 자동 스크롤하며 전체를 캡처",
        "tip_scroll_region_t": "스크롤 캡처 (영역 지정)",
        "tip_scroll_region_h": "드래그한 영역을 자동 스크롤하며 전체를 캡처",
        "tip_shot_all_t": "전체 디스플레이 캡처",
        "tip_shot_all_h": "모든 모니터의 현재 화면을 한 장으로 캡처",
        "tip_shot_display_t": "디스플레이 캡처",
        "tip_shot_display_h": "선택한 모니터의 현재 화면을 캡처",
        "tip_shot_window_t": "윈도우 캡처",
        "tip_shot_window_h": "선택한 창의 현재 화면을 캡처",
        "tip_shot_region_t": "영역 지정 캡처",
        "tip_shot_region_h": "드래그한 영역의 현재 화면을 캡처",
        "guide_window": "캡처할 창 위에 마우스를 올리고 클릭해 주세요.  (ESC = 취소)",
        "btn_hotkeys": "단축키 매핑",
        "hk_title": "단축키 매핑",
        "hk_hint": "입력창을 클릭한 뒤 원하는 키 조합을 누르세요.  (Esc = 해제)",
        "hk_col_name": "캡처",
        "hk_col_key": "단축키",
        "hk_save": "저장",
        "hk_close": "닫기",
        "hk_none": "(없음)",
        "hk_dup_fmt": "단축키가 중복됩니다: {keys}",
        "hk_saved": "단축키를 저장했습니다.",
        "opt_scroll_top": "최상위 위치로 자동 스크롤 후 캡처 시작",
        "opt_multi_monitor": "멀티 모니터 지원",
        "opt_hide_app": "캡처 프로그램 숨기기",
        "opt_sticky": "웹페이지 Sticky(고정) 메뉴 처리",
        "opt_hide_mouse": "캡처 시 마우스 숨기기",
        "opt_auto_copy": "캡처 후 클립보드에 자동 복사",
        "copied_status": "클립보드 복사됨",
        "opt_split": "높이 분할 자르기",
        "lbl_split_height": "높이(px)",
        "lf_options": "옵션",
        "btn_more": "더보기",
        "btn_less": "숨기기",
        "opt_on_top": "항상 위에 위치",
        "speed_hint": "빠를수록 정확도가 떨어질 수 있어요",
        "lbl_speed": "스크롤 속도",
        "btn_reset": "초기화",
        "btn_reset_all": "기본값 복원",
        "confirm_reset": "모든 옵션(체크박스·스크롤 속도·단축키·언어)을 기본값으로 되돌릴까요?",
        "reset_done": "기본값으로 초기화했습니다.",
        "lbl_language": "언어",
        "lf_save_folder": "캡처 저장 폴더",
        "btn_change": "변경",
        "btn_open": "열기",
        "lf_captured": "캡처한 파일",
        "btn_refresh": "새로고침",
        "btn_open_item": "열기",
        "btn_copy": "복사",
        "btn_delete": "삭제",
        "viewer_view": "보기",
        "viewer_draw": "✏ 선 그리기",
        "viewer_undo": "되돌리기",
        "viewer_save": "저장",
        "viewer_save_as": "다른 이름으로 저장",
        "viewer_fit": "맞춤",
        "viewer_hint_view": "끌어서 이동 · Ctrl+휠 확대/축소",
        "viewer_hint_draw": "끌어서 선 그리기 · Ctrl+Z 되돌리기 · Ctrl+S 저장",
        "viewer_saved_fmt": "저장했습니다: {name}",
        "viewer_save_fail": "저장에 실패했습니다.",
        "viewer_open_fail": "이미지를 열 수 없습니다.",
        "viewer_unsaved": "그린 내용을 저장하지 않았습니다. 저장할까요?",
        "viewer_edit": "✏ 편집",
        "viewer_crop": "✂ 자르기",
        "viewer_crop_apply": "✓ 자르기 적용",
        "viewer_tool_pen": "선 그리기",
        "viewer_tool_line": "직선",
        "viewer_tool_arrow_l": "왼쪽 화살표",
        "viewer_tool_arrow_r": "오른쪽 화살표",
        "viewer_tool_arrow_b": "양쪽 화살표",
        "viewer_tool_rect": "사각형",
        "viewer_tool_tri": "삼각형",
        "viewer_tool_oval": "원",
        "viewer_line_color": "선 색",
        "viewer_fill_color": "면 색",
        "viewer_width": "선 두께",
        "viewer_theme_colors": "테마 색상",
        "viewer_std_colors": "표준 색",
        "viewer_custom_colors": "사용자 지정 색",
        "viewer_more_colors": "다른 색(M)...",
        "viewer_eyedropper": "색상 추출",
        "viewer_no_fill": "채우기 없음",
        "viewer_hint_pen": "끌어서 자유롭게 그리기 · Ctrl+Z 되돌리기 · Ctrl+S 저장",
        "viewer_hint_shape": "끌어서 그리기 · Shift: 정사각형·정원·45° · Ctrl+Z 되돌리기",
        "viewer_hint_crop": "끌어서 남길 영역 선택 · Enter 자르기 적용 · Esc 취소",
        "viewer_hint_dropper": "이미지에서 가져올 색을 클릭하세요 · Esc 취소",
        "confirm_delete_fmt": "정말 삭제하시겠습니까?\n{name}",
        "delete_fail": "파일 삭제에 실패했습니다.",
        "copied_mark": "✓",
        "status_ready": "준비됨 — [캡처 시작]을 누르세요",
        "status_preparing": "캡처 준비 중...",
        "status_moving_top": "상단으로 이동 중...",
        "status_detecting": "고정 영역 감지 중...",
        "status_capturing": "캡처 중...",
        "status_capturing_fmt": "캡처 중... (높이 {h}px)",
        "status_done_fmt": "완료: {name}",
        "status_done_split_fmt": "완료: {n}개 파일로 분할 저장됨",
        "status_cancelled": "취소되었습니다",
        "panel_title": "스크롤 캡처 중",
        "btn_stop": "■ 중지",
        "btn_cancel_cap": "취소",
        "panel_hint": "중지 = 여기까지 저장 · 취소(Esc) = 저장 안 함",
        "status_stopping": "중지하는 중... 여기까지 저장합니다",
        "status_cancelling": "취소하는 중...",
        "status_stopped_early": "캡처를 시작하기 전에 중지되어 저장할 내용이 없습니다",
        "status_stopped_fmt": "중지 — 여기까지 저장했습니다: {name}",
        "status_stopped_split_fmt": "중지 — 여기까지 {n}개 파일로 나눠 저장했습니다",
        "status_error": "오류 / 안내",
        "guide_region": "캡처할 '스크롤 영역'을 드래그하세요   (ESC = 취소)",
        "guide_monitor": "캡처할 모니터로 마우스를 이동 후 클릭해 주세요.  (ESC = 취소)",
        "please_wait": "이미지 저장 중입니다. 잠시만 기다려 주세요...",
        "folder_missing": "(폴더 없음)",
        "no_files": "아직 캡처한 파일이 없습니다.",
        "info_title": "안내",
        "done_saved_fmt": "저장되었습니다:\n{path}",
        "err_small_region": "선택한 영역이 너무 작습니다.",
        "err_no_scroll": ("스크롤이 되지 않아 한 화면만 캡처되었습니다.\n"
                          "· 대상 대화 영역(스크롤되는 부분)을 정확히 지정했는지\n"
                          "· 이 프로그램을 관리자 권한으로 실행했는지 확인하세요."),
        "err_no_scroll_mac": ("스크롤이 되지 않아 한 화면만 캡처되었습니다.\n"
                              "· 대상 영역(스크롤되는 부분)을 정확히 지정했는지\n"
                              "· 시스템 설정 > 개인정보 보호 및 보안 > '손쉬운 사용'에\n"
                              "  이 앱이 허용되어 있는지 확인하세요."),
        "mac_perm_msg": ("캡처하려면 macOS 권한이 필요합니다.\n\n"
                         "시스템 설정 > 개인정보 보호 및 보안에서\n"
                         "  · 화면 기록\n  · 손쉬운 사용\n"
                         "항목에 'ScrollCapture'를 허용한 뒤 앱을 다시 실행해 주세요."),
        "copy_done": "이미지를 클립보드에 복사했습니다.",
        "copy_fail": "클립보드 복사에 실패했습니다.",
        "ok_mark": "OK",
        "btn_check_update": "업데이트 확인",
        "update_latest": "최신 버전입니다.",
        "update_avail_fmt": "새 버전 {ver} 이(가) 있습니다.",
        "update_fail": "업데이트 확인에 실패했습니다.",
        "btn_download": "다운로드",
    },
    "en": {
        "btn_capture_region": "🎯  Capture (Select Area)",
        "btn_capture_full": "🖥  Capture (Full Area)",
        "tip_scroll_display_t": "Scroll Capture (Display)",
        "tip_scroll_display_h": "Auto-scroll the selected monitor and capture it all",
        "tip_scroll_window_t": "Scroll Capture (Window)",
        "tip_scroll_window_h": "Auto-scroll the selected window and capture it all",
        "tip_scroll_region_t": "Scroll Capture (Area)",
        "tip_scroll_region_h": "Auto-scroll the dragged area and capture it all",
        "tip_shot_all_t": "Capture All Displays",
        "tip_shot_all_h": "Capture the current view of all monitors in one shot",
        "tip_shot_display_t": "Capture Display",
        "tip_shot_display_h": "Capture the current view of the selected monitor",
        "tip_shot_window_t": "Capture Window",
        "tip_shot_window_h": "Capture the current view of the selected window",
        "tip_shot_region_t": "Capture Area",
        "tip_shot_region_h": "Capture the current view of the dragged area",
        "guide_window": "Hover over the window to capture, then click.  (ESC = cancel)",
        "btn_hotkeys": "Hotkeys",
        "hk_title": "Hotkey Mapping",
        "hk_hint": "Click a field and press the key combo.  (Esc = clear)",
        "hk_col_name": "Capture",
        "hk_col_key": "Hotkey",
        "hk_save": "Save",
        "hk_close": "Close",
        "hk_none": "(none)",
        "hk_dup_fmt": "Duplicate hotkey: {keys}",
        "hk_saved": "Hotkeys saved.",
        "opt_scroll_top": "Auto-scroll to top before capturing",
        "opt_multi_monitor": "Multi-monitor support",
        "opt_hide_app": "Hide capture window",
        "opt_sticky": "Handle web sticky header",
        "opt_hide_mouse": "Hide cursor while capturing",
        "opt_auto_copy": "Copy to clipboard after capture",
        "copied_status": "Copied to clipboard",
        "opt_split": "Split by height",
        "lbl_split_height": "Height(px)",
        "lf_options": "Options",
        "btn_more": "More",
        "btn_less": "Less",
        "opt_on_top": "Always on top",
        "speed_hint": "Faster may reduce accuracy",
        "lbl_speed": "Scroll speed",
        "btn_reset": "Reset",
        "btn_reset_all": "Restore Defaults",
        "confirm_reset": "Reset all options (checkboxes, speed, hotkeys, language) to defaults?",
        "reset_done": "Options reset to defaults.",
        "lbl_language": "Language",
        "lf_save_folder": "Save folder",
        "btn_change": "Change",
        "btn_open": "Open",
        "lf_captured": "Captured files",
        "btn_refresh": "Refresh",
        "btn_open_item": "Open",
        "btn_copy": "Copy",
        "btn_delete": "Delete",
        "viewer_view": "View",
        "viewer_draw": "✏ Draw",
        "viewer_undo": "Undo",
        "viewer_save": "Save",
        "viewer_save_as": "Save As",
        "viewer_fit": "Fit",
        "viewer_hint_view": "Drag to move · Ctrl+Wheel to zoom",
        "viewer_hint_draw": "Drag to draw · Ctrl+Z undo · Ctrl+S save",
        "viewer_saved_fmt": "Saved: {name}",
        "viewer_save_fail": "Failed to save the image.",
        "viewer_open_fail": "Cannot open the image.",
        "viewer_unsaved": "Your drawing is not saved. Save it now?",
        "viewer_edit": "✏ Edit",
        "viewer_crop": "✂ Crop",
        "viewer_crop_apply": "✓ Apply Crop",
        "viewer_tool_pen": "Pen",
        "viewer_tool_line": "Line",
        "viewer_tool_arrow_l": "Left Arrow",
        "viewer_tool_arrow_r": "Right Arrow",
        "viewer_tool_arrow_b": "Double Arrow",
        "viewer_tool_rect": "Rectangle",
        "viewer_tool_tri": "Triangle",
        "viewer_tool_oval": "Circle",
        "viewer_line_color": "Line",
        "viewer_fill_color": "Fill",
        "viewer_width": "Width",
        "viewer_theme_colors": "Theme Colors",
        "viewer_std_colors": "Standard Colors",
        "viewer_custom_colors": "Custom Colors",
        "viewer_more_colors": "More Colors...",
        "viewer_eyedropper": "Eyedropper",
        "viewer_no_fill": "No Fill",
        "viewer_hint_pen": "Drag to draw freely · Ctrl+Z undo · Ctrl+S save",
        "viewer_hint_shape": "Drag to draw · Shift: square/circle/45° · Ctrl+Z undo",
        "viewer_hint_crop": "Drag to select the area to keep · Enter apply · Esc cancel",
        "viewer_hint_dropper": "Click the image to pick a color · Esc cancel",
        "confirm_delete_fmt": "Are you sure you want to delete?\n{name}",
        "delete_fail": "Failed to delete the file.",
        "copied_mark": "✓",
        "status_ready": "Ready — press [Capture]",
        "status_preparing": "Preparing...",
        "status_moving_top": "Moving to top...",
        "status_detecting": "Detecting fixed areas...",
        "status_capturing": "Capturing...",
        "status_capturing_fmt": "Capturing... (height {h}px)",
        "status_done_fmt": "Done: {name}",
        "status_done_split_fmt": "Done: split into {n} files",
        "status_cancelled": "Cancelled",
        "panel_title": "Scroll capturing",
        "btn_stop": "■ Stop",
        "btn_cancel_cap": "Cancel",
        "panel_hint": "Stop = save up to here · Cancel (Esc) = discard",
        "status_stopping": "Stopping... saving up to here",
        "status_cancelling": "Cancelling...",
        "status_stopped_early": "Stopped before capturing began — nothing to save",
        "status_stopped_fmt": "Stopped — saved up to here: {name}",
        "status_stopped_split_fmt": "Stopped — saved up to here as {n} files",
        "status_error": "Error / Notice",
        "guide_region": "Drag the scrolling area to capture   (ESC = cancel)",
        "guide_monitor": "Move the mouse to the monitor to capture, then click.  (ESC = cancel)",
        "please_wait": "Saving image. Please wait...",
        "folder_missing": "(folder not found)",
        "no_files": "No captured files yet.",
        "info_title": "Notice",
        "done_saved_fmt": "Saved:\n{path}",
        "err_small_region": "The selected area is too small.",
        "err_no_scroll": ("Only one screen was captured because scrolling did not work.\n"
                          "· Check that you selected the actual scrolling area\n"
                          "· Try running this program as administrator."),
        "err_no_scroll_mac": ("Only one screen was captured because scrolling did not work.\n"
                              "· Check that you selected the actual scrolling area\n"
                              "· Allow this app in System Settings > Privacy & Security\n"
                              "  > Accessibility."),
        "mac_perm_msg": ("macOS permissions are required to capture.\n\n"
                         "In System Settings > Privacy & Security, allow 'ScrollCapture' in\n"
                         "  · Screen Recording\n  · Accessibility\n"
                         "then restart the app."),
        "copy_done": "Image copied to clipboard.",
        "copy_fail": "Failed to copy to clipboard.",
        "ok_mark": "OK",
        "btn_check_update": "Check for updates",
        "update_latest": "You have the latest version.",
        "update_avail_fmt": "New version {ver} is available.",
        "update_fail": "Failed to check for updates.",
        "btn_download": "Download",
    },
    "ja": {
        "btn_capture_region": "🎯  キャプチャ開始 (範囲選択)",
        "btn_capture_full": "🖥  キャプチャ開始 (全体)",
        "tip_scroll_display_t": "スクロールキャプチャ (ディスプレイ)",
        "tip_scroll_display_h": "選択したモニターを自動スクロールして全体をキャプチャ",
        "tip_scroll_window_t": "スクロールキャプチャ (ウィンドウ)",
        "tip_scroll_window_h": "選択したウィンドウを自動スクロールして全体をキャプチャ",
        "tip_scroll_region_t": "スクロールキャプチャ (範囲指定)",
        "tip_scroll_region_h": "ドラッグした範囲を自動スクロールして全体をキャプチャ",
        "tip_shot_all_t": "全ディスプレイキャプチャ",
        "tip_shot_all_h": "すべてのモニターの現在の画面を1枚でキャプチャ",
        "tip_shot_display_t": "ディスプレイキャプチャ",
        "tip_shot_display_h": "選択したモニターの現在の画面をキャプチャ",
        "tip_shot_window_t": "ウィンドウキャプチャ",
        "tip_shot_window_h": "選択したウィンドウの現在の画面をキャプチャ",
        "tip_shot_region_t": "範囲キャプチャ",
        "tip_shot_region_h": "ドラッグした範囲の現在の画面をキャプチャ",
        "guide_window": "キャプチャするウィンドウにマウスを合わせてクリックしてください。 (ESC = キャンセル)",
        "btn_hotkeys": "ショートカット",
        "hk_title": "ショートカット設定",
        "hk_hint": "入力欄をクリックしてキーの組み合わせを押してください。 (Esc = 解除)",
        "hk_col_name": "キャプチャ",
        "hk_col_key": "ショートカット",
        "hk_save": "保存",
        "hk_close": "閉じる",
        "hk_none": "(なし)",
        "hk_dup_fmt": "ショートカットが重複しています: {keys}",
        "hk_saved": "ショートカットを保存しました。",
        "opt_scroll_top": "キャプチャ前に一番上へ自動スクロール",
        "opt_multi_monitor": "マルチモニター対応",
        "opt_hide_app": "キャプチャ画面を隠す",
        "opt_sticky": "Web上部固定メニューの処理",
        "opt_hide_mouse": "キャプチャ中はカーソルを隠す",
        "opt_auto_copy": "キャプチャ後クリップボードへ自動コピー",
        "copied_status": "クリップボードにコピー済み",
        "opt_split": "高さで分割",
        "lbl_split_height": "高さ(px)",
        "lf_options": "オプション",
        "btn_more": "もっと見る",
        "btn_less": "閉じる",
        "opt_on_top": "常に手前に表示",
        "speed_hint": "速いほど精度が下がる場合があります",
        "lbl_speed": "スクロール速度",
        "btn_reset": "リセット",
        "btn_reset_all": "既定に戻す",
        "confirm_reset": "すべてのオプション(チェックボックス・スクロール速度・ショートカット・言語)を既定に戻しますか？",
        "reset_done": "既定に戻しました。",
        "lbl_language": "言語",
        "lf_save_folder": "保存フォルダ",
        "btn_change": "変更",
        "btn_open": "開く",
        "lf_captured": "キャプチャしたファイル",
        "btn_refresh": "更新",
        "btn_open_item": "開く",
        "btn_copy": "コピー",
        "btn_delete": "削除",
        "viewer_view": "表示",
        "viewer_draw": "✏ 線を描く",
        "viewer_undo": "元に戻す",
        "viewer_save": "保存",
        "viewer_save_as": "名前を付けて保存",
        "viewer_fit": "合わせる",
        "viewer_hint_view": "ドラッグで移動 · Ctrl+ホイールで拡大/縮小",
        "viewer_hint_draw": "ドラッグで線を描く · Ctrl+Z 元に戻す · Ctrl+S 保存",
        "viewer_saved_fmt": "保存しました: {name}",
        "viewer_save_fail": "保存に失敗しました。",
        "viewer_open_fail": "画像を開けません。",
        "viewer_unsaved": "描いた内容が保存されていません。保存しますか？",
        "viewer_edit": "✏ 編集",
        "viewer_crop": "✂ トリミング",
        "viewer_crop_apply": "✓ トリミング適用",
        "viewer_tool_pen": "ペン",
        "viewer_tool_line": "直線",
        "viewer_tool_arrow_l": "左矢印",
        "viewer_tool_arrow_r": "右矢印",
        "viewer_tool_arrow_b": "両矢印",
        "viewer_tool_rect": "四角形",
        "viewer_tool_tri": "三角形",
        "viewer_tool_oval": "円",
        "viewer_line_color": "線の色",
        "viewer_fill_color": "塗りつぶし",
        "viewer_width": "線の太さ",
        "viewer_theme_colors": "テーマの色",
        "viewer_std_colors": "標準の色",
        "viewer_custom_colors": "ユーザー設定の色",
        "viewer_more_colors": "その他の色(M)...",
        "viewer_eyedropper": "スポイト",
        "viewer_no_fill": "塗りつぶしなし",
        "viewer_hint_pen": "ドラッグで自由に描く · Ctrl+Z 元に戻す · Ctrl+S 保存",
        "viewer_hint_shape": "ドラッグで描く · Shift: 正方形・正円・45° · Ctrl+Z 元に戻す",
        "viewer_hint_crop": "残す範囲をドラッグで選択 · Enter 適用 · Esc 取消",
        "viewer_hint_dropper": "画像をクリックして色を取得 · Esc 取消",
        "confirm_delete_fmt": "本当に削除しますか？\n{name}",
        "delete_fail": "ファイルの削除に失敗しました。",
        "copied_mark": "✓",
        "status_ready": "準備完了 — [キャプチャ開始] を押してください",
        "status_preparing": "準備中...",
        "status_moving_top": "上へ移動中...",
        "status_detecting": "固定領域を検出中...",
        "status_capturing": "キャプチャ中...",
        "status_capturing_fmt": "キャプチャ中... (高さ {h}px)",
        "status_done_fmt": "完了: {name}",
        "status_done_split_fmt": "完了: {n}個のファイルに分割保存されました",
        "status_cancelled": "キャンセルされました",
        "panel_title": "スクロールキャプチャ中",
        "btn_stop": "■ 停止",
        "btn_cancel_cap": "キャンセル",
        "panel_hint": "停止 = ここまで保存 · キャンセル(Esc) = 保存しない",
        "status_stopping": "停止中... ここまで保存します",
        "status_cancelling": "キャンセル中...",
        "status_stopped_early": "キャプチャ開始前に停止したため、保存する内容がありません",
        "status_stopped_fmt": "停止 — ここまで保存しました: {name}",
        "status_stopped_split_fmt": "停止 — ここまで {n} 個のファイルに分けて保存しました",
        "status_error": "エラー / お知らせ",
        "guide_region": "キャプチャする'スクロール範囲'をドラッグしてください   (ESC = キャンセル)",
        "guide_monitor": "キャプチャするモニターへマウスを移動してクリックしてください。  (ESC = キャンセル)",
        "please_wait": "画像を保存中です。しばらくお待ちください...",
        "folder_missing": "(フォルダなし)",
        "no_files": "まだキャプチャしたファイルがありません。",
        "info_title": "お知らせ",
        "done_saved_fmt": "保存しました:\n{path}",
        "err_small_region": "選択した範囲が小さすぎます。",
        "err_no_scroll": ("スクロールできず1画面のみキャプチャされました。\n"
                          "· スクロールする範囲を正しく指定したか\n"
                          "· 管理者権限で実行しているか確認してください。"),
        "err_no_scroll_mac": ("スクロールできず1画面のみキャプチャされました。\n"
                              "· スクロールする範囲を正しく指定したか\n"
                              "· システム設定 > プライバシーとセキュリティ > アクセシビリティで\n"
                              "  このアプリが許可されているか確認してください。"),
        "mac_perm_msg": ("キャプチャには macOS の権限が必要です。\n\n"
                         "システム設定 > プライバシーとセキュリティで\n"
                         "  · 画面収録\n  · アクセシビリティ\n"
                         "に 'ScrollCapture' を許可し、アプリを再起動してください。"),
        "copy_done": "画像をクリップボードにコピーしました。",
        "copy_fail": "クリップボードへのコピーに失敗しました。",
        "ok_mark": "OK",
        "btn_check_update": "更新を確認",
        "update_latest": "最新バージョンです。",
        "update_avail_fmt": "新しいバージョン {ver} があります。",
        "update_fail": "更新の確認に失敗しました。",
        "btn_download": "ダウンロード",
    },
    "zh": {
        "btn_capture_region": "🎯  开始截图 (选择区域)",
        "btn_capture_full": "🖥  开始截图 (整个区域)",
        "tip_scroll_display_t": "滚动截图 (显示器)",
        "tip_scroll_display_h": "自动滚动所选显示器并截取全部内容",
        "tip_scroll_window_t": "滚动截图 (窗口)",
        "tip_scroll_window_h": "自动滚动所选窗口并截取全部内容",
        "tip_scroll_region_t": "滚动截图 (区域)",
        "tip_scroll_region_h": "自动滚动拖选区域并截取全部内容",
        "tip_shot_all_t": "全部显示器截图",
        "tip_shot_all_h": "将所有显示器的当前画面截为一张",
        "tip_shot_display_t": "显示器截图",
        "tip_shot_display_h": "截取所选显示器的当前画面",
        "tip_shot_window_t": "窗口截图",
        "tip_shot_window_h": "截取所选窗口的当前画面",
        "tip_shot_region_t": "区域截图",
        "tip_shot_region_h": "截取拖选区域的当前画面",
        "guide_window": "请将鼠标移到要截取的窗口上并点击。 (ESC = 取消)",
        "btn_hotkeys": "快捷键",
        "hk_title": "快捷键映射",
        "hk_hint": "点击输入框后按下想要的组合键。 (Esc = 清除)",
        "hk_col_name": "截图",
        "hk_col_key": "快捷键",
        "hk_save": "保存",
        "hk_close": "关闭",
        "hk_none": "(无)",
        "hk_dup_fmt": "快捷键重复: {keys}",
        "hk_saved": "已保存快捷键。",
        "opt_scroll_top": "截图前自动滚动到顶部",
        "opt_multi_monitor": "多显示器支持",
        "opt_hide_app": "隐藏截图程序",
        "opt_sticky": "处理网页顶部固定菜单",
        "opt_hide_mouse": "截图时隐藏鼠标",
        "opt_auto_copy": "截图后自动复制到剪贴板",
        "copied_status": "已复制到剪贴板",
        "opt_split": "按高度分割裁切",
        "lbl_split_height": "高度(px)",
        "lf_options": "选项",
        "btn_more": "更多",
        "btn_less": "收起",
        "opt_on_top": "始终置顶",
        "speed_hint": "速度越快，精度可能越低",
        "lbl_speed": "滚动速度",
        "btn_reset": "重置",
        "btn_reset_all": "恢复默认",
        "confirm_reset": "将所有选项(复选框·滚动速度·快捷键·语言)恢复为默认值吗？",
        "reset_done": "已恢复为默认设置。",
        "lbl_language": "语言",
        "lf_save_folder": "保存文件夹",
        "btn_change": "更改",
        "btn_open": "打开",
        "lf_captured": "已截图的文件",
        "btn_refresh": "刷新",
        "btn_open_item": "打开",
        "btn_copy": "复制",
        "btn_delete": "删除",
        "viewer_view": "查看",
        "viewer_draw": "✏ 画线",
        "viewer_undo": "撤销",
        "viewer_save": "保存",
        "viewer_save_as": "另存为",
        "viewer_fit": "适应",
        "viewer_hint_view": "拖动移动 · Ctrl+滚轮缩放",
        "viewer_hint_draw": "拖动画线 · Ctrl+Z 撤销 · Ctrl+S 保存",
        "viewer_saved_fmt": "已保存: {name}",
        "viewer_save_fail": "保存失败。",
        "viewer_open_fail": "无法打开图像。",
        "viewer_unsaved": "画的内容尚未保存。现在保存吗？",
        "viewer_edit": "✏ 编辑",
        "viewer_crop": "✂ 裁剪",
        "viewer_crop_apply": "✓ 应用裁剪",
        "viewer_tool_pen": "画笔",
        "viewer_tool_line": "直线",
        "viewer_tool_arrow_l": "左箭头",
        "viewer_tool_arrow_r": "右箭头",
        "viewer_tool_arrow_b": "双向箭头",
        "viewer_tool_rect": "矩形",
        "viewer_tool_tri": "三角形",
        "viewer_tool_oval": "圆形",
        "viewer_line_color": "线条颜色",
        "viewer_fill_color": "填充颜色",
        "viewer_width": "线条粗细",
        "viewer_theme_colors": "主题颜色",
        "viewer_std_colors": "标准色",
        "viewer_custom_colors": "自定义颜色",
        "viewer_more_colors": "其他颜色(M)...",
        "viewer_eyedropper": "取色器",
        "viewer_no_fill": "无填充",
        "viewer_hint_pen": "拖动自由绘制 · Ctrl+Z 撤销 · Ctrl+S 保存",
        "viewer_hint_shape": "拖动绘制 · Shift: 正方形/正圆/45° · Ctrl+Z 撤销",
        "viewer_hint_crop": "拖动选择要保留的区域 · Enter 应用 · Esc 取消",
        "viewer_hint_dropper": "点击图像取色 · Esc 取消",
        "confirm_delete_fmt": "确定要删除吗？\n{name}",
        "delete_fail": "删除文件失败。",
        "copied_mark": "✓",
        "status_ready": "就绪 — 请点击 [开始截图]",
        "status_preparing": "准备中...",
        "status_moving_top": "正在移到顶部...",
        "status_detecting": "正在检测固定区域...",
        "status_capturing": "正在截图...",
        "status_capturing_fmt": "正在截图... (高度 {h}px)",
        "status_done_fmt": "完成: {name}",
        "status_done_split_fmt": "完成: 已分割保存为 {n} 个文件",
        "status_cancelled": "已取消",
        "panel_title": "正在滚动截图",
        "btn_stop": "■ 停止",
        "btn_cancel_cap": "取消",
        "panel_hint": "停止 = 保存到此处 · 取消(Esc) = 不保存",
        "status_stopping": "正在停止... 保存到此处",
        "status_cancelling": "正在取消...",
        "status_stopped_early": "在开始截图前已停止，没有可保存的内容",
        "status_stopped_fmt": "已停止 — 已保存到此处: {name}",
        "status_stopped_split_fmt": "已停止 — 已分成 {n} 个文件保存到此处",
        "status_error": "错误 / 提示",
        "guide_region": "拖动要截取的'滚动区域'   (ESC = 取消)",
        "guide_monitor": "请将鼠标移动到要截取的显示器并点击。  (ESC = 取消)",
        "please_wait": "正在保存图片，请稍候...",
        "folder_missing": "(文件夹不存在)",
        "no_files": "还没有截图文件。",
        "info_title": "提示",
        "done_saved_fmt": "已保存:\n{path}",
        "err_small_region": "所选区域太小。",
        "err_no_scroll": ("由于无法滚动，只截取了一屏。\n"
                          "· 请确认已正确选择可滚动的区域\n"
                          "· 请尝试以管理员身份运行本程序。"),
        "err_no_scroll_mac": ("由于无法滚动，只截取了一屏。\n"
                              "· 请确认已正确选择可滚动的区域\n"
                              "· 请在 系统设置 > 隐私与安全性 > 辅助功能 中\n"
                              "  允许本应用。"),
        "mac_perm_msg": ("截图需要 macOS 权限。\n\n"
                         "请在 系统设置 > 隐私与安全性 中为 'ScrollCapture' 允许\n"
                         "  · 屏幕录制\n  · 辅助功能\n"
                         "然后重新启动应用。"),
        "copy_done": "图片已复制到剪贴板。",
        "copy_fail": "复制到剪贴板失败。",
        "ok_mark": "OK",
        "btn_check_update": "检查更新",
        "update_latest": "已是最新版本。",
        "update_avail_fmt": "有新版本 {ver}。",
        "update_fail": "检查更新失败。",
        "btn_download": "下载",
    },
}


TR_EXTRA = {
    "ko": {
        "tg_horizontal": "가로", "tgt_horizontal": "가로 스크롤 캡처",
        "tgh_horizontal": "켜면 왼쪽→오른쪽으로 스크롤하며 캡처합니다(끄면 세로: 위→아래)",
        "opt_direction": "스크롤 방향", "opt_dir_v": "세로 (위→아래)",
        "opt_dir_h": "가로 (왼쪽→오른쪽)",
        "tg_scroll_top": "맨 위부터", "tg_sticky": "고정 메뉴", "tg_hide_app": "앱 숨김",
        "tg_hide_mouse": "커서 숨김", "tg_auto_copy": "자동 복사", "tg_split": "높이 분할",
        "tg_on_top": "항상 위", "tg_ai": "AI",
        "tgt_scroll_top": "맨 위부터 캡처", "tgt_sticky": "웹페이지 고정 메뉴 처리",
        "tgt_hide_app": "캡처 중 프로그램 숨기기", "tgt_hide_mouse": "캡처 시 마우스 숨기기",
        "tgt_auto_copy": "캡처 후 클립보드에 자동 복사", "tgt_split": "높이 분할 자르기",
        "tgt_on_top": "항상 위에 위치", "tgt_ai": "AI Assistant",
        "tgh_scroll_top": "켜면 맨 위로 올린 뒤 끝까지 캡처, 끄면 지금 위치부터",
        "tgh_sticky": "WordPress 관리자처럼 위·옆 메뉴가 고정된 페이지에서 켜세요",
        "tgh_hide_app": "캡처하는 동안 이 창을 숨깁니다",
        "tgh_hide_mouse": "결과 이미지에 마우스 포인터가 찍히지 않게",
        "tgh_auto_copy": "저장과 함께 이미지를 클립보드에 복사",
        "tgh_split": "긴 결과를 정한 높이마다 나눠 저장 — 켜면 아래에서 높이 조절",
        "tgh_on_top": "이 창을 다른 창 위에 둡니다",
        "tgh_ai": "오른쪽에 AI 채팅을 엽니다 — 말로 캡처 요청",
        "tgh_settings": "모든 옵션·언어·단축키·업데이트·시작 시 실행",
        "viewer_tool_select": "영역 선택",
        "viewer_tool_object": "객체 선택",
        "viewer_hint_object": "눌러서 선택 · Ctrl+클릭 추가 · Shift+클릭 추가/제외 · 빈 곳을 끌어 여러 개 선택 · 끌어서 이동 · 손잡이로 크기 조절(여러 개는 비율 유지) · Delete 지우기 · Ctrl+A 모두 선택",
        "viewer_hint_select": "끌어서 선택 · 안을 끌면 잘라서 이동 · 선·모서리로 크기 조절 · Ctrl+C 복사 · Ctrl+X 잘라내기 · Delete 지우기 · Ctrl+V 붙여넣기",
        "viewer_hint_crop2": "끌어서 남길 영역 선택 · 선·모서리를 끌어 조절 · 바깥을 끌면 새로 선택 · Enter 적용 · Esc 취소",
        "viewer_hint_view2": "끌어서 이동 · Ctrl+휠 확대/축소 · ←/→ 이전·다음 이미지",
        "viewer_copy": "복사", "viewer_cut": "잘라내기", "viewer_delete": "지우기",
        "viewer_paste": "붙여넣기", "viewer_copied": "선택 영역을 클립보드에 복사했습니다",
        "viewer_paste_none": "클립보드에 이미지가 없습니다",
        "viewer_prev": "이전 이미지", "viewer_next": "다음 이미지",
        "tg_speed": "속도", "tgt_speed": "스크롤 속도 조절",
        "tgh_speed": "켜면 아래에서 스크롤 속도를 고릅니다(끄면 기본 1x)",
        "opt_speed": "스크롤 속도 조절 사용 (끄면 1x)", "lbl_split": "높이 분할",
        "btn_settings": "설정", "btn_close": "닫기", "btn_update_now": "업데이트",
        "btn_schedule": "스케줄", "tray_log": "로그",
        "new_window": "새 창", "new_window_h": "실행 중이어도 새로 띄웁니다",
        "log_app_start": "시작 v{ver}", "log_app_start_new": "새 창 시작 v{ver}",
        "log_app_quit": "종료", "log_login": "로그인 {name}", "log_option": "옵션 변경 {name}={value}",
        "log_scroll": "스크롤 캡처", "log_shot": "한 장 캡처", "log_cancelled": "캡처 취소",
        "log_stopped": "(중간에 중지)", "log_upd_got": "업데이트 내려받음 {ver}",
        "log_upd_install": "업데이트 설치 시작 {ver}", "log_upd_fail": "업데이트 실패 {msg}",
        "opt_tray": "창을 닫아도 트레이에서 계속 실행",
        "opt_autostart": "컴퓨터 시작 시 프로그램 실행",
        "opt_auto_update": "새 버전을 자동으로 받아 두고 설치 여부 묻기",
        "tray_open": "열기", "tray_scroll": "스크롤 캡처", "tray_shot": "한 장 캡처",
        "tray_quit": "종료", "tray_running": "트레이에서 계속 실행 중입니다. 종료하려면 트레이 아이콘 메뉴에서 [종료]를 누르세요.",
        "tray_done": "캡처 완료: {name}",
        "upd_confirm": "새 버전 {ver} 이(가) 있습니다.\n지금 업데이트하고 다시 시작할까요?\n\n(설치 중 Windows 관리자 승인 창이 나오면 [예]를 눌러 주세요)",
        "upd_confirm_mac": "새 버전 {ver} 이(가) 있습니다.\n지금 업데이트하고 다시 시작할까요?",
        "upd_downloading": "업데이트 내려받는 중… {pct}%",
        "upd_ready": "업데이트 {ver} 준비됨 — 프로그램을 끝낼 때 설치합니다",
        "upd_installing": "업데이트를 설치합니다. 잠시 후 다시 시작됩니다.",
        "upd_failed": "업데이트 실패: {msg}",
        "upd_latest": "최신 버전입니다 (v{ver})",
        "region": "영역", "window": "창", "display": "화면", "all": "전체 화면",
    },
    "en": {
        "tg_horizontal": "Sideways", "tgt_horizontal": "Horizontal scrolling capture",
        "tgh_horizontal": "On: scroll left→right while capturing (off = vertical, top→bottom)",
        "opt_direction": "Scroll direction", "opt_dir_v": "Vertical (top→bottom)",
        "opt_dir_h": "Horizontal (left→right)",
        "tg_scroll_top": "From top", "tg_sticky": "Sticky", "tg_hide_app": "Hide app",
        "tg_hide_mouse": "No cursor", "tg_auto_copy": "Auto copy", "tg_split": "Split",
        "tg_on_top": "On top", "tg_ai": "AI",
        "tgt_scroll_top": "Capture from the top", "tgt_sticky": "Handle sticky menus",
        "tgt_hide_app": "Hide this window while capturing",
        "tgt_hide_mouse": "Hide the mouse pointer", "tgt_auto_copy": "Copy to clipboard",
        "tgt_split": "Split tall images", "tgt_on_top": "Always on top", "tgt_ai": "AI Assistant",
        "tgh_scroll_top": "On: scroll to the top first. Off: start from the current position",
        "tgh_sticky": "Turn on for pages with fixed top/side menus (e.g. WordPress admin)",
        "tgh_hide_app": "Hides this window during the capture",
        "tgh_hide_mouse": "Keeps the pointer out of the image",
        "tgh_auto_copy": "Also copies the image to the clipboard",
        "tgh_split": "Saves tall results as several files — set the height below",
        "tgh_on_top": "Keeps this window above others",
        "tgh_ai": "Opens the AI chat on the right — ask for captures in words",
        "tgh_settings": "All options, language, hotkeys, updates, start at login",
        "viewer_tool_select": "Area select",
        "viewer_tool_object": "Select objects",
        "viewer_hint_object": "Click to select · Ctrl+click add · Shift+click add/remove · drag on empty space to select several · drag to move · handles resize (keeps ratio for several) · Delete remove · Ctrl+A select all",
        "viewer_hint_select": "Drag to select · drag inside to cut and move · drag edges/corners to resize · Ctrl+C copy · Ctrl+X cut · Delete erase · Ctrl+V paste",
        "viewer_hint_crop2": "Drag to select the area to keep · drag edges/corners to adjust · drag outside for a new area · Enter apply · Esc cancel",
        "viewer_hint_view2": "Drag to move · Ctrl+Wheel to zoom · ←/→ previous/next image",
        "viewer_copy": "Copy", "viewer_cut": "Cut", "viewer_delete": "Erase",
        "viewer_paste": "Paste", "viewer_copied": "Copied the selection to the clipboard",
        "viewer_paste_none": "No image on the clipboard",
        "viewer_prev": "Previous image", "viewer_next": "Next image",
        "tg_speed": "Speed", "tgt_speed": "Scroll speed",
        "tgh_speed": "On: choose the scroll speed below (off = 1x)",
        "opt_speed": "Use a custom scroll speed (off = 1x)", "lbl_split": "Split height",
        "btn_settings": "Settings", "btn_close": "Close", "btn_update_now": "Update",
        "btn_schedule": "Schedule", "tray_log": "Log",
        "new_window": "New window", "new_window_h": "Open another window",
        "log_app_start": "Started v{ver}", "log_app_start_new": "New window started v{ver}",
        "log_app_quit": "Quit", "log_login": "Sign in {name}", "log_option": "Option {name}={value}",
        "log_scroll": "Scrolling capture", "log_shot": "Single shot",
        "log_cancelled": "Capture cancelled", "log_stopped": "(stopped early)",
        "log_upd_got": "Update downloaded {ver}", "log_upd_install": "Update install started {ver}",
        "log_upd_fail": "Update failed {msg}",
        "opt_tray": "Keep running in the tray when the window is closed",
        "opt_autostart": "Start when I sign in",
        "opt_auto_update": "Download new versions automatically and ask to install",
        "tray_open": "Open", "tray_scroll": "Scrolling capture", "tray_shot": "Single shot",
        "tray_quit": "Quit", "tray_running": "Still running in the tray. Use Quit in the tray menu to exit.",
        "tray_done": "Captured: {name}",
        "upd_confirm": "Version {ver} is available.\nUpdate now and restart?\n\n(Click Yes if Windows asks for administrator approval)",
        "upd_confirm_mac": "Version {ver} is available.\nUpdate now and restart?",
        "upd_downloading": "Downloading update… {pct}%",
        "upd_ready": "Update {ver} is ready — it will be installed when you quit",
        "upd_installing": "Installing the update. The app will restart shortly.",
        "upd_failed": "Update failed: {msg}", "upd_latest": "You have the latest version (v{ver})",
        "region": "Region", "window": "Window", "display": "Display", "all": "All displays",
    },
}
TR_EXTRA["ja"] = dict(TR_EXTRA["en"], **{
    "tg_horizontal": "横", "tgt_horizontal": "横スクロールキャプチャ",
    "tgh_horizontal": "オン: 左→右にスクロールしてキャプチャ(オフ = 縦)",
    "opt_direction": "スクロール方向", "opt_dir_v": "縦 (上→下)", "opt_dir_h": "横 (左→右)",
    "tg_scroll_top": "先頭から", "tg_sticky": "固定メニュー", "tg_hide_app": "アプリ非表示",
    "tg_hide_mouse": "カーソル非表示", "tg_auto_copy": "自動コピー", "tg_split": "分割",
    "tg_on_top": "最前面", "btn_settings": "設定", "btn_close": "閉じる", "tg_speed": "速度",
    "viewer_tool_select": "範囲選択", "viewer_tool_object": "オブジェクト選択",
    "viewer_hint_object": "クリックで選択 · Ctrl+クリック 追加 · Shift+クリック 追加/除外 · 空き領域をドラッグで複数選択 · ドラッグで移動 · ハンドルでサイズ変更 · Delete 削除",
    "viewer_copy": "コピー", "viewer_cut": "切り取り",
    "viewer_delete": "消去", "viewer_paste": "貼り付け",
    "viewer_hint_select": "ドラッグで選択 · 内側をドラッグで切り取って移動 · 辺・角でサイズ変更 · Ctrl+C コピー · Ctrl+X 切り取り · Delete 消去 · Ctrl+V 貼り付け",
    "viewer_hint_crop2": "残す範囲をドラッグで選択 · 辺・角をドラッグで調整 · 外側をドラッグで選び直し · Enter 適用 · Esc 取消",
    "viewer_hint_view2": "ドラッグで移動 · Ctrl+ホイールで拡大/縮小 · ←/→ 前・次の画像",
    "btn_schedule": "スケジュール", "tray_log": "ログ", "new_window": "新しいウィンドウ",
    "btn_update_now": "更新", "tray_open": "開く", "tray_quit": "終了",
    "tray_scroll": "スクロールキャプチャ", "tray_shot": "キャプチャ",
    "opt_tray": "ウィンドウを閉じてもトレイで実行を続ける",
    "opt_autostart": "サインイン時に起動", "opt_auto_update": "新しいバージョンを自動でダウンロードし、インストールを確認",
})
TR_EXTRA["zh"] = dict(TR_EXTRA["en"], **{
    "tg_horizontal": "横向", "tgt_horizontal": "横向滚动截图",
    "tgh_horizontal": "开启: 从左到右滚动截图(关闭 = 纵向)",
    "opt_direction": "滚动方向", "opt_dir_v": "纵向 (上→下)", "opt_dir_h": "横向 (左→右)",
    "tg_scroll_top": "从顶部", "tg_sticky": "固定菜单", "tg_hide_app": "隐藏程序",
    "tg_hide_mouse": "隐藏鼠标", "tg_auto_copy": "自动复制", "tg_split": "分割",
    "tg_on_top": "置顶", "btn_settings": "设置", "btn_close": "关闭", "tg_speed": "速度",
    "viewer_tool_select": "区域选择", "viewer_tool_object": "对象选择",
    "viewer_hint_object": "单击选择 · Ctrl+单击 添加 · Shift+单击 添加/移除 · 在空白处拖动选择多个 · 拖动移动 · 拖动手柄调整大小 · Delete 删除",
    "viewer_copy": "复制", "viewer_cut": "剪切",
    "viewer_delete": "擦除", "viewer_paste": "粘贴",
    "viewer_hint_select": "拖动选择 · 拖动内部可剪切并移动 · 拖动边/角调整大小 · Ctrl+C 复制 · Ctrl+X 剪切 · Delete 擦除 · Ctrl+V 粘贴",
    "viewer_hint_crop2": "拖动选择要保留的区域 · 拖动边/角调整 · 在外部拖动重新选择 · Enter 应用 · Esc 取消",
    "viewer_hint_view2": "拖动移动 · Ctrl+滚轮缩放 · ←/→ 上一张/下一张",
    "btn_schedule": "定时", "tray_log": "日志", "new_window": "新窗口",
    "btn_update_now": "更新", "tray_open": "打开", "tray_quit": "退出",
    "tray_scroll": "滚动截图", "tray_shot": "截图",
    "opt_tray": "关闭窗口后在托盘中继续运行", "opt_autostart": "登录时启动",
    "opt_auto_update": "自动下载新版本并询问是否安装",
})
for _lg, _d in TR_EXTRA.items():
    TR.setdefault(_lg, {}).update(_d)


def tr(lang, key, **kw):
    d = TR.get(lang, TR["ko"])
    s = d.get(key, TR["ko"].get(key, key))
    return s.format(**kw) if kw else s

# ------------------------------------------------------------------
# DPI 인식 (고해상도 모니터 좌표/크기 정확도)
# ------------------------------------------------------------------
if not IS_MAC:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

WHEEL_DELTA = 120
SCROLL_NOTCHES = 2       # 캡처(하강) 시 한 스텝 노치 — 작을수록 겹침이 안정적
SCROLL_NOTCHES_TOP = 5   # 상단으로 빠르게 이동할 때 노치
RENDER_WAIT = 0.35       # 스크롤 후 렌더링 대기(초)
GA_ROOT = 2
METHODS = ["wheel", "send", "key"]  # 스크롤 방식 우선순위
METHOD_STATS = {}   # 실제로 화면을 움직인 스크롤 방식 횟수(진단용)


def _count_method(m):
    METHOD_STATS[m] = METHOD_STATS.get(m, 0) + 1


# ==================================================================
# 창 활성화 / 스크롤 저수준 함수
# ==================================================================
def ensure_foreground(hwnd):
    """대상 창을 확실하게 앞으로 가져온다(AttachThreadInput 우회 포함)."""
    if not hwnd:
        return
    if IS_MAC:
        pm.ensure_foreground(hwnd)
        return
    try:
        fg = win32gui.GetForegroundWindow()
        if fg == hwnd:
            return
        cur = win32api.GetCurrentThreadId()
        fg_t = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
        tg_t = win32process.GetWindowThreadProcessId(hwnd)[0]
        attached = []
        for t in {fg_t, tg_t}:
            if t and t != cur:
                try:
                    win32process.AttachThreadInput(cur, t, True)
                    attached.append(t)
                except Exception:
                    pass
        try:
            # 최소화된 경우에만 복원(최대화 창을 축소시키지 않도록 SW_RESTORE 무분별 호출 금지)
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        for t in attached:
            try:
                win32process.AttachThreadInput(cur, t, False)
            except Exception:
                pass
    except Exception:
        pass


def _wheel(hwnd, cx, cy, notches, horiz=False):
    """최후 수단: 실제 마우스 휠 입력. 포인터를 잠깐 옮겼다가 '즉시' 원위치
    (스크롤 중에도 사용자가 마우스를 자유롭게 쓸 수 있도록).
    horiz: 가로 휠(notches > 0 = 왼쪽, < 0 = 오른쪽 — 세로의 위/아래와 같은 부호)."""
    ensure_foreground(hwnd)
    home = win32api.GetCursorPos()
    try:
        win32api.SetCursorPos((cx, cy))
        time.sleep(0.03)
        step = WHEEL_DELTA if notches > 0 else -WHEEL_DELTA
        flag = win32con.MOUSEEVENTF_WHEEL
        if horiz:                              # 가로 휠은 + 가 오른쪽
            flag, step = 0x01000, -step        # MOUSEEVENTF_HWHEEL
        for _ in range(abs(notches)):
            win32api.mouse_event(flag, 0, 0, step, 0)
            time.sleep(0.02)
        time.sleep(0.04)
    finally:
        win32api.SetCursorPos(home)


def _own_window(h):
    try:
        return bool(h) and win32process.GetWindowThreadProcessId(h)[1] == os.getpid()
    except Exception:
        return False


def _child_at(hwnd, x, y):
    """대상 창 안에서 (x, y) 에 있는 가장 안쪽 자식 창 — 다른 창에 가려져 있어도."""
    from ctypes import wintypes
    f = ctypes.windll.user32.ChildWindowFromPointEx
    f.argtypes = [wintypes.HWND, wintypes.POINT, wintypes.UINT]
    f.restype = wintypes.HWND
    h = hwnd
    try:
        for _ in range(16):
            px, py = win32gui.ScreenToClient(h, (x, y))
            c = f(h, wintypes.POINT(px, py), 0x1 | 0x2)   # 숨김·비활성 자식 제외
            if not c or c == h:
                break
            h = c
    except Exception:
        pass
    return h


def _sendmsg_wheel(cx, cy, notches, hwnd=None, horiz=False):
    """영역 중앙 위치의 창에 WM_MOUSEWHEEL 메시지를 직접 전달."""
    try:
        child = win32gui.WindowFromPoint((cx, cy))
        if hwnd:
            # 그 위치에 다른 창(사용자가 클릭해 앞으로 온 창, 떠 있는 패널 등)이
            # 올라와 있으면 그 창이 아니라 캡처 대상 창 안의 자식 창으로 보낸다
            # (대상 앱 자신의 팝업·툴팁 등 같은 프로세스 창은 예전처럼 그 창으로)
            try:
                root = ctypes.windll.user32.GetAncestor(child, GA_ROOT)
                foreign = (root != hwnd and win32process.GetWindowThreadProcessId(root)[1]
                           != win32process.GetWindowThreadProcessId(hwnd)[1])
            except Exception:
                foreign = False
            if foreign:
                child = _child_at(hwnd, cx, cy)
        delta = (WHEEL_DELTA if notches > 0 else -WHEEL_DELTA) * abs(notches)
        msg = win32con.WM_MOUSEWHEEL
        if horiz:                              # WM_MOUSEHWHEEL: + 가 오른쪽
            msg, delta = 0x020E, -delta
        wparam = (delta & 0xFFFF) << 16
        lparam = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
        win32gui.SendMessage(child, msg, wparam, lparam)
    except Exception:
        pass


def _key(hwnd, cx, cy, down, notches=1, horiz=False):
    """방향키(↓/↑, 가로면 →/←) 입력 — 커서를 옮기지 않음.
    (PageDown 은 한 번에 화면 대부분을 넘겨 이어 붙이기가 깨지므로 작은 단위로)"""
    ensure_foreground(hwnd)
    if horiz:
        key = win32con.VK_RIGHT if down else win32con.VK_LEFT
    else:
        key = win32con.VK_DOWN if down else win32con.VK_UP
    for _ in range(min(12, max(1, abs(int(notches)) * 2))):
        # 키 입력은 '앞에 있는 창'으로 가므로, 사용자가 다른 창을 눌렀으면 보내지 않음
        try:
            fg = ctypes.windll.user32.GetAncestor(win32gui.GetForegroundWindow(), GA_ROOT)
            if hwnd and fg != hwnd:
                return
        except Exception:
            pass
        win32api.keybd_event(key, 0, 0, 0)
        time.sleep(0.015)
        win32api.keybd_event(key, 0, win32con.KEYEVENTF_KEYUP, 0)
        time.sleep(0.015)


def _foreign_window_at(x, y):
    """(x, y) 아래의 '다른 프로세스' 최상위 창 (Z 순서 위부터). 없으면 None."""
    found = []

    def cb(h, _):
        if found:
            return True
        try:
            if (win32gui.IsWindowVisible(h) and not win32gui.IsIconic(h)
                    and not _own_window(h)):
                l, t, r, b = win32gui.GetWindowRect(h)
                if l <= x < r and t <= y < b and (r - l) > 40 and (b - t) > 40:
                    found.append(h)
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(cb, None)
    except Exception:
        pass
    return found[0] if found else None


# 가로 스크롤 캡처: 엔진은 '세로'로만 생각하고, 화면과 닿는 곳(찍기·스크롤 보내기·창 찾기)에서
# 가로↔세로를 바꿔(전치) 준다. 엔진의 '아래로' = 실제 '오른쪽으로'.
_HORIZ = [False]


def _real_pt(x, y):
    """엔진 좌표 → 실제 화면 좌표."""
    return (y, x) if _HORIZ[0] else (x, y)


def apply_scroll(hwnd, cx, cy, method, down, notches, park=None):
    cx, cy = _real_pt(cx, cy)
    hz = _HORIZ[0]
    if IS_MAC:   # 포인터를 옮기지 않는 이벤트 전달(send) 우선
        pm.apply_scroll(hwnd, cx, cy, method, down, notches)
        return
    if method == "wheel":
        _wheel(hwnd, cx, cy, -notches if down else notches, horiz=hz)
    elif method == "send":
        _sendmsg_wheel(cx, cy, -notches if down else notches, hwnd, horiz=hz)
    else:
        _key(hwnd, cx, cy, down, notches, horiz=hz)
    # 캡처 직전 커서를 콘텐츠 밖으로 이동 → 마우스오버(hover) 배경색 변화 방지
    if park is not None:
        try:
            win32api.SetCursorPos(park)
        except Exception:
            pass


# ==================================================================
# 캡처 유틸
# ==================================================================
def screen_grabber():
    """캡처 세션(Windows: mss). macOS 는 Quartz 를 직접 사용하므로 빈 컨텍스트."""
    if IS_MAC:
        return contextlib.nullcontext(None)
    return mss.mss()


def grab(sct, region):
    if _HORIZ[0]:            # 가로 캡처: 실제 영역을 찍어 전치(엔진에는 세로로 보임)
        x, y, w, h = region
        img = _grab_real(sct, (y, x, h, w))
        return np.ascontiguousarray(img.transpose(1, 0, 2))
    return _grab_real(sct, region)


def _grab_real(sct, region):
    x, y, w, h = region
    if IS_MAC:   # Retina 는 실제 픽셀(2배) 해상도로 반환
        return pm.grab_region(x, y, w, h)
    shot = sct.grab({"left": x, "top": y, "width": w, "height": h})
    img = np.array(shot)  # BGRA
    return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)


def freeze_screen():
    """지금 이 순간의 전체 화면(모든 모니터)을 한 장으로 고정.
    오버레이가 뜨면 마우스 오버 메뉴가 닫히고 영상은 계속 재생되므로,
    캡처를 누른 '그 순간'을 먼저 찍어 두고 이후 선택·저장에 사용한다."""
    vx, vy, vw, vh = virtual_screen()
    with screen_grabber() as sct:
        img = grab(sct, (vx, vy, vw, vh))
    sc = max(1, int(round(img.shape[1] / float(vw))))
    return {"org": (vx, vy), "sc": sc, "img": img}


def crop_frozen(frozen, region):
    """정지 화면에서 화면 좌표 영역(region)을 잘라낸다(Retina 배율 반영)."""
    vx, vy = frozen["org"]
    sc = frozen["sc"]
    img = frozen["img"]
    x, y, w, h = region
    x0 = max(0, int(round((x - vx) * sc)))
    y0 = max(0, int(round((y - vy) * sc)))
    x1 = min(img.shape[1], int(round((x - vx + w) * sc)))
    y1 = min(img.shape[0], int(round((y - vy + h) * sc)))
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise RuntimeError("region outside frozen screen")
    return np.ascontiguousarray(img[y0:y1, x0:x1])


def set_main_capture_excluded(root, excluded):
    """앱 메인 창을 화면 캡처에서만 제외/복원(창을 숨기는 지연 없이 바로 찍기 위해)."""
    if IS_MAC:
        pm.set_capture_excluded(excluded)
        return
    try:
        u = ctypes.windll.user32
        hwnd = u.GetAncestor(root.winfo_id(), GA_ROOT)
        u.SetWindowDisplayAffinity(hwnd, 0x11 if excluded else 0)
    except Exception:
        pass


def grab_settled(sct, region, max_wait=1.2, step=0.06):
    """스크롤 애니메이션이 끝나 화면이 멈춘 뒤의 프레임.
    Chrome 등은 스크롤을 부드럽게 움직이므로, PC 가 바쁘면 정해진 대기 시간 안에
    애니메이션이 끝나지 않아 '움직이는 도중'을 찍게 된다 → 이동량이 들쭉날쭉해짐.
    연속 두 장이 같아질 때까지(최대 max_wait초) 기다린다."""
    a = grab(sct, region)
    t0 = time.time()
    while time.time() - t0 < max_wait:
        time.sleep(step)
        b = grab(sct, region)
        if images_equal(a, b):
            return b
        a = b
    _dbg("grab not settled (animation still running)")
    return a


def find_delta(prev, curr, max_frac=0.6, side_margin=24):
    """
    아래로 몇 px 스크롤됐는지(delta)와 매칭 신뢰도(score)를 반환.
    - 키 큰 템플릿(문맥이 풍부)으로 반복되는 UI 요소(구분선/버튼)에 오매칭되지 않도록 함
    - 탐색 범위를 아래쪽으로 제한(delta ∈ [0, H*max_frac])해 먼 곳의 동일 패턴 매칭 방지
    """
    H, W = prev.shape[:2]
    if curr.shape[:2] != (H, W):
        curr = curr[:H, :W]
    pg = cv2.cvtColor(prev, cv2.COLOR_BGR2GRAY)
    cg = cv2.cvtColor(curr, cv2.COLOR_BGR2GRAY)

    mx = min(side_margin, max(1, W // 4))
    maxd = max(4, int(H * max_frac))

    def match(ty, th):
        if ty + th >= H - 2:
            th = H - 2 - ty
        if th < 20:
            return 0, 0.0
        templ = cg[ty:ty + th, mx:W - mx]
        y1 = min(H, ty + maxd + th)
        field = pg[ty:y1, mx:W - mx]   # ty에서 시작 → field 내 y좌표가 곧 delta
        if field.shape[0] < templ.shape[0] + 1 or templ.shape[1] > field.shape[1]:
            return 0, 0.0
        res = cv2.matchTemplate(field, templ, cv2.TM_CCOEFF_NORMED)
        _, maxv, _, maxloc = cv2.minMaxLoc(res)
        return maxloc[1], float(maxv)

    # 위쪽 기준(기본): 키 큰 템플릿으로 반복 요소 오매칭 방지
    d1, s1 = match(max(4, H // 20), max(80, H // 3))
    if s1 >= 0.8:
        return d1, s1
    # 중간 기준: 위쪽에 고정(sticky) 메뉴가 막 나타나 위쪽 기준이 흐려질 때 대비
    if s1 < 0.5:
        d2, s2 = match(int(H * 0.3), max(60, H // 4))
        if s2 >= 0.8 and d2 > 2:
            return d2, s2
    # 아래쪽 기준: 이전 화면의 아래 부분을 현재 화면에서 찾는다. 한 번에 많이 움직이면
    # (화면의 60% 이상) 위쪽 기준 템플릿이 이전 화면 밖으로 나가 원리상 찾을 수 없음
    th3 = max(60, H // 5)
    if H - th3 - 2 > 20:
        templ = pg[H - th3 - 2:H - 2, mx:W - mx]
        field = cg[0:H - 2, mx:W - mx]
        res = cv2.matchTemplate(field, templ, cv2.TM_CCOEFF_NORMED)
        _, s3, _, loc3 = cv2.minMaxLoc(res)
        d3 = (H - th3 - 2) - loc3[1]
        if s3 >= 0.8 and 2 < d3 <= maxd and s3 > s1:
            return d3, float(s3)
    return d1, s1


def mostly_same(a, b, frac=0.15, row_thr=2.5):
    """바뀐 행이 전체의 frac 미만이면 '같은 화면'(스크롤되지 않음)으로 본다.
    스크롤되면 내용이 위로 밀려 대부분의 행이 바뀌지만, 떠 있는 '맨 위로' 버튼이나
    마우스 오버 효과는 일부 행만 바꾼다 → 페이지 끝에서 같은 화면이 중복으로 붙는 것 방지."""
    if a.shape != b.shape:
        return False
    rd = np.mean(np.abs(a.astype(np.int16) - b.astype(np.int16)), axis=(1, 2))
    return float((rd > row_thr).mean()) < frac


def same_view(a, b):
    """같은 화면(스크롤되지 않음)인지. 완전히 같거나, 일부만 바뀌었고(떠 있는 버튼·마우스
    오버) 같은 위치에서 거의 완전히 일치할 때만 True.
    (여백이 많은 페이지는 실제로 스크롤돼도 바뀐 줄이 적으므로 위치 일치까지 확인)"""
    if images_equal(a, b):
        return True
    if not mostly_same(a, b):
        return False
    d, score = find_delta(a, b, max_frac=0.6)
    return d <= 2 and score >= 0.9


def images_equal(a, b, thresh=1.2):
    if a.shape != b.shape:
        return False
    return float(np.mean(cv2.absdiff(a, b))) < thresh


# ==================================================================
# 캡처 중지 / 취소
# ==================================================================
class CaptureCancelled(Exception):
    """[취소] 또는 Esc — 결과를 저장하지 않고 끝낸다."""


class CaptureControl:
    """캡처 스레드와 UI 사이의 중지/취소 신호.
    stop  : 지금까지 캡처한 부분까지 저장하고 끝냄 ([중지])
    cancel: 저장하지 않고 끝냄 ([취소] / Esc)"""

    def __init__(self):
        self.stop = threading.Event()
        self.cancel = threading.Event()
        self.stopped = False        # 실제로 '중지'로 끝났는지(완료 메시지용)


_CTL = None   # 현재 진행 중인 캡처의 제어 객체(캡처 스레드 1개만 동작)


_DBG_PATH = [None]


def _dbg_begin():
    """스크롤 캡처 1회의 진단 로그 시작. SC_LOG=<파일> 이 없으면 설정 폴더의
    last_capture_log.txt 에 '마지막 캡처'만 남긴다(문제 재현 시 원인 확인용)."""
    path = os.environ.get("SC_LOG")
    if not path:
        try:
            path = os.path.join(os.path.dirname(config_path()), "last_capture_log.txt")
            open(path, "w", encoding="utf-8").close()
        except Exception:
            path = None
    _DBG_PATH[0] = path


def _dbg(msg):
    """진단 로그(_dbg_begin 으로 정한 파일에 기록)."""
    path = _DBG_PATH[0]
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.time():.2f} {msg}\n")
    except Exception:
        pass


def _check_abort():
    """준비 단계(맨 위 이동/고정 영역 감지) 중의 중지·취소는 모두 '취소'로 처리
    (아직 이어붙인 결과가 없으므로 저장할 것이 없음)."""
    c = _CTL
    if c is not None and (c.cancel.is_set() or c.stop.is_set()):
        raise CaptureCancelled()


# ==================================================================
# 캡처 엔진
# ==================================================================
# 포인터를 (잠깐이라도) 움직이는 스크롤 방식 — 다른 방식이 되면 쓰지 않는다
#  hid/sess: macOS 에서 위치 지정 휠도 포인터를 그 위치로 옮김(CI 실측)
POINTER_MOVING = {"hid", "sess", "wheel"}


def _static_edges(a, b, thr=2.5):
    """두 프레임에서 위/아래로 '변하지 않은' 줄 수(고정 헤더·하단 바). 너무 크면 0."""
    rd = np.mean(np.abs(a.astype(np.int16) - b.astype(np.int16)), axis=(1, 2))
    H = len(rd)
    t = 0
    while t < H and rd[t] <= thr:
        t += 1
    bt = 0
    while bt < H - t and rd[H - 1 - bt] <= thr:
        bt += 1
    if t + bt > H * 0.6:
        return 0, 0
    return t, bt


def probe_methods(sct, region, hwnd, cx, cy, notches, wait, point_out=None):
    """캡처 시작 시 실제로 동작하는 스크롤 방식을 먼저 찾는다.
    - 포인터를 옮기지 않는 방식(send/hid/key)이 동작하면 이번 캡처에서는 휠(wheel:
      포인터를 잠깐 옮김)을 아예 쓰지 않는다 → 맨 위/맨 끝 확인 중에도 포인터가 안 움직임
    - (macOS) '아래로'를 보냈는데 위로 가면 스크롤 방향을 뒤집는다(방향 반전 유틸 대응)
    시험으로 움직인 만큼은 되돌려 놓는다.
    반환: (방식, 시험 스크롤로 실제 움직인 px — 모르면 None)"""
    free = [m for m in METHODS if m not in POINTER_MOVING]
    moving = [m for m in METHODS if m in POINTER_MOVING]
    tries = [(m, d) for m in free + moving for d in (True, False)]
    for m, down in tries:
        _check_abort()
        a = grab(sct, region)
        apply_scroll(hwnd, cx, cy, m, down=down, notches=notches)
        time.sleep(wait)
        b = grab_settled(sct, region)
        if same_view(a, b):
            continue
        if point_out is not None and m not in POINTER_MOVING and len(point_out) < 4:
            # 스크롤 지점 아래의 '안쪽 스크롤 상자'(입력칸·목록 상자)만 움직였으면 되돌리고
            # 지점을 상자 밖으로 옮겨 다시 시험 — 측정 단계부터 상자를 건드리지 않도록
            box = _inner_scroll_box(a, b, need_both=True)
            _dbg(f"probe {m}: change box {box}")
            if box is not None:
                scl = a.shape[1] / float(region[2])
                px, py = (cx - region[0]) * scl, (cy - region[1]) * scl
                Hh, Ww = a.shape[:2]
                if (box[3] - box[2] < Ww * 0.8 and box[2] <= px < box[3]
                        and box[0] <= py < box[1]):
                    pt = _point_outside(box, (0, Hh, 0, Ww), (px, py))
                    apply_scroll(hwnd, cx, cy, m, down=not down, notches=notches)
                    time.sleep(wait * 1.5)
                    grab_settled(sct, region)
                    if pt is not None:
                        ncx = region[0] + int(pt[0] / scl)
                        ncy = region[1] + int(pt[1] / scl)
                        _dbg(f"probe: inner box {box} at ({cx},{cy}) -> point ({ncx},{ncy})")
                        point_out.append((ncx, ncy))
                        return probe_methods(sct, region, hwnd, ncx, ncy, notches, wait,
                                             point_out)
        # 실제 이동량(넓은 범위에서 확실한 일치만). 창 전체 캡처의 브라우저 도구 막대처럼
        # 움직이지 않는 위/아래 줄은 빼고 잰다(섞이면 일치 점수가 낮아져 측정 실패)
        t0, b0 = _static_edges(a, b)
        aa, bb = a[t0:a.shape[0] - b0], b[t0:b.shape[0] - b0]
        dd, sd = find_delta(aa, bb, max_frac=0.95)
        du, su = find_delta(bb, aa, max_frac=0.95)
        went_down = dd > 2 and sd >= 0.6 and sd >= su
        went_up = (not went_down) and du > 2 and su >= 0.6
        moved_px = dd if went_down else (du if went_up else None)
        if IS_MAC and m != "key" and ((down and went_up) or (not down and went_down)):
            pm.SCROLL_SIGN[0] *= -1             # 반대로 움직임 → 방향 보정
            back = down                          # 보정된 방향으로 같은 명령 = 되돌리기
        else:
            back = not down
        apply_scroll(hwnd, cx, cy, m, down=back, notches=notches)
        time.sleep(wait)
        METHODS.remove(m)
        METHODS.insert(0, m)
        if m not in POINTER_MOVING:              # 포인터를 옮기는 방식은 이번엔 사용 안 함
            METHODS[:] = [x for x in METHODS if x not in POINTER_MOVING]
        if not IS_MAC and m != "key" and moved_px:
            # 메시지 휠로 실제 스크롤되면 방향키는 쓰지 않는다. 끝에서 방향키를 보내면
            # 앱에 따라 스크롤 대신 다른 동작을 함 — 예: 카카오톡은 메시지를 선택(회색 표시)해
            # 화면이 바뀐 것을 '스크롤됨'으로 오인, 고정 영역 측정·위치 복원이 어긋남
            METHODS[:] = [x for x in METHODS if x != "key"]
        return m, moved_px
    return None, None


def _moved_down(a, b):
    """a → b 사이에 페이지가 아래로 스크롤됐는지(내용이 위로 밀림)."""
    h = a.shape[0]
    d, score = find_delta(a, b, max_frac=0.6)
    return 2 < d <= h and score >= 0.5


def scroll_to_top(sct, region, hwnd, cx, cy, notches, wait, park=None):
    """대상을 맨 위로 스크롤. 마지막으로 성공한 방식 인덱스를 반환."""
    prev = grab(sct, region)
    pref = 0
    stagnant = 0
    for _ in range(400):
        _check_abort()
        moved = False
        for m in METHODS[pref:] + METHODS[:pref]:
            apply_scroll(hwnd, cx, cy, m, down=False, notches=notches, park=park)
            time.sleep(wait)
            cur = grab(sct, region)
            if not images_equal(prev, cur):
                moved = True
                pref = METHODS.index(m)
                prev = cur
                _count_method(m)
                break
        if not moved:
            stagnant += 1
            if stagnant >= 2:
                break
        else:
            stagnant = 0
    return pref


def _flat_rows(frames, tol=24, frac=0.03):
    """
    모든 프레임에서 '내용이 거의 없는' 행 — (H,) 불리언.
    한 가지 색이 대부분이거나(빈 여백·가로 테두리 줄 제외 영역) 가로 방향 경계가 거의 없는 행.
    """
    out = None
    for f in frames:
        fi = f.astype(np.int16)
        med = np.median(f, axis=1, keepdims=True).astype(np.int16)
        uni = (np.abs(fi - med).max(axis=2) > tol).mean(axis=1) < frac
        edge = (np.abs(np.diff(fi, axis=1)).max(axis=2) > tol).mean(axis=1) < frac / 3
        fl = uni | edge
        out = fl if out is None else (out & fl)
    return out


def _static_top_rows(frames, limit):
    """실제로 스크롤된 모든 프레임쌍에서 '완전히 같은' 맨 위 줄 수(limit 미만일 때만, 아니면 0)."""
    pairs = [(a, b) for a, b in zip(frames, frames[1:]) if not images_equal(a, b)]
    if not pairs:
        return 0
    n = min(limit, frames[0].shape[0])
    same = np.ones(n, bool)
    for a, b in pairs:
        d = np.abs(a[:n].astype(np.int16) - b[:n].astype(np.int16)).max(axis=2)
        same &= (d > 24).mean(axis=1) < 0.01
    t = 0
    while t < n and same[t]:
        t += 1
    return t if t < limit else 0


def _rows_differ(a, b, tol=40, frac=0.01):
    """두 이미지(같은 크기)에서 눈에 띄게 다른 행 — (H,) 불리언."""
    d = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    return (d > tol).mean(axis=1) > frac


def _fill_right_cols(img, ncols, bg, ref=12):
    """img(뷰)의 오른쪽 ncols 열을 채운다. 바로 왼쪽 ref 열이 '고른 한 가지 색'인 행은 그 색으로
    이어 칠하고(말풍선·띠가 끝까지 이어짐), 글자 등이 섞인 행은 배경색 bg 로 칠한다.
    (모두 한 가지 배경색이면 말풍선이 많은 화면에서 엉뚱한 색 블록이 생기고,
     모두 왼쪽 색을 따르면 글자 줄마다 짧은 가로선이 생김)"""
    w = img.shape[1]
    if ncols <= 0 or ncols >= w or img.shape[0] == 0:
        return
    a = max(0, w - ncols - ref)
    blk = img[:, a:w - ncols].astype(np.int16)
    col = np.median(blk, axis=1)
    uni = (np.abs(blk - col[:, None, :]).max(axis=2) > 24).mean(axis=1) < 0.05
    out = np.empty((img.shape[0], 3), img.dtype)
    out[:] = bg
    out[uni] = col[uni].astype(img.dtype)
    img[:, w - ncols:] = out[:, None, :]


def _inner_scroll_box(a, b, need_both=False):
    """a→b 사이에 화면 '일부 상자'(웹페이지 안의 스크롤 상자·입력칸 등)만 세로로 움직였으면
    그 상자 (y0, y1, x0, x1), 아니면 None. 페이지 전체가 스크롤되면 내용 있는 모든 행이
    바뀌므로, 상자 밖(위·아래 또는 좌·우)에 내용이 있는데 그대로인 부분이 있어야 한다."""
    if a.shape != b.shape:
        return None
    H, W = a.shape[:2]
    ai = a.astype(np.int16)
    ch = np.abs(ai - b.astype(np.int16)).max(axis=2) > 30
    rows = np.where(ch.sum(axis=1) > 2)[0]
    cols = np.where(ch.sum(axis=0) > 2)[0]
    if rows.size < 6 or cols.size < 6:
        return None
    y0, y1, x0, x1 = int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1
    if y1 - y0 < 60 or (y1 - y0 > H * 0.92 and x1 - x0 > W * 0.92):
        return None
    ink = np.abs(np.diff(ai, axis=1)).max(axis=2) > 30          # (H, W-1) 글자·선 등
    still = ink & ~ch[:, 1:]
    out_v = still.copy()
    out_v[y0:y1] = False                                         # 상자 위·아래
    side = still[y0:y1].copy()
    side[:, max(0, x0 - 2):x1 + 2] = False                       # 상자 좌·우
    # 상자 위·아래에 '그대로인 내용'이 있어야 안쪽 상자(좌·우만 그대로면 고정 사이드바·빈
    # 여백 옆에서 페이지가 스크롤된 것과 구분 안 됨)
    if out_v.sum() < W * 2:
        return None
    if need_both and (out_v[:y0].sum() < W or out_v[y1:].sum() < W):
        return None                          # 위·아래 모두에 그대로인 내용이 있어야
    d, sc_ = find_delta(a[y0:y1, x0:x1], b[y0:y1, x0:x1], max_frac=0.9)
    if d > 2 and sc_ >= 0.6:
        return (y0, y1, x0, x1)
    return None


def _point_outside(box, area, cur):
    """상자 box(y0,y1,x0,x1) 밖, area(y0,y1,x0,x1) 안의 스크롤 지점(이미지 좌표 x, y).
    같은 높이의 좌/우 여유를 먼저, 없으면 위/아래. 마땅한 곳이 없으면 None."""
    by0, by1, bx0, bx1 = box
    ay0, ay1, ax0, ax1 = area
    cx, cy = cur
    cand = []
    if bx0 - ax0 >= 30:
        cand.append((bx0 - ax0, ((ax0 + bx0) // 2, min(max(cy, ay0 + 10), ay1 - 10))))
    if ax1 - bx1 >= 30:
        cand.append((ax1 - bx1, ((bx1 + ax1) // 2, min(max(cy, ay0 + 10), ay1 - 10))))
    if not cand:
        if by0 - ay0 >= 30:
            cand.append((by0 - ay0, (cx, (ay0 + by0) // 2)))
        if ay1 - by1 >= 30:
            cand.append((ay1 - by1, (cx, (by1 + ay1) // 2)))
    if not cand:
        return None
    return max(cand)[1]


def _clean_row(band, look=120):
    """band(첫 화면의 좌측 밴드) 아래쪽 look 줄 중 가로 경계가 가장 적은 '깨끗한' 한 줄
    (같으면 아래쪽 우선) — 사이드바 배경을 끝까지 늘려 붙일 때 사용. 글자 등이 섞여
    깨끗한 줄이 없으면 None."""
    H, W = band.shape[:2]
    if H == 0 or W == 0:
        return None
    sub = band[max(0, H - look):].astype(np.int16)
    edges = (np.abs(np.diff(sub, axis=1)).max(axis=2) > 30).sum(axis=1)
    k = int(np.argmin(edges[::-1]))            # 아래쪽부터 가장 적은 줄
    i = sub.shape[0] - 1 - k
    if edges[i] > max(4, W // 25):
        return None
    return band[max(0, H - look) + i].copy()


def _content_span(changed, win=32, frac=0.4, frames=None):
    """
    changed(불리언 배열)에서 '가장 긴 연속 고밀도 구간'(=스크롤 콘텐츠)의 (상단, 하단) 인덱스.
    - 밀도를 win 창으로 평활화 → 콘텐츠 사이 빈 여백에 강함
    - 고정영역의 짧은 애니메이션/배지는 '짧은 구간'이라 가장 긴 구간(콘텐츠)에 밀려 무시됨
    - frames 를 주면, 두 콘텐츠 구간 사이의 짧은 '빈 여백 줄' 틈은 이어 붙인다
      (스크롤 간격과 문단 간격이 우연히 맞아 여백 줄끼리 겹치면 콘텐츠가 끊겨 보여,
       그 아래 전체를 고정 하단으로 오판하던 문제 — 예: 1920 폭 GitHub 릴리스 페이지)
    구간이 없으면 None.
    """
    n = len(changed)
    if n == 0:
        return None
    c = np.asarray(changed, dtype=np.float64)
    win = max(4, min(win, n))
    dens = np.convolve(c, np.ones(win) / win, mode="same")
    dense = dens >= frac
    segs = []
    i = 0
    while i < n:
        if dense[i]:
            j = i
            while j < n and dense[j]:
                j += 1
            segs.append([i, j - 1])
            i = j
        else:
            i += 1
    if not segs:
        return None
    if frames is not None and len(segs) > 1:
        flat = _flat_rows(frames)
        merged = [segs[0]]
        for s in segs[1:]:
            p = merged[-1]
            gap = flat[p[1] + 1:s[0]]
            if gap.size <= max(80, n // 10) and gap.mean() >= 0.8:
                p[1] = s[1]
            else:
                merged.append(s)
        segs = merged
    best = max(segs, key=lambda s: s[1] - s[0])
    return (best[0], best[1])


def measure_fixed_regions(sct, region, hwnd, cx, cy, notches, wait, park=None,
                          restore=True):
    """
    스크롤해도 변하지 않는 고정 영역을 감지:
      - 상단(헤더)/하단(고정 바): 가로 밴드 높이 (top, bot)
      - 좌/우 고정 메뉴 + 스크롤바: 세로 밴드 폭 (left, right)  ← 변경된 '행 비율'로 판단해
        썸(thumb)만 움직이는 스크롤바도 포착
    감지 후 원래 위치로 복원한다(restore=False 면 복원하지 않고, 실제로 움직인
    프레임들을 'moved' 로 돌려줘 본 캡처에 그대로 이어 쓴다 → 위아래 왕복 없음).
    좌/우 밴드의 배경색도 함께 반환.
    """
    frames = [grab(sct, region)]
    moved = [frames[0]]
    downs = 0
    for _ in range(3):
        _check_abort()
        got = None
        for m in METHODS:
            apply_scroll(hwnd, cx, cy, m, down=True, notches=notches, park=park)
            time.sleep(wait)
            f = grab_settled(sct, region)
            if not images_equal(frames[-1], f):
                got = f
                downs += 1
                moved.append(f)
                _count_method(m)
                break
        frames.append(got if got is not None else grab(sct, region))

    # 이미 맨 끝(아래로 안 움직임) → 위로 스크롤하며 측정(고정 영역은 방향과 무관)한 뒤
    # 다시 아래로 원위치. 안 그러면 헤더·입력창 등을 모른 채 이어 붙여 화면마다 반복됨
    ups = 0
    if downs == 0:
        for _ in range(3):
            _check_abort()
            got = None
            for m in METHODS:
                apply_scroll(hwnd, cx, cy, m, down=False, notches=notches, park=park)
                time.sleep(wait)
                f = grab_settled(sct, region)
                if not images_equal(frames[-1], f):
                    got = f
                    ups += 1
                    break
            frames.append(got if got is not None else grab(sct, region))
        for _ in range(ups):
            before = grab(sct, region)
            for m in METHODS:
                apply_scroll(hwnd, cx, cy, m, down=True, notches=notches, park=park)
                time.sleep(wait * 0.7)
                if not images_equal(before, grab(sct, region)):
                    break

    # 원래 위치로 복원
    for _ in range(downs if restore else 0):
        before = grab(sct, region)
        for m in METHODS:
            apply_scroll(hwnd, cx, cy, m, down=False, notches=notches, park=park)
            time.sleep(wait * 0.7)
            if not images_equal(before, grab(sct, region)):
                break

    H, W = frames[0].shape[:2]
    row_thr = 2.5
    row_changed = np.zeros(H, bool)   # 모든 프레임쌍의 '바뀐 행' 합집합(union)
    # 스크롤된 프레임끼리(맨 위 프레임 제외)의 '바뀐 행' — sticky(스크롤 시 나타나는 고정메뉴) 감지용
    row_changed_scrolled = np.zeros(H, bool)
    scrolled = frames[1:]
    for a, b in zip(scrolled, scrolled[1:]):
        if images_equal(a, b):
            continue
        rd = np.mean(np.abs(a.astype(np.int16) - b.astype(np.int16)), axis=(1, 2))
        row_changed_scrolled |= (rd > row_thr)
    lefts, rights = [], []
    for a, b in zip(frames, frames[1:]):
        if images_equal(a, b):
            continue
        ai = a.astype(np.int16)
        bi = b.astype(np.int16)
        # 가로 밴드(행) — 합집합에 누적(과소 감지로 인한 상단 누출/반복 방지)
        rd = np.mean(np.abs(ai - bi), axis=(1, 2))
        row_changed |= (rd > row_thr)
        # 세로 밴드(열)
        #  - 고정 메뉴: 열 평균차가 거의 0 (완전 정지)
        #  - 스크롤바: 썸만 움직여 평균차는 크지만 '바뀐 행 비율'은 낮음 → 우측 끝 좁게 확장
        cmean = np.mean(np.abs(ai - bi), axis=(0, 2))    # (W,) 열 평균차
        cfrac = (np.abs(ai - bi).max(axis=2) > 22).mean(axis=0)  # (W,) 바뀐 행 비율
        col_thr = 2.5
        l = 0
        # 평균차만 보면 '대부분 같고 일부만 바뀌는' 열(상자 테두리·상자와 틈이 번갈아 지나가는
        # 본문 가장자리)도 고정으로 잡혀 메뉴 밴드가 본문까지 넓어짐 → 바뀐 행이 거의 없어야 고정
        while l < W and cmean[l] < col_thr and cfrac[l] < 0.03:
            l += 1
        rstat = 0
        k = W - 1
        while k >= 0 and cmean[k] < col_thr:
            rstat += 1
            k -= 1
        # 우측 스크롤바(썸 이동) 좁게 확장(최대 24px)
        sb = 0
        k2 = W - 1 - rstat
        while k2 >= 0 and sb < 24 and cfrac[k2] < 0.45:
            sb += 1
            k2 -= 1
        lefts.append(l)
        rights.append(rstat + sb)

    def pick(vals, cap, minsz):
        v = min(vals) if vals else 0
        return 0 if v < minsz else min(v, cap)

    # 상/하단: '가장 긴 고밀도 구간'(=스크롤 콘텐츠)의 위/아래를 고정영역 경계로 확정
    span = _content_span(row_changed, win=32, frac=0.4, frames=frames)
    if span is not None:
        top = span[0]
        bot = H - 1 - span[1]
    else:
        top = bot = 0
    # 경계를 콘텐츠 쪽으로 살짝(6px) 밀어 고정영역 누출(반복)을 확실히 차단
    if top < 16:
        # 얇은 고정 줄(예: 카카오톡 대화 영역 맨 위 1px 구분선)은 '모든 프레임에서 똑같은'
        # 맨 위 줄만 헤더로 둔다 — 안 그러면 매 스텝 이음매마다 그 줄이 찍혀 가로 줄무늬가 생김
        top = _static_top_rows(frames, 16)
    else:
        top = min(top + 6, H // 2)
    bot = 0 if bot < 16 else min(bot + 6, H // 2)
    left = pick(lefts, int(W * 0.45), 6)
    right = pick(rights, int(W * 0.45), 6)

    # sticky(스크롤 시 나타나는 상단 고정메뉴): 스크롤된 프레임끼리의 고정 상단 - 일반 고정 상단
    sspan = _content_span(row_changed_scrolled, win=32, frac=0.4, frames=scrolled)
    scrolled_top = 0
    if sspan is not None and sspan[0] >= 16:
        scrolled_top = min(sspan[0] + 6, H // 2)
    sticky = max(0, scrolled_top - top)
    if sticky < 16 or sticky > H // 2:
        sticky = 0

    f0 = frames[0]
    left_bg = (np.median(f0[:, :left].reshape(-1, 3), axis=0).astype(np.uint8)
               if left else None)
    right_bg = (np.median(f0[:, W - right:].reshape(-1, 3), axis=0).astype(np.uint8)
                if right else None)

    return {"top": top, "bot": bot, "left": left, "right": right,
            "left_bg": left_bg, "right_bg": right_bg, "sticky": sticky,
            "moved": moved, "downs": downs, "ups": ups}


def _scroll_down_n(sct, region, hwnd, cx, cy, notches, wait, park, n):
    """n번 아래로 스크롤(작동하는 방식 자동 선택)."""
    for _ in range(n):
        _check_abort()
        before = grab(sct, region)
        for m in METHODS:
            apply_scroll(hwnd, cx, cy, m, down=True, notches=notches, park=park)
            time.sleep(wait)
            if not images_equal(before, grab(sct, region)):
                break


def detect_fixed_deep(sct, region, hwnd, cx, cy, notches, wait, park):
    """
    '이전 캡처와 새 캡처에서 같은 위치에 같은 내용 = 고정 영역'을 실제로 구현.
    한참 깊이 스크롤한 뒤(=sticky 활성화) 그 위치의 연속 프레임을 비교해,
    스크롤해도 안 바뀌는 고정 밴드(상단 top / 좌 left / 우 right)를 감지한다.
    (초기 감지는 얕아 GitHub처럼 한참 내려가야 나타나는 sticky를 놓치므로 별도 감지)
    반환: (top, left, right) 픽셀.
    """
    # 감지는 '작은 스텝(휠)'으로 깊이를 제어(PageDown 큰 스텝이 바닥을 지나치는 것 방지)
    saved_methods = list(METHODS)
    try:
        # sticky 활성화용으로 적당히 내려간 뒤, '실제로 움직인' 프레임만 수집
        _scroll_down_n(sct, region, hwnd, cx, cy, notches, wait, park, 5)
        frames = [grab(sct, region)]
        for _ in range(6):
            _scroll_down_n(sct, region, hwnd, cx, cy, notches, wait, park, 2)
            f = grab(sct, region)
            if images_equal(frames[-1], f):
                break  # 바닥 도달 → 더 수집 불가
            frames.append(f)
    finally:
        METHODS[:] = saved_methods
    if len(frames) < 2:
        return 0, 0, 0
    H, W = frames[0].shape[:2]
    rchg = np.zeros(H, bool)
    lefts, rights = [], []
    for a, b in zip(frames, frames[1:]):
        if images_equal(a, b):
            continue
        ai = a.astype(np.int16)
        bi = b.astype(np.int16)
        # 상단 고정 밴드용 '바뀐 행'
        rchg |= (np.mean(np.abs(ai - bi), axis=(1, 2)) > 2.5)
        # 좌/우 고정 밴드용 열 분석(고정메뉴=평균차0, 스크롤바=썸만 이동)
        cmean = np.mean(np.abs(ai - bi), axis=(0, 2))
        cfrac = (np.abs(ai - bi).max(axis=2) > 22).mean(axis=0)
        l = 0
        while l < W and cmean[l] < 2.5 and cfrac[l] < 0.03:
            l += 1
        rs = 0
        k = W - 1
        while k >= 0 and cmean[k] < 2.5:
            rs += 1
            k -= 1
        sb = 0
        k2 = W - 1 - rs
        while k2 >= 0 and sb < 24 and cfrac[k2] < 0.45:
            sb += 1
            k2 -= 1
        lefts.append(l)
        rights.append(rs + sb)
    rspan = _content_span(rchg, win=32, frac=0.4, frames=frames)
    top = min(rspan[0] + 14, H // 2) if (rspan and rspan[0] >= 16) else 0
    left = min(min(lefts), int(W * 0.45)) if (lefts and min(lefts) >= 6) else 0
    right = min(min(rights), int(W * 0.45)) if (rights and min(rights) >= 6) else 0
    # 깊은 곳의 '빈 여백'(예: README 옆 흰 공간)은 고정 메뉴가 아님 → 그 위치의 실제 내용
    # 경계까지 축소(안 그러면 위쪽의 About 사이드바처럼 스크롤되는 내용이 잘려 나감)
    left = _trim_left_band(frames[-1], left)
    right = _trim_right_band(frames[-1], right, W)
    return top, left, right


def _trim_left_band(frame, L, thr=250):
    """좌측 고정 밴드가 흰 여백까지 물면 실제 내용(비흰색)이 있는 마지막 열까지로 축소."""
    if L <= 0:
        return 0
    col_has = (frame[:, :L] < thr).any(axis=2).any(axis=0)  # (L,) 열별 비흰색 유무
    idx = np.where(col_has)[0]
    if idx.size == 0:
        return 0
    return int(min(L, idx.max() + 4))


def _trim_right_band(frame, R, W, thr=250):
    """우측 고정 밴드가 흰 여백까지 물면 실제 내용이 시작되는 열부터로 축소."""
    if R <= 0:
        return 0
    col_has = (frame[:, W - R:] < thr).any(axis=2).any(axis=0)  # (R,)
    idx = np.where(col_has)[0]
    if idx.size == 0:
        return 0
    return int(min(R, R - idx.min() + 4))


def _sticky_rows(a, b, cl, cr, h):
    """
    두 프레임(a=이전, b=현재)에서 '같은 위치에 같은 내용'인 상단 고정 밴드(sticky) 높이.
    (스크롤됐는데도 안 바뀐 최상단 = sticky 메뉴)
    """
    diff = np.mean(np.abs(a[:h, cl:cr].astype(np.int16)
                          - b[:h, cl:cr].astype(np.int16)), axis=(1, 2))
    span = _content_span(diff > 2.5, win=24, frac=0.4,
                         frames=[a[:h, cl:cr], b[:h, cl:cr]])
    if span is None or span[0] < 16:
        return 0
    return min(span[0] + 10, h // 2)


def capture_scrolling_region(region, status_cb, opts=None):
    """
    opts: {'auto_top': bool, 'speed': float, 'strings': dict}
    """
    global _CTL
    opts = opts or {}
    _CTL = opts.get("control")
    _dbg_begin()
    horiz = bool(opts.get("horizontal"))
    _dbg(f"version={APP_VERSION} sticky={opts.get('handle_sticky')} "
         f"speed={opts.get('speed')} auto_top={opts.get('auto_top')} horizontal={horiz}")
    if horiz:                # 가로: 엔진은 전치된 화면(세로)으로 동작 → 결과를 되돌린다
        x, y, w, h = region
        region = (y, x, h, w)
        if opts.get("point"):
            px_, py_ = opts["point"]
            opts = dict(opts, point=(py_, px_))
    _HORIZ[0] = horiz
    if IS_MAC:
        pm.HORIZ[0] = horiz
    try:
        img = _capture_scrolling_region(region, status_cb, opts)
        if horiz:
            img = np.ascontiguousarray(img.transpose(1, 0, 2))
        _dbg(f"done {img.shape[1]}x{img.shape[0]}")
        return img
    finally:
        _CTL = None
        _HORIZ[0] = False
        if IS_MAC:
            pm.HORIZ[0] = False
        if IS_MAC:
            pm.restore_pointer()     # 휠 방식으로 옮겼던 포인터를 원위치로


def _capture_scrolling_region(region, status_cb, opts):
    ctl = _CTL
    S = opts.get("strings", {})
    auto_top = opts.get("auto_top", True)
    handle_sticky = opts.get("handle_sticky", False)
    hide_mouse = opts.get("hide_mouse", True)
    speed = float(opts.get("speed", 1.0))
    notches = max(1, round(2 * speed))          # 하강 스텝
    top_notches = max(2, round(5 * speed))      # 상단 이동 스텝
    wait = min(0.8, max(0.12, 0.35 / speed))    # 렌더 대기

    def msg(key, default, **kw):
        return (S.get(key, default)).format(**kw) if kw else S.get(key, default)

    x, y, w, h = region
    if w < 10 or h < 10:
        raise RuntimeError(S.get("err_small_region", "선택한 영역이 너무 작습니다."))
    cx, cy = x + w // 2, y + h // 2
    if opts.get("point"):                  # CLI/AI: 스크롤할 위치 지정(화면 좌표)
        px_, py_ = opts["point"]
        if x <= px_ < x + w and y <= py_ < y + h:
            cx, cy = int(px_), int(py_)
    max_out_h = int(opts.get("max_height") or 0)   # CLI/AI: 결과 최대 높이(이미지 px)

    # 캡처 중 마우스 포인터를 옮기지 않는다(사용자 요청): park(커서 이동) 사용 안 함.
    park = None

    # 커서를 움직이지 않는 방식(send/key: 대상 창에 직접 스크롤 메시지)을 우선하고,
    # 이 방식들이 안 먹히는 창에서만 마지막으로 wheel(커서 위치 필요)을 쓴다.
    # 포인터를 옮기지 않는 방식 우선: 직접 전달(send) → (macOS) 위치 지정 휠(hid) → 방향키(key)
    # → 최후에만 실제 휠(wheel: 포인터를 잠깐 옮겼다 즉시 원위치)
    METHODS[:] = (["send", "key", "hid", "wheel"] if IS_MAC
                  else ["send", "key", "wheel"])
    if os.environ.get("SCROLLCAPTURE_METHODS"):     # 진단용: 방식 강제 지정
        METHODS[:] = os.environ["SCROLLCAPTURE_METHODS"].split(",")
    METHOD_STATS.clear()

    rcx, rcy = _real_pt(cx, cy)
    if IS_MAC:
        hwnd = pm.window_at_point(rcx, rcy)
    else:
        child = win32gui.WindowFromPoint((rcx, rcy))
        hwnd = ctypes.windll.user32.GetAncestor(child, GA_ROOT)
        if _own_window(hwnd):
            hwnd = _foreign_window_at(rcx, rcy) or hwnd
    ensure_foreground(hwnd)
    time.sleep(0.4)

    pref = 0
    header_img = None
    footer_img = None
    footer_live = False
    footer_rows = None      # 마지막 화면 하단 중 첫 화면과 달랐던 행(=스크롤되는 내용)

    with screen_grabber() as sct:
        # 화면 좌표(region, 포인트) ↔ 이미지 픽셀 배율. Windows=1, macOS Retina=2.
        # 이후 w/h 는 '이미지 픽셀' 크기, region/cx/cy 는 '화면 좌표'로 사용한다.
        probe = grab(sct, region)
        sc = max(1, int(round(probe.shape[1] / float(w))))
        xs, ys, ws, hs = region
        h, w = probe.shape[:2]
        del probe

        step_target = h * min(0.45, 0.25 * speed)   # 한 스텝 목표 이동량(px)
        # ---------- 0) 동작하는 스크롤 방식 확인(+ macOS 방향 보정) ----------
        _dbg(f"start region={region} img={w}x{h} sc={sc} hwnd={hwnd} "
             f"methods={METHODS} notches={notches} wait={wait:.2f}")
        if not os.environ.get("SC_NO_PROBE"):          # (진단용 끄기 스위치)
            pts_ = []
            pm_, moved_px = probe_methods(sct, region, hwnd, cx, cy, notches, wait,
                                          point_out=pts_)
            if pts_:                      # 안쪽 스크롤 상자를 피해 옮긴 지점으로 계속
                cx, cy = pts_[-1]
            _dbg(f"probe -> {pm_} moved={moved_px} methods={METHODS}")
            # 한 칸 스크롤이 실제로 몇 px 인지에 맞춰 칸 수 조정 → 매 스텝 이동량을
            # 화면 높이의 약 25%(속도 옵션 비례)로 맞춘다. 브라우저/설정에 따라 한 칸
            # 이동량이 달라도(예: Chrome 이 한 번에 60% 이동) 충분히 겹치게 스크롤.
            if moved_px:
                per = moved_px / float(notches)
                target = step_target
                notches = int(min(12, max(1, round(target / per))))
                top_notches = int(min(20, max(2, round(target * 2.5 / per))))
                _dbg(f"adapt per_notch={per:.0f}px -> notches={notches} "
                     f"top={top_notches}")

        # ---------- 1) (옵션) 맨 위로 이동 ----------
        if auto_top:
            status_cb(S.get("status_moving_top", "상단으로 이동 중..."))
            pre_top = grab(sct, region)
            pref = scroll_to_top(sct, region, hwnd, cx, cy, top_notches, wait, park=park)
            if (not os.environ.get("SC_NO_PROBE")
                    and not same_view(pre_top, grab(sct, region))):
                # 맨 위가 아닌 곳(특히 맨 아래 근처)에서 시작했으면 처음 잰 한 칸 이동량이
                # 끝에 막혀 작게 나왔을 수 있다 → 맨 위에서 다시 재서 칸 수를 맞춘다
                # (CI 실측: 맨 아래에서 시작 시 24px/칸으로 잘못 재 큰 걸음으로 건너뜀)
                _pm2, mv2 = probe_methods(sct, region, hwnd, cx, cy, 2, wait)
                if mv2:
                    per = mv2 / 2.0
                    notches = int(min(12, max(1, round(step_target / per))))
                    top_notches = int(min(20, max(2, round(step_target * 2.5 / per))))
                _dbg(f"re-probe at top -> moved={mv2} notches={notches}")

        # ---------- 1-b) 고정 상/하/좌/우 영역 감지 ----------
        # 깊은 sticky 감지(옵션)가 없으면 감지하며 내려간 프레임을 본 캡처에 그대로 이어 쓴다
        # (다시 위로 올라가지 않음). 옵션이 켜져 있으면 예전처럼 위치를 복원한다.
        status_cb(S.get("status_detecting", "고정 영역 감지 중..."))
        # Windows Chrome 등은 스크롤 애니메이션 때문에 감지 프레임과 실제 위치가 어긋나
        # 이어 쓰기가 깨진다(CI 실측: 13.5k→19.7k px) → macOS 에서만 사용
        replay_mode = (IS_MAC and not handle_sticky
                       and not os.environ.get("SC_NO_REPLAY"))
        reg = measure_fixed_regions(sct, region, hwnd, cx, cy, notches, wait,
                                    park=park, restore=not replay_mode)
        pt_moved = False
        if not replay_mode and reg.get("downs", 0) + reg.get("ups", 0) > 0:
            tb, bb, lb, rb = reg["top"], reg["bot"], reg["left"], reg["right"]
            if tb + bb > h * 0.4 and lb + rb > w * 0.3:
                # 바뀐 곳이 화면 가운데 상자뿐 → 페이지가 아니라 그 상자(웹페이지 안의
                # 스크롤 상자·입력칸)만 스크롤된 것. 상자 밖 지점에서 다시 측정해 보고 낫다면 사용
                pt = _point_outside((tb, h - bb, lb, w - rb), (0, h, 0, w),
                                    ((cx - xs) * sc, (cy - ys) * sc))
                if pt is not None:
                    ncx, ncy = xs + pt[0] // sc, ys + pt[1] // sc
                    reg2 = measure_fixed_regions(sct, region, hwnd, ncx, ncy, notches, wait,
                                                 park=park, restore=True)
                    s1 = tb + bb + lb + rb
                    s2 = reg2["top"] + reg2["bot"] + reg2["left"] + reg2["right"]
                    ok2 = reg2.get("downs", 0) + reg2.get("ups", 0) > 0 and s2 < s1
                    _dbg(f"inner box at start: point ({cx},{cy}) -> ({ncx},{ncy}) "
                         f"bands {s1} -> {s2} {'use' if ok2 else 'keep'}")
                    if ok2:
                        reg = reg2
                        cx, cy = ncx, ncy
                        pt_moved = True
                        # 한 칸 이동량도 처음엔 상자 기준으로 쟀으므로 새 지점에서 다시 잰다
                        # (안 그러면 페이지가 한 번에 화면보다 많이 넘어가 이어 붙이기 실패)
                        _pm2, mv2 = probe_methods(sct, region, hwnd, cx, cy, 2, wait)
                        if mv2:
                            per = mv2 / 2.0
                            notches = int(min(12, max(1, round(step_target / per))))
                            top_notches = int(min(20, max(2, round(step_target * 2.5 / per))))
                        _dbg(f"re-probe at new point -> moved={mv2} notches={notches}")
        top_band, bot_band = reg["top"], reg["bot"]
        left_band, right_band = reg["left"], reg["right"]
        _dbg(f"bands top={top_band} bot={bot_band} left={left_band} "
             f"right={right_band} downs={reg.get('downs')} ups={reg.get('ups')} "
             f"replay={replay_mode}")
        replay = reg["moved"] if replay_mode else None
        if auto_top and not replay_mode:
            pref = scroll_to_top(sct, region, hwnd, cx, cy, top_notches, wait, park=park)

        # 고정 상단(헤더)은 맨 위 1회, 고정 하단(트레이바 등)은 메모리에 보관 후 맨 아래에 덮음
        if sc > 1:   # Retina: 화면 좌표가 정수가 되도록 밴드를 배율의 배수로 올림
            top_band = -(-top_band // sc) * sc if top_band > 0 else 0
            bot_band = -(-bot_band // sc) * sc if bot_band > 0 else 0
        H_full = h
        full0 = replay[0] if replay else grab_settled(sct, region)
        if top_band > 0:
            header_img = full0[0:top_band].copy()
        if bot_band > 0:
            footer_img = full0[H_full - bot_band:H_full].copy()
        if top_band > 0 or bot_band > 0:
            y2 = ys + top_band // sc
            hs2 = hs - (top_band + bot_band) // sc
            h = h - top_band - bot_band
            region = (xs, y2, ws, hs2)
            if pt_moved:     # 안쪽 스크롤 상자를 피해 옮긴 지점은 유지(새 영역 안으로만)
                cy = min(max(cy, y2 + 5), y2 + hs2 - 5)
            else:
                cx, cy = xs + ws // 2, y2 + hs2 // 2

        # ---------- 1-c) (옵션) sticky 등 '깊이 스크롤해야 나타나는' 고정 영역 감지 ----------
        # 실제 깊은 위치의 연속 프레임을 비교해 위/좌/우 고정 밴드를 잡아 초기 감지를 보강.
        sticky_base = 0
        if handle_sticky:
            status_cb(S.get("status_detecting", "고정 영역 감지 중..."))
            dtop, dleft, dright = detect_fixed_deep(
                sct, region, hwnd, cx, cy, notches, wait, park)
            sticky_base = min(dtop, h // 2)
            left_band = max(left_band, dleft)
            right_band = max(right_band, dright)
            scroll_to_top(sct, region, hwnd, cx, cy, top_notches, wait, park=park)

        step_target = h * min(0.45, 0.25 * speed)   # (고정 상/하단을 뺀 높이 기준)
        # ---------- 2) 아래로 스크롤하며 캡처 (composite 덮어쓰기) ----------
        SCORE_THR = 0.5
        status_cb(S.get("status_capturing", "캡처 중..."))

        def inner(f):   # 측정 프레임(전체 영역) → 고정 상/하단을 뺀 본 캡처 영역
            return np.ascontiguousarray(f[top_band:H_full - bot_band])

        # 헤더는 '실제로 캡처를 시작하는 화면'에서 다시 잡는다. 헤더 띠 아래쪽 여유분(6px)에는
        # 내용이 걸치는데, 측정 뒤 맨 위로 이동(sticky 감지 등)하면 처음 위치의 내용 조각이 남음
        if header_img is not None and not replay:
            try:
                hf = grab(sct, (xs, ys, ws, hs))
                if hf.shape[0] == H_full and hf.shape[1] == header_img.shape[1]:
                    header_img = hf[0:top_band].copy()
            except Exception as e:
                _dbg(f"header regrab failed: {e}")

        canvas = inner(replay[0]) if replay else grab_settled(sct, region)
        # 좌/우 밴드가 흰 여백까지 물어 콘텐츠를 자르지 않도록 실제 내용 경계까지 축소
        if left_band > 0:
            left_band = _trim_left_band(canvas, left_band)
        if right_band > 0:
            right_band = _trim_right_band(canvas, right_band, w)
        cl, cr = left_band, w - right_band
        if cr - cl < max(40, w // 4):   # 콘텐츠 폭이 너무 좁으면 좌/우 밴드 무시
            left_band = right_band = 0
            cl, cr = 0, w
        # 배경색: 좌측 메뉴는 메뉴색, 우측 스크롤바 자리는 콘텐츠색으로 채움
        left_bg = (np.median(canvas[:, :left_band].reshape(-1, 3), axis=0).astype(np.uint8)
                   if left_band else None)
        content_bg = np.median(canvas[:, cl:cr].reshape(-1, 3), axis=0).astype(np.uint8)
        # 첫 컷의 좌/우(사이드바 기준) — 마지막 컷 비교용
        first_left = canvas[:h, :left_band].copy() if left_band else None
        first_right = canvas[:h, w - right_band:].copy() if right_band else None
        prev = canvas.copy()
        frame0 = canvas.copy()          # scroll0 첫 프레임 — 전환 sticky 정리용
        last_delta = 0
        offset = 0
        first_off = None                # 첫 place의 offset(전환 sticky 위치)
        sticky_seen = 0                 # 매 스텝 감지된 최대 sticky 높이
        left_mask = np.zeros(canvas.shape[0], bool)   # 좌측에 '실제 내용'을 쓴 행
        # 우측 밴드(스크롤바로 본 자리)에서 '페이지와 함께 움직인' 행 수 / 확인한 행 수.
        # 많으면 스크롤바가 아니라 실제 내용(예: 카카오톡 말풍선 오른쪽 끝) → 지우지 않음
        right_stat = [0, 0]
        # 우측 밴드 열별 '함께 움직인 픽셀' 수 — 내용 열과 스크롤바 썸 열을 가르는 데 사용
        right_col_ev = np.zeros(right_band, np.int64)
        right_col_nm = np.zeros(right_band, np.int64)   # 바뀌었는데 '함께 움직이지 않은' 픽셀
        right_steps = [0]
        cap_fmt = S.get("status_capturing_fmt", "캡처 중... (높이 {h}px)")

        # 진행률(%) — 스크롤바 썸 위치로 계산. 없으면 단계 기반으로 완만히 상승.
        progress_cb = opts.get("progress_cb")
        sb_x0 = (w - min(right_band, 24)) if right_band else None
        track_col = None
        if sb_x0 is not None:
            strip0 = canvas[0:h, sb_x0:w].astype(np.int16)
            track_col = np.median(strip0.reshape(-1, 3), axis=0)
        last_pct = 0.0
        last_reported = -1

        def calc_pct(frame):
            if sb_x0 is None or track_col is None:
                return None
            try:
                strip = frame[:, sb_x0:w].astype(np.int16)
                dif = np.abs(strip - track_col).sum(axis=(1, 2))  # (h,)
                mx = float(dif.max())
                if mx < 60:
                    return None
                rows = np.where(dif > mx * 0.5)[0]
                if rows.size < 3:
                    return None
                top = int(rows.min())
                th = int(rows.max()) - top + 1
                return min(1.0, max(0.0, top / max(1, h - th)))
            except Exception:
                return None

        def report(frame):
            nonlocal last_pct, last_reported
            if not progress_cb:
                return
            p = calc_pct(frame)
            if p is None:
                last_pct = min(0.95, last_pct + 0.02)   # 폴백: 완만히 상승
            else:
                last_pct = max(last_pct, p)              # 단조 증가
            ip = int(round(last_pct * 100))
            if ip != last_reported:
                last_reported = ip
                progress_cb(ip)

        def order():
            return METHODS[pref:] + METHODS[:pref]

        def C(fr):
            # 콘텐츠 열만(정렬·변화감지용) + sticky 상단 제외
            return fr[sticky_base:h, cl:cr]

        last_place = {"off": None, "st": 0, "bak": None, "frame": None}

        def place(frame, d, st=None):
            # 콘텐츠 열(cl:cr)과 상단 sticky(st)를 제외하고 덮어씀.
            # 좌측 밴드는 '첫 컷(사이드바)과 다른 행 = 실제 내용'만 복원(전체폭 표/footer 살림).
            nonlocal canvas, offset, left_mask, first_off
            if st is None:
                st = sticky_base
            offset += d
            if first_off is None:
                first_off = offset
            need = offset + h
            if canvas.shape[0] < need:
                add = need - canvas.shape[0]
                canvas = np.vstack([canvas,
                                    np.zeros((add, canvas.shape[1], 3), canvas.dtype)])
                left_mask = np.concatenate([left_mask, np.zeros(add, bool)])
            # 고정 메뉴가 '처음 나타난' 직전 컷은 메뉴를 그대로 찍었으므로(그땐 감지 불가),
            # 이번에 감지된 높이만큼 그 자리를 덮기 전 내용(백업)으로 되돌린다.
            # (좌측 고정 메뉴 열에 남은 조각까지 전체 폭으로 복원)
            lp = last_place
            if st > lp["st"] and lp["bak"] is not None:
                bk, bm = lp["bak"]
                a, b = lp["st"], min(st, bk.shape[0])
                if b > a:
                    canvas[lp["off"] + a:lp["off"] + b] = bk[a:b]
                    left_mask[lp["off"] + a:lp["off"] + b] = bm[a:b]
            n_bak = min(h // 2, h - d) if lp["off"] is not None else 0
            bak = ((canvas[offset:offset + n_bak].copy(),
                    left_mask[offset:offset + n_bak].copy()) if n_bak > 0 else None)
            canvas[offset + st:offset + h, cl:cr] = frame[st:h, cl:cr]
            pf = last_place.get("frame")
            last_place.update(off=offset, st=st, bak=bak, frame=frame)
            if right_band:
                rb = w - right_band
                if pf is not None and 0 < d < h:
                    r16 = frame[st:h, rb:].astype(np.int16)
                    q16 = pf[:h, rb:].astype(np.int16)
                    rows = np.arange(st, h)
                    inb = rows + d < h
                    if inb.any():
                        ri = r16[inb]
                        mv = np.mean(np.abs(ri - q16[rows[inb] + d]), axis=(1, 2)) <= 6
                        sm = np.mean(np.abs(ri - q16[rows[inb]]), axis=(1, 2)) <= 6
                        # 가로로 한 색인 행(스크롤바 썸이 비켜난 트랙 등)은 근거에서 제외
                        nu = (ri.max(axis=1) - ri.min(axis=1)).max(axis=1) > 30
                        right_stat[0] += int((mv & ~sm & nu).sum())
                        right_stat[1] += int(inb.sum())
                        pmv = np.abs(ri - q16[rows[inb] + d]).max(axis=2) <= 12
                        pch = np.abs(ri - q16[rows[inb]]).max(axis=2) > 24
                        right_col_ev[:] += (pmv & pch).sum(axis=0)
                        right_col_nm[:] += (~pmv & pch).sum(axis=0)
                        right_steps[0] += 1
                canvas[offset + st:offset + h, rb:] = frame[st:h, rb:]
            if left_band and first_left is not None:
                seg = frame[st:h, :left_band]
                s16 = seg.astype(np.int16)
                dl = np.mean(np.abs(s16 - first_left[st:h].astype(np.int16)), axis=(1, 2))
                keep = dl > 12
                if pf is not None and 0 < d < h:
                    # 좌측 열에 '페이지와 함께 스크롤된' 내용(전체폭 표·footer)만 복원.
                    # 직전 프레임과 같은 자리에 그대로 있는 행 = 고정(sticky) 목차 등 → 제외
                    # (안 그러면 목차가 매 스텝 다시 찍혀 여러 번 반복됨)
                    p16 = pf[:h, :left_band].astype(np.int16)
                    rows = np.arange(st, h)
                    same = np.mean(np.abs(s16 - p16[st:h]), axis=(1, 2)) <= 6
                    src = rows + d
                    inb = src < h
                    moved = np.zeros(len(rows), bool)
                    if inb.any():
                        moved[inb] = np.mean(np.abs(s16[inb] - p16[src[inb]]),
                                             axis=(1, 2)) <= 6
                    # 새로 드러난 아래쪽 행은 확인할 직전 행이 없으므로 '고정 아님'만 확인.
                    # 단 이번 스텝에 왼쪽 열 내용이 페이지와 함께 움직이지 않았다면(메뉴가 막
                    # 고정되는 순간 등) 새로 드러난 행도 고정 메뉴 → 찍지 않음
                    # 직전 화면의 왼쪽 열 어딘가에 이미 있던 줄(막 고정된 메뉴가 다시 보이는 것)은
                    # 다시 찍지 않고, 처음 보이는 줄만 남긴다
                    new_row = np.ones(len(rows), bool)
                    if (~inb).any():
                        q = s16[~inb][:, ::2].reshape(int((~inb).sum()), -1).astype(np.float32)
                        pp = p16[:, ::2].reshape(p16.shape[0], -1).astype(np.float32)
                        # 행마다 직전 화면의 가장 비슷한 행과의 평균 차(작으면 이미 본 줄)
                        best = np.full(q.shape[0], 1e9, np.float32)
                        for i0 in range(0, pp.shape[0], 128):
                            dd = np.abs(q[:, None, :] - pp[None, i0:i0 + 128, :]).mean(axis=2)
                            best = np.minimum(best, dd.min(axis=1))
                        new_row[~inb] = best > 6
                    keep &= ~same & (moved | (~inb & new_row))
                di = np.where(keep)[0]
                if di.size:
                    rr = offset + st + di
                    canvas[rr, :left_band] = seg[di]
                    left_mask[rr] = True
            report(frame)

        grow = {"cand": 0}

        def grow_left(a, b, st, d):
            """캡처 도중 화면에 '붙어' 움직이지 않게 된 왼쪽 열(예: GitHub 릴리스 목록)을
            좌측 고정 밴드에 더한다 — 처음엔 함께 스크롤되다 나중에 붙는 목차가 매 컷
            본문처럼 찍혀 여러 번 반복되는 것 방지. (고정 메뉴 처리 옵션일 때만)"""
            nonlocal left_band, cl, first_left, left_bg
            if not handle_sticky or cr - cl < max(40, w // 4):
                return
            dif = np.abs(a[st:h, cl:cr].astype(np.int16) - b[st:h, cl:cr].astype(np.int16))
            cm = dif.mean(axis=(0, 2))
            cf = (dif.max(axis=2) > 22).mean(axis=0)
            n, lim = 0, (cr - cl) // 3
            while n < lim and cm[n] < 1.0 and cf[n] < 0.03:
                n += 1
            L = _trim_left_band(b, cl + n) if n >= 6 else 0
            if os.environ.get("SC_DEBUG_GROW"):
                _dbg(f"grow? cl={cl} n={n} L={L} d={d} cand={grow['cand']}")
            if L < max(left_band + 6, 24):      # 비어 있는 여백뿐이면 무시
                grow["cand"] = 0
                return
            # 같은 모양이 일정 간격으로 반복되는 내용(목록 아이콘·줄 표식)은 스크롤 거리가
            # 간격의 배수면 '안 움직인 것'처럼 보인다 → 스크롤한 만큼 옮긴 자리와도
            # 일치하면 붙은 목차가 아니라 함께 스크롤되는 내용
            if 0 < d < h - st - 20:
                ai = a[st + d:h, cl:L].astype(np.int16)
                bi = b[st:h - d, cl:L].astype(np.int16)
                # 내용(글자·선)이 있는 행만 — 어두운 메뉴 배경처럼 한 색으로 칠해진 행은 제외
                # (안 그러면 배경끼리 '같다'고 보아 붙은 메뉴를 함께 스크롤되는 내용으로 오판)
                ink = (np.abs(np.diff(bi, axis=1)).max(axis=2) > 30).sum(axis=1) >= 2
                if ink.sum() < 8:
                    grow["cand"] = 0
                    return
                if float(np.abs(ai - bi).mean(axis=(1, 2))[ink].mean()) < 4.0:
                    grow["cand"] = 0
                    return
            # 두 스텝 연속 같은 결과일 때만 확정(우연히 같은 한 스텝 오판 방지)
            if abs(grow["cand"] - L) > 4:
                grow["cand"] = L
                grow["start"] = offset + d   # 이번 컷부터는 붙은(고정된) 메뉴가 찍힘
                return
            _dbg(f"grow left band {left_band} -> {L} (stuck from row {grow.get('start')})")
            # 붙기 전까지 찍힌 왼쪽 열은 실제 내용(함께 스크롤되던 목차·메뉴) → 유지,
            # 붙은 뒤(확정을 기다리던 컷 포함) 찍힌 부분은 마지막에 밴드 채우기로 지움
            s0 = int(grow.get("start") or offset)
            left_mask[:min(s0, left_mask.size)] = True
            left_mask[min(s0, left_mask.size):] = False
            left_band = L
            cl = L
            first_left = frame0[:h, :L].copy()
            left_bg = content_bg              # (깨끗한 줄을 못 찾을 때) 페이지 배경색
            grow["cand"] = 0

        def halted():
            """본 캡처 중: 취소면 예외, 중지면 True(여기까지 저장)."""
            if max_out_h and canvas.shape[0] >= max_out_h:
                if ctl is not None:
                    ctl.stopped = True
                _dbg(f"max height reached {canvas.shape[0]}")
                return True
            if ctl is None:
                return False
            if ctl.cancel.is_set():
                raise CaptureCancelled()
            if ctl.stop.is_set():
                ctl.stopped = True
                return True
            return False

        # 고정 영역 감지 때 내려가며 찍은 프레임을 이어 붙인다(다시 올라가지 않음).
        # 정합이 안 되면 그만큼 위로 되돌아가 예전 방식으로 처음부터.
        if replay:
            ok = True
            for f in replay[1:]:
                cur = inner(f)
                st = max(sticky_base, _sticky_rows(prev, cur, cl, cr, h))
                delta, score = find_delta(prev[st:h, cl:cr], cur[st:h, cl:cr],
                                          max_frac=0.6)
                if 2 < delta <= h - st and score >= SCORE_THR:
                    place(cur, delta, st)
                    prev = cur
                    last_delta = delta
                    sticky_seen = max(sticky_seen, st)
                else:
                    ok = False
                    break
            if not ok:
                # 감지 때 내려간 만큼 되돌아감(실제로 움직이는 방식으로)
                for _ in range(reg.get("downs", 0)):
                    b0 = grab(sct, region)
                    for m in METHODS:
                        apply_scroll(hwnd, cx, cy, m, down=False, notches=notches,
                                     park=park)
                        time.sleep(wait)
                        if not images_equal(b0, grab(sct, region)):
                            break
                if auto_top:
                    scroll_to_top(sct, region, hwnd, cx, cy, top_notches, wait,
                                  park=park)
                canvas = grab(sct, region)
                prev = canvas.copy()
                offset = 0
                first_off = None
                left_mask = np.zeros(canvas.shape[0], bool)
                last_delta = 0
                sticky_seen = 0
                last_place.update(off=None, st=0, bak=None, frame=None)

        inner_moves = 0       # 안쪽 스크롤 상자를 피해 지점을 옮긴 횟수
        inner_pending = None  # 방금 옮기기 전 지점 (x, y, 큰 상자?) — 옮긴 곳에서 안 움직이면 되돌림
        inner_off = False     # 안쪽 상자 감지 끔(그 상자가 실제 스크롤 영역인 페이지)
        for _ in range(8000):
            if halted():
                break
            before = prev

            # (a) 작은 스텝으로 정확히 진행 (콘텐츠 열만으로 정렬)
            #     매 스텝 '이전/현재 프레임의 상단 동일영역'을 sticky로 감지해 제외(제안 방식).
            best = None
            inner_retry = False
            for m in order():
                if halted():
                    break
                apply_scroll(hwnd, cx, cy, m, down=True, notches=notches, park=park)
                time.sleep(wait)
                cur = grab_settled(sct, region)
                if inner_pending is not None:
                    if images_equal(C(before), C(cur)) and inner_pending[2]:
                        # 옮긴 지점에서는 아무것도 안 움직임 → 그 '상자'가 실제 스크롤 영역
                        # (가운데만 스크롤되는 페이지 등) → 원래 지점으로 되돌리고 감지 끔
                        _dbg(f"inner box: nothing moved at ({cx},{cy}) -> back to "
                             f"{inner_pending}, inner check off")
                        cx, cy = inner_pending[0], inner_pending[1]
                        inner_pending = None
                        inner_off = True
                        inner_retry = True
                        break
                    inner_pending = None
                if (inner_moves < 12 and not inner_off
                        and not images_equal(C(before), C(cur))):
                    # 페이지가 아니라 스크롤 지점 아래의 '안쪽 스크롤 상자'만 움직였으면
                    # 같은 자리에서 되돌리고 지점을 상자 밖으로 옮겨 다시 스크롤
                    s0 = sticky_base
                    box = _inner_scroll_box(before[s0:h, cl:cr], cur[s0:h, cl:cr])
                    if box is not None:
                        box = (box[0] + s0, box[1] + s0, box[2] + cl, box[3] + cl)
                        rx_, ry_ = region[0], region[1]
                        px_, py_ = (cx - rx_) * sc, (cy - ry_) * sc
                        if not (box[2] <= px_ < box[3] and box[0] <= py_ < box[1]):
                            # 지점이 상자 밖인데도 상자가 움직임 → 지점 탓이 아니라 그 상자가
                            # 이 페이지의 스크롤 영역 → 감지 끄고 평소대로 진행
                            _dbg(f"inner box {box} not under point ({cx},{cy}) -> "
                                 f"main scroll area, inner check off")
                            inner_off = True
                            box = None
                    if box is not None:
                        apply_scroll(hwnd, cx, cy, m, down=False, notches=notches, park=park)
                        time.sleep(wait)
                        rx, ry = region[0], region[1]
                        pt = _point_outside(box, (s0, h, cl, cr),
                                            ((cx - rx) * sc, (cy - ry) * sc))
                        inner_moves += 1
                        _dbg(f"inner box {box} at ({cx},{cy}) -> "
                             f"{'none' if pt is None else (rx + pt[0] // sc, ry + pt[1] // sc)}")
                        if pt is not None:
                            # 화면 대부분을 차지하는 '상자'면 실제 스크롤 영역일 수 있음
                            # (옮긴 지점에서 안 움직이면 되돌림). 작은 상자면 페이지 끝으로 봄
                            big = (box[1] - box[0] >= (h - s0) * 0.5
                                   and box[3] - box[2] >= (cr - cl) * 0.4)
                            inner_pending = (cx, cy, big)
                            cx, cy = rx + pt[0] // sc, ry + pt[1] // sc
                            inner_retry = True
                            break
                # 매 스텝 '이전/현재 프레임 상단의 같은 내용' = 고정(sticky) 메뉴 → 제외
                st = sticky_base
                if handle_sticky or not os.environ.get("SC_NO_STICKY"):
                    st = max(sticky_base, _sticky_rows(before, cur, cl, cr, h))
                delta, score = find_delta(
                    before[st:h, cl:cr], cur[st:h, cl:cr], max_frac=0.6)
                _dbg(f"a m={m} st={st} delta={delta} score={score:.3f} "
                     f"off={offset}")
                fd = os.environ.get("SC_FRAMES")
                if fd and offset < 1600:         # 진단: 처음 몇 스텝의 전/후 화면 저장
                    try:
                        os.makedirs(fd, exist_ok=True)
                        k = len(os.listdir(fd)) // 2
                        cv2.imwrite(os.path.join(fd, f"f{k:02d}_a_before.png"), before)
                        cv2.imwrite(os.path.join(fd, f"f{k:02d}_b_cur.png"), cur)
                    except Exception:
                        pass
                if (not (2 < delta <= h - st and score >= SCORE_THR)
                        and not images_equal(C(before), C(cur))):
                    # 고정 메뉴 추정(st)이 커서 비교 범위가 좁아졌거나 한 번에 많이 움직였으면
                    # 고정 메뉴 추정을 빼고 넓은 범위에서 다시 찾는다(엄격한 기준)
                    d2, s2 = find_delta(before[sticky_base:h, cl:cr],
                                        cur[sticky_base:h, cl:cr], max_frac=0.95)
                    if 2 < d2 <= h - sticky_base and s2 >= 0.75:
                        _dbg(f"a retry wide d={d2} score={s2:.3f}")
                        delta, score = d2, s2
                        st = min(st, max(sticky_base, h - d2 - 20))
                if 2 < delta <= h - st and score >= SCORE_THR:
                    best = (cur, delta, st)
                    pref = METHODS.index(m)
                    _count_method(m)
                    # 실제 이동량으로 한 번에 스크롤할 칸 수를 계속 보정(목표: 화면 높이의
                    # 약 1/4). 시작 때 측정이 안 됐거나 브라우저가 이동량을 바꿔도 겹침 유지
                    if score >= 0.75 and delta > 8:
                        per = delta / float(notches)
                        want = int(min(12, max(1, round(step_target / per))))
                        if want != notches and (want < notches or delta < step_target * 0.6):
                            _dbg(f"adapt notches {notches} -> {want} (delta={delta})")
                            notches = want
                    break
                if (not images_equal(C(before), C(cur))
                        and not same_view(C(before), C(cur))):
                    # 움직였는데 정합만 실패 → 다른 방식을 더 실행하면 이동이 겹치므로 중단.
                    # 한 번에 너무 많이 움직였을 가능성이 크므로 다음부터 칸 수를 절반으로
                    pref = METHODS.index(m)
                    if notches > 1:
                        _dbg(f"align failed -> notches {notches} -> {max(1, notches // 2)}")
                        notches = max(1, notches // 2)
                    break
            if ctl is not None and ctl.stopped:
                break
            if inner_retry:
                continue
            if best is not None:
                cur, delta, st = best
                grow_left(before, cur, st, delta)
                place(cur, delta, st)
                prev = cur
                last_delta = delta
                sticky_seen = max(sticky_seen, st)
                if canvas.shape[0] > 100000:
                    break
                status_cb(cap_fmt.format(h=canvas.shape[0]))
                continue

            # (b) 화면이 실제로 스크롤됐으나 정합 실패 → 직전 delta로 진행
            #     (일부만 바뀐 경우 = 떠 있는 버튼/마우스 오버 → 스크롤 아님)
            if not images_equal(C(before), C(cur)) and not same_view(C(before), C(cur)):
                st = max(sticky_base, _sticky_rows(before, cur, cl, cr, h),
                         last_place["st"])            # 고정 메뉴 높이는 계속 제외
                d = last_delta if last_delta > 2 else h // 4
                if d > h - st:
                    st = 0
                _dbg(f"b d={d} st={st}")
                place(cur, d, st)
                prev = cur
                status_cb(cap_fmt.format(h=canvas.shape[0]))
                continue

            # (c) 변화 없음 → 점점 큰 스크롤로 단색구간/바닥 판별
            crossed = None
            for pn in (8, 20):
                if halted():
                    break
                for m in order()[:1]:      # 확인된 방식만(다른 방식·키 입력을 남발하지 않음)
                    apply_scroll(hwnd, cx, cy, m, down=True, notches=pn, park=park)
                    time.sleep(wait * 1.4)
                    cur = grab_settled(sct, region)
                    if (not images_equal(C(before), C(cur))
                            and not same_view(C(before), C(cur))):
                        crossed = cur
                        pref = METHODS.index(m)
                        break
                if crossed is not None:
                    break
            if crossed is None:
                _dbg(f"c end (no crossing) off={offset}")
                break  # 진짜 바닥(또는 중지)

            cur = crossed
            st = max(sticky_base, _sticky_rows(before, cur, cl, cr, h))
            delta, score = find_delta(before[st:h, cl:cr], cur[st:h, cl:cr],
                                      max_frac=0.95)
            if 2 < delta <= h - st and score >= SCORE_THR:
                d = delta
            else:
                d, st = h, 0
            _dbg(f"c crossed d={d} st={st} delta={delta} score={score:.3f}")
            place(cur, d, st)
            prev = cur
            status_cb(cap_fmt.format(h=canvas.shape[0]))
            continue

        # 고정 하단은 '마지막 화면'의 하단과 비교 — 첫 화면 하단과 다르면 실제로는 스크롤되는
        # 내용을 고정 하단으로 오판한 것(첫 화면 하단을 붙이면 페이지 위쪽 내용이 맨 끝에 붙음)
        # → 마지막 화면의 하단(=마지막 컷 바로 아래 내용)을 붙인다.
        if footer_img is not None:
            try:
                live = grab(sct, (xs, ys, ws, hs))
                foot = live[H_full - bot_band:H_full]
                # 평균 차이가 아니라 '행 단위'로 비교 — 하단 띠 위쪽 몇 줄(대화 내용 여유분)만
                # 달라도 첫 화면 하단을 붙이면 엉뚱한 내용 조각이 맨 끝에 남음
                if foot.shape == footer_img.shape and _rows_differ(foot, footer_img).any():
                    inner_now = np.ascontiguousarray(live[top_band:H_full - bot_band])
                    if images_equal(inner_now, prev):
                        footer_rows = _rows_differ(foot, footer_img)
                        footer_img = foot.copy()
                        footer_live = True
                    else:
                        footer_img = None   # 마지막 컷과 화면이 어긋남(중지 등) → 붙이지 않음
                    _dbg(f"footer not fixed -> {'last screen' if footer_live else 'dropped'}")
            except Exception as e:
                _dbg(f"footer check failed: {e}")

    # 화면 캡처(그랩) 단계 종료 → 이후는 합성/저장(화면 캡처 없음). '진행중' 오버레이 표시 신호.
    processing_cb = opts.get("processing_cb")
    if processing_cb:
        try:
            processing_cb()
        except Exception:
            pass

    if canvas.shape[0] <= h + 4 and not (ctl is not None and ctl.stopped):
        raise RuntimeError(S.get(
            "err_no_scroll",
            "스크롤이 되지 않아 한 화면만 캡처되었습니다.\n"
            "· 대상 대화 영역(스크롤되는 부분)을 정확히 지정했는지\n"
            "· 이 프로그램을 관리자 권한으로 실행했는지 확인하세요."))

    # 전환 sticky 정리: 딥 감지 실패로 첫 스크롤 컷에 한 번 찍힌 sticky를,
    # 첫 프레임(scroll0)의 실제 내용으로 덮어 제거(=GitHub에서 1회 나오던 것 제거).
    if handle_sticky and sticky_seen > 0 and first_off is not None:
        e = first_off + sticky_seen
        if e <= h and e <= canvas.shape[0]:
            canvas[first_off:e, cl:cr] = frame0[first_off:e, cl:cr]

    # 좌측: place가 '실제 내용'을 쓴 행(left_mask)은 그대로 두고, 나머지(=사이드바)만 배경색.
    # 우측(스크롤바 자리)은 배경색으로 채우고 마지막 컷 footer만 실제 내용 복원.
    right_content = right_stat[1] > 0 and right_stat[0] >= right_stat[1] * 0.03
    sb_cols = right_band          # 배경색으로 지울 오른쪽 열 수(스크롤바 자리)
    if right_content:
        # 내용이 닿는 밴드라도 맨 오른쪽의 스크롤바 썸 열은 지운다.
        # 썸은 페이지와 따로(조금씩) 움직여 '바뀌었는데 함께 움직이지 않은' 픽셀이 생기고,
        # 내용 열은 거의 없다 → 오른쪽 끝 24px 안에서 그런 열부터 끝까지 지움
        sbl = ((right_col_nm > right_col_ev * 0.3)
               & (right_col_nm >= max(1, right_steps[0]) * 2))
        tail = min(right_band, 24)
        idx = np.where(sbl[right_band - tail:])[0]
        sb_cols = int(tail - idx.min()) if idx.size else 0
    elif right_band > 0 and right_steps[0] > 0:
        # 스크롤바로 본 밴드도 '썸처럼 바뀐' 열부터 끝까지만 지운다. 스크롤해도 똑같아 보이는
        # 열(표 오른쪽 테두리·단색 여백 등)은 각 화면 그대로 남김 — 통째로 지우면 표 틀이 깨짐
        sbl = ((right_col_nm > right_col_ev * 0.3)
               & (right_col_nm >= max(1, right_steps[0]) * 2))
        idx = np.where(sbl)[0]
        sb_cols = int(right_band - idx.min()) if idx.size else 0
        if 0 < sb_cols < right_band and frame0.shape[1] == w:
            # 썸 열 왼쪽에 붙은 트랙 열(썸이 지나가지 않아 안 바뀐 같은 색 열)도 함께 지움
            fz = frame0[:h].astype(np.int16)
            track = np.median(fz[:, w - sb_cols], axis=0)
            while sb_cols < right_band:
                c = fz[:, w - sb_cols - 1]
                if (np.abs(np.median(c, axis=0) - track).max() > 8
                        or float(c.std(axis=0).max()) > 6):
                    break
                sb_cols += 1
    if right_band > 0:
        _dbg(f"right band {right_band}: moved rows {right_stat[0]}/{right_stat[1]} "
             f"-> {'content' if right_content else 'scrollbar'}, clear {sb_cols} cols")
    if canvas.shape[0] > h:
        # 첫 컷 맨 아래의 창 모서리(macOS 둥근 모서리)·가장자리도 좌/우 밴드에 남지 않게
        # 첫 컷 아래쪽 몇 줄부터 채운다
        f0 = max(sticky_base + 1, h - 16 * sc)
        if left_band > 0 and frame0.shape[1] == canvas.shape[1]:
            # 첫 화면 범위의 좌측 열은 첫 화면 그대로(캡처 도중 붙은 목차로 판단되기 전에
            # 찍힌 목차 조각 제거)
            canvas[:f0, :left_band] = frame0[:f0, :left_band]
        if left_band > 0 and left_bg is not None:
            # 사이드바 자리는 첫 화면 아래쪽의 '깨끗한 한 줄'을 끝까지 늘려 붙임(메뉴 배경이
            # 끝까지 이어짐). 그런 줄이 없으면 대표 배경색
            left_fill = _clean_row(frame0[:f0, :left_band])                 if frame0.shape[1] == canvas.shape[1] else None
            reg = canvas[f0:, :left_band]
            reg[~left_mask[f0:]] = left_fill if left_fill is not None else left_bg
        # 지울 열의 첫 화면 범위는 첫 화면 그대로(place 가 나중 프레임의 썸으로 덮었을 수 있음)
        if sb_cols > 0 and frame0.shape[1] == canvas.shape[1]:
            canvas[:f0, w - sb_cols:] = frame0[:f0, w - sb_cols:]
        if right_content and sb_cols > 0:
            _fill_right_cols(canvas[f0:], sb_cols, content_bg)
        if right_band > 0 and not right_content and sb_cols > 0:
            _fill_right_cols(canvas[f0:], sb_cols, content_bg)
            if first_right is not None:
                cs = prev[:h, w - sb_cols:]
                d = np.mean(np.abs(cs.astype(np.int16)
                                   - first_right[:, right_band - sb_cols:].astype(np.int16)),
                            axis=(1, 2))
                r = h - 1
                while r >= 0 and d[r] > 8:
                    r -= 1
                if r + 1 < h:
                    idx = np.arange(r + 1, h)
                    canvas[offset + idx, w - sb_cols:] = cs[idx]

    # 고정 상단(헤더)은 맨 위, 고정 하단(트레이바 등)은 맨 아래에 1회 덮어 붙임
    if header_img is not None and header_img.shape[1] == canvas.shape[1]:
        canvas = np.vstack([header_img, canvas])
    if footer_img is not None and footer_img.shape[1] == canvas.shape[1]:
        if footer_live:   # 스크롤되는 내용이면 좌/우 밴드(사이드바·스크롤바)는 본문과 같이 정리
            # 단, 첫 화면과 같은 행(입력창 등 진짜 고정 부분)은 그대로 둔다
            rows = (footer_rows if footer_rows is not None
                    else np.ones(footer_img.shape[0], bool))
            if left_band > 0 and left_bg is not None:
                lf = (_clean_row(frame0[:max(1, h - 16 * sc), :left_band])
                      if frame0.shape[1] == footer_img.shape[1] else None)
                footer_img[rows, :left_band] = lf if lf is not None else left_bg
            if sb_cols > 0 and rows.any():
                live_rows = footer_img[rows]
                _fill_right_cols(live_rows, sb_cols, content_bg)
                footer_img[rows] = live_rows
        canvas = np.vstack([canvas, footer_img])
    return canvas


def save_png(img, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    H, W = img.shape[:2]
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(out_dir, f"capture_{ts}_{W}x{H}.png")
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("이미지 인코딩 실패")
    buf.tofile(path)  # 한글 경로 대응
    return path


def save_png_split(img, out_dir, split_h):
    """설정된 높이(px)마다 이미지를 잘라 01, 02, 03... 순번으로 저장."""
    os.makedirs(out_dir, exist_ok=True)
    H, W = img.shape[:2]
    split_h = max(1, int(split_h))
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    n = max(1, (H + split_h - 1) // split_h)
    digits = max(2, len(str(n)))
    paths = []
    for i in range(n):
        y0 = i * split_h
        y1 = min(H, y0 + split_h)
        piece = img[y0:y1]
        idx = str(i + 1).zfill(digits)
        path = os.path.join(out_dir, f"capture_{ts}_{W}x{H}_{idx}.png")
        ok, buf = cv2.imencode(".png", piece)
        if not ok:
            raise RuntimeError("이미지 인코딩 실패")
        buf.tofile(path)
        paths.append(path)
    return paths


# ==================================================================
# 영역 선택 오버레이
# ==================================================================
# 지금 열려 있는 선택 화면의 '취소' 함수. 선택 중 Esc 를 전역 단축키로 받아 호출한다
# (macOS 는 테두리 없는 Tk 창이 키 입력을 받지 못해 Esc 가 전달되지 않음).
_ACTIVE_OVERLAY = [None]
# 자체 점검(CI)용 마지막 선택 화면 정보
LAST_OVERLAY_INFO = {}


class RegionSelector:
    """드래그로 영역 선택. multi=True면 전체 가상 화면(멀티 모니터) 위에서 선택.
    Windows: 가상 화면 전체를 덮는 오버레이 1개, 실제 좌표는 win32 커서 좌표(DPI 안전).
    macOS  : 창이 디스플레이를 넘을 수 없으므로 모니터마다 오버레이를 하나씩 띄운다.

    화면을 한 장 찍어 어둡게 깔고, 선택 중인 영역만 원래 밝기로 보여 준다
    (선택 영역은 반투명 마스킹 없음). 포인터는 가운데 공백 없는 흰색 줄 십자."""

    DIM = 0.55          # 선택 영역 밖 어둡게(1.0 = 원래 밝기)
    CROSS = 22          # 십자선 한쪽 길이(px)

    def __init__(self, master, multi=False, guide="", frozen=None):
        self.result = None
        self._start_scr = None
        self._start_root = None
        self._sel = None
        self._pending = None
        self._job = None
        self._closed = False
        LAST_OVERLAY_INFO.clear()
        if IS_MAC:
            areas = get_monitors() if multi else [primary_screen()]
        else:
            areas = [virtual_screen() if multi else primary_screen()]

        self.tops = []
        self.views = []        # 모니터(오버레이)별 그리기 정보
        for (vx, vy, vw, vh) in areas:
            top = tk.Toplevel(master)
            top.overrideredirect(True)
            top.geometry(f"{vw}x{vh}+{vx}+{vy}")
            top.attributes("-topmost", True)
            # 포인터: Windows 는 직접 그린 흰색 줄 십자(시스템 포인터 숨김),
            # macOS 는 시스템 십자 포인터(하드웨어가 그려 지연 없음)
            cur = "crosshair" if IS_MAC else "none"
            top.configure(bg="black", cursor=cur)
            cv = tk.Canvas(top, highlightthickness=0, bg="black", cursor=cur)
            cv.pack(fill="both", expand=True)
            v = {"cv": cv, "ox": vx, "oy": vy, "w": vw, "h": vh}
            bright, dark = self._backdrop(top, vx, vy, vw, vh, frozen)
            if dark is not None:
                v["bright"], v["dark"] = bright, dark
                cv.create_image(0, 0, anchor="nw", image=dark)
                v["hole_img"] = tk.PhotoImage(master=top)
                v["hole"] = cv.create_image(0, 0, anchor="nw",
                                            image=v["hole_img"], state="hidden")
            else:        # 화면을 못 찍으면 예전 방식(창 전체 반투명)
                top.attributes("-alpha", 0.28)
                v["hole"] = None
            v["rect"] = cv.create_rectangle(0, 0, 0, 0, outline="#ff3b30",
                                            width=1, state="hidden")
            # 안내 문구(그림자 + 흰 글자)
            for dx, col in ((2, "black"), (0, "white")):
                cv.create_text(vw // 2 + dx, 40 + dx, text=guide, fill=col,
                               font=(UI_FONT, 16, "bold"))
            # 줄 십자 포인터: 검은 테두리(3px) 위에 흰 선(1px) — 흰 배경에서도 보이게
            v["cross"] = [] if IS_MAC else [
                cv.create_line(0, 0, 0, 0, fill="black", width=3),
                cv.create_line(0, 0, 0, 0, fill="black", width=3),
                cv.create_line(0, 0, 0, 0, fill="white", width=1),
                cv.create_line(0, 0, 0, 0, fill="white", width=1)]
            if not IS_MAC:
                # Windows: Tk 마우스 이벤트 사용
                cv.bind("<Motion>", self._hover)
                cv.bind("<ButtonPress-1>", self._down)
                cv.bind("<B1-Motion>", self._move)
                cv.bind("<ButtonRelease-1>", self._up)
            # 취소: Esc (전역 단축키로도 받음 — _ACTIVE_OVERLAY)
            top.bind("<Escape>", lambda e: self._cancel())
            self.tops.append(top)
            self.views.append(v)
        self.top = self.tops[0]
        try:
            px, py = (pm.mouse_pos() if IS_MAC else self.top.winfo_pointerxy())
            self._draw_cross(px, py)
        except Exception:
            pass
        self.top.focus_force()
        if IS_MAC:
            # macOS: 테두리 없는 Tk 창은 마우스 이동/키 이벤트를 제대로 못 받으므로
            #  - 창을 Dock·메뉴 막대 위 레벨로 올리고(화면 전체 덮기)
            #  - 마우스 위치·버튼 상태를 직접 읽어(폴링) 십자/드래그를 처리한다.
            for t in self.tops:
                t.update()
            used, levels = [], []
            for area in areas:
                w = pm.overlay_window(area, exclude=used)
                if w is not None:
                    used.append(w)
                    levels.append(int(w.level()))
            LAST_OVERLAY_INFO["levels"] = levels
            pm.esc_watch_start()
            self._prev_btn = pm.left_button_down()
            self._job = self.top.after(15, self._mac_poll)
        else:
            self.top.grab_set()
            if len(self.tops) > 1:   # 다른 모니터의 오버레이도 클릭을 받도록 전역 grab 해제
                self.top.grab_release()
        _ACTIVE_OVERLAY[0] = self._cancel
        try:
            master.wait_window(self.top)
        finally:
            if _ACTIVE_OVERLAY[0] == self._cancel:
                _ACTIVE_OVERLAY[0] = None
            LAST_OVERLAY_INFO["result"] = self.result

    # ---------- 배경(어두운 화면 / 밝은 원본) ----------
    def _backdrop(self, top, x, y, w, h, frozen=None):
        try:
            if frozen is not None:          # 캡처를 누른 순간의 화면
                img = crop_frozen(frozen, (x, y, w, h))
            else:
                with screen_grabber() as sct:
                    img = grab(sct, (x, y, w, h))
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            if rgb.shape[1] != w or rgb.shape[0] != h:     # Retina(2배) → 화면 좌표 크기
                rgb = cv2.resize(rgb, (w, h), interpolation=cv2.INTER_AREA)
            dark = (rgb.astype(np.float32) * self.DIM).astype(np.uint8)
            return (ImageTk.PhotoImage(Image.fromarray(rgb), master=top),
                    ImageTk.PhotoImage(Image.fromarray(dark), master=top))
        except Exception:
            return None, None

    # ---------- 그리기 ----------
    def _pointer(self, e):
        if IS_MAC:
            return (e.x_root, e.y_root)
        return win32gui.GetCursorPos()

    def _draw_cross(self, gx, gy):
        LAST_OVERLAY_INFO["cross"] = (int(gx), int(gy))
        L = self.CROSS
        for v in self.views:
            if not v["cross"]:              # macOS: 시스템 포인터 사용(그리지 않음)
                continue
            x, y = gx - v["ox"], gy - v["oy"]
            hb, vb, hw, vw_ = v["cross"]
            cv = v["cv"]
            cv.coords(hb, x - L, y, x + L + 1, y)
            cv.coords(vb, x, y - L, x, y + L + 1)
            cv.coords(hw, x - L, y, x + L + 1, y)
            cv.coords(vw_, x, y - L, x, y + L + 1)
            for i in v["cross"]:
                cv.tag_raise(i)

    def _draw_sel(self):
        self._pending = None
        if self._sel is None:
            return
        x1, y1, x2, y2 = self._sel
        gx1, gx2 = min(x1, x2), max(x1, x2)
        gy1, gy2 = min(y1, y2), max(y1, y2)
        for v in self.views:
            cv = v["cv"]
            lx1, ly1 = gx1 - v["ox"], gy1 - v["oy"]
            lx2, ly2 = gx2 - v["ox"], gy2 - v["oy"]
            cv.coords(v["rect"], lx1 - 1, ly1 - 1, lx2, ly2)   # 1px, 선택 영역 바깥
            cv.itemconfigure(v["rect"], state="normal")
            if v["hole"] is None:
                continue
            # 이 모니터 안쪽으로 자른 선택 영역만 밝은 원본에서 복사
            cx1, cy1 = max(0, lx1), max(0, ly1)
            cx2, cy2 = min(v["w"], lx2), min(v["h"], ly2)
            if cx2 - cx1 < 1 or cy2 - cy1 < 1:
                cv.itemconfigure(v["hole"], state="hidden")
                continue
            img = v["hole_img"]
            img.blank()
            img.configure(width=cx2 - cx1, height=cy2 - cy1)
            img.tk.call(str(img), "copy", str(v["bright"]),
                        "-from", cx1, cy1, cx2, cy2, "-to", 0, 0)
            cv.coords(v["hole"], cx1, cy1)
            cv.itemconfigure(v["hole"], state="normal")
            cv.tag_raise(v["rect"])
        for v in self.views:              # 십자 포인터는 항상 맨 위
            for i in v["cross"]:
                v["cv"].tag_raise(i)

    def _schedule_sel(self):
        if self._pending is None:      # 마우스 이동이 빠를 때 그리기 합치기
            self._pending = self.top.after_idle(self._draw_sel)

    # ---------- 마우스 ----------
    def _mac_poll(self):
        """macOS: 마우스 위치/버튼을 직접 읽어 십자·드래그 처리(15ms 간격)."""
        if self._closed:
            return
        try:
            x, y = pm.mouse_pos()
            esc = pm.esc_pressed()
            if esc:                             # Esc = 취소
                LAST_OVERLAY_INFO["esc_via"] = esc
                self._cancel()
                return
            if pm.right_button_down():          # 우클릭 = 취소
                self._cancel()
                return
            btn = pm.left_button_down()
            if btn and not self._prev_btn:
                self._down_at(x, y, (x, y))
            elif btn and self._start_root is not None:
                self._move_at(x, y)
            elif not btn and self._prev_btn and self._start_scr is not None:
                self._up_at((x, y))
                return
            else:
                self._draw_cross(x, y)
            self._prev_btn = btn
        except Exception:
            pass
        if not self._closed:
            self._job = self.top.after(15, self._mac_poll)

    def _hover(self, e):
        self._draw_cross(e.x_root, e.y_root)

    def _down(self, e):
        self._down_at(e.x_root, e.y_root, self._pointer(e))

    def _down_at(self, gx, gy, scr):
        self._start_scr = scr
        self._start_root = (gx, gy)
        self._sel = (gx, gy, gx, gy)
        self._draw_cross(gx, gy)

    def _move(self, e):
        self._move_at(e.x_root, e.y_root)

    def _move_at(self, gx, gy):
        self._draw_cross(gx, gy)
        if self._start_root is not None:
            self._sel = (self._start_root[0], self._start_root[1], gx, gy)
            self._schedule_sel()

    def _up(self, e):
        self._up_at(self._pointer(e))

    def _up_at(self, end):
        if self._start_scr is None:
            return
        x1, y1 = self._start_scr
        x2, y2 = end
        x, y = int(min(x1, x2)), int(min(y1, y2))
        w, h = int(abs(x2 - x1)), int(abs(y2 - y1))
        self.result = (x, y, w, h) if (w >= 10 and h >= 10) else None
        self._close()

    def _cancel(self):
        self.result = None
        self._close()

    def _close(self):
        if self._closed:
            return
        self._closed = True
        if IS_MAC:
            pm.esc_watch_stop()
        if self._job:
            try:
                self.top.after_cancel(self._job)
            except Exception:
                pass
        for t in self.tops[1:] + self.tops[:1]:   # 대기 중인 첫 창은 마지막에
            try:
                t.destroy()
            except Exception:
                pass


class MonitorPicker:
    """마우스가 올라간 모니터를 반투명으로 덮고 안내문구를 표시.
    다른 모니터로 이동하면 그 모니터로 오버레이가 따라간다. 클릭 시 선택."""

    def __init__(self, master, guide=""):
        self.result = None
        self.monitors = get_monitors()
        self.cur = None
        self._job = None

        self.top = tk.Toplevel(master)
        self.top.overrideredirect(True)
        self.top.attributes("-alpha", 0.32)
        self.top.attributes("-topmost", True)
        self.top.configure(bg="#1e6fff", cursor="hand2")
        self.lbl = tk.Label(self.top, text=guide, bg="#1e6fff", fg="white",
                            font=(UI_FONT, 16, "bold"))
        self.lbl.place(relx=0.5, rely=0.5, anchor="center")
        self.top.bind("<Escape>", lambda e: self._close(None))
        self._nswin = None
        self._closed = False
        if IS_MAC:
            # macOS: 클릭도 직접 읽음(폴링), 오버레이는 Dock·메뉴 막대 위 레벨
            self._prev_btn = pm.left_button_down()
            pm.esc_watch_start()
        else:
            self.top.bind("<Button-1>", lambda e: self._pick())
        self._poll()
        self.top.focus_force()
        _ACTIVE_OVERLAY[0] = lambda: self._close(None)
        try:
            master.wait_window(self.top)
        finally:
            _ACTIVE_OVERLAY[0] = None

    def _mon_at(self, x, y):
        for r in self.monitors:
            mx, my, mw, mh = r
            if mx <= x < mx + mw and my <= y < my + mh:
                return r
        return None

    def _poll(self):
        if self._closed:
            return
        try:
            x, y = (pm.mouse_pos() if IS_MAC else win32gui.GetCursorPos())
        except Exception:
            x, y = 0, 0
        r = self._mon_at(x, y)
        if r and r != self.cur:
            self.cur = r
            self.top.geometry(f"{r[2]}x{r[3]}+{r[0]}+{r[1]}")
            if IS_MAC:
                try:
                    self.top.update()
                    if self._nswin is None:
                        self._nswin = pm.overlay_window(r)
                    else:
                        pm.place_overlay(self._nswin, r)
                except Exception:
                    pass
        if IS_MAC:
            if pm.right_button_down() or pm.esc_pressed():
                self._close(None)
                return
            btn = pm.left_button_down()
            if not btn and self._prev_btn and self.cur:   # 클릭(뗄 때) = 선택
                self._close(self.cur)
                return
            self._prev_btn = btn
        self._job = self.top.after(30 if IS_MAC else 60, self._poll)

    def _pick(self):
        self._close(self.cur)

    def _close(self, result):
        if self._closed:
            return
        self._closed = True
        if IS_MAC:
            pm.esc_watch_stop()
        self.result = result
        if self._job:
            try:
                self.top.after_cancel(self._job)
            except Exception:
                pass
        self.top.destroy()


class WindowPicker:
    """마우스 아래의 창을 빨간 테두리로 강조하고, 클릭하면 그 창을 선택.
    (전체를 덮지 않아 아래 창을 WindowFromPoint 로 감지할 수 있음)."""

    def __init__(self, master, guide=""):
        self.result = None      # (x, y, w, h)
        self.hwnd = None
        self.cur_hwnd = None
        self._job = None
        self._own_hwnds = set()

        # 안내 배너(상단 중앙)
        self.top = tk.Toplevel(master)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.attributes("-alpha", 0.93)
        self.top.configure(bg="#1e6fff")
        tk.Label(self.top, text=guide, bg="#1e6fff", fg="white",
                 font=(UI_FONT, 14, "bold"), padx=22, pady=12).pack()
        self.top.update_idletasks()
        vx, vy, vw, vh = primary_screen() if IS_MAC else virtual_screen()
        bw = self.top.winfo_width()
        self.top.geometry(f"+{vx + (vw - bw) // 2}+{vy + 40}")

        # 강조 테두리(얇은 4개 스트립)
        self.edges = []
        for _ in range(4):
            e = tk.Toplevel(master)
            e.overrideredirect(True)
            e.attributes("-topmost", True)
            e.configure(bg="#ff3b30")
            e.withdraw()
            self.edges.append(e)

        self.top.bind("<Escape>", lambda e: self._close(None))
        self.top.focus_force()
        self._prev_btn = self._left_down()
        if IS_MAC:
            pm.esc_watch_start()
        self.top.after(60, self._register_own)
        self._job = self.top.after(120, self._poll)
        _ACTIVE_OVERLAY[0] = lambda: self._close(None)
        try:
            master.wait_window(self.top)
        finally:
            _ACTIVE_OVERLAY[0] = None

    @staticmethod
    def _left_down():
        if IS_MAC:
            return pm.left_button_down()
        return bool(win32api.GetAsyncKeyState(0x01) & 0x8000)

    def _register_own(self):
        if IS_MAC:          # macOS 는 자기 프로세스(pid) 창을 통째로 제외
            return
        for w in [self.top] + self.edges:
            try:
                hid = w.winfo_id()
                self._own_hwnds.add(hid)
                self._own_hwnds.add(
                    ctypes.windll.user32.GetAncestor(hid, GA_ROOT))
            except Exception:
                pass

    def _window_under(self, x, y):
        if IS_MAC:
            return pm.window_at_point(x, y)
        try:
            root = ctypes.windll.user32.GetAncestor(
                win32gui.WindowFromPoint((x, y)), GA_ROOT)
        except Exception:
            return None
        if not root or root in self._own_hwnds:
            return None
        return root

    def _draw_outline(self, hwnd):
        try:
            l, t, w, h = get_window_rect(hwnd)
        except Exception:
            return
        th = 4
        geoms = [
            (w, th, l, t),                 # top
            (w, th, l, t + h - th),        # bottom
            (th, h, l, t),                 # left
            (th, h, l + w - th, t),        # right
        ]
        for e, (gw, gh, gx, gy) in zip(self.edges, geoms):
            try:
                e.geometry(f"{max(1, int(gw))}x{max(1, int(gh))}+{int(gx)}+{int(gy)}")
                e.deiconify()
                e.lift()
            except Exception:
                pass

    def _poll(self):
        try:
            x, y = (self.top.winfo_pointerxy() if IS_MAC
                    else win32gui.GetCursorPos())
        except Exception:
            x, y = 0, 0
        hwnd = self._window_under(x, y)
        if hwnd and hwnd != self.cur_hwnd:
            self.cur_hwnd = hwnd
            self._draw_outline(hwnd)

        if IS_MAC and (pm.right_button_down() or pm.esc_pressed()):  # 우클릭/Esc = 취소
            self._close(None)
            return
        btn = self._left_down()
        if btn and not self._prev_btn and self.cur_hwnd:
            self._close(self.cur_hwnd)
            return
        self._prev_btn = btn
        self._job = self.top.after(60, self._poll)

    def _close(self, hwnd):
        if IS_MAC:
            pm.esc_watch_stop()
        if self._job:
            try:
                self.top.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        if hwnd:
            self.hwnd = hwnd
            try:
                self.result = get_window_rect(hwnd)
            except Exception:
                self.result = None
        for w in self.edges + [self.top]:
            try:
                w.destroy()
            except Exception:
                pass


class Tooltip:
    """위젯 아래 중앙에 표시되는 툴팁. 첫 줄은 굵은 제목(+단축키), 다음 줄은 사용 안내.
    title/hint/key 는 문자열 또는 표시 시점에 호출되는 callable 모두 허용(단축키 최신 반영)."""

    def __init__(self, widget, title, hint, key=None):
        self.widget = widget
        self.title = title
        self.hint = hint
        self.key = key
        self.tip = None
        self._after = None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._leave, add="+")

    @staticmethod
    def _val(v):
        try:
            return v() if callable(v) else v
        except Exception:
            return ""

    def _enter(self, _=None):
        self._cancel()
        self._after = self.widget.after(300, self._show)

    def _cancel(self):
        if self._after:
            try:
                self.widget.after_cancel(self._after)
            except Exception:
                pass
            self._after = None

    def _show(self):
        if self.tip or not self.widget.winfo_exists():
            return
        cx = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.attributes("-topmost", True)
        frm = tk.Frame(tw, bg="#2b2b2b", highlightbackground="#555",
                       highlightthickness=1)
        frm.pack()
        # 제목 줄: 제목(굵게) + 단축키(옆에, 옅은 파랑)
        head = tk.Frame(frm, bg="#2b2b2b")
        head.pack(anchor="w", padx=10, pady=(6, 0))
        tk.Label(head, text=self._val(self.title), bg="#2b2b2b", fg="white",
                 font=(UI_FONT, 9, "bold")).pack(side="left")
        key_txt = self._val(self.key)
        if key_txt:
            tk.Label(head, text=key_txt, bg="#2b2b2b", fg="#8fb7ff",
                     font=(UI_FONT, 9, "bold")).pack(side="left", padx=(8, 0))
        tk.Label(frm, text=self._val(self.hint), bg="#2b2b2b", fg="#cfcfcf",
                 font=(UI_FONT, 8), justify="left", wraplength=220).pack(
                     anchor="w", padx=10, pady=(1, 7))
        tw.update_idletasks()
        tw.geometry(f"+{cx - tw.winfo_width() // 2}+{y}")

    def _leave(self, _=None):
        self._cancel()
        if self.tip:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None


WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000


class HotkeyManager:
    """전역 단축키(RegisterHotKey)를 백그라운드 스레드에서 등록/수신.
    hwnd=None 으로 등록하면 WM_HOTKEY 가 그 스레드 큐로 전달된다."""

    def __init__(self, dispatch_cb):
        self.dispatch_cb = dispatch_cb      # (mode) -> None (메인 스레드로 넘겨야 함)
        self.bindings = {}                  # mode -> (mods, vk)
        self._thread = None
        self._tid = None
        self._stop = threading.Event()

    def set_bindings(self, bindings):
        self.bindings = {m: (v[0], v[1]) for m, v in bindings.items() if v}
        self.restart()

    def restart(self):
        self.stop()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        t = self._thread
        if t and t.is_alive():
            self._stop.set()
            if self._tid:
                try:
                    win32api.PostThreadMessage(self._tid, win32con.WM_NULL, 0, 0)
                except Exception:
                    pass
            t.join(timeout=1.0)
        self._thread = None
        self._tid = None

    def _run(self):
        user32 = ctypes.windll.user32
        self._tid = win32api.GetCurrentThreadId()
        ids = {}
        i = 1
        for mode, (mods, vk) in self.bindings.items():
            try:
                if user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, vk):
                    ids[i] = mode
            except Exception:
                pass
            i += 1
        try:
            from ctypes import wintypes
            msg = wintypes.MSG()
            while not self._stop.is_set():
                r = user32.GetMessageW(ctypes.byref(msg), 0, 0, 0)
                if r == 0 or r == -1:
                    break
                if msg.message == WM_HOTKEY:
                    mode = ids.get(int(msg.wParam))
                    if mode:
                        try:
                            self.dispatch_cb(mode)
                        except Exception:
                            pass
        finally:
            for hid in list(ids):
                try:
                    user32.UnregisterHotKey(None, hid)
                except Exception:
                    pass


if IS_MAC:   # macOS: Carbon RegisterEventHotKey 기반(같은 인터페이스)
    HotkeyManager = pm.HotkeyManager


# keysym -> 표시 이름
_KEY_SPECIAL = {
    "space": "Space", "Return": "Enter", "Escape": "Esc", "Tab": "Tab",
    "Prior": "PageUp", "Next": "PageDown", "Home": "Home", "End": "End",
    "Delete": "Del", "Insert": "Ins", "BackSpace": "Backspace",
    "Up": "Up", "Down": "Down", "Left": "Left", "Right": "Right",
}
_MOD_KEYSYMS = {"Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L",
                "Shift_R", "Win_L", "Win_R", "Super_L", "Super_R",
                "Meta_L", "Meta_R"}
# Shift+숫자로 나오는 기호 keysym → 원래 숫자(표시용)
_SHIFT_DIGIT = {"exclam": "1", "at": "2", "numbersign": "3", "dollar": "4",
                "percent": "5", "asciicircum": "6", "ampersand": "7",
                "asterisk": "8", "parenleft": "9", "parenright": "0"}


def _key_display_name(keysym):
    kl = keysym.lower()
    if kl in _SHIFT_DIGIT:            # Shift+숫자 → 숫자로 표시
        return _SHIFT_DIGIT[kl]
    if keysym in _KEY_SPECIAL:
        return _KEY_SPECIAL[keysym]
    if len(keysym) == 1:
        return keysym.upper()
    if keysym.startswith("F") and keysym[1:].isdigit():
        return keysym
    if keysym.startswith("KP_"):
        return keysym[3:]
    return keysym.capitalize() if keysym else None


def _round_rect_points(x1, y1, x2, y2, r):
    return [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
            x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]


class RoundButton(tk.Canvas):
    """Canvas 로 그린 모서리 둥근 얇은 버튼(ttk 사각 버튼 대체).
    kind: 'secondary'(흰 배경+연한 테두리) 또는 'primary'(파란 배경)."""

    def __init__(self, master, text="", command=None, kind="secondary",
                 font=None, padx=12, pady=5, radius=8, min_width=0, icon=None):
        self.kind = kind
        self.icon = icon            # Lucide 아이콘 이름(글자 왼쪽에 표시)
        self.command = command
        self.radius = radius
        self.padx = padx
        self.pady = pady
        self.min_width = min_width
        self._text = text
        self._enabled = True
        self._hover = False
        self.font = font or (pick_font_family(), -12)
        super().__init__(master, highlightthickness=0, bd=0, bg=MC["bg"],
                         takefocus=0, cursor="hand2")
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._draw()

    ICON_PX = 14
    ICON_GAP = 5

    def _size(self):
        f = tkfont.Font(font=self.font)
        tw = f.measure(self._text) if self._text else 0
        iw = (self.ICON_PX + (self.ICON_GAP if self._text else 0)) if self.icon else 0
        w = max(self.min_width, tw + iw + self.padx * 2)
        h = max(f.metrics("linespace"), self.ICON_PX if self.icon else 0) + self.pady * 2
        return int(w), int(h)

    def _draw(self, press=False):
        self.delete("all")
        w, h = self._size()
        self.configure(width=w, height=h)
        C = MC
        if not self._enabled:
            fill, fg, bd = C["surface"], C["muted"], C["border"]
        elif self.kind == "primary":
            fill = C["primary_hover"] if (self._hover or press) else C["primary"]
            fg, bd = "#ffffff", fill
        elif self.kind == "danger":
            fill = "#FDECEA" if (self._hover or press) else C["white"]
            fg = "#E53935"
            bd = "#E53935" if self._hover else C["border"]
        else:
            fill = C["surface"] if (self._hover or press) else C["white"]
            fg = C["text"]
            bd = C["primary"] if self._hover else C["border"]
        self.create_polygon(_round_rect_points(1, 1, w - 1, h - 1, self.radius),
                            smooth=True, splinesteps=24, fill=fill,
                            outline=bd, width=1)
        if self.icon:
            try:
                import lucide
                f = tkfont.Font(font=self.font)
                tw = f.measure(self._text) if self._text else 0
                total = self.ICON_PX + (self.ICON_GAP + tw if self._text else 0)
                x0 = (w - total) // 2
                self._icon_ph = lucide.photo(self.icon, self.ICON_PX, fg, 2.2)
                self.create_image(x0, h // 2, image=self._icon_ph, anchor="w")
                if self._text:
                    self.create_text(x0 + self.ICON_PX + self.ICON_GAP, h // 2 + 1,
                                     text=self._text, fill=fg, font=self.font, anchor="w")
                return
            except Exception:
                pass
        self.create_text(w // 2, h // 2 + 1, text=self._text, fill=fg,
                         font=self.font)

    def _on_enter(self, _=None):
        if self._enabled:
            self._hover = True
            self._draw()

    def _on_leave(self, _=None):
        self._hover = False
        self._draw()

    def _on_press(self, _=None):
        if self._enabled:
            self._draw(press=True)

    def _on_release(self, e=None):
        if not self._enabled:
            return
        self._draw()
        # 커서가 버튼 위에서 떼졌을 때만 실행
        if 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            if self.command:
                self.command()

    def set_text(self, text):
        self._text = text
        self._draw()

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if self._enabled else "arrow")
        self._draw()


class SpeedSlider(tk.Canvas):
    """세그먼트형 커스텀 슬라이더. 핸들 가로폭 = 전체폭 / 단계수(눈금과 정렬).
    가운데 grip 선이 없고, 창 가로에 따라 폭이 자동 조정된다."""

    def __init__(self, master, values, idx_var, on_change=None, height=26):
        self.values = values
        self.n = max(1, len(values))
        self.idx_var = idx_var
        self.on_change = on_change
        super().__init__(master, height=height, highlightthickness=0, bd=0,
                         bg=MC["bg"], cursor="hand2")
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Button-1>", self._on_click)
        self.bind("<B1-Motion>", self._on_click)
        self._draw()

    def _on_click(self, e):
        sw = max(1.0, self.winfo_width() / self.n)
        i = max(0, min(self.n - 1, int(e.x // sw)))
        changed = (i != self.idx_var.get())
        self.idx_var.set(i)
        self._draw()
        if changed and self.on_change:
            self.on_change()

    def refresh(self):
        self._draw()

    def _draw(self):
        self.delete("all")
        w = self.winfo_width()
        h = int(self.cget("height"))
        if w <= 1:
            return
        C = MC
        # 트랙(얇은 라운드 바)
        ty0, ty1 = h * 0.40, h * 0.60
        self.create_polygon(
            _round_rect_points(1, ty0, w - 1, ty1, (ty1 - ty0) / 2),
            smooth=True, splinesteps=12, fill=C["surface"], outline=C["surface"])
        # 핸들(한 구간 폭 = 전체/단계수)
        sw = w / self.n
        i = max(0, min(self.n - 1, self.idx_var.get()))
        x0, x1 = i * sw + 2, (i + 1) * sw - 2
        self.create_polygon(
            _round_rect_points(x0, 2, x1, h - 2, 8),
            smooth=True, splinesteps=16, fill=C["primary"], outline=C["primary"])


class TickSlider(tk.Canvas):
    """메인 화면 옵션 조절 막대(스크롤 속도 · 높이 분할): 제목 · 둥근 손잡이 · 아래 눈금.
    눈금은 같은 간격, 눈금 가까이(snap px) 놓으면 눈금에 붙고 그 사이는 values 단위로 미세 조정."""

    H = 62

    def __init__(self, master, title, ticks, values, get, set_, fmt, on_change=None,
                 on_commit=None, show_value=False, handle_w=None, snap=9):
        super().__init__(master, height=self.H, highlightthickness=0, bd=0, bg=MC["bg"],
                         cursor="hand2", takefocus=0)
        self.title, self.ticks, self.values = title, list(ticks), sorted(values)
        self.get, self.set_, self.fmt = get, set_, fmt
        self.on_change, self.on_commit = on_change, on_commit
        self.show_value, self.handle_w, self.snap = show_value, handle_w, snap
        fam = pick_font_family()
        self.f_title = (fam, -12, "bold")
        self.f_tick = (fam, -10)
        self.f_tick_b = (fam, -10, "bold")
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)

    def _geom(self):
        w = max(60, self.winfo_width())
        n = max(1, len(self.ticks) - 1)
        hw = self.handle_w or max(28, min(80, (w - 40) / n * 0.6))
        pad = max(hw / 2 + 2, 20)
        return pad, max(pad + 10, w - pad), hw

    def x_of(self, v, x0=None, x1=None):
        if x0 is None:
            x0, x1, _ = self._geom()
        t = self.ticks
        n = len(t) - 1
        if n < 1:
            return x0
        seg = (x1 - x0) / n
        v = max(t[0], min(t[-1], v))
        for i in range(n):
            if v <= t[i + 1]:
                return x0 + (i + (v - t[i]) / float(t[i + 1] - t[i])) * seg
        return x1

    def value_at(self, x):
        x0, x1, _ = self._geom()
        tk_ = min(self.ticks, key=lambda t: abs(self.x_of(t, x0, x1) - x))
        if abs(self.x_of(tk_, x0, x1) - x) <= self.snap:
            return tk_                                    # 눈금 가까이 → 눈금에 붙음
        return min(self.values, key=lambda v: abs(self.x_of(v, x0, x1) - x))

    def _drag(self, e):
        v = self.value_at(e.x)
        if v != self.get():
            self.set_(v)
            self._draw()
            if self.on_change:
                self.on_change(v)

    def _release(self, _e=None):
        if self.on_commit:
            self.on_commit()

    def refresh(self):
        self._draw()

    def _draw(self):
        try:
            self.delete("all")
        except tk.TclError:
            return
        if self.winfo_width() <= 1:
            return
        x0, x1, hw = self._geom()
        v = self.get()
        self.create_text(2, 0, text=self.title, anchor="nw", fill=MC["text"],
                         font=self.f_title)
        ty = 35
        self.create_polygon(_round_rect_points(x0 - hw / 2, ty - 3, x1 + hw / 2, ty + 3, 3),
                            smooth=True, splinesteps=12, fill="#E3E6EA", outline="#E3E6EA")
        cx = self.x_of(v, x0, x1)
        self.create_polygon(_round_rect_points(cx - hw / 2, ty - 7, cx + hw / 2, ty + 7, 7),
                            smooth=True, splinesteps=16, fill=MC["primary"],
                            outline=MC["primary"])
        if self.show_value:
            self.create_text(cx, ty - 9, text=self.fmt(v), anchor="s", fill=MC["text"],
                             font=self.f_tick_b)
        for t in self.ticks:
            on = (t == v)
            self.create_text(self.x_of(t, x0, x1), ty + 11, text=self.fmt(t), anchor="n",
                             fill=MC["primary"] if on else MC["muted"],
                             font=self.f_tick_b if on else self.f_tick)


class IconRoundButton(tk.Canvas):
    """캡처 아이콘 버튼: 카드색 배경을 꽉 채운 둥근 사각(1px 테두리) + 중앙 아이콘."""

    def __init__(self, master, image, command=None, radius=12, height=60):
        self.image = image
        self.command = command
        self.radius = radius
        self._enabled = True
        self._hover = False
        super().__init__(master, height=height, highlightthickness=0, bd=0,
                         bg=MC["bg"], cursor="hand2")
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _draw(self, press=False):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1:
            return
        C = MC
        bd = C["primary"] if (self._hover and self._enabled) else "#E5E5E5"
        fill = C["card"] if self._enabled else C["surface"]
        self.create_polygon(_round_rect_points(1, 1, w - 1, h - 1, self.radius),
                            smooth=True, splinesteps=24, fill=fill,
                            outline=bd, width=1)
        self.create_image(w // 2, h // 2, image=self.image)

    def _on_enter(self, _=None):
        self._hover = True
        self._draw()

    def _on_leave(self, _=None):
        self._hover = False
        self._draw()

    def _on_press(self, _=None):
        if self._enabled:
            self._draw(press=True)

    def _on_release(self, e=None):
        if not self._enabled:
            return
        self._draw()
        if 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            if self.command:
                self.command()

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if self._enabled else "arrow")
        self._draw()


class IconToggle(tk.Canvas):
    """메인 화면 옵션 아이콘(둥근 정사각형). 켜짐: 파란 배경 + 흰색 굵은 아이콘·글자,
    꺼짐: 회색 배경 + 검정 굵은 아이콘·글자. variable 이 없으면 일반 버튼(설정 등)."""

    ON_BG, OFF_BG, OFF_HOVER = "#03A9F4", "#E3E6EA", "#D3D8DE"

    def __init__(self, master, icon, text, variable=None, command=None, size=52,
                 font=None):
        super().__init__(master, width=size, height=size, highlightthickness=0, bd=0,
                         bg=MC["bg"], cursor="hand2", takefocus=0)
        self.icon, self.text, self.var, self.command = icon, text, variable, command
        self.size = size
        self.font = font or (pick_font_family(), -10, "bold")
        self._hover = False
        self._ph = None
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)
        if variable is not None:
            self._trace = variable.trace_add("write", lambda *a: self._draw())
            self.bind("<Destroy>", self._untrace, add="+")
        self._draw()

    def _untrace(self, _=None):
        try:
            self.var.trace_remove("write", self._trace)
        except Exception:
            pass

    def _set_hover(self, v):
        self._hover = v
        self._draw()

    def is_on(self):
        try:
            return bool(self.var.get()) if self.var is not None else False
        except tk.TclError:
            return False

    def _draw(self):
        try:
            self.delete("all")
        except tk.TclError:
            return
        s = self.size
        on = self.is_on()
        if on:
            bg = MC["primary_hover"] if self._hover else self.ON_BG
            fg = "#FFFFFF"
        else:
            bg = self.OFF_HOVER if self._hover else self.OFF_BG
            fg = "#111111"
        self.create_polygon(_round_rect_points(1, 1, s - 1, s - 1, 11), smooth=True,
                            splinesteps=24, fill=bg, outline=bg)
        try:
            import lucide
            self._ph = lucide.photo(self.icon, int(s * 0.40), fg, 2.4)
            self.create_image(s // 2, int(s * 0.38), image=self._ph)
        except Exception:
            pass
        self.create_text(s // 2, int(s * 0.80), text=self.text, fill=fg, font=self.font)

    def _click(self, e):
        if not (0 <= e.x < self.size and 0 <= e.y < self.size):
            return
        if self.var is not None:
            self.var.set(not self.is_on())
        if self.command:
            self.command()


class HotkeyDialog:
    """캡처 7종의 단축키를 편집하는 모달 창. 저장 시 on_save(dict) 호출."""

    def __init__(self, master, t, hotkeys, on_save):
        self.t = t
        self.on_save = on_save
        # temp: mode -> (mods, vk, text) 또는 None
        self.temp = {m: (hotkeys.get(m) if hotkeys.get(m) else None)
                     for m in HOTKEY_MODES}
        self.entries = {}

        self.top = tk.Toplevel(master)
        self.top.title(t("hk_title"))
        self.top.transient(master)
        self.top.resizable(False, False)
        self.top.configure(bg=MC["bg"])
        try:
            ico = resource_path("icon.ico")
            if os.path.isfile(ico):
                self.top.iconbitmap(ico)
        except Exception:
            pass

        frm = ttk.Frame(self.top, padding=12)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text=t("hk_hint"), style="Muted.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        for i, m in enumerate(HOTKEY_MODES, start=1):
            ttk.Label(frm, text=t(f"tip_{m}_t")).grid(
                row=i, column=0, sticky="w", padx=(0, 10), pady=3)
            e = ttk.Entry(frm, width=22, justify="center")
            e.grid(row=i, column=1, sticky="ew", pady=3)
            e.bind("<KeyPress>", lambda ev, mm=m: self._on_key(ev, mm))
            e.bind("<FocusIn>", lambda ev, ee=e: ee.selection_range(0, "end"))
            self.entries[m] = e
            self._refresh_entry(m)

        frm.columnconfigure(1, weight=1)

        btns = ttk.Frame(frm)
        btns.grid(row=len(HOTKEY_MODES) + 1, column=0, columnspan=2,
                  sticky="e", pady=(12, 0))
        RoundButton(btns, text=t("hk_close"), kind="secondary",
                    command=self.top.destroy).pack(side="right", padx=(8, 0))
        RoundButton(btns, text=t("hk_save"), kind="primary",
                    command=self._save).pack(side="right")

        self.top.bind("<Escape>", lambda e: None)  # Esc는 입력창에서 '해제'로 사용
        self.top.update_idletasks()
        # 부모 중앙에 배치
        try:
            px = master.winfo_rootx() + (master.winfo_width()
                                         - self.top.winfo_width()) // 2
            py = master.winfo_rooty() + 60
            self.top.geometry(f"+{max(0, px)}+{max(0, py)}")
        except Exception:
            pass
        self.top.grab_set()
        self.top.focus_force()

    def _refresh_entry(self, mode):
        e = self.entries[mode]
        val = self.temp.get(mode)
        text = val[2] if val else self.t("hk_none")
        e.config(state="normal")
        e.delete(0, "end")
        e.insert(0, text)
        e.config(state="readonly")

    def _on_key(self, event, mode):
        ks = event.keysym
        if ks in _MOD_KEYSYMS:
            return "break"
        if ks == "Escape":                 # 해제
            self.temp[mode] = None
            self._refresh_entry(mode)
            return "break"
        if IS_MAC:
            return self._on_key_mac(event, mode)
        mods = 0
        parts = []
        if win32api.GetKeyState(win32con.VK_CONTROL) < 0:
            mods |= 0x0002
            parts.append("Ctrl")
        if win32api.GetKeyState(win32con.VK_MENU) < 0:
            mods |= 0x0001
            parts.append("Alt")
        if win32api.GetKeyState(win32con.VK_SHIFT) < 0:
            mods |= 0x0004
            parts.append("Shift")
        if (win32api.GetKeyState(win32con.VK_LWIN) < 0
                or win32api.GetKeyState(win32con.VK_RWIN) < 0):
            mods |= 0x0008
            parts.append("Win")
        name = _key_display_name(ks)
        if not name:
            return "break"
        parts.append(name)
        self.temp[mode] = (mods, int(event.keycode), " + ".join(parts))
        self._refresh_entry(mode)
        return "break"

    def _on_key_mac(self, event, mode):
        """macOS: 지금 눌린 물리 키코드/수정자를 NSEvent 에서 직접 얻는다
        (Option 조합으로 바뀐 문자와 무관). 실패 시 Tk keysym/state 로 폴백."""
        info = pm.current_key_event()
        if info is not None:
            kc, mods = info
        else:
            kc = pm.keysym_to_keycode(_key_display_name(event.keysym) or "")
            st = int(event.state)
            mods = 0
            if st & 0x0001:
                mods |= pm.MOD_SHIFT
            if st & 0x0004:
                mods |= pm.MOD_CONTROL
            if st & 0x0010:
                mods |= pm.MOD_OPTION
            if st & 0x0008:
                mods |= pm.MOD_CMD
        if kc is None or kc in pm.MODIFIER_KEYCODES:
            return "break"
        name = pm.KEYCODE_NAMES.get(kc)
        if not name:
            return "break"
        parts = pm.mods_text(mods) + [name]
        self.temp[mode] = (mods, int(kc), " + ".join(parts))
        self._refresh_entry(mode)
        return "break"

    def _save(self):
        # 중복 검사
        seen = {}
        for m in HOTKEY_MODES:
            v = self.temp.get(m)
            if not v:
                continue
            key = (v[0], v[1])
            if key in seen:
                messagebox.showwarning(
                    self.t("hk_title"),
                    self.t("hk_dup_fmt", keys=v[2]))
                return
            seen[key] = m
        out = {m: ({"mods": v[0], "vk": v[1], "text": v[2]} if v else None)
               for m, v in self.temp.items()}
        self.on_save(out)
        messagebox.showinfo(self.t("hk_title"), self.t("hk_saved"))
        self.top.destroy()


class CapturePanel:
    """스크롤 캡처 중 떠 있는 작은 패널: [■ 중지](여기까지 저장) / [취소](저장 안 함).
    제목 부분을 끌어서 옮길 수 있고, 캡처 결과 이미지에는 찍히지 않는다."""

    def __init__(self, master, t, region, on_stop, on_cancel, pos=None,
                 on_moved=None):
        self.on_moved = on_moved
        self._drag = None
        C = MC
        self.top = top = tk.Toplevel(master)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=C["primary"])                     # 1px 파란 테두리
        body = tk.Frame(top, bg=C["white"])
        body.pack(padx=1, pady=1)
        head = tk.Frame(body, bg=C["white"], cursor="fleur")
        head.pack(fill="x", padx=10, pady=(8, 0))
        grip = tk.Label(head, text="⠿", bg=C["white"], fg=C["muted"],
                        font=(UI_FONT, 11), cursor="fleur")
        grip.pack(side="left")
        title = tk.Label(head, text=t("panel_title"), bg=C["white"], fg=C["text"],
                         font=(pick_font_family(), -13, "bold"), cursor="fleur")
        title.pack(side="left", padx=(4, 0))
        self.info = tk.Label(body, text=t("status_preparing"), bg=C["white"],
                             fg=C["primary"], font=(pick_font_family(), -12),
                             anchor="w", width=26)
        self.info.pack(fill="x", padx=10, pady=(4, 0))
        btns = tk.Frame(body, bg=C["white"])
        btns.pack(fill="x", padx=10, pady=(8, 0))
        self.b_stop = RoundButton(btns, text=t("btn_stop"), kind="primary", icon="square",
                                  min_width=96, command=on_stop)
        self.b_stop.pack(side="left")
        self.b_cancel = RoundButton(btns, text=t("btn_cancel_cap"), kind="danger", icon="x",
                                    min_width=96, command=on_cancel)
        self.b_cancel.pack(side="left", padx=(8, 0))
        hint = tk.Label(body, text=t("panel_hint"), bg=C["white"], fg=C["muted"],
                        font=(pick_font_family(), -11))
        hint.pack(fill="x", padx=10, pady=(6, 8))
        for w in (top, body, head, grip, title, self.info, hint):
            w.bind("<ButtonPress-1>", self._press)
            w.bind("<B1-Motion>", self._motion)
            w.bind("<ButtonRelease-1>", self._release)

        top.update_idletasks()
        pw, ph = top.winfo_reqwidth(), top.winfo_reqheight()
        x, y = self._place(region, pw, ph, pos)
        top.geometry(f"+{x}+{y}")
        top.update()
        self._exclude_from_capture()

    # ----- 위치: 저장된 위치(캡처 영역과 안 겹칠 때) → 영역과 안 겹치는 모서리 -----
    @staticmethod
    def _overlap(a, b, m=8):
        ax, ay, aw, ah = a
        bx, by, bw, bh = b
        return not (ax + aw + m <= bx or bx + bw + m <= ax
                    or ay + ah + m <= by or by + bh + m <= ay)

    def _place(self, region, pw, ph, pos):
        mons = get_monitors()
        if pos:
            px, py = int(pos[0]), int(pos[1])
            inside = any(mx <= px and my <= py and px + pw <= mx + mw
                         and py + ph <= my + mh for mx, my, mw, mh in mons)
            if inside and not self._overlap((px, py, pw, ph), region):
                return px, py
        rx, ry, rw, rh = region
        cx, cy = rx + rw // 2, ry + rh // 2
        home = [m for m in mons
                if m[0] <= cx < m[0] + m[2] and m[1] <= cy < m[1] + m[3]]
        order = home + [m for m in mons if m not in home]
        for mx, my, mw, mh in order:
            for x, y in ((mx + mw - pw - 24, my + mh - ph - 64),
                         (mx + 24, my + mh - ph - 64),
                         (mx + mw - pw - 24, my + 48),
                         (mx + 24, my + 48)):
                if not self._overlap((x, y, pw, ph), region):
                    return x, y
        mx, my, mw, mh = order[0]
        return mx + mw - pw - 24, my + mh - ph - 64

    def _exclude_from_capture(self):
        if IS_MAC:
            pm.set_capture_excluded(True)
            return
        try:
            u = ctypes.windll.user32
            hwnd = u.GetAncestor(self.top.winfo_id(), GA_ROOT)
            # 클릭해도 대상 창의 포커스를 빼앗지 않음
            ex = u.GetWindowLongW(hwnd, -20)                  # GWL_EXSTYLE
            u.SetWindowLongW(hwnd, -20, ex | 0x08000000)      # WS_EX_NOACTIVATE
            # 화면 캡처에서 제외 (Windows 10 2004+)
            u.SetWindowDisplayAffinity(hwnd, 0x11)            # WDA_EXCLUDEFROMCAPTURE
        except Exception:
            pass

    # ----- 끌어서 이동 -----
    def _press(self, e):
        self._drag = (e.x_root - self.top.winfo_x(), e.y_root - self.top.winfo_y())

    def _motion(self, e):
        if self._drag:
            self.top.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")

    def _release(self, e):
        if self._drag and self.on_moved:
            self.on_moved(self.top.winfo_x(), self.top.winfo_y())
        self._drag = None

    def set_info(self, text):
        try:
            self.info.config(text=text)
        except Exception:
            pass

    def lock(self, text):
        """중지/취소를 누른 뒤: 버튼 비활성 + 안내."""
        self.set_info(text)
        for b in (self.b_stop, self.b_cancel):
            try:
                b.set_enabled(False)
            except Exception:
                pass

    def close(self):
        if IS_MAC:
            pm.set_capture_excluded(False)
        try:
            self.top.destroy()
        except Exception:
            pass


class BusyOverlay:
    """캡처 후 저장/합성 중 '잠시만 기다려 주세요' + 큰 진행 아이콘을 화면 가운데 표시."""

    def __init__(self, master, text):
        self._job = None
        self.top = tk.Toplevel(master)
        self.top.overrideredirect(True)
        vx, vy, vw, vh = primary_screen() if IS_MAC else virtual_screen()
        self.top.geometry(f"{vw}x{vh}+{vx}+{vy}")
        self.top.attributes("-alpha", 0.6)
        self.top.attributes("-topmost", True)
        self.top.configure(bg="black", cursor="watch")
        box = tk.Frame(self.top, bg="black")
        box.place(relx=0.5, rely=0.5, anchor="center")
        self.canvas = tk.Canvas(box, width=120, height=120, bg="black",
                                highlightthickness=0)
        self.canvas.pack(pady=(0, 24))
        self.canvas.create_oval(15, 15, 105, 105, outline="#333", width=10)
        self._arc = self.canvas.create_arc(15, 15, 105, 105, start=90,
                                            extent=90, style="arc",
                                            outline="#4aa3ff", width=10)
        tk.Label(box, text=text, bg="black", fg="white",
                 font=(UI_FONT, 20, "bold")).pack()
        self._start = 90
        self._spin()

    def _spin(self):
        try:
            self._start = (self._start - 18) % 360
            self.canvas.itemconfig(self._arc, start=self._start)
            self._job = self.top.after(50, self._spin)
        except Exception:
            pass

    def close(self):
        if self._job:
            try:
                self.top.after_cancel(self._job)
            except Exception:
                pass
        try:
            self.top.destroy()
        except Exception:
            pass


# ==================================================================
# Clean Material UI 스킨 (색상 / 폰트)
# ==================================================================
MC = {
    "primary": "#03A9F4",        # Ocean Blue
    "primary_hover": "#0288D1",  # Deep Ocean
    "bg": "#FFFFFF",             # Surface White
    "surface": "#F5F5F5",        # Light Gray
    "text": "#333333",           # Dark Slate
    "muted": "#757575",          # Muted Gray
    "border": "#E0E0E0",         # Line Gray
    "list_hover": "#E1F5FE",     # 매우 연한 블루
    "card": "#F4F6F9",           # 아이콘 카드 배경색
    "thumb": "#BDBDBD",
    "thumb_hover": "#9E9E9E",
    "white": "#FFFFFF",
    "disabled": "#BBBBBB",
}


def pick_font_family():
    """Pretendard / Noto Sans KR 우선, 없으면 맑은 고딕."""
    try:
        import tkinter.font as tkfont
        fams = set(tkfont.families())
        for f in ("Pretendard", "Noto Sans KR", "맑은 고딕", "Malgun Gothic",
                  "Apple SD Gothic Neo"):
            if f in fams:
                return f
    except Exception:
        pass
    return UI_FONT


# ==================================================================
# 파일 뷰어 — 확대/축소·스크롤, 편집 모드(선 그리기)·저장
# ==================================================================
def _hex_rgb(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _rgb_hex(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(v)))) for v in rgb[:3])


def _hex_mix(c, other, t):
    """색 c 를 other 쪽으로 t(0~1)만큼 섞은 색."""
    a, b = _hex_rgb(c), _hex_rgb(other)
    return _rgb_hex([a[i] + (b[i] - a[i]) * t for i in range(3)])


def _office_palette():
    """Windows(오피스) 기본 색 팔레트: 테마 색 10개 × (기본 + 밝게/어둡게 5단계), 표준 색 10개."""
    base = ["#FFFFFF", "#000000", "#C00000", "#FF0000", "#FF8C00",
            "#FFD700", "#00B050", "#00B0F0", "#4472C4", "#7030A0"]
    rows = [base]
    for k in range(5):
        row = []
        for i, c in enumerate(base):
            if i == 0:          # 흰색 → 점점 어두운 회색
                row.append(_hex_mix(c, "#000000", (0.05, 0.15, 0.25, 0.35, 0.5)[k]))
            elif i == 1:        # 검정 → 점점 밝은 회색(아래로 갈수록 어둡게)
                row.append(_hex_mix(c, "#FFFFFF", (0.5, 0.35, 0.25, 0.15, 0.05)[k]))
            elif k < 3:         # 밝게 80%·60%·40%
                row.append(_hex_mix(c, "#FFFFFF", (0.8, 0.6, 0.4)[k]))
            else:               # 어둡게 25%·50%
                row.append(_hex_mix(c, "#000000", (0.25, 0.5)[k - 3]))
        rows.append(row)
    std = ["#C00000", "#FF0000", "#FFC000", "#FFFF00", "#92D050",
           "#00B050", "#00B0F0", "#0070C0", "#002060", "#7030A0"]
    return rows, std


class _Popup:
    """도구 막대 아래에 뜨는 작은 선택 창(바깥을 누르거나 Esc 면 닫힘)."""

    def __init__(self, viewer, anchor):
        self.viewer = viewer
        self.top = tk.Toplevel(viewer.top)
        self.top.wm_overrideredirect(True)
        self.top.configure(bg="#C8C8C8")
        self.body = tk.Frame(self.top, bg="white")
        self.body.pack(padx=1, pady=1)
        self.anchor = anchor
        self.top.bind("<Escape>", lambda e: self.close())
        self.top.bind("<ButtonPress-1>", self._maybe_outside, add="+")

    def show(self):
        t = self.top
        t.update_idletasks()
        x = self.anchor.winfo_rootx() + self.anchor.winfo_width() + 4
        y = self.anchor.winfo_rooty()
        sh = t.winfo_screenheight()
        y = max(0, min(y, sh - t.winfo_reqheight() - 40))
        t.geometry(f"+{x}+{y}")
        t.deiconify()
        t.lift()
        try:
            t.grab_set()
        except tk.TclError:
            pass
        t.focus_force()

    def _maybe_outside(self, e):
        t = self.top
        x, y = e.x_root, e.y_root
        if not (t.winfo_rootx() <= x < t.winfo_rootx() + t.winfo_width()
                and t.winfo_rooty() <= y < t.winfo_rooty() + t.winfo_height()):
            self.close()

    def close(self):
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        try:
            self.top.destroy()
        except tk.TclError:
            pass


class ColorPopup(_Popup):
    """테마 색상 / 표준 색 / 사용자 지정 색 / 다른 색... / 색상 추출 — Windows 기본 팔레트 모양."""
    CELL, GAP = 18, 4
    CUSTOM = []          # 사용자 지정 색(최근 10개, 앱 실행 중 유지)

    def __init__(self, viewer, anchor, current, on_pick, allow_none=False):
        super().__init__(viewer, anchor)
        self.on_pick = on_pick
        self.current = current
        t = viewer.t
        f = viewer.app.f_cap
        rows, std = _office_palette()
        pad = dict(anchor="w", padx=8)
        if allow_none:
            b = tk.Label(self.body, text="✕  " + t("viewer_no_fill"), bg="white",
                         fg=MC["text"], font=f, cursor="hand2", anchor="w")
            b.pack(fill="x", padx=4, pady=(6, 2))
            b.bind("<Enter>", lambda e: b.configure(bg="#E5F3FF"))
            b.bind("<Leave>", lambda e: b.configure(bg="white"))
            b.bind("<ButtonRelease-1>", lambda e: self._pick(None))
        self._section(t("viewer_theme_colors"), [rows[0]] + [None] + rows[1:], pad)
        self._section(t("viewer_std_colors"), [std], pad)
        cust = (self.CUSTOM + [None] * 10)[:10]
        self._section(t("viewer_custom_colors"), [cust], pad)
        tk.Frame(self.body, height=1, bg=MC["border"]).pack(fill="x", padx=4, pady=(6, 2))
        for key, cmd in (("viewer_more_colors", self._more), ("viewer_eyedropper", self._dropper)):
            b = tk.Label(self.body, text=t(key), bg="white", fg=MC["text"], font=f,
                         cursor="hand2", anchor="w")
            b.pack(fill="x", padx=4, pady=1)
            b.bind("<Enter>", lambda e, w_=b: w_.configure(bg="#E5F3FF"))
            b.bind("<Leave>", lambda e, w_=b: w_.configure(bg="white"))
            b.bind("<ButtonRelease-1>", lambda e, c=cmd: c())
        tk.Frame(self.body, height=6, bg="white").pack()
        self.show()

    def _section(self, title, rows, pad):
        fam, size = self.viewer.app.f_cap[0], self.viewer.app.f_cap[1]
        tk.Label(self.body, text=title, bg="#F0F0F0", fg=MC["text"], anchor="w",
                 font=(fam, size, "bold")).pack(fill="x", padx=4, pady=(6, 3))
        C, G = self.CELL, self.GAP
        n_gap = sum(1 for r in rows if r is None)
        nrows = len(rows) - n_gap
        cw = 10 * C + 9 * G + 2
        ch = nrows * C + n_gap * G + 2
        cv = tk.Canvas(self.body, width=cw, height=ch, bg="white", highlightthickness=0,
                       cursor="hand2")
        cv.pack(padx=8)
        cells = []
        y = 1
        for r in rows:
            if r is None:
                y += G
                continue
            for i, col in enumerate(r):
                x = 1 + i * (C + G)
                if col is None:
                    cv.create_rectangle(x, y, x + C - 1, y + C - 1, outline="#C8C8C8", fill="white")
                    continue
                sel = (self.current or "").upper() == col.upper()
                it = cv.create_rectangle(x, y, x + C - 1, y + C - 1, fill=col,
                                         outline="#E07000" if sel else "#C8C8C8",
                                         width=2 if sel else 1)
                cells.append((x, y, col, it))
            y += C
        hover = {"it": None}

        def at(e):
            for x, y, col, it in cells:
                if x <= e.x < x + C and y <= e.y < y + C:
                    return col, it
            return None, None

        def move(e):
            _col, it = at(e)
            if hover["it"] is not None and hover["it"] != it:
                cv.delete("hov")
            if it is not None and hover["it"] != it:
                x0, y0, x1, y1 = cv.coords(it)
                cv.create_rectangle(x0 - 1, y0 - 1, x1 + 1, y1 + 1, outline="#E07000",
                                    width=2, tags="hov")
            hover["it"] = it

        cv.bind("<Motion>", move)
        cv.bind("<Leave>", lambda e: (cv.delete("hov"), hover.update(it=None)))
        def click(e):
            col, _it = at(e)
            if col:
                self._pick(col)
        cv.bind("<ButtonRelease-1>", click)

    def _pick(self, col):
        self.close()
        self.on_pick(col)

    def _more(self):
        from tkinter import colorchooser
        self.close()
        init = self.current or "#FF0000"
        try:
            res = colorchooser.askcolor(color=init, parent=self.viewer.top)
        except tk.TclError:
            res = (None, None)
        if res and res[1]:
            col = res[1].upper()
            self.remember(col)
            self.on_pick(col)

    def _dropper(self):
        self.close()
        cb = self.on_pick

        def picked(col):
            self.remember(col)
            cb(col)
        self.viewer.start_eyedropper(picked)

    @classmethod
    def remember(cls, col):
        col = col.upper()
        if col in cls.CUSTOM:
            cls.CUSTOM.remove(col)
        cls.CUSTOM.insert(0, col)
        del cls.CUSTOM[10:]


class WidthPopup(_Popup):
    """선 굵기 1~15px 목록(굵기 미리보기 선 포함)."""

    def __init__(self, viewer, anchor, current, on_pick):
        super().__init__(viewer, anchor)
        f = viewer.app.f_cap
        for wv in range(1, 16):
            row = tk.Canvas(self.body, width=150, height=max(22, wv + 10), bg="white",
                            highlightthickness=0, cursor="hand2")
            row.pack(padx=3, pady=0)

            def paint(c=row, v=wv, hov=False):
                c.delete("all")
                hh = int(c.cget("height"))
                if v == current or hov:
                    c.create_rectangle(1, 1, 148, hh - 2,
                                       outline=MC["primary"] if v == current else "#C8C8C8",
                                       fill="#E5F3FF" if hov else "white")
                c.create_text(10, hh // 2, text=f"{v}px", anchor="w", font=f, fill=MC["text"])
                c.create_line(52, hh // 2, 140, hh // 2, width=v, fill="#202020")
            paint()
            row.bind("<Enter>", lambda e, p=paint: p(hov=True))
            row.bind("<Leave>", lambda e, p=paint: p())
            row.bind("<ButtonRelease-1>", lambda e, v=wv: (self.close(), on_pick(v)))
        self.show()


class ImageViewer:
    """캡처 파일 보기·편집 창. 긴 스크롤 캡처도 보이는 부분만 그려 가볍게 동작.
    - 편집: 툴박스(선 그리기·직선·화살표·사각형·삼각형·원) — 그린 것은 '이미지 픽셀' 좌표의
      벡터로 기억했다가 저장할 때 이미지에 그린다
    - 자르기: 그 시점까지 그린 것을 이미지에 넣고 잘라 새 바탕으로(되돌리기 가능)"""

    TOOLS = ["object", "select", "pen", "line", "arrow_l", "arrow_r", "arrow_b", "rect", "tri", "oval"]
    BG = (255, 255, 255)         # 지우기·잘라내기 후 채우는 바탕색(흰색)
    CURSORS = {"n": "sb_v_double_arrow", "s": "sb_v_double_arrow",
               "e": "sb_h_double_arrow", "w": "sb_h_double_arrow",
               "nw": "top_left_corner", "se": "bottom_right_corner",
               "ne": "top_right_corner", "sw": "bottom_left_corner", "in": "fleur"}
    SHAPES = ("rect", "tri", "oval")
    ZOOMS = [0.1, 0.15, 0.25, 0.33, 0.5, 0.67, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0]

    def __init__(self, app, path, on_saved=None, on_close=None):
        self.app = app
        self.t = app.t
        self.path = path
        self.on_saved = on_saved
        self.on_close = on_close
        with Image.open(path) as im:
            self.img = im.convert("RGB")       # 현재 바탕(자르기를 적용한 결과)
        self.shapes = []             # [(op, [캔버스 항목])] — 마지막 자르기 이후 그린 것
        self.actions = []            # 되돌리기 목록: ("shape",) / ("crop", 이전 바탕, 이전 op들)
        self.cur = None              # 그리는 중인 op
        self.cur_items = []
        self.mode = "view"           # view / edit / crop
        self.tool = "pen"
        self.color = "#FF0000"
        self.fill = None             # 도형 면 색(None = 채우기 없음)
        self.width = 3
        self.crop_box = None
        self._crop_start = None
        self.sel_box = None          # 선택 영역(이미지 좌표)
        self.obj_sel = []            # 객체 선택 도구로 고른 그린 것(op dict, 같은 객체로 비교)
        self.float_img = None        # 떠 있는(옮기는 중인) 조각 — 잘라 낸 영역·붙여 넣은 이미지
        self.float_box = None        # 떠 있는 조각의 위치·크기(이미지 좌표, 실수)
        self._fphoto = None
        self._drag = None            # 끌기 중인 동작(조절선·이동 등)
        self._nav_on = False         # 보기 모드에서 마우스가 이미지 위에 있음(이전/다음 표시)
        self._nav_hot = None
        self._nav_list = None
        self._pick_cb = None         # 색상 추출 중이면 콜백
        self.scale = 1.0
        self._photo = None
        self._render_job = None
        self._fitted = False

        C = MC
        app_ = app
        self.top = tk.Toplevel(app_.root)
        self.top.configure(bg=C["bg"])
        self.top.title(os.path.basename(path))
        sw, sh = self.top.winfo_screenwidth(), self.top.winfo_screenheight()
        W, H = self.img.size
        ww = int(min(sw * 0.85, max(760, W + 120)))
        wh = int(sh * 0.85)
        self.top.geometry(f"{ww}x{wh}+{(sw - ww) // 2}+{max(0, (sh - wh) // 3)}")
        self.top.minsize(600, 420)
        try:
            ico = resource_path("icon.ico")
            if os.path.isfile(ico):
                self.top.iconbitmap(ico)
        except Exception:
            pass

        # ----- 위 도구 막대: 보기 · 자르기 · 되돌리기 · 저장 -----
        bar = tk.Frame(self.top, bg=C["surface"])
        bar.pack(side="top", fill="x")
        inner = tk.Frame(bar, bg=C["surface"])
        inner.pack(side="left", padx=8, pady=6)

        icons = {"viewer_view": "zoom-in", "viewer_edit": "pencil", "viewer_crop": "crop",
                 "viewer_crop_apply": "check", "viewer_undo": "undo-2",
                 "viewer_save": "save", "viewer_save_as": "download",
                 "viewer_fit": "maximize"}

        def btn(parent, key, cmd, kind="secondary", text=None, icon=None):
            b = RoundButton(parent, text=text if text is not None else self.t(key),
                            kind=kind, command=cmd, font=app_.f_cap, padx=10, pady=4,
                            icon=icon or icons.get(key))
            b.configure(bg=C["surface"])
            b.pack(side="left", padx=2)
            return b

        self.b_view = btn(inner, "viewer_view", lambda: self.set_mode("view"), "primary")
        self.b_edit = btn(inner, "viewer_edit", lambda: self.set_mode("edit"))
        self.b_crop = btn(inner, "viewer_crop", lambda: self.set_mode("crop"))
        self.b_crop_ok = btn(inner, "viewer_crop_apply", self.apply_crop, "primary")
        tk.Frame(inner, width=10, bg=C["surface"]).pack(side="left")
        self.b_undo = btn(inner, "viewer_undo", self.undo)
        self.b_save = btn(inner, "viewer_save", self.save, "primary")
        btn(inner, "viewer_save_as", self.save_as)

        zf = tk.Frame(bar, bg=C["surface"])
        zf.pack(side="right", padx=8, pady=6)
        btn(zf, None, lambda: self.zoom_step(-1), text="", icon="zoom-out")
        self.zoom_lbl = tk.Label(zf, text="100%", width=6, bg=C["surface"],
                                 fg=C["text"], font=app_.f_cap)
        self.zoom_lbl.pack(side="left")
        btn(zf, None, lambda: self.zoom_step(1), text="", icon="zoom-in")
        btn(zf, "viewer_fit", self.fit)
        btn(zf, None, lambda: self.set_zoom(1.0), text="100%")

        # ----- 상태 줄 -----
        self.status = tk.Label(self.top, anchor="w", bg=C["bg"], fg=C["muted"],
                               font=app_.f_cap)
        self.status.pack(side="bottom", fill="x", padx=8, pady=(2, 4))

        body = tk.Frame(self.top, bg=C["bg"])
        body.pack(side="top", fill="both", expand=True)

        # ----- 왼쪽 툴박스 -----
        box = tk.Frame(body, bg=C["surface"], highlightbackground=C["border"],
                       highlightthickness=1)
        box.pack(side="left", fill="y")
        self.tool_btns = {}
        grid = tk.Frame(box, bg=C["surface"])
        grid.pack(padx=4, pady=(6, 4))
        for i, tl in enumerate(self.TOOLS):
            c = tk.Canvas(grid, width=34, height=30, bg=C["surface"], highlightthickness=0,
                          cursor="hand2")
            c.grid(row=i // 2, column=i % 2, padx=1, pady=1)
            c.bind("<Button-1>", lambda e, v=tl: self.set_tool(v))
            Tooltip(c, self.t("viewer_tool_" + tl), self.t(
                {"pen": "viewer_hint_pen", "select": "viewer_hint_select",
                 "object": "viewer_hint_object"}.get(
                    tl, "viewer_hint_shape")))
            self.tool_btns[tl] = c
        tk.Frame(box, height=1, bg=C["border"]).pack(fill="x", padx=4, pady=4)

        def labeled(key):
            tk.Label(box, text=self.t(key), bg=C["surface"], fg=C["muted"],
                     font=app_.f_cap).pack(anchor="w", padx=6)
            c = tk.Canvas(box, width=70, height=26, bg=C["surface"], highlightthickness=0,
                          cursor="hand2")
            c.pack(padx=4, pady=(0, 6))
            return c
        self.c_color = labeled("viewer_line_color")
        self.c_fill = labeled("viewer_fill_color")
        self.c_width = labeled("viewer_width")
        self.c_color.bind("<Button-1>", lambda e: ColorPopup(
            self, self.c_color, self.color, self._set_color))
        self.c_fill.bind("<Button-1>", lambda e: self._fill_enabled() and ColorPopup(
            self, self.c_fill, self.fill, self._set_fill, allow_none=True))
        self.c_width.bind("<Button-1>", lambda e: WidthPopup(
            self, self.c_width, self.width, self._set_width))

        # ----- 이미지 영역 -----
        area = tk.Frame(body, bg=C["bg"])
        area.pack(side="left", fill="both", expand=True)
        self.cv = tk.Canvas(area, bg="#9E9E9E", highlightthickness=0,
                            xscrollincrement=1, yscrollincrement=1)
        vs = ttk.Scrollbar(area, orient="vertical", command=self._yview)
        hs = ttk.Scrollbar(area, orient="horizontal", command=self._xview)
        self.cv.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        vs.pack(side="right", fill="y")
        hs.pack(side="bottom", fill="x")
        self.cv.pack(side="left", fill="both", expand=True)

        cv = self.cv
        cv.bind("<Configure>", self._on_configure)
        cv.bind("<ButtonPress-1>", self._on_press)
        cv.bind("<B1-Motion>", self._on_drag)
        cv.bind("<ButtonRelease-1>", self._on_release)
        cv.bind("<Motion>", self._on_motion)
        cv.bind("<Leave>", self._on_leave)
        cv.bind("<Button-3>", self._context_menu)
        if IS_MAC:
            cv.bind("<Button-2>", self._context_menu)
        for w_ in (self.top, cv):
            w_.bind("<MouseWheel>", self._on_wheel)
            w_.bind("<Shift-MouseWheel>", lambda e: self._on_wheel(e, horiz=True))
            w_.bind("<Control-MouseWheel>", lambda e: self._on_wheel(e, zoom=True))
            if IS_MAC:
                w_.bind("<Command-MouseWheel>", lambda e: self._on_wheel(e, zoom=True))
        for mod in (("Control",) + (("Command",) if IS_MAC else ())):
            self.top.bind(f"<{mod}-z>", lambda e: self.undo())
            self.top.bind(f"<{mod}-s>", lambda e: self.save())
            self.top.bind(f"<{mod}-0>", lambda e: self.fit())
            self.top.bind(f"<{mod}-c>", lambda e: self.sel_copy())
            self.top.bind(f"<{mod}-x>", lambda e: self.sel_cut())
            self.top.bind(f"<{mod}-v>", lambda e: self.paste_clipboard())
            self.top.bind(f"<{mod}-a>", lambda e: self.obj_select_all())
        for k in ("<Delete>", "<BackSpace>"):
            self.top.bind(k, lambda e: self.sel_delete())
        self.top.bind("<Left>", lambda e: self.mode == "view" and self.nav(-1))
        self.top.bind("<Right>", lambda e: self.mode == "view" and self.nav(1))
        self.top.bind("<Return>", lambda e: self.apply_crop() if self.mode == "crop" else None)
        self.top.bind("<Escape>", lambda e: self._escape())
        self.top.protocol("WM_DELETE_WINDOW", self.close)

        self._draw_tools()
        self._update_status()
        self.top.after(30, self.top.focus_force)

    # ---------- 상태 ----------
    @property
    def dirty(self):
        return bool(self.actions)

    @property
    def strokes(self):          # (이전 버전 호환) 그린 것 목록
        return self.shapes

    def _fill_enabled(self):
        if self.tool == "object" and self.mode == "edit":
            return any(op["kind"] in self.SHAPES for op in self.obj_sel)
        return self.tool in self.SHAPES

    # ---------- 도구 막대 그리기 ----------
    TOOL_LUCIDE = {"object": "mouse-pointer-2", "select": "square-dashed-mouse-pointer", "pen": "pencil", "line": "slash", "arrow_l": "arrow-left",
                   "arrow_r": "arrow-right", "arrow_b": "move-horizontal", "rect": "square",
                   "tri": "triangle", "oval": "circle"}

    def _tool_icon(self, c, tl, sel):
        c.delete("all")
        if sel:
            c.create_rectangle(1, 1, 33, 29, outline=MC["primary"], fill="#E1F5FE", width=1)
        k = "#333333"
        try:
            import lucide
            ph = lucide.photo(self.TOOL_LUCIDE[tl], 20, MC["primary_hover"] if sel else k, 2.0)
            c._ph = ph
            c.create_image(17, 15, image=ph)
            return
        except Exception:
            pass
        if tl == "pen":
            c.create_line(8, 21, 12, 13, 17, 18, 22, 9, 26, 12, fill=k, width=2, smooth=True,
                          capstyle="round")
        elif tl == "line":
            c.create_line(8, 22, 26, 8, fill=k, width=2, capstyle="round")
        elif tl.startswith("arrow"):
            arrow = {"arrow_l": "first", "arrow_r": "last", "arrow_b": "both"}[tl]
            c.create_line(7, 15, 27, 15, fill=k, width=2, arrow=arrow, arrowshape=(7, 8, 4))
        elif tl == "rect":
            c.create_rectangle(8, 8, 26, 22, outline=k, width=2)
        elif tl == "tri":
            c.create_polygon(17, 7, 27, 23, 7, 23, outline=k, fill="", width=2)
        elif tl == "oval":
            c.create_oval(7, 7, 27, 23, outline=k, width=2)

    def _draw_tools(self):
        edit = (self.mode == "edit")
        for tl, c in self.tool_btns.items():
            self._tool_icon(c, tl, edit and tl == self.tool)
        # 선 색
        c = self.c_color
        c.delete("all")
        c.create_rectangle(4, 4, 44, 22, fill=self.color, outline="#9E9E9E")
        c.create_text(58, 13, text="▾", fill=MC["text"])
        # 면 색
        c = self.c_fill
        c.delete("all")
        en = self._fill_enabled()
        if self.fill:
            c.create_rectangle(4, 4, 44, 22, fill=self.fill, outline="#9E9E9E")
        else:
            c.create_rectangle(4, 4, 44, 22, fill="white", outline="#9E9E9E")
            c.create_line(5, 21, 43, 5, fill="#E53935", width=2)
        c.create_text(58, 13, text="▾", fill=MC["text"] if en else MC["disabled"])
        if not en:        # 도형이 아닐 때는 흐리게(사용 안 함)
            c.create_rectangle(3, 3, 45, 23, outline=MC["surface"], width=3)
            c.create_line(4, 13, 44, 13, fill=MC["surface"], width=20, stipple="" if IS_MAC
                          else "gray50")
        c.configure(cursor="hand2" if en else "arrow")
        # 굵기
        c = self.c_width
        c.delete("all")
        c.create_text(4, 13, text=f"{self.width}px", anchor="w", font=self.app.f_cap,
                      fill=MC["text"])
        c.create_line(34, 13, 52, 13, width=min(self.width, 12), fill="#202020")
        c.create_text(62, 13, text="▾", fill=MC["text"])
        # 위 막대
        for b, m in ((self.b_view, "view"), (self.b_edit, "edit"), (self.b_crop, "crop")):
            b.kind = "primary" if self.mode == m else "secondary"
            b._draw()
        self.b_crop_ok.set_enabled(self.mode == "crop" and self.crop_box is not None)
        self.b_undo.set_enabled(bool(self.actions))
        self.b_save.set_enabled(self.dirty)
        self._apply_cursor()

    def _apply_cursor(self):
        if self._pick_cb is not None or self.mode == "crop":
            cur = "crosshair"
        elif self.mode == "edit":
            cur = ("none" if self.tool == "pen" else "crosshair" if self.tool == "select"
                   else "arrow")
        else:
            cur = "fleur"
        try:
            self.cv.configure(cursor=cur)
        except tk.TclError:
            self.cv.configure(cursor="dotbox")
        if not (self.mode == "edit" and self.tool == "pen" and self._pick_cb is None):
            self.cv.delete("dot")

    def set_mode(self, mode):
        if mode == "draw":            # (이전 버전 호환)
            mode = "edit"
        self._commit_float()
        if mode != "crop":
            self._clear_crop()
        if mode != "edit":
            self._clear_sel()
            self._clear_obj()
        self.mode = mode
        self._draw_tools()
        self._update_status()
        self._draw_nav()

    def set_tool(self, tl):
        if tl != "select":
            self._commit_float()
            self._clear_sel()
        if tl != "object":
            self._clear_obj()
        self.tool = tl
        self.set_mode("edit")

    def _set_color(self, col):
        if col:
            self.color = col
            self._obj_style(color=col)
            self.set_mode("edit")

    def _set_fill(self, col):
        self.fill = col
        self._obj_style(fill=col)
        self._draw_tools()

    def _set_width(self, wv):
        self.width = int(wv)
        self._obj_style(width=int(wv))
        self.set_mode("edit")

    # (이전 버전 호환)
    def set_color(self, col):
        self._set_color(col)

    def set_width(self, wv):
        self._set_width(wv)

    def _update_status(self):
        W, H = self.img.size
        name = os.path.basename(self.path) + (" *" if self.dirty else "")
        if self._pick_cb is not None:
            key = "viewer_hint_dropper"
        elif self.mode == "crop":
            key = "viewer_hint_crop2"
        elif self.mode == "edit":
            key = {"pen": "viewer_hint_pen", "select": "viewer_hint_select",
                 "object": "viewer_hint_object"}.get(
                self.tool, "viewer_hint_shape")
        else:
            key = "viewer_hint_view2"
        self.status.configure(text=f"{name}   {W} x {H} px   ·   {self.t(key)}")
        self.top.title(name)

    def _escape(self):
        if self.obj_sel or (self._drag or {}).get("kind") == "obj_marquee":
            self._clear_obj()
            self._draw_tools()
            return
        if self.float_img is not None or self.sel_box is not None:
            self._commit_float()
            self._clear_sel()
            self._draw_tools()
            return
        if self._pick_cb is not None:
            self._pick_cb = None
            self._draw_tools()
            self._update_status()
        elif self.mode == "crop" and self.crop_box is not None:
            self._clear_crop()
            self._draw_tools()
        elif self.mode != "view":
            self.set_mode("view")
        else:
            self.close()

    # ---------- 확대/축소 ----------
    def _fit_scale(self):
        cw = max(50, self.cv.winfo_width())
        return min(1.0, cw / float(self.img.size[0]))

    def fit(self):
        self.set_zoom(self._fit_scale())

    def zoom_step(self, k):
        s = self.scale
        if k > 0:
            nxt = [z for z in self.ZOOMS if z > s + 1e-6]
            self.set_zoom(nxt[0] if nxt else self.ZOOMS[-1])
        else:
            prv = [z for z in self.ZOOMS if z < s - 1e-6]
            self.set_zoom(prv[-1] if prv else self.ZOOMS[0])

    def set_zoom(self, s, anchor=None):
        s = max(0.05, min(8.0, float(s)))
        cv = self.cv
        vw, vh = cv.winfo_width(), cv.winfo_height()
        ax, ay = anchor if anchor else (vw / 2.0, vh / 2.0)
        ix = (cv.canvasx(ax)) / self.scale
        iy = (cv.canvasy(ay)) / self.scale
        self.scale = s
        self._update_region()
        x0r, y0r, x1r, y1r = (float(v) for v in cv.cget("scrollregion").split())
        cv.xview_moveto(max(0.0, (ix * s - ax - x0r) / max(1.0, x1r - x0r)))
        cv.yview_moveto(max(0.0, (iy * s - ay - y0r) / max(1.0, y1r - y0r)))
        self.zoom_lbl.configure(text=f"{int(round(s * 100))}%")
        self._redraw_shapes()
        self._draw_crop()
        self._draw_sel()
        self._schedule_render()

    # ---------- 보이는 부분만 그리기 ----------
    def _yview(self, *a):
        self.cv.yview(*a)
        self._schedule_render()

    def _xview(self, *a):
        self.cv.xview(*a)
        self._schedule_render()

    def _update_region(self):
        """스크롤 범위 — 이미지가 창보다 작으면 가운데에 오도록 앞쪽을 비워 둔다."""
        W, H = self.img.size
        sw_, sh_ = W * self.scale, H * self.scale
        vw, vh = self.cv.winfo_width(), self.cv.winfo_height()
        ox = max(0, (vw - sw_) / 2.0)
        oy = max(0, (vh - sh_) / 2.0)
        self.cv.configure(scrollregion=(-ox, -oy, max(sw_, 1) + ox, max(sh_, 1) + oy))

    def _on_configure(self, _e=None):
        if not self._fitted and self.cv.winfo_width() > 50:
            self._fitted = True
            self.fit()
            return
        self._update_region()
        self._schedule_render()

    def _schedule_render(self):
        if self._render_job is None:
            self._render_job = self.top.after(15, self._render)

    def _render(self):
        self._render_job = None
        cv = self.cv
        try:
            vw, vh = cv.winfo_width(), cv.winfo_height()
        except tk.TclError:
            return
        s = self.scale
        W, H = self.img.size
        x0, y0 = max(0, int(cv.canvasx(0))), max(0, int(cv.canvasy(0)))
        x1 = min(int(W * s), x0 + vw + 1)
        y1 = min(int(H * s), y0 + vh + 1)
        cv.delete("img")
        if x1 <= x0 or y1 <= y0:
            return
        box = (x0 / s, y0 / s, min(W, x1 / s), min(H, y1 / s))
        part = self.img.resize((x1 - x0, y1 - y0),
                               Image.LANCZOS if s < 1 else Image.NEAREST
                               if s >= 2 else Image.BILINEAR, box=box)
        self._photo = ImageTk.PhotoImage(part)
        cv.create_image(x0, y0, image=self._photo, anchor="nw", tags="img")
        cv.tag_lower("img")
        if self.float_img is not None:      # 떠 있는 조각은 보이는 부분만 다시 그림
            self._draw_sel()
        self._draw_nav()

    # ---------- 스크롤 ----------
    def _on_wheel(self, e, horiz=False, zoom=False):
        d = e.delta if IS_MAC else e.delta / 120.0
        if zoom:
            self.zoom_step(1 if d > 0 else -1)
            return "break"
        px = int(-d * (40 if not IS_MAC else 12))
        if horiz:
            self.cv.xview_scroll(px, "units")
        else:
            self.cv.yview_scroll(px, "units")
        self._schedule_render()
        return "break"

    # ---------- 마우스 ----------
    def _img_xy(self, e):
        return (self.cv.canvasx(e.x) / self.scale, self.cv.canvasy(e.y) / self.scale)

    def _on_leave(self, _e=None):
        self.cv.delete("dot")
        if self._nav_on:
            self._nav_on = False
            self._nav_hot = None
            self.cv.delete("nav")

    def _set_cursor(self, cur):
        try:
            if str(self.cv.cget("cursor")) != cur:
                self.cv.configure(cursor=cur)
        except tk.TclError:
            pass

    def _on_motion(self, e):
        if self._pick_cb is not None:
            return
        if self.mode == "view":              # 이전/다음 버튼 · 개수 표시
            was = self._nav_on
            hot = self._nav_at(e)
            if not was:
                self._nav_on = True
                self._nav_list = self._siblings()
            if not was or hot != self._nav_hot:
                self._nav_hot = hot
                self._draw_nav()
            self._set_cursor("hand2" if hot else "fleur")
            return
        if self.mode == "crop":              # 조절선·모서리 위에서는 크기 조절 커서
            code = self._hit(self.crop_box, e)
            self._set_cursor(self.CURSORS.get(code, "crosshair") if code != "in"
                             else "crosshair")
            return
        if self.mode == "edit" and self.tool == "select":
            box = self.float_box if self.float_img is not None else self.sel_box
            self._set_cursor(self.CURSORS.get(self._hit(box, e), "crosshair"))
            return
        if self.mode == "edit" and self.tool == "object":
            self._set_cursor(self._obj_cursor(e))
            return
        # 선 그리기: 포인터 대신 굵기만 한 점(선 색)을 보여 줌
        if self.mode != "edit" or self.tool != "pen":
            return
        cv = self.cv
        x, y = cv.canvasx(e.x), cv.canvasy(e.y)
        r = max(1.5, self.width * self.scale / 2.0)
        cv.delete("dot")
        cv.create_oval(x - r, y - r, x + r, y + r, fill=self.color,
                       outline="#FFFFFF" if self.color.upper() != "#FFFFFF" else "#606060",
                       tags="dot")

    def _on_press(self, e):
        self.cv.focus_set()
        if self._pick_cb is not None:
            self._eyedrop(e)
            return
        if self.mode == "view":
            step = self._nav_at(e)
            if step:
                self.nav(step)
                return
            self.cv.scan_mark(e.x, e.y)
            return
        x, y = self._img_xy(e)
        if self.mode == "crop":
            code = self._hit(self.crop_box, e)
            if code and code != "in":        # 조절선·모서리 → 크기 조절
                self._drag = {"kind": "crop_resize", "code": code, "box0": self.crop_box}
                return
            self._drag = None                # 그 밖을 끌면 새로 선택
            self._crop_start = (x, y)
            self.crop_box = None
            self._draw_crop()
            return
        if self.tool == "select":
            self._sel_press(e, x, y)
            return
        if self.tool == "object":
            self._obj_press(e, x, y)
            return
        if self.tool == "pen":
            self.cur = {"kind": "pen", "color": self.color, "width": self.width,
                        "pts": [(x, y)]}
        else:
            self.cur = {"kind": self.tool, "color": self.color, "width": self.width,
                        "fill": self.fill if self.tool in self.SHAPES else None,
                        "p0": (x, y), "p1": (x, y)}
        self.cur_items = self._items_for(self.cur)

    def _on_drag(self, e):
        if self._pick_cb is not None:
            return
        if self.mode == "view":
            self.cv.scan_dragto(e.x, e.y, gain=1)
            self._schedule_render()
            return
        x, y = self._img_xy(e)
        if self.mode == "crop":
            d = self._drag
            if d and d["kind"] == "crop_resize":
                self.crop_box = self._clamp_box(*self._resize(d["box0"], d["code"], x, y))
                self._draw_crop()
                return
            if self._crop_start is None:
                return
            sx, sy = self._crop_start
            self.crop_box = self._clamp_box(sx, sy, x, y)
            self._draw_crop()
            return
        if self.tool == "select":
            self._sel_drag(x, y)
            return
        if self.tool == "object":
            self._obj_drag(e, x, y)
            return
        self._on_motion(e)
        if self.cur is None:
            return
        if self.cur["kind"] == "pen":
            pts = self.cur["pts"]
            if abs(x - pts[-1][0]) + abs(y - pts[-1][1]) < 1.0 / max(self.scale, 0.01):
                return
            pts.append((x, y))
        else:
            if e.state & 0x0001:          # Shift: 정사각형·정원 / 45° 단위
                x, y = self._constrain(self.cur["kind"], self.cur["p0"], (x, y))
            self.cur["p1"] = (x, y)
        for it in self.cur_items:
            self.cv.delete(it)
        self.cur_items = self._items_for(self.cur)

    def _on_release(self, _e):
        if self.mode == "edit" and self.tool == "object":
            self._obj_release()
            return
        if self.mode == "edit" and self.tool == "select":
            d, self._drag = self._drag, None
            if d and d["kind"] in ("sel_new", "sel_resize") and self.sel_box is not None:
                x0, y0, x1, y1 = self.sel_box
                if x1 - x0 < 2 or y1 - y0 < 2:
                    self.sel_box = None
            self._draw_sel()
            self._draw_tools()
            return
        if self.mode == "crop":
            self._drag = None
            self._crop_start = None
            if self.crop_box is not None:
                x0, y0, x1, y1 = self.crop_box
                if x1 - x0 < 4 or y1 - y0 < 4:
                    self._clear_crop()
            self._draw_tools()
            return
        if self.mode != "edit" or self.cur is None:
            return
        op, items = self.cur, self.cur_items
        self.cur, self.cur_items = None, []
        if op["kind"] != "pen" and op["p0"] == op["p1"]:
            for it in items:
                self.cv.delete(it)
            return
        self.add_op(op, items)

    @staticmethod
    def _constrain(kind, p0, p1):
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        if kind in ImageViewer.SHAPES:
            m = max(abs(dx), abs(dy))
            return (p0[0] + (m if dx >= 0 else -m), p0[1] + (m if dy >= 0 else -m))
        ang = math.atan2(dy, dx)
        step = math.pi / 4
        a = round(ang / step) * step
        ln = math.hypot(dx, dy)
        return (p0[0] + ln * math.cos(a), p0[1] + ln * math.sin(a))

    # ---------- 그린 것(op) ----------
    def add_op(self, op, items=None):
        if items is None:
            items = self._items_for(op)
        self.shapes.append((op, items))
        self.actions.append(("shape",))
        self._draw_tools()
        self._update_status()

    def add_stroke(self, stroke, item=None):
        """(이전 버전 호환) (색, 굵기, 점 목록) 선 하나 추가."""
        col, wv, pts = stroke
        self.add_op({"kind": "pen", "color": col, "width": wv, "pts": list(pts)},
                    [item] if item is not None else None)

    @staticmethod
    def _arrow_parts(op):
        """직선/화살표 → (선 시작, 선 끝, [머리 삼각형 점 3개, ...]) — 이미지 좌표."""
        (x0, y0), (x1, y1) = op["p0"], op["p1"]
        k = op["kind"]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy) or 1.0
        ux, uy = dx / ln, dy / ln
        nx, ny = -uy, ux
        w = float(op["width"])
        L = max(10.0, w * 3.5)
        Hh = max(5.0, w * 1.8)
        heads_at = {"arrow_l": [0], "arrow_r": [1], "arrow_b": [0, 1]}.get(k, [])
        if heads_at and ln < L * 1.2 * len(heads_at):
            f = ln / (L * 1.2 * len(heads_at))
            L, Hh = L * f, Hh * f
        a, b = (x0, y0), (x1, y1)
        heads = []
        if 1 in heads_at:
            bx, by = x1 - ux * L, y1 - uy * L
            heads.append([(x1, y1), (bx + nx * Hh, by + ny * Hh), (bx - nx * Hh, by - ny * Hh)])
            b = (x1 - ux * L * 0.8, y1 - uy * L * 0.8)
        if 0 in heads_at:
            bx, by = x0 + ux * L, y0 + uy * L
            heads.append([(x0, y0), (bx + nx * Hh, by + ny * Hh), (bx - nx * Hh, by - ny * Hh)])
            a = (x0 + ux * L * 0.8, y0 + uy * L * 0.8)
        return a, b, heads

    @staticmethod
    def _tri_pts(p0, p1):
        x0, x1 = sorted((p0[0], p1[0]))
        y0, y1 = sorted((p0[1], p1[1]))
        return [((x0 + x1) / 2.0, y0), (x1, y1), (x0, y1)]

    def _items_for(self, op):
        cv, s = self.cv, self.scale
        col = op["color"]
        wv = max(1.0, op["width"] * s)
        k = op["kind"]
        tags = "stroke"
        if k == "pen":
            pts = op["pts"]
            if len(pts) == 1:
                pts = [pts[0], (pts[0][0] + 0.01, pts[0][1])]
            xy = [v * s for p in pts for v in p]
            return [cv.create_line(*xy, fill=col, width=wv, capstyle="round",
                                   joinstyle="round", tags=tags)]
        if k in ("line", "arrow_l", "arrow_r", "arrow_b"):
            a, b, heads = self._arrow_parts(op)
            items = [cv.create_line(a[0] * s, a[1] * s, b[0] * s, b[1] * s, fill=col,
                                    width=wv, capstyle="round" if k == "line" else "butt",
                                    tags=tags)]
            for hd in heads:
                items.append(cv.create_polygon(*[v * s for p in hd for v in p], fill=col,
                                               outline=col, tags=tags))
            return items
        (x0, y0), (x1, y1) = op["p0"], op["p1"]
        fill = op.get("fill") or ""
        if k == "rect":
            return [cv.create_rectangle(x0 * s, y0 * s, x1 * s, y1 * s, outline=col, width=wv,
                                        fill=fill, tags=tags)]
        if k == "oval":
            return [cv.create_oval(x0 * s, y0 * s, x1 * s, y1 * s, outline=col, width=wv,
                                   fill=fill, tags=tags)]
        if k == "tri":
            pts = self._tri_pts(op["p0"], op["p1"])
            return [cv.create_polygon(*[v * s for p in pts for v in p], outline=col,
                                      width=wv, fill=fill, joinstyle="miter", tags=tags)]
        return []

    def _redraw_shapes(self):
        self.cv.delete("stroke")
        self.shapes = [(op, self._items_for(op)) for op, _ in self.shapes]
        self._draw_obj_sel()

    def undo(self):
        if not self.actions:
            return
        a = self.actions.pop()
        if a[0] == "shape":
            if self.shapes:
                _op, items = self.shapes.pop()
                for it in items:
                    self.cv.delete(it)
        elif a[0] == "ops":                     # 객체 이동·크기·지우기·색 바꾸기 되돌리기
            self._clear_obj()
            self.cv.delete("stroke")
            self.shapes = [(op, self._items_for(op)) for op in a[1]]
        elif a[0] == "raster":                  # 선택 영역 지우기·옮기기·붙여넣기 되돌리기
            self._clear_obj()
            self.float_img = self.float_box = self.sel_box = None
            self.cv.delete("sel")
            self.cv.delete("stroke")
            self.img = a[1]
            self.shapes = [(op, self._items_for(op)) for op in a[2]]
            self._schedule_render()
        else:                                   # 자르기 되돌리기
            self._clear_obj()
            self.cv.delete("stroke")
            self.img = a[1]
            self.shapes = [(op, []) for op in a[2]]
            self._clear_crop()
            self.fit()
        self._draw_tools()
        self._update_status()

    # ---------- 자르기 ----------
    def _clamp_box(self, ax, ay, bx, by):
        W, H = self.img.size
        x0, x1 = sorted((ax, bx))
        y0, y1 = sorted((ay, by))
        x0, y0 = max(0, int(round(x0))), max(0, int(round(y0)))
        x1, y1 = min(W, int(round(x1))), min(H, int(round(y1)))
        return (x0, y0, x1, y1)

    def _clear_crop(self):
        self.crop_box = None
        self._crop_start = None
        try:
            self.cv.delete("crop")
        except tk.TclError:
            pass

    def _draw_crop(self):
        cv, s = self.cv, self.scale
        cv.delete("crop")
        if self.crop_box is None:
            return
        W, H = self.img.size
        x0, y0, x1, y1 = (v * s for v in self.crop_box)
        Ws, Hs = W * s, H * s
        if not IS_MAC:      # 잘려 나갈 바깥을 어둡게(macOS Tk 는 점무늬 채우기 미지원)
            for r in ((0, 0, Ws, y0), (0, y1, Ws, Hs), (0, y0, x0, y1), (x1, y0, Ws, y1)):
                if r[2] > r[0] and r[3] > r[1]:
                    cv.create_rectangle(*r, fill="black", outline="", stipple="gray50",
                                        tags="crop")
        cv.create_rectangle(x0, y0, x1, y1, outline="white", width=1, tags="crop")
        cv.create_rectangle(x0, y0, x1, y1, outline=MC["primary"], width=2, dash=(6, 4),
                            tags="crop")
        cw, ch = self.crop_box[2] - self.crop_box[0], self.crop_box[3] - self.crop_box[1]
        t_ = cv.create_text(x0 + 8, y0 + 6, text=f"{cw} x {ch}", anchor="nw", fill="white",
                            font=self.app.f_cap, tags="crop")
        bb = cv.bbox(t_)
        if bb:
            bg_ = cv.create_rectangle(bb[0] - 4, bb[1] - 2, bb[2] + 4, bb[3] + 2,
                                      fill="#333333", outline="", tags="crop")
            cv.tag_lower(bg_, t_)
        self._draw_handles(x0, y0, x1, y1, "crop")
        cv.tag_raise("crop")

    def set_crop(self, box):
        """자를 영역 지정(이미지 좌표) — 마우스 또는 자체 점검에서 호출."""
        self.mode = "crop"
        self.crop_box = self._clamp_box(*box)
        self._draw_crop()
        self._draw_tools()
        self._update_status()

    def apply_crop(self):
        self._commit_float()
        if self.mode != "crop" or self.crop_box is None:
            return False
        x0, y0, x1, y1 = self.crop_box
        if x1 - x0 < 4 or y1 - y0 < 4:
            return False
        prev_img = self.img
        prev_ops = self._ops_copy()
        self._clear_obj()
        self.img = self.rendered().crop((x0, y0, x1, y1))
        self.cv.delete("stroke")
        self.shapes = []
        self.actions.append(("crop", prev_img, prev_ops))
        self._clear_crop()
        self.mode = "view"
        self.fit()
        self._draw_tools()
        self._update_status()
        return True

    # ---------- 조절선·손잡이 ----------
    def _hit(self, box, e):
        """box(이미지 좌표)의 어느 곳을 가리키는지: 'n','se' 등 선·모서리 / 'in' 안 / None 밖."""
        if box is None:
            return None
        s = self.scale
        cx, cy = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        x0, y0, x1, y1 = (v * s for v in box)
        t = 7
        if not (x0 - t <= cx <= x1 + t and y0 - t <= cy <= y1 + t):
            return None
        v = "n" if abs(cy - y0) <= t else ("s" if abs(cy - y1) <= t else "")
        h = "w" if abs(cx - x0) <= t else ("e" if abs(cx - x1) <= t else "")
        return (v + h) or "in"

    @staticmethod
    def _resize(box0, code, x, y):
        x0, y0, x1, y1 = box0
        if code.endswith("w"):
            x0 = x
        if code.endswith("e"):
            x1 = x
        if code.startswith("n"):
            y0 = y
        if code.startswith("s"):
            y1 = y
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))

    def _draw_handles(self, x0, y0, x1, y1, tag):
        r = 4
        mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        for hx, hy in ((x0, y0), (mx, y0), (x1, y0), (x1, my), (x1, y1), (mx, y1),
                       (x0, y1), (x0, my)):
            self.cv.create_rectangle(hx - r, hy - r, hx + r, hy + r, fill="white",
                                     outline=MC["primary_hover"], width=1, tags=tag)

    # ---------- 객체 선택 도구(그린 것 고르기·옮기기·크기 조절·지우기) ----------
    LINES = ("line", "arrow_l", "arrow_r", "arrow_b")

    def _ops_copy(self):
        import copy
        return [copy.deepcopy(op) for op, _ in self.shapes]

    @staticmethod
    def _op_geom(op):
        """op 의 모양 상자(선 굵기 제외, 이미지 좌표)."""
        if op["kind"] == "pen":
            xs = [p[0] for p in op["pts"]]
            ys = [p[1] for p in op["pts"]]
        else:
            xs = [op["p0"][0], op["p1"][0]]
            ys = [op["p0"][1], op["p1"][1]]
        return (min(xs), min(ys), max(xs), max(ys))

    def _op_bbox(self, op):
        """보이는 범위(선 굵기·화살표 머리 포함)."""
        x0, y0, x1, y1 = self._op_geom(op)
        r = float(op["width"]) / 2.0 + 2
        if op["kind"] in self.LINES and op["kind"] != "line":
            r = max(r, float(op["width"]) * 1.8 + 6)
        return (x0 - r, y0 - r, x1 + r, y1 + r)

    @staticmethod
    def _seg_dist(px, py, ax, ay, bx, by):
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0.0 if L <= 1e-12 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
        return math.hypot(px - (ax + t * dx), py - (ay + t * dy))

    @staticmethod
    def _in_poly(x, y, pts):
        inside = False
        n = len(pts)
        for i in range(n):
            (ax, ay), (bx, by) = pts[i], pts[(i + 1) % n]
            if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / ((by - ay) or 1e-12) + ax:
                inside = not inside
        return inside

    def _op_hit(self, op, x, y):
        """(x, y)(이미지 좌표)가 그 그린 것 위인지 — 선은 선 가까이, 채운 도형은 안쪽도."""
        tol = float(op["width"]) / 2.0 + 5.0 / max(self.scale, 0.05)
        k = op["kind"]
        if k == "pen":
            pts = op["pts"]
            if len(pts) == 1:
                return math.hypot(x - pts[0][0], y - pts[0][1]) <= tol
            return any(self._seg_dist(x, y, *pts[i], *pts[i + 1]) <= tol
                       for i in range(len(pts) - 1))
        if k in self.LINES:
            if k != "line":
                tol += float(op["width"])
            return self._seg_dist(x, y, *op["p0"], *op["p1"]) <= tol
        x0, y0, x1, y1 = self._op_geom(op)
        filled = bool(op.get("fill"))
        if k == "oval":
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            rx, ry = max((x1 - x0) / 2.0, 1e-6), max((y1 - y0) / 2.0, 1e-6)
            d = math.hypot((x - cx) / rx, (y - cy) / ry)
            if filled and d <= 1.0:
                return True
            return abs(d - 1.0) * min(rx, ry) <= tol
        if k == "tri":
            pts = self._tri_pts((x0, y0), (x1, y1))
        else:
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if filled and self._in_poly(x, y, pts):
            return True
        return any(self._seg_dist(x, y, *pts[i], *pts[(i + 1) % len(pts)]) <= tol
                   for i in range(len(pts)))

    def _op_at(self, x, y):
        """그 위치의 맨 위(나중에 그린) 객체."""
        for op, _items in reversed(self.shapes):
            if self._op_hit(op, x, y):
                return op
        return None

    def _osel_has(self, op):
        return any(o is op for o in self.obj_sel)

    def _group_box(self):
        if not self.obj_sel:
            return None
        bs = [self._op_geom(op) for op in self.obj_sel]
        return (min(b[0] for b in bs), min(b[1] for b in bs),
                max(b[2] for b in bs), max(b[3] for b in bs))

    def _single_line(self):
        return len(self.obj_sel) == 1 and self.obj_sel[0]["kind"] in self.LINES

    def _end_at(self, e):
        """선 하나만 골랐을 때 끝점 손잡이 위인지: 'p0' / 'p1' / None."""
        if not self._single_line():
            return None
        op, s = self.obj_sel[0], self.scale
        cx, cy = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        for k in ("p1", "p0"):
            if math.hypot(cx - op[k][0] * s, cy - op[k][1] * s) <= 8:
                return k
        return None

    def _box_code(self, e):
        """여러 개/도형 선택 상자의 손잡이 위치(선 하나일 때는 끝점만)."""
        if not self.obj_sel or self._single_line():
            return None
        # 테두리 전체가 아니라 손잡이(8개) 위에서만 — 테두리에 걸친 객체도 고를 수 있게
        s = self.scale
        x0, y0, x1, y1 = (v * s for v in self._group_box())
        mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        cx, cy = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        for code, hx, hy in (("nw", x0, y0), ("ne", x1, y0), ("se", x1, y1), ("sw", x0, y1),
                             ("n", mx, y0), ("e", x1, my), ("s", mx, y1), ("w", x0, my)):
            if abs(cx - hx) <= 7 and abs(cy - hy) <= 7:
                return code
        return None

    def _obj_cursor(self, e):
        if self._end_at(e):
            return "crosshair"
        code = self._box_code(e)
        if code:
            return self.CURSORS.get(code, "arrow")
        x, y = self._img_xy(e)
        return "fleur" if self._op_at(x, y) is not None else "arrow"

    def _clear_obj(self):
        self.obj_sel = []
        if self._drag and str(self._drag.get("kind", "")).startswith("obj"):
            self._drag = None
        try:
            self.cv.delete("osel")
        except tk.TclError:
            pass

    def _obj_press(self, e, x, y):
        import copy
        ctrl = bool(e.state & 0x0004) or (IS_MAC and bool(e.state & 0x0008))
        shift = bool(e.state & 0x0001)
        before = self._ops_copy()
        end = self._end_at(e)
        if end:
            self._drag = {"kind": "obj_end", "end": end, "before": before, "moved": False}
            return
        code = self._box_code(e)
        if code:
            self._drag = {"kind": "obj_resize", "code": code, "box0": self._group_box(),
                          "orig": [(op, copy.deepcopy(op)) for op in self.obj_sel],
                          "before": before, "moved": False}
            return
        op = self._op_at(x, y)
        if op is None and not (ctrl or shift) and self.obj_sel \
                and self._hit(self._group_box(), e) == "in":
            pass                                   # 고른 상자 안의 빈 곳 → 함께 옮기기
        elif op is None:                           # 빈 곳 → 끌어서 여러 개 고르기
            if not (ctrl or shift):
                self.obj_sel = []
            self._drag = {"kind": "obj_marquee", "start": (x, y), "cur": (x, y),
                          "base": list(self.obj_sel)}
            self._draw_obj_sel()
            self._draw_tools()
            return
        elif shift:                                # Shift: 추가 · 제외
            if self._osel_has(op):
                self.obj_sel = [o for o in self.obj_sel if o is not op]
                self._drag = None
                self._draw_obj_sel()
                self._draw_tools()
                return
            self.obj_sel.append(op)
        elif ctrl:                                 # Ctrl(Cmd): 추가만
            if not self._osel_has(op):
                self.obj_sel.append(op)
        elif not self._osel_has(op):
            self.obj_sel = [op]
        self._drag = {"kind": "obj_move", "start": (x, y),
                      "orig": [(o, copy.deepcopy(o)) for o in self.obj_sel],
                      "before": before, "moved": False}
        self._sync_style()
        self._draw_obj_sel()
        self._draw_tools()

    @staticmethod
    def _op_apply(op, orig, f):
        if op["kind"] == "pen":
            op["pts"] = [f(*p) for p in orig["pts"]]
        else:
            op["p0"] = f(*orig["p0"])
            op["p1"] = f(*orig["p1"])

    def _obj_drag(self, e, x, y):
        d = self._drag
        if not d:
            return
        k = d["kind"]
        if k == "obj_marquee":
            d["cur"] = (x, y)
            self._draw_obj_sel()
            return
        if k == "obj_move":
            dx, dy = x - d["start"][0], y - d["start"][1]
            for op, orig in d["orig"]:
                self._op_apply(op, orig, lambda px, py: (px + dx, py + dy))
            d["moved"] = d["moved"] or abs(dx) + abs(dy) > 0
        elif k == "obj_end":
            op = self.obj_sel[0]
            other = op["p0" if d["end"] == "p1" else "p1"]
            if e.state & 0x0001:                   # Shift: 45° 단위
                x, y = self._constrain(op["kind"], other, (x, y))
            op[d["end"]] = (x, y)
            d["moved"] = True
        elif k == "obj_resize":
            bx0, by0, bx1, by1 = d["box0"]
            w0, h0 = bx1 - bx0, by1 - by0
            code = d["code"]
            keep = len(code) == 2 and (len(d["orig"]) > 1 or bool(e.state & 0x0001))
            if keep and w0 >= 1 and h0 >= 1:       # 여러 개(또는 Shift): 비율 유지
                sxd = 1 if "e" in code else -1
                syd = 1 if code[0] == "s" else -1
                ax = bx0 if sxd > 0 else bx1
                ay = by0 if syd > 0 else by1
                k_ = max((x - ax) * sxd / w0, (y - ay) * syd / h0, 0.02)
                nx0 = ax if sxd > 0 else ax - w0 * k_
                ny0 = ay if syd > 0 else ay - h0 * k_
                nb = (nx0, ny0, nx0 + w0 * k_, ny0 + h0 * k_)
            else:
                nb = self._resize(d["box0"], code, x, y)
            sx = (nb[2] - nb[0]) / w0 if w0 >= 1 else 1.0
            sy = (nb[3] - nb[1]) / h0 if h0 >= 1 else 1.0
            ox = nb[0] if w0 >= 1 else bx0
            oy = nb[1] if h0 >= 1 else by0
            for op, orig in d["orig"]:
                self._op_apply(op, orig, lambda px, py: (ox + (px - bx0) * sx,
                                                         oy + (py - by0) * sy))
            d["moved"] = True
        self._redraw_shapes()

    def _obj_release(self):
        d, self._drag = self._drag, None
        if not d:
            return
        if d["kind"] == "obj_marquee":
            (ax, ay), (bx, by) = d["start"], d["cur"]
            x0, x1 = sorted((ax, bx))
            y0, y1 = sorted((ay, by))
            sel = list(d["base"])
            if x1 - x0 > 1 or y1 - y0 > 1:
                for op, _items in self.shapes:
                    gx0, gy0, gx1, gy1 = self._op_geom(op)
                    if gx0 >= x0 and gy0 >= y0 and gx1 <= x1 and gy1 <= y1 \
                            and not any(o is op for o in sel):
                        sel.append(op)
            self.obj_sel = sel
            self._sync_style()
        elif d.get("moved"):
            self.actions.append(("ops", d["before"]))
            self._update_status()
        self._draw_obj_sel()
        self._draw_tools()

    def _sync_style(self):
        """객체 하나를 고르면 왼쪽 선 색·면 색·굵기 표시를 그 객체 값으로."""
        if len(self.obj_sel) == 1:
            op = self.obj_sel[0]
            self.color = op.get("color") or self.color
            self.width = int(round(op.get("width") or self.width))
            if op["kind"] in self.SHAPES:
                self.fill = op.get("fill")

    def _draw_obj_sel(self):
        cv, s = self.cv, self.scale
        try:
            cv.delete("osel")
        except tk.TclError:
            return
        d = self._drag or {}
        if d.get("kind") == "obj_marquee":
            (ax, ay), (bx, by) = d["start"], d["cur"]
            cv.create_rectangle(ax * s, ay * s, bx * s, by * s, outline=MC["primary"],
                                width=1, dash=(4, 3), tags="osel")
        if self.obj_sel:
            many = len(self.obj_sel) > 1
            for op in self.obj_sel:                # 고른 것마다 얇은 점선 상자
                x0, y0, x1, y1 = (v * s for v in self._op_bbox(op))
                cv.create_rectangle(x0, y0, x1, y1, outline=MC["primary"], width=1,
                                    dash=(2, 2) if many else (4, 3), tags="osel")
            if self._single_line():                # 선 하나: 끝점 손잡이
                op = self.obj_sel[0]
                for k in ("p0", "p1"):
                    px, py = op[k][0] * s, op[k][1] * s
                    cv.create_oval(px - 5, py - 5, px + 5, py + 5, fill="white",
                                   outline=MC["primary_hover"], width=2, tags="osel")
            else:
                x0, y0, x1, y1 = (v * s for v in self._group_box())
                if many:
                    cv.create_rectangle(x0, y0, x1, y1, outline="#202020", width=1,
                                        dash=(4, 3), tags="osel")
                self._draw_handles(x0, y0, x1, y1, "osel")
        cv.tag_raise("osel")
        cv.tag_raise("nav")

    def obj_select(self, indices, add=False):
        """그린 것 고르기(순서 번호) — 자체 점검·자동화용."""
        self.set_tool("object")
        ops = [op for op, _ in self.shapes]
        pick = [ops[i] for i in indices if 0 <= i < len(ops)]
        sel = list(self.obj_sel) if add else []
        for o in pick:
            if not any(x is o for x in sel):
                sel.append(o)
        self.obj_sel = sel
        self._sync_style()
        self._draw_obj_sel()
        self._draw_tools()

    def obj_select_all(self):
        if self.mode != "edit" or self.tool != "object":
            return False
        self.obj_sel = [op for op, _ in self.shapes]
        self._draw_obj_sel()
        self._draw_tools()
        return True

    def obj_delete(self):
        if not self.obj_sel:
            return False
        before = self._ops_copy()
        keep = []
        for op, items in self.shapes:
            if self._osel_has(op):
                for it in items:
                    self.cv.delete(it)
            else:
                keep.append((op, items))
        self.shapes = keep
        self.actions.append(("ops", before))
        self._clear_obj()
        self._draw_tools()
        self._update_status()
        return True

    def _obj_style(self, **kw):
        """고른 객체의 선 색·면 색·굵기를 바꾼다(되돌리기 가능)."""
        if not (self.mode == "edit" and self.tool == "object" and self.obj_sel):
            return
        before = self._ops_copy()
        changed = False
        for op in self.obj_sel:
            for k, v in kw.items():
                if k == "fill" and op["kind"] not in self.SHAPES:
                    continue
                if op.get(k) != v:
                    op[k] = v
                    changed = True
        if changed:
            self.actions.append(("ops", before))
            self._redraw_shapes()
            self._update_status()

    # ---------- 선택 도구 ----------
    def _clear_sel(self):
        self.sel_box = None
        self._drag = None
        try:
            self.cv.delete("sel")
        except tk.TclError:
            pass

    def _sel_press(self, e, x, y):
        if self.float_img is not None:
            code = self._hit(self.float_box, e)
            if code == "in":
                self._drag = {"kind": "float_move", "start": (x, y), "box0": self.float_box}
                return
            if code:
                self._drag = {"kind": "float_resize", "code": code, "box0": self.float_box}
                return
            self._commit_float()                       # 바깥을 누르면 내려놓기
        elif self.sel_box is not None:
            code = self._hit(self.sel_box, e)
            if code == "in":                           # 잡고 끌면 잘라서 옮기기
                self._lift()
                self._drag = {"kind": "float_move", "start": (x, y), "box0": self.float_box}
                return
            if code:
                self._drag = {"kind": "sel_resize", "code": code, "box0": self.sel_box}
                return
        self.sel_box = None
        self._drag = {"kind": "sel_new", "start": (x, y)}
        self._draw_sel()

    def _sel_drag(self, x, y):
        d = self._drag
        if not d:
            return
        k = d["kind"]
        if k == "sel_new":
            self.sel_box = self._clamp_box(d["start"][0], d["start"][1], x, y)
        elif k == "sel_resize":
            self.sel_box = self._clamp_box(*self._resize(d["box0"], d["code"], x, y))
        elif k == "float_move":
            dx, dy = x - d["start"][0], y - d["start"][1]
            b = d["box0"]
            self.float_box = (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)
        elif k == "float_resize":
            b = self._resize(d["box0"], d["code"], x, y)
            if b[2] - b[0] >= 2 and b[3] - b[1] >= 2:
                self.float_box = b
        self._draw_sel()

    def _flatten_for_edit(self, box=None):
        """되돌리기 지점을 남긴 뒤 고칠 새 바탕(PIL)을 돌려준다. box(이미지 좌표)에 걸친
        그린 것만 바탕에 넣고, 나머지는 계속 객체로 남겨 둔다(객체 선택 도구로 고칠 수 있게)."""
        from PIL import ImageDraw
        self.actions.append(("raster", self.img, self._ops_copy()))
        base = self.img.copy()
        if box is None:
            return base
        bx0, by0, bx1, by1 = box
        d = ImageDraw.Draw(base)
        keep = []
        for op, items in self.shapes:
            x0, y0, x1, y1 = self._op_bbox(op)
            if x1 >= bx0 and x0 <= bx1 and y1 >= by0 and y0 <= by1:
                self._draw_op(d, op)
                for it in items:
                    self.cv.delete(it)
            else:
                keep.append((op, items))
        self.shapes = keep
        self._clear_obj()
        return base

    def _lift(self):
        """선택 영역을 잘라 떠 있는 조각으로 — 원래 자리는 바탕색(흰색)."""
        x0, y0, x1, y1 = self.sel_box
        base = self._flatten_for_edit(self.sel_box)
        self.float_img = base.crop((x0, y0, x1, y1))
        base.paste(self.BG, (x0, y0, x1, y1))
        self.img = base
        self.float_box = (float(x0), float(y0), float(x1), float(y1))
        self.sel_box = None
        self._schedule_render()
        self._draw_tools()
        self._update_status()

    def _float_sized(self):
        x0, y0, x1, y1 = self.float_box
        w, h = max(1, int(round(x1 - x0))), max(1, int(round(y1 - y0)))
        im = self.float_img
        return im if im.size == (w, h) else im.resize((w, h), Image.LANCZOS)

    def _commit_float(self):
        """떠 있는 조각을 지금 자리에 내려놓는다(되돌리기는 잘라 내기/붙여넣기 전으로)."""
        if self.float_img is None:
            return
        im = self._float_sized()
        x0, y0 = int(round(self.float_box[0])), int(round(self.float_box[1]))
        base = self.img.copy()
        if im.mode == "RGBA":
            base.paste(im.convert("RGB"), (x0, y0), im)
        else:
            base.paste(im.convert("RGB"), (x0, y0))
        self.img = base
        self.float_img = self.float_box = None
        self.sel_box = None
        try:
            self.cv.delete("sel")
        except tk.TclError:
            pass
        self._schedule_render()

    def _draw_sel(self):
        cv, s = self.cv, self.scale
        try:
            cv.delete("sel")
        except tk.TclError:
            return
        floating = self.float_img is not None
        box = self.float_box if floating else self.sel_box
        if box is None:
            return
        x0, y0, x1, y1 = (v * s for v in box)
        if floating:                          # 보이는 부분만 크기에 맞춰 그림
            vx0, vy0 = cv.canvasx(0), cv.canvasy(0)
            ix0, iy0 = max(x0, vx0), max(y0, vy0)
            ix1 = min(x1, vx0 + cv.winfo_width())
            iy1 = min(y1, vy0 + cv.winfo_height())
            if ix1 - ix0 >= 1 and iy1 - iy0 >= 1:
                fw, fh = self.float_img.size
                kx, ky = fw / max(1e-6, x1 - x0), fh / max(1e-6, y1 - y0)
                part = self.float_img.resize(
                    (max(1, int(ix1 - ix0)), max(1, int(iy1 - iy0))), Image.BILINEAR,
                    box=((ix0 - x0) * kx, (iy0 - y0) * ky, (ix1 - x0) * kx,
                         (iy1 - y0) * ky))
                self._fphoto = ImageTk.PhotoImage(part)
                cv.create_image(ix0, iy0, image=self._fphoto, anchor="nw", tags="sel")
        cv.create_rectangle(x0, y0, x1, y1, outline="white", width=1, tags="sel")
        cv.create_rectangle(x0, y0, x1, y1, outline="#202020", width=1, dash=(4, 3),
                            tags="sel")
        self._draw_handles(x0, y0, x1, y1, "sel")
        cv.tag_raise("sel")
        cv.tag_raise("nav")

    def set_selection(self, box):
        """선택 영역 지정(이미지 좌표) — 자체 점검에서 사용."""
        self.set_tool("select")
        self.sel_box = self._clamp_box(*box)
        self._draw_sel()
        self._draw_tools()

    def _sel_image(self):
        if self.float_img is not None:
            return self._float_sized()
        if self.sel_box is not None:
            return self.rendered().crop(self.sel_box)
        return None

    def sel_copy(self):
        if self.mode != "edit" or self.tool != "select":
            return False
        im = self._sel_image()
        if im is None:
            return False
        ok = copy_ndarray_to_clipboard(np.ascontiguousarray(
            np.array(im.convert("RGB"))[:, :, ::-1]))
        if ok:
            self.status.configure(text=self.t("viewer_copied"))
        return ok

    def sel_delete(self):
        if self.mode == "edit" and self.tool == "object":
            return self.obj_delete()
        if self.mode != "edit" or self.tool != "select":
            return False
        if self.float_img is not None:        # 떠 있는 조각 버리기(원래 자리는 이미 흰색)
            self.float_img = self.float_box = None
            self.cv.delete("sel")
        elif self.sel_box is not None:
            x0, y0, x1, y1 = self.sel_box
            base = self._flatten_for_edit(self.sel_box)
            base.paste(self.BG, (x0, y0, x1, y1))
            self.img = base
            self.sel_box = None
            self.cv.delete("sel")
            self._schedule_render()
        else:
            return False
        self._draw_tools()
        self._update_status()
        return True

    def sel_cut(self):
        if self._sel_image() is None or self.mode != "edit" or self.tool != "select":
            return False
        self.sel_copy()                       # 클립보드에 복사 + 바탕색으로 채움
        return self.sel_delete()

    def paste_clipboard(self):
        try:
            from PIL import ImageGrab
            data = ImageGrab.grabclipboard()
        except Exception:
            data = None
        if isinstance(data, list):            # 파일을 복사한 경우: 첫 이미지 파일
            for f in data:
                try:
                    with Image.open(f) as im:
                        data = im.copy()
                    break
                except Exception:
                    continue
        if not isinstance(data, Image.Image):
            self.status.configure(text=self.t("viewer_paste_none"))
            return False
        im = data.convert("RGBA") if data.mode in ("RGBA", "LA", "P", "PA") else \
            data.convert("RGB")
        self.paste_image(im)
        return True

    def paste_image(self, im):
        """이미지를 붙여 넣기 — 선택 도구로 바뀌고 떠 있는 조각이 되어 옮길 수 있다."""
        self.set_tool("select")
        self._clear_sel()
        self.img = self._flatten_for_edit()
        s = self.scale
        W, H = self.img.size
        w, h = im.size
        x0 = max(0.0, self.cv.canvasx(0) / s) + 16 / s
        y0 = max(0.0, self.cv.canvasy(0) / s) + 16 / s
        x0 = max(0.0, min(x0, W - w))
        y0 = max(0.0, min(y0, H - h))
        self.float_img = im
        self.float_box = (x0, y0, x0 + w, y0 + h)
        self._draw_sel()
        self._draw_tools()
        self._update_status()

    def _context_menu(self, e):
        if self.mode != "edit" or self.tool != "select":
            return
        has = self.float_img is not None or self.sel_box is not None
        st = "normal" if has else "disabled"
        mod = "Cmd" if IS_MAC else "Ctrl"
        m = tk.Menu(self.top, tearoff=0)
        m.add_command(label=self.t("viewer_copy"), accelerator=f"{mod}+C",
                      command=self.sel_copy, state=st)
        m.add_command(label=self.t("viewer_cut"), accelerator=f"{mod}+X",
                      command=self.sel_cut, state=st)
        m.add_command(label=self.t("viewer_delete"), accelerator="Delete",
                      command=self.sel_delete, state=st)
        m.add_separator()
        m.add_command(label=self.t("viewer_paste"), accelerator=f"{mod}+V",
                      command=self.paste_clipboard)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    # ---------- 이전/다음 이미지 ----------
    def _siblings(self):
        """같은 폴더의 PNG 목록(메인 목록과 같은 최신순)과 지금 파일의 위치."""
        cur = os.path.normcase(os.path.abspath(self.path))
        d = os.path.dirname(cur)
        try:
            files = [os.path.normcase(os.path.join(d, f)) for f in os.listdir(d)
                     if f.lower().endswith(".png")]
        except OSError:
            files = []

        def mt(f):
            try:
                return os.path.getmtime(f)
            except OSError:
                return 0
        files.sort(key=mt, reverse=True)
        if cur not in files:
            files.insert(0, cur)
        return files, files.index(cur)

    def _nav_at(self, e):
        if self.mode != "view" or not self._nav_on:
            return None
        cx, cy = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        for it in self.cv.find_overlapping(cx, cy, cx, cy):
            tags = self.cv.gettags(it)
            if "nav_prev" in tags:
                return -1
            if "nav_next" in tags:
                return 1
        return None

    def _draw_nav(self):
        cv = self.cv
        try:
            cv.delete("nav")
        except tk.TclError:
            return
        if not self._nav_on or self.mode != "view" or self._pick_cb is not None:
            return
        files, i = self._nav_list or self._siblings()
        vw, vh = cv.winfo_width(), cv.winfo_height()
        ox, oy = cv.canvasx(0), cv.canvasy(0)
        r = 22
        cy = oy + vh / 2.0
        for step, cx, tag in ((-1, ox + 18 + r, "nav_prev"), (1, ox + vw - 18 - r, "nav_next")):
            if not 0 <= i + step < len(files):
                continue
            hot = (self._nav_hot == step)
            cv.create_oval(cx - r, cy - r, cx + r, cy + r,
                           fill="#E1F5FE" if hot else "white",
                           outline=MC["primary"] if hot else "#BDBDBD", width=1,
                           tags=("nav", tag))
            k = -step
            cv.create_line(cx + 4 * k, cy - 9, cx - 5 * k, cy, cx + 4 * k, cy + 9,
                           fill=MC["primary_hover"] if hot else "#333333", width=3,
                           capstyle="round", joinstyle="round", tags=("nav", tag))
        t_ = cv.create_text(ox + vw / 2.0, oy + vh - 20, text=f"{i + 1}/{len(files)}",
                            fill="white", font=self.app.f_cap, tags="nav")
        bb = cv.bbox(t_)
        if bb:
            pill = cv.create_polygon(
                _round_rect_points(bb[0] - 10, bb[1] - 3, bb[2] + 10, bb[3] + 3,
                                   (bb[3] - bb[1] + 6) / 2.0),
                smooth=True, splinesteps=12, fill="#333333", outline="#333333", tags="nav")
            cv.tag_lower(pill, t_)
        cv.tag_raise("nav")

    def nav(self, step):
        """이전(-1)/다음(+1) 이미지로 — 저장하지 않은 편집이 있으면 먼저 묻는다."""
        files, i = self._siblings()
        j = i + step
        if not 0 <= j < len(files):
            return False
        if not self._confirm_leave():
            return False
        return self.load(files[j])

    def load(self, path):
        try:
            with Image.open(path) as im:
                img = im.convert("RGB")
        except Exception:
            self.status.configure(text=self.t("viewer_open_fail"))
            return False
        old = self.path
        self.path = path
        self.img = img
        self.cv.delete("stroke")
        self.shapes, self.actions, self.cur, self.cur_items = [], [], None, []
        self.obj_sel = []
        self.cv.delete("osel")
        self.float_img = self.float_box = None
        self._clear_sel()
        self._clear_crop()
        vs = getattr(self.app, "_viewers", None)     # 열린 창 목록도 새 파일로
        if isinstance(vs, dict):
            for k in [k for k, v in vs.items() if v is self]:
                vs.pop(k, None)
            vs[path] = self
        self._nav_list = self._siblings() if self._nav_on else None
        self.fit()
        self._draw_tools()
        self._update_status()
        self._draw_nav()
        _ = old
        return True

    # ---------- 색상 추출 ----------
    def start_eyedropper(self, cb):
        self._pick_cb = cb
        self._apply_cursor()
        self._update_status()

    def _eyedrop(self, e):
        x, y = self._img_xy(e)
        W, H = self.img.size
        cb = self._pick_cb
        self._pick_cb = None
        if 0 <= x < W and 0 <= y < H:
            cb(_rgb_hex(self.img.getpixel((int(x), int(y)))))
        self._draw_tools()
        self._update_status()

    # ---------- 저장 ----------
    def rendered(self):
        """바탕 이미지에 그린 것을 넣은 이미지(PIL)."""
        from PIL import ImageDraw
        out = self.img.copy()
        d = ImageDraw.Draw(out)
        for op, _items in self.shapes:
            self._draw_op(d, op)
        return out

    def _draw_op(self, d, op):
        col = op["color"]
        w = max(1, int(round(op["width"])))
        r = w / 2.0
        k = op["kind"]

        def cap(x, y):
            d.ellipse((x - r, y - r, x + r, y + r), fill=col)
        if k == "pen":
            pts = op["pts"]
            if len(pts) > 1:
                d.line(pts, fill=col, width=w, joint="curve")
            for x, y in (pts[0], pts[-1]):
                cap(x, y)
            return
        if k in ("line", "arrow_l", "arrow_r", "arrow_b"):
            a, b, heads = self._arrow_parts(op)
            d.line([a, b], fill=col, width=w)
            if k == "line":
                cap(*a)
                cap(*b)
            for hd in heads:
                d.polygon(hd, fill=col)
            return
        fill = op.get("fill")
        (x0, y0), (x1, y1) = op["p0"], op["p1"]
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        if k == "rect":
            if fill:
                d.rectangle((x0, y0, x1, y1), fill=fill)
            d.rectangle((x0 - r, y0 - r, x1 + r, y1 + r), outline=col, width=w)
        elif k == "oval":
            if fill:
                d.ellipse((x0, y0, x1, y1), fill=fill)
            d.ellipse((x0 - r, y0 - r, x1 + r, y1 + r), outline=col, width=w)
        elif k == "tri":
            pts = self._tri_pts((x0, y0), (x1, y1))
            if fill:
                d.polygon(pts, fill=fill)
            d.line(pts + [pts[0], pts[1]], fill=col, width=w, joint="curve")

    def _write(self, path):
        self._commit_float()
        try:
            img = self.rendered()
            img.save(path, "PNG")
        except Exception:
            messagebox.showwarning(self.t("info_title"), self.t("viewer_save_fail"),
                                   parent=self.top)
            return False
        if os.path.abspath(path) == os.path.abspath(self.path):
            self.img = img
            self.cv.delete("stroke")
            self.shapes = []
            self.actions = []
            self._clear_obj()
            self._schedule_render()
        self._draw_tools()
        self._update_status()
        self.status.configure(text=self.t("viewer_saved_fmt", name=os.path.basename(path)))
        if self.on_saved:
            try:
                self.on_saved(path)
            except Exception:
                pass
        return True

    def save(self):
        if not self.dirty:
            return True
        return self._write(self.path)

    def save_as(self):
        d, name = os.path.split(self.path)
        stem, _ext = os.path.splitext(name)
        p = filedialog.asksaveasfilename(parent=self.top, initialdir=d,
                                         initialfile=f"{stem}_edit.png",
                                         defaultextension=".png",
                                         filetypes=[("PNG", "*.png")])
        if p:
            self._write(p)

    def _confirm_leave(self):
        """저장하지 않은 편집이 있으면 저장할지 묻는다. 계속해도 되면 True."""
        self._commit_float()
        if self.dirty:
            r = messagebox.askyesnocancel(self.t("info_title"), self.t("viewer_unsaved"),
                                          parent=self.top)
            if r is None:
                return False
            if r and not self.save():
                return False
        return True

    def close(self):
        if not self._confirm_leave():
            return
        if self._render_job is not None:
            try:
                self.top.after_cancel(self._render_job)
            except Exception:
                pass
        self.top.destroy()
        if self.on_close:
            self.on_close(self)


# ==================================================================
# 메인 GUI
# ==================================================================
class App:
    def __init__(self):
        self.busy = False
        self._thumbs = []
        self.cfg = load_cfg()

        self.root = tk.Tk()
        if IS_MAC:
            # Tk(macOS)는 72dpi 기준이라 pt 글꼴이 작게 보임 → Windows(96dpi)와 같은 크기로
            try:
                self.root.tk.call("tk", "scaling", 96.0 / 72.0)
            except Exception:
                pass
        self.root.geometry(f"{560 + self._ai_width()}x760")
        self.root.minsize(520 + self._ai_width(), 680)
        self.root.configure(bg=MC["bg"])
        try:
            ico = resource_path("icon.ico")
            if os.path.isfile(ico):
                self.root.iconbitmap(ico)
        except Exception:
            pass

        # ----- Clean Material UI 폰트/스타일 -----
        fam = pick_font_family()
        self.f_title = (fam, -16, "bold")   # Panel Title 16px Bold
        self.f_text = (fam, -14)            # 본문/리스트 14px
        self.f_bold = (fam, -14, "bold")
        self.f_cap = (fam, -12)             # 보조 12px
        self._setup_style()

        # 상태 변수 (언어 전환 시에도 유지)
        default_dir = self.cfg.get("save_dir") or default_save_dir()
        self.save_dir = tk.StringVar(value=default_dir)
        self.opt_scroll_top = tk.BooleanVar(value=bool(self.cfg.get("scroll_top", True)))
        self.opt_multi = tk.BooleanVar(value=bool(self.cfg.get("multi_monitor", True)))
        self.opt_hide = tk.BooleanVar(value=bool(self.cfg.get("hide_app", True)))
        self.opt_on_top = tk.BooleanVar(value=bool(self.cfg.get("on_top", False)))
        self.opt_sticky = tk.BooleanVar(value=bool(self.cfg.get("sticky", False)))
        self.opt_horiz = tk.BooleanVar(value=bool(self.cfg.get("horizontal", False)))
        self.opt_hide_mouse = tk.BooleanVar(value=bool(self.cfg.get("hide_mouse", True)))
        self.opt_auto_copy = tk.BooleanVar(value=bool(self.cfg.get("auto_copy", True)))
        self.opt_split_enabled = tk.BooleanVar(value=bool(self.cfg.get("split_enabled", False)))
        self.split_height_var = tk.StringVar(
            value=str(int(self.cfg.get("split_height", 4000) or 4000)))
        self.opt_expanded = tk.BooleanVar(value=bool(self.cfg.get("options_expanded", False)))
        self.opt_ai = tk.BooleanVar(value=bool((self.cfg.get("ai") or {}).get("enabled")))
        self.opt_tray = tk.BooleanVar(value=bool(self.cfg.get("tray", True)))
        self.opt_auto_update = tk.BooleanVar(value=bool(self.cfg.get("auto_update", True)))
        try:
            import autostart
            self.opt_autostart = tk.BooleanVar(value=autostart.is_enabled())
        except Exception:
            self.opt_autostart = tk.BooleanVar(value=False)
        self.tray = None
        self._tray_q = collections.deque()
        self._from_tray = False
        self._pending_update = None      # 받아 둔 설치 파일(종료할 때 설치)
        self._updating = False
        self._ai_cb = None          # AI 어시스턴트가 시작한 캡처의 완료 콜백
        self._ai_last = None        # 마지막으로 저장한 캡처 파일
        self.speed_idx = tk.IntVar(value=int(self.cfg.get("speed_idx", SPEED_DEFAULT_IDX)))
        self.opt_speed = tk.BooleanVar(value=speed_enabled(self.cfg))
        # 설정 창·설정 파일에서 바뀌어도 메인 화면 조절 막대를 다시 그림
        for _v in (self.speed_idx, self.split_height_var):
            _v.trace_add("write", lambda *a: self._refresh_adjust())
        self.status = tk.StringVar()
        self._update_info = None   # 사용 가능한 업데이트 정보
        self._busy_overlay = None  # 저장 중 '진행중' 오버레이

        self.hotkeys = self._load_hotkeys()
        self._hk_queue = collections.deque()
        self._starting = False
        self.hotkeys_mgr = HotkeyManager(self._hotkey_fire)

        # 주 앱(하나): 트레이·스케줄 담당. '새 창'으로 더 띄운 앱은 닫으면 끝난다.
        self.primary = instance.become_primary()
        self.schedule_engine = None
        self.root.report_callback_exception = self._on_exception

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.attributes("-topmost", self.opt_on_top.get())
        self.refresh_list()
        self._apply_hotkeys()
        if self.primary:
            self._start_primary()
        if "--tray" in sys.argv and self.tray is not None and self.tray.running:
            self.root.withdraw()             # 시작 시 실행: 트레이로 조용히
        if IS_MAC:
            try:      # Dock 아이콘을 누르면 창 다시 보이기
                self.root.createcommand("::tk::mac::ReopenApplication", self.show_main)
            except Exception:
                pass
        self._cfg_mtime = self._cfg_stamp()
        self.root.after(2000, self._watch_cfg)
        # 순환 쓰레기 수집이 작업 스레드에서 돌면 버려진 Tk 이미지를 그 스레드가 지우다가
        # 화면 스레드와 서로 기다리며 멈출 수 있다 → 수집은 화면 스레드에서만
        gc.disable()
        self.root.after(1000, self._pump_gc)
        self.root.after(200, self._pump_instance)
        self._set_new_window_menu()
        self._log("program", True, "app_start" if self.primary else "app_start_new",
                  ver=APP_VERSION)
        if self.primary:
            self._auto_check_update()
        if IS_MAC:
            self.root.after(50, self._pump_hotkeys)
        if IS_MAC and not os.environ.get("SCROLLCAPTURE_NO_PERM_PROMPT"):
            self.root.after(600, self._check_mac_permissions)

    # ---------- macOS 권한(화면 기록 / 손쉬운 사용) ----------
    def _check_mac_permissions(self):
        screen, ax = pm.permissions_status()
        if screen and ax:
            return
        pm.request_permissions()            # 시스템 권한 요청 창
        messagebox.showinfo(self.t("info_title"), self.t("mac_perm_msg"))
        pm.open_privacy_settings("ScreenCapture" if not screen
                                 else "Accessibility")

    # ---------- 번역 헬퍼 ----------
    def t(self, key, **kw):
        return tr(self.cfg.get("lang", "ko"), key, **kw)

    # ---------- Clean Material UI 스타일 ----------
    def _setup_style(self):
        C = MC
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure(".", background=C["bg"], foreground=C["text"],
                     font=self.f_text, focuscolor=C["bg"])
        st.configure("TFrame", background=C["bg"])
        st.configure("TLabel", background=C["bg"], foreground=C["text"])
        st.configure("Muted.TLabel", background=C["bg"], foreground=C["muted"],
                     font=self.f_cap)
        st.configure("Title.TLabel", background=C["bg"], foreground=C["text"],
                     font=self.f_title)
        st.configure("Primary.TLabel", background=C["bg"],
                     foreground=C["primary"], font=self.f_bold)
        # 패널(LabelFrame): 얇은 테두리 + 굵은 제목
        st.configure("TLabelframe", background=C["bg"], bordercolor="#EDEDED",
                     relief="solid", borderwidth=1, lightcolor="#EDEDED",
                     darkcolor="#EDEDED")
        st.configure("TLabelframe.Label", background=C["bg"],
                     foreground=C["text"], font=self.f_bold)
        # 체크박스
        st.configure("TCheckbutton", background=C["bg"], foreground=C["text"],
                     font=self.f_text)
        st.map("TCheckbutton",
               background=[("active", C["bg"])],
               foreground=[("disabled", C["muted"])])
        # Entry / Combobox
        st.configure("TEntry", fieldbackground=C["white"],
                     bordercolor=C["border"], foreground=C["text"],
                     insertcolor=C["text"], padding=4)
        st.configure("TCombobox", fieldbackground=C["white"],
                     background=C["white"], bordercolor=C["border"],
                     arrowcolor=C["muted"], foreground=C["text"], padding=3)
        st.map("TCombobox", fieldbackground=[("readonly", C["white"])],
               foreground=[("readonly", C["text"])])
        # Primary 버튼(파란 배경/흰 글자)
        st.configure("Primary.TButton", background=C["primary"],
                     foreground=C["white"], font=self.f_bold, borderwidth=0,
                     relief="flat", padding=(12, 5), focuscolor=C["primary"])
        st.map("Primary.TButton",
               background=[("active", C["primary_hover"]),
                           ("pressed", C["primary_hover"]),
                           ("disabled", C["disabled"])],
               foreground=[("disabled", "#F0F0F0")])
        # Secondary 버튼(흰 배경/회색 테두리)
        st.configure("Secondary.TButton", background=C["white"],
                     foreground=C["text"], bordercolor=C["border"],
                     borderwidth=1, relief="solid", font=self.f_cap,
                     padding=(8, 3), focuscolor=C["white"])
        st.map("Secondary.TButton",
               background=[("active", C["surface"]), ("pressed", C["surface"])],
               bordercolor=[("active", C["primary"])])
        # 경로(변경/열기) 전용 컴팩트 버튼 — 가로 폭 축소
        st.configure("Path.TButton", background=C["white"],
                     foreground=C["text"], bordercolor=C["border"],
                     borderwidth=1, relief="solid", font=self.f_cap,
                     padding=(2, 3), focuscolor=C["white"])
        st.map("Path.TButton",
               background=[("active", C["surface"]), ("pressed", C["surface"])],
               bordercolor=[("active", C["primary"])])
        # 캡처 아이콘 버튼(얇은 테두리 + 라운드 카드 이미지)
        st.configure("Icon.TButton", background=C["bg"], borderwidth=1,
                     bordercolor="#E5E5E5", relief="solid", padding=3,
                     lightcolor="#E5E5E5", darkcolor="#E5E5E5",
                     focuscolor=C["bg"])
        st.map("Icon.TButton",
               background=[("active", C["bg"]),
                           ("pressed", C["bg"]),
                           ("disabled", C["bg"])],
               bordercolor=[("active", C["primary"]), ("pressed", C["primary"])],
               lightcolor=[("active", C["primary"]), ("pressed", C["primary"])],
               darkcolor=[("active", C["primary"]), ("pressed", C["primary"])])
        # 얇은 스크롤바
        st.configure("Thin.Vertical.TScrollbar", troughcolor=C["surface"],
                     background=C["thumb"], bordercolor=C["surface"],
                     arrowcolor=C["surface"], arrowsize=12, gripcount=0,
                     lightcolor=C["thumb"], darkcolor=C["thumb"], relief="flat")
        st.map("Thin.Vertical.TScrollbar",
               background=[("active", C["thumb_hover"]),
                           ("pressed", C["thumb_hover"])])
        # 진행바
        st.configure("Material.Horizontal.TProgressbar",
                     troughcolor=C["surface"], background=C["primary"],
                     bordercolor=C["surface"], lightcolor=C["primary"],
                     darkcolor=C["primary"])
        # 스크롤 속도 슬라이더(가운데 선 없는 넓은 핸들)
        st.configure("Speed.Horizontal.TScale", background=C["bg"],
                     troughcolor=C["surface"], bordercolor=C["surface"],
                     lightcolor=C["primary"], darkcolor=C["primary"],
                     sliderlength=30, sliderthickness=18)
        st.map("Speed.Horizontal.TScale",
               background=[("active", C["primary_hover"])])
        self.style = st
        self._make_check_images()

    def _make_check_images(self):
        """머티리얼 체크박스(18px, 라운드 2px, 파란 채움 + 흰 체크)."""
        try:
            from PIL import ImageDraw
            C = MC
            ss = 4
            s = 18 * ss
            r = 2 * ss

            def mk(checked):
                img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
                d = ImageDraw.Draw(img)
                if checked:
                    d.rounded_rectangle([1, 1, s - 2, s - 2], radius=r,
                                        fill=C["primary"])
                    lw = max(2, int(s * 0.11))
                    d.line([s * 0.27, s * 0.52, s * 0.43, s * 0.68],
                           fill="white", width=lw)
                    d.line([s * 0.43, s * 0.68, s * 0.75, s * 0.30],
                           fill="white", width=lw)
                else:
                    d.rounded_rectangle([2, 2, s - 3, s - 3], radius=r,
                                        outline=C["muted"], width=2 * ss)
                return ImageTk.PhotoImage(img.resize((18, 18), Image.LANCZOS))

            self.img_check = mk(True)
            self.img_uncheck = mk(False)
            st = self.style
            st.element_create("mat.checkind", "image", self.img_uncheck,
                              ("selected", self.img_check),
                              ("!selected", "disabled", self.img_uncheck),
                              sticky="", width=24)
            st.layout("TCheckbutton", [
                ("Checkbutton.padding", {"sticky": "nswe", "children": [
                    ("mat.checkind", {"side": "left", "sticky": ""}),
                    ("Checkbutton.focus", {"side": "left", "sticky": "",
                                           "children": [
                        ("Checkbutton.label", {"sticky": "nswe"})]})]})])
            st.configure("TCheckbutton", background=C["bg"],
                         foreground=C["text"], font=self.f_text,
                         padding=(0, 1))
        except Exception:
            pass

    # ---------- AI 어시스턴트 ----------
    def _ai_width(self):
        try:
            on = self.opt_ai.get()
        except AttributeError:
            on = bool((self.cfg.get("ai") or {}).get("enabled"))
        if not on:
            return 0
        import ai_ui
        return ai_ui.CHAT_W

    def _make_chat(self):
        import ai_ui
        self.chat = ai_ui.ChatPanel(self.root, self)
        slaves = self.root.pack_slaves()
        kw = {"before": slaves[0]} if slaves else {}
        self.chat.pack(side="right", fill="y", **kw)

    def _toggle_ai(self):
        import ai_ui
        on = self.opt_ai.get()
        self._save_cfg()
        self.root.update_idletasks()
        w, h = self.root.winfo_width(), self.root.winfo_height()
        if on and getattr(self, "chat", None) is None:
            self.root.minsize(520 + ai_ui.CHAT_W, 680)
            self.root.geometry(f"{w + ai_ui.CHAT_W}x{h}")
            self._make_chat()
        elif not on and getattr(self, "chat", None) is not None:
            try:
                self.chat.popup.close()
                self.chat.destroy()
            except Exception:
                pass
            self.chat = None
            self.root.minsize(520, 680)
            self.root.geometry(f"{max(520, w - ai_ui.CHAT_W)}x{h}")

    def _open_ai_settings(self):
        import ai_ui

        def saved():
            if getattr(self, "chat", None) is not None:
                self.chat.refresh_state()
        ai_ui.AISettingsDialog(self, on_saved=saved)

    def ai_last_file(self):
        p = self._ai_last
        if p and os.path.isfile(p):
            return p
        try:     # 저장 폴더에서 가장 최근 파일
            d = self.save_dir.get()
            fs = [os.path.join(d, f) for f in os.listdir(d)
                  if f.lower().endswith((".png", ".jpg", ".jpeg"))]
            return max(fs, key=os.path.getmtime) if fs else None
        except OSError:
            return None

    def ai_files_added(self, paths):
        if paths:
            self._ai_last = paths[0]
            try:
                d = os.path.abspath(self.save_dir.get())
                if os.path.dirname(os.path.abspath(paths[0])) == d:
                    self._prepend_files(paths, None)
            except Exception:
                pass

    def ai_capture(self, kind, target, overrides, cb):
        """AI 어시스턴트/'/' 명령의 캡처. target: {'pick': region|window|display} 또는
        capture_api 대상(window/monitor/region/all). 끝나면 cb(결과 dict)."""
        if self.busy or self._starting:
            cb({"ok": False, "error": "busy"})
            return
        if "pick" in target:
            self._ai_cb = cb
            self._ai_req = {"overrides": overrides or {}}
            self.start_capture(f"{kind}_{target['pick']}")
            return

        def work():
            try:
                import capture_api as api
                if (kind == "shot" and target.get("window") not in (None, "")
                        and not target.get("content_only")):
                    # 가려진 창도 앞으로 가져오지 않고 그 창만 직접 캡처(안 되면 아래 방식)
                    h0, _i = api.find_window(target["window"])
                    img, _stale = api.window_image_fresh(h0)
                    if img is not None:
                        path = save_png(img, self.save_dir.get())

                        def fin():
                            self._ai_cb = cb
                            self._cap_kind = "shot"
                            self._hidden = False
                            self._done(path, False, img)
                        self.root.after(0, fin)
                        return
                region, h, _desc = api.resolve_target(target)
            except Exception as e:
                msg = getattr(e, "message", None) or str(e)
                self.root.after(0, lambda: cb({"ok": False, "error": msg}))
                return

            def go():
                self._ai_cb = cb
                self._ai_req = {"preset": (region, h), "overrides": overrides or {}}
                self.start_capture(f"{kind}_window" if h else f"{kind}_region")
            self.root.after(0, go)
        threading.Thread(target=work, daemon=True).start()

    def _ai_finish(self, res):
        cb, self._ai_cb = self._ai_cb, None
        if cb is not None:
            try:
                cb(res)
            except Exception:
                pass

    def _save_cfg(self):
        ai = dict(self.cfg.get("ai") or {})
        ai["enabled"] = bool(self.opt_ai.get())
        self.cfg["ai"] = ai
        old = dict(self.cfg)
        self.cfg.update({
            "scroll_top": self.opt_scroll_top.get(),
            "multi_monitor": self.opt_multi.get(),
            "hide_app": self.opt_hide.get(),
            "on_top": self.opt_on_top.get(),
            "sticky": self.opt_sticky.get(),
            "horizontal": bool(self.opt_horiz.get()),
            "hide_mouse": self.opt_hide_mouse.get(),
            "auto_copy": self.opt_auto_copy.get(),
            "split_enabled": self.opt_split_enabled.get(),
            "split_height": self._split_height(),
            "speed_idx": self.speed_idx.get(),
            "speed_enabled": bool(self.opt_speed.get()),
            "save_dir": self.save_dir.get(),
            "options_expanded": self.opt_expanded.get(),
            "tray": bool(self.opt_tray.get()),
            "auto_update": bool(self.opt_auto_update.get()),
        })
        save_cfg(self.cfg)
        self._own_save = self._cfg_stamp()
        for k, v in self.cfg.items():           # 바뀐 옵션만 로그에
            if k in old and old[k] != v and k not in ("ai", "options_expanded"):
                self._log("program", True, "option", name=k, value=v)

    def _split_height(self):
        try:
            v = int(str(self.split_height_var.get()).strip())
        except (TypeError, ValueError):
            v = 4000
        return max(SPLIT_MIN, min(SPLIT_MAX, v))

    def _validate_digits(self, proposed):
        return proposed == "" or proposed.isdigit()

    def _update_split_state(self):
        state = "normal" if self.opt_split_enabled.get() else "disabled"
        try:
            self.split_height_entry.config(state=state)
        except Exception:
            pass

    def _on_split_toggle(self):
        self._update_split_state()
        self._layout_adjust()
        self._save_cfg()

    def _on_speed_toggle(self):
        self._layout_adjust()
        self._save_cfg()

    def _capture_speed(self):
        return self._speed() if self.opt_speed.get() else 1.0

    # ---------- 옵션 아이콘 아래 조절 막대(스크롤 속도 · 높이 분할) ----------
    def _build_adjust(self, parent):
        self.adj = tk.Frame(parent, bg=MC["bg"])
        self.adj.columnconfigure(0, weight=1, uniform="adj")
        self.adj.columnconfigure(1, weight=1, uniform="adj")
        n = len(SPEED_VALUES)

        def set_speed(v):
            self.speed_idx.set(SPEED_VALUES.index(v))
            self._update_speed_label()

        self.speed_tick = TickSlider(
            self.adj, self.t("lbl_speed"), SPEED_VALUES, SPEED_VALUES,
            get=lambda: SPEED_VALUES[max(0, min(n - 1, self.speed_idx.get()))],
            set_=set_speed, fmt=lambda v: "%gx" % v, on_commit=self._save_cfg)
        self.split_tick = TickSlider(
            self.adj, self.t("lbl_split"), SPLIT_TICKS, SPLIT_VALUES,
            get=self._split_height, set_=lambda v: self.split_height_var.set(str(v)),
            fmt=lambda v: f"{v:,}", on_commit=self._save_cfg, show_value=True, handle_w=40)
        self._layout_adjust()

    def _layout_adjust(self):
        """켜진 조절 막대만 보이기 — 하나면 전체 폭, 둘이면 반씩."""
        adj = getattr(self, "adj", None)
        if adj is None:
            return
        try:
            shown = [w for on, w in ((self.opt_speed.get(), self.speed_tick),
                                     (self.opt_split_enabled.get(), self.split_tick)) if on]
            for w in (self.speed_tick, self.split_tick):
                w.grid_forget()
            if not shown:
                adj.pack_forget()
                return
            if not adj.winfo_ismapped():
                adj.pack(fill="x", pady=(10, 0))
            if len(shown) == 1:
                shown[0].grid(row=0, column=0, columnspan=2, sticky="ew", padx=2)
            else:
                shown[0].grid(row=0, column=0, sticky="ew", padx=(2, 10))
                shown[1].grid(row=0, column=1, sticky="ew", padx=(10, 2))
        except tk.TclError:
            pass

    def _refresh_adjust(self):
        for name in ("speed_tick", "split_tick"):
            w = getattr(self, name, None)
            if w is not None:
                try:
                    w.refresh()
                except tk.TclError:
                    pass

    def _on_split_height_focusout(self, event=None):
        self.split_height_var.set(str(self._split_height()))
        self._save_cfg()

    def _toggle_topmost(self):
        self.root.attributes("-topmost", self.opt_on_top.get())
        self._save_cfg()

    # ---------- 옵션 영역 더보기/숨기기 ----------
    def _toggle_options(self):
        self.opt_expanded.set(not self.opt_expanded.get())
        self._apply_options_expanded()
        self._save_cfg()

    def _apply_options_expanded(self):
        if not getattr(self, "opt_clip", None):     # (옵션은 설정 창으로 옮김)
            return
        try:
            self.opt_content.update_idletasks()
        except Exception:
            pass
        expanded = self.opt_expanded.get()
        if expanded:
            self.opt_clip.pack_propagate(True)
            self.opt_clip.configure(height=1)
        else:
            row_h = 24
            try:
                col1 = self.opt_content.winfo_children()[0].winfo_children()[0]
                row_h = max(16, col1.winfo_children()[0].winfo_reqheight())
            except Exception:
                pass
            self.opt_clip.pack_propagate(False)
            self.opt_clip.configure(height=int(row_h * 2) + 4)
        try:
            self.more_btn.set_text(
                self.t("btn_less") if expanded else self.t("btn_more"))
        except Exception:
            pass

    # ---------- 전역 단축키 ----------
    def _load_hotkeys(self):
        """cfg 저장값 + 기본값 병합 → {mode: (mods, vk, text) 또는 None}."""
        saved = self.cfg.get("hotkeys") or {}
        hk = {}
        for m in HOTKEY_MODES:
            if m in saved:
                v = saved[m]
                hk[m] = ((int(v["mods"]), int(v["vk"]), v.get("text", ""))
                         if v else None)
            else:
                hk[m] = DEFAULT_HOTKEYS[m]
        return hk

    def _hotkey_text(self, mode):
        """툴팁 제목 옆에 표시할 현재 단축키 문자열(없으면 '')."""
        v = self.hotkeys.get(mode)
        return v[2] if v else ""

    def _apply_hotkeys(self, capturing=False):
        binds = {m: (v[0], v[1]) for m, v in self.hotkeys.items() if v}
        if capturing:   # 캡처 중에만 Esc 를 전역 '취소' 키로 등록
            binds[CANCEL_MODE] = ESC_HOTKEY
        try:
            self.hotkeys_mgr.set_bindings(binds)
        except Exception:
            pass

    def _hotkey_fire(self, mode):
        """단축키 수신 → 메인 루프에서 처리.
        Windows: 단축키 스레드에서 호출 → root.after 로 메인 스레드에 넘김.
        macOS  : Carbon 콜백은 Tk 이벤트 처리 '도중'에 불리므로 여기서 Tk 를 호출하면
                 tkinter 내부 상태가 깨져 앱이 비정상 종료된다 → 큐에만 넣고 폴링으로 처리."""
        if IS_MAC:
            self._hk_queue.append(mode)
            return
        try:
            self.root.after(0, lambda m=mode: self._on_hotkey(m))
        except Exception:
            pass

    def _pump_hotkeys(self):
        """(macOS) 단축키 큐를 50ms 마다 메인 루프에서 처리."""
        self.root.after(50, self._pump_hotkeys)
        while self._hk_queue:
            self._on_hotkey(self._hk_queue.popleft())

    def _on_hotkey(self, mode):
        if mode == CANCEL_MODE:
            ov = _ACTIVE_OVERLAY[0]
            if ov is not None:          # 영역/모니터/창 선택 화면 취소
                LAST_OVERLAY_INFO["esc_via"] = "hotkey"
                ov()
            else:                       # 스크롤 캡처 취소
                self._panel_cancel()
        elif mode == SELFTEST_MODE:
            cb = getattr(self, "_selftest_hook", None)
            if cb:
                cb()
        else:
            self.start_capture(mode)

    def _open_hotkeys(self):
        # 편집 중에는 전역 단축키를 잠시 중지(입력하려는 조합이 캡처로 발동되는 것 방지)
        try:
            self.hotkeys_mgr.stop()
        except Exception:
            pass
        try:
            dlg = HotkeyDialog(self.root, self.t, self.hotkeys,
                               self._on_hotkeys_saved)
            self.root.wait_window(dlg.top)      # 창이 닫힐 때까지 대기
        finally:
            self._apply_hotkeys()               # 닫히면 전역 단축키 다시 등록

    def _on_hotkeys_saved(self, out):
        self.cfg["hotkeys"] = out
        save_cfg(self.cfg)
        self.hotkeys = self._load_hotkeys()
        # 재등록은 _open_hotkeys 의 wait_window 종료 후 일괄 처리

    # ---------- 트레이 / 종료 ----------
    def _start_tray(self):
        if os.environ.get("SCROLLCAPTURE_NO_TRAY"):
            return
        try:
            import tray
            ico = resource_path("icon.ico")
            self.tray = tray.Tray(f"{APP_TITLE} v{APP_VERSION}", ico, self._tray_items,
                                  self.show_main, self._tray_q.append)
            if not self.tray.start():
                self.tray = None
        except Exception:
            self.tray = None
        self.root.after(100, self._pump_tray)

    # ---------- 앱 하나만 실행 · 새 창 · 스케줄 · 로그 ----------
    def _log(self, category, ok, key, **kw):
        applog.log(category, ok, self._log_text(key, **kw))

    @staticmethod
    def _log_text(key, **kw):
        return tr("ko" if applog.lang() == "ko" else "en", "log_" + key, **kw)

    def _on_exception(self, et, ev, tb):
        """화면 처리 중 예외: 로그에 남기고(같은 오류는 1분에 한 번) 계속 실행."""
        import traceback
        f = traceback.extract_tb(tb)[-1] if tb else None
        msg = f"{et.__name__}: {ev}" + (
            f" ({os.path.basename(f.filename)}:{f.lineno})" if f else "")
        last = getattr(self, "_last_exc", ("", 0))
        if msg != last[0] or time.time() - last[1] > 60:
            self._last_exc = (msg, time.time())
            applog.log("program", False, msg)
        if sys.stderr is not None:
            traceback.print_exception(et, ev, tb)

    def _start_primary(self):
        self._start_tray()
        if os.environ.get("SCROLLCAPTURE_NO_SCHEDULE"):
            return
        try:
            import scheduler
            self.schedule_engine = scheduler.Engine(
                hold=lambda: _ACTIVE_OVERLAY[0] is not None or self.busy or self._starting)
            self.schedule_engine.start()
        except Exception as e:
            applog.log("schedule", False, f"{type(e).__name__}: {e}")

    def _pump_gc(self, n=1):
        if n % 60 == 0:
            gc.collect()
        elif gc.get_count()[0] > 700:
            gc.collect(1 if n % 10 == 0 else 0)
        try:
            self.root.after(1000, lambda: self._pump_gc(n + 1))
        except tk.TclError:
            pass

    def _pump_instance(self, n=0):
        """다른 실행이 보낸 '창 띄우기' 요청 처리. 주 앱이 끝났으면 역할을 이어받는다."""
        try:
            if self.primary:
                if instance.take_show_request():
                    self._show_requested()
            elif n % 15 == 14 and instance.become_primary():
                self.primary = True
                self._start_primary()
        except Exception:
            pass
        try:
            self.root.after(200, lambda: self._pump_instance(n + 1))
        except tk.TclError:
            pass

    def _show_requested(self):
        if self.busy or self._starting:         # 캡처 중이면 끝난 뒤에 띄운다
            self._from_tray = False
            return
        self.show_main()

    def _set_new_window_menu(self):
        """작업 표시줄(Dock) 아이콘 우클릭 메뉴의 '새 창(N)'."""
        try:
            if IS_MAC:
                instance.set_dock_menu(self.t("new_window"))
            elif getattr(sys, "frozen", False) and not os.environ.get("SCROLLCAPTURE_SELFTEST"):
                instance.set_jump_list(self.t("new_window") + "(N)", self.t("new_window_h"))
        except Exception as e:
            applog.log("program", False, f"new window menu: {type(e).__name__}: {e}")

    def open_schedules(self):
        import schedule_ui
        w = getattr(self, "_sched_win", None)
        if w is None or not w.alive():
            self._sched_win = w = schedule_ui.ScheduleWindow(self)
        schedule_ui._front(w.top)
        return w

    def open_log(self, category=None, schedule=None, over=None):
        import schedule_ui
        w = getattr(self, "_log_win", None)
        if w is None or not w.alive():
            self._log_win = w = schedule_ui.LogWindow(self, category, schedule, over)
        else:
            w.show(category, schedule)
        schedule_ui._front(w.top)
        return w

    def _pump_tray(self):
        while self._tray_q:
            cb = self._tray_q.popleft()
            try:
                cb()
            except Exception:
                pass
        try:
            self.root.after(100, self._pump_tray)
        except tk.TclError:
            pass

    def _tray_items(self):
        t = self.t
        items = [(t("tray_open"), self.show_main), None]
        for kind in ("scroll", "shot"):
            for what in (("region", "window", "display") if kind == "scroll"
                         else ("region", "window", "display", "all")):
                items.append((f"{t('tray_' + kind)} · {t(what)}",
                              lambda m=f"{kind}_{what}": self.start_capture(m)))
            items.append(None)
        items += [(t("btn_settings"), lambda: (self.show_main(), self._open_settings())),
                  (t("tray_log"), self.open_log),
                  (t("btn_check_update"), self._check_update_manual), None,
                  (t("tray_quit"), self.quit_app)]
        return items

    def show_main(self):
        try:
            self.root.deiconify()
            self.root.lift()
            if not IS_MAC:                      # 다른 창에 가려지지 않게 확실히 맨 위로
                self.root.attributes("-topmost", True)
                self.root.update_idletasks()
                self.root.attributes("-topmost", bool(self.opt_on_top.get()))
            self.root.focus_force()
        except tk.TclError:
            pass

    def _on_close(self):
        """창 닫기: 트레이가 있으면 트레이로(계속 실행), 아니면 종료."""
        if self.opt_tray.get() and self.tray is not None and self.tray.running:
            self.root.withdraw()
            if not self.cfg.get("tray_hint_shown"):
                self.cfg["tray_hint_shown"] = True
                save_cfg(self.cfg)
                self.tray.notify(APP_TITLE, self.t("tray_running"))
            return
        self.quit_app()

    def quit_app(self):
        try:
            self.hotkeys_mgr.stop()
        except Exception:
            pass
        if self.schedule_engine is not None:
            self.schedule_engine.stop()
        self._log("program", True, "app_quit")
        if self.tray is not None:
            self.tray.stop()
        if self._pending_update and not self._updating:   # 받아 둔 업데이트는 끝낼 때 설치
            try:
                updater.install(self._pending_update)
            except Exception:
                pass
        instance.resign()
        self.root.destroy()

    def _restore_after_capture(self):
        """캡처가 끝나면 창 다시 보이기 — 트레이에서 시작한 캡처면 트레이에 둔 채 알림만."""
        if self._from_tray:
            self._from_tray = False
            return
        self.root.deiconify()

    def _toggle_autostart(self):
        import autostart
        want = bool(self.opt_autostart.get())
        ok = autostart.set_enabled(want)
        if not ok:
            self.opt_autostart.set(autostart.is_enabled())
        self._log("program", ok, "option", name="autostart", value="on" if want else "off")

    # ---------- 설정 파일 변경 감시(sccap config 등 다른 곳에서 바꾼 옵션 반영) ----------
    def _cfg_stamp(self):
        try:
            return os.path.getmtime(config_path())
        except OSError:
            return 0

    def _watch_cfg(self):
        try:
            st = self._cfg_stamp()
            if st and st != self._cfg_mtime and abs(st - getattr(self, "_own_save", 0)) > 1.0:
                self._cfg_mtime = st
                self._reload_cfg()
            else:
                self._cfg_mtime = st
            self.root.after(2000, self._watch_cfg)
        except tk.TclError:
            pass

    def _reload_cfg(self):
        new = load_cfg()
        pairs = [("scroll_top", self.opt_scroll_top), ("multi_monitor", self.opt_multi),
                 ("hide_app", self.opt_hide), ("on_top", self.opt_on_top),
                 ("sticky", self.opt_sticky), ("hide_mouse", self.opt_hide_mouse),
                 ("horizontal", self.opt_horiz),
                 ("auto_copy", self.opt_auto_copy), ("split_enabled", self.opt_split_enabled),
                 ("tray", self.opt_tray), ("auto_update", self.opt_auto_update)]
        for k, var in pairs:
            if k in new and bool(new[k]) != bool(var.get()):
                var.set(bool(new[k]))
        if "split_height" in new:
            self.split_height_var.set(str(new["split_height"]))
        if "speed_idx" in new:
            self.speed_idx.set(int(new["speed_idx"]))
        if speed_enabled(new) != bool(self.opt_speed.get()):
            self.opt_speed.set(speed_enabled(new))
        self._layout_adjust()
        if new.get("save_dir") and new["save_dir"] != self.save_dir.get():
            self.save_dir.set(new["save_dir"])
            self.refresh_list()
        self.root.attributes("-topmost", self.opt_on_top.get())
        ai_on = bool((new.get("ai") or {}).get("enabled"))
        self.cfg.update({k: v for k, v in new.items() if k != "ai"})
        if ai_on != bool(self.opt_ai.get()):
            self.opt_ai.set(ai_on)
            self._toggle_ai()
        try:
            import autostart
            self.opt_autostart.set(autostart.is_enabled())
        except Exception:
            pass

    # ---------- UI 구성 ----------
    def _titled_box(self, title, expand=False, pad=(12, 8), right=None):
        """제목을 박스 '밖(위)'에 두고, 아래에 1px 테두리 박스를 만든 뒤
        내부 여백 프레임을 돌려준다(자식은 이 프레임에 배치).
        right: 제목 줄 맨 오른쪽에 둘 위젯을 만드는 함수(부모를 받음)."""
        hd = tk.Frame(self.root, bg=MC["bg"])
        hd.pack(fill="x", padx=(16, 14), pady=(8, 2))
        tk.Label(hd, text=title, bg=MC["bg"], fg=MC["text"],
                 font=self.f_bold, anchor="w").pack(side="left", anchor="s")
        if right is not None:
            right(hd).pack(side="right")
        box = tk.Frame(self.root, bg=MC["bg"], highlightthickness=1,
                       highlightbackground="#E5E5E5", highlightcolor="#E5E5E5")
        box.pack(fill="both" if expand else "x", expand=expand,
                 padx=14, pady=(0, 4))
        inner = tk.Frame(box, bg=MC["bg"])
        inner.pack(fill="both", expand=True, padx=pad[0], pady=pad[1])
        return inner

    def _build_ui(self):
        for w in self.root.winfo_children():
            w.destroy()
        self.root.title(f"{APP_TITLE} v{APP_VERSION}")

        # AI 어시스턴트 채팅 패널(오른쪽, 세로 전체) — 다른 위젯보다 먼저 pack
        self.chat = None
        if self.opt_ai.get():
            self._make_chat()

        # 업데이트 알림 배너(사용 가능할 때만 표시)
        self.update_bar = tk.Frame(self.root, bg=MC["list_hover"])
        self.update_lbl = tk.Label(self.update_bar, bg=MC["list_hover"],
                                   fg=MC["primary_hover"], font=self.f_cap)
        self.update_lbl.pack(side="left", padx=12, pady=5)
        dlbtn = RoundButton(self.update_bar, text=self.t("btn_update_now"),
                            kind="primary", icon="download", command=self._open_update)
        dlbtn.configure(bg=MC["list_hover"])
        dlbtn.pack(side="right", padx=10, pady=5)

        # 캡처 버튼 7개 (아이콘 + 툴팁). 한 줄로 가로 정렬.
        #  스크롤 3종(디스플레이/윈도우/영역) + 즉시 캡처 4종(전체/디스플레이/윈도우/영역)
        top = ttk.Frame(self.root, padding=(12, 10, 12, 4))
        top.pack(fill="x")
        self.btn_bar = top
        self._icon_imgs = make_capture_icons(46)
        modes = CAPTURE_ICON_MODES
        self.cap_buttons = []
        for i, m in enumerate(modes):
            b = IconRoundButton(top, image=self._icon_imgs[m], height=58,
                                command=lambda mm=m: self.start_capture(mm))
            b.grid(row=0, column=i, sticky="nsew", padx=2)
            top.columnconfigure(i, weight=1, uniform="cap")
            Tooltip(b, self.t(f"tip_{m}_t"), self.t(f"tip_{m}_h"),
                    key=(lambda mm=m: self._hotkey_text(mm)))
            self.cap_buttons.append(b)

        # 진행 바(%) — 캡처 프로그램을 숨기지 않을 때 표시. 진행률에 따라 채워짐.
        self.prog_frame = ttk.Frame(self.root, padding=(14, 0, 14, 0))
        self.prog_var = tk.IntVar(value=0)
        self.progress = ttk.Progressbar(self.prog_frame, mode="determinate",
                                        maximum=100, variable=self.prog_var,
                                        style="Material.Horizontal.TProgressbar")
        self.progress.pack(side="left", fill="x", expand=True)
        self.pct_lbl = tk.Label(self.prog_frame, text="00%", width=5,
                                bg=MC["bg"], fg=MC["primary"], font=self.f_bold)
        # prog_frame 은 필요할 때만 pack (여기서는 숨김)

        # ===== 옵션: 자주 쓰는 캡처 옵션 아이콘 + [설정](전체 옵션은 새 창) =====
        def gear_btn(parent):        # [설정]: AI Assistant 창의 설정 버튼과 같은 모양
            b = RoundButton(parent, text=self.t("btn_settings"), kind="secondary",
                            icon="settings", command=self._open_settings)
            Tooltip(b, self.t("btn_settings"), self.t("tgh_settings"))
            self.settings_btn = b
            return b

        def opt_btns(parent):        # [스케줄] [설정]
            import schedule_ui
            f = tk.Frame(parent, bg=MC["bg"])
            b = RoundButton(f, text=self.t("btn_schedule"), kind="secondary",
                            icon="calendar-clock", command=self.open_schedules)
            Tooltip(b, self.t("btn_schedule"), schedule_ui.T(self, "tip"))
            b.pack(side="left", padx=(0, 4))
            self.schedule_btn = b
            gear_btn(f).pack(side="left")
            return f
        optf = self._titled_box(self.t("lf_options"), pad=(10, 8), right=opt_btns)
        row = tk.Frame(optf, bg=MC["bg"])
        row.pack(fill="x")
        self.opt_toggles = {}
        for i, (key, var, icon, cmd) in enumerate(self._toggle_defs()):
            tg = IconToggle(row, icon, self.t("tg_" + key), variable=var, command=cmd)
            tg.grid(row=0, column=i, padx=2)
            Tooltip(tg, self.t("tgt_" + key), self.t("tgh_" + key))
            self.opt_toggles[key] = tg
        for c in range(len(self.opt_toggles)):
            row.columnconfigure(c, weight=1)
        self._build_adjust(optf)

        # 저장 폴더
        dirf = self._titled_box(self.t("lf_save_folder"), pad=(12, 8))
        ttk.Entry(dirf, textvariable=self.save_dir).pack(
            side="left", fill="x", expand=True)
        RoundButton(dirf, text=self.t("btn_change"), kind="secondary", icon="folder-pen",
                    min_width=52, command=self.change_dir).pack(
                        side="left", padx=(8, 0))
        RoundButton(dirf, text=self.t("btn_open"), kind="secondary", icon="folder-open",
                    min_width=52, command=self.open_dir).pack(
                        side="left", padx=(4, 0))

        # 상태
        if not self.status.get():
            self.status.set(self.t("status_ready"))
        ttk.Label(self.root, textvariable=self.status, style="Primary.TLabel",
                  wraplength=470).pack(fill="x", padx=14, pady=(0, 4))

        # 파일 목록
        listf = self._titled_box(self.t("lf_captured"), expand=True, pad=(10, 8))
        head = ttk.Frame(listf)
        head.pack(fill="x")
        # 새로고침: 아래 열기/복사 버튼과 오른쪽 끝이 맞도록 스크롤바 폭만큼 띄움
        RoundButton(head, text=self.t("btn_refresh"), kind="secondary", icon="refresh-cw",
                    min_width=52, command=self.refresh_list).pack(
                        side="right", padx=(0, 8))

        canvas = tk.Canvas(listf, borderwidth=0, highlightthickness=0,
                           bg=MC["bg"], height=345)   # 약 4개 항목이 보이는 높이
        vsb = tk.Scrollbar(listf, orient="vertical", command=canvas.yview,
                           width=12, bd=0, relief="flat",
                           troughcolor=MC["surface"], bg=MC["thumb"],
                           activebackground=MC["thumb_hover"],
                           highlightthickness=0, elementborderwidth=0)
        canvas.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        self.list_inner = tk.Frame(canvas, bg=MC["bg"])
        self._win = canvas.create_window((0, 0), window=self.list_inner, anchor="nw")
        self.list_inner.bind(
            "<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(self._win, width=e.width))
        if IS_MAC:   # macOS 는 delta 가 ±1~수 단위(트랙패드 포함)
            canvas.bind_all(
                "<MouseWheel>", lambda e: canvas.yview_scroll(-e.delta, "units"))
        else:
            canvas.bind_all(
                "<MouseWheel>",
                lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))
        self._list_canvas = canvas

        # 이미 발견된 업데이트가 있으면 배너 복원(언어 전환 후 등)
        if self._update_info and self._update_info.get("newer"):
            self._show_update_banner(self._update_info)

    # ---------- 옵션 아이콘 / 설정 창 ----------
    def _toggle_defs(self):
        """메인 화면에 아이콘으로 두는 캡처 옵션: (키, 변수, Lucide 아이콘, 바뀔 때 할 일)"""
        return [
            ("horizontal", self.opt_horiz, "arrow-left-right", self._save_cfg),
            ("scroll_top", self.opt_scroll_top, "arrow-up-to-line", self._save_cfg),
            ("sticky", self.opt_sticky, "panel-top", self._save_cfg),
            ("hide_app", self.opt_hide, "eye-off", self._save_cfg),
            ("hide_mouse", self.opt_hide_mouse, "mouse-pointer-ban", self._save_cfg),
            ("auto_copy", self.opt_auto_copy, "clipboard-copy", self._save_cfg),
            ("speed", self.opt_speed, "gauge", self._on_speed_toggle),
            ("split", self.opt_split_enabled, "scissors", self._on_split_toggle),
            ("on_top", self.opt_on_top, "pin", self._toggle_topmost),
            ("ai", self.opt_ai, "bot", self._toggle_ai),
        ]

    def _open_settings(self):
        """전체 옵션을 새 창에서 설정(바꾸는 즉시 저장·적용)."""
        w = getattr(self, "_settings_win", None)
        if w is not None:
            try:
                w.deiconify()
                w.lift()
                w.focus_force()
                return
            except tk.TclError:
                pass
        top = tk.Toplevel(self.root)
        self._settings_win = top
        top.title(self.t("btn_settings"))
        top.configure(bg=MC["bg"])
        top.resizable(False, False)
        top.transient(self.root)

        def close():
            self._on_split_height_focusout()
            self._settings_win = None
            top.destroy()
        top.protocol("WM_DELETE_WINDOW", close)
        top.bind("<Escape>", lambda e: close())
        body = ttk.Frame(top, padding=(18, 14, 18, 8))
        body.pack(fill="both", expand=True)
        self._build_settings_body(body)
        bar = ttk.Frame(top, padding=(18, 0, 18, 14))
        bar.pack(fill="x")
        RoundButton(bar, text=self.t("btn_close"), kind="primary", icon="check",
                    command=close).pack(side="right")
        top.update_idletasks()
        x = self.root.winfo_rootx() + 40
        y = self.root.winfo_rooty() + 60
        top.geometry(f"+{x}+{y}")
        top.minsize(top.winfo_reqwidth(), top.winfo_reqheight())

    def _build_settings_body(self, body):
        # 텍스트 옵션 2칸
        cols = ttk.Frame(body)
        cols.pack(fill="x")
        col1 = ttk.Frame(cols)
        col1.pack(side="left", fill="both", expand=True, anchor="nw")
        col2 = ttk.Frame(cols)
        col2.pack(side="left", fill="both", expand=True, anchor="nw")

        # 1칸: 스크롤 방향 / 최상위 자동 스크롤 / 멀티 모니터 / 캡처 프로그램 숨기기
        dirf = ttk.Frame(col1)
        dirf.pack(anchor="w", fill="x", pady=(0, 2))
        ttk.Label(dirf, text=self.t("opt_direction")).pack(anchor="w")
        for val, key in ((False, "opt_dir_v"), (True, "opt_dir_h")):
            ttk.Radiobutton(dirf, text=self.t(key), variable=self.opt_horiz, value=val,
                            command=self._save_cfg).pack(anchor="w", padx=(12, 0))
        ttk.Checkbutton(col1, text=self.t("opt_scroll_top"),
                        variable=self.opt_scroll_top,
                        command=self._save_cfg).pack(anchor="w")
        ttk.Checkbutton(col1, text=self.t("opt_multi_monitor"),
                        variable=self.opt_multi,
                        command=self._save_cfg).pack(anchor="w")
        ttk.Checkbutton(col1, text=self.t("opt_hide_app"),
                        variable=self.opt_hide,
                        command=self._save_cfg).pack(anchor="w")
        ttk.Checkbutton(col1, text=self.t("opt_sticky"),
                        variable=self.opt_sticky,
                        command=self._save_cfg).pack(anchor="w")
        ttk.Checkbutton(col1, text=self.t("opt_hide_mouse"),
                        variable=self.opt_hide_mouse,
                        command=self._save_cfg).pack(anchor="w")
        ttk.Checkbutton(col1, text=self.t("opt_auto_copy"),
                        variable=self.opt_auto_copy,
                        command=self._save_cfg).pack(anchor="w")

        # 높이 분할 자르기(체크 시 아래 높이 입력 필드 활성화)
        ttk.Checkbutton(col1, text=self.t("opt_split"),
                        variable=self.opt_split_enabled,
                        command=self._on_split_toggle).pack(anchor="w")
        splitf = ttk.Frame(col1)
        splitf.pack(anchor="w", fill="x", padx=(20, 0))
        ttk.Label(splitf, text=self.t("lbl_split_height")).pack(side="left")
        vcmd = (self.root.register(self._validate_digits), "%P")
        self.split_height_entry = ttk.Entry(
            splitf, width=6, justify="right", textvariable=self.split_height_var,
            validate="key", validatecommand=vcmd)
        self.split_height_entry.pack(side="left", padx=(6, 2))
        ttk.Label(splitf, text="px").pack(side="left")
        self.split_height_entry.bind("<FocusOut>", self._on_split_height_focusout)
        self._update_split_state()

        # 2칸: AI Assistant 사용 + 설정 / 항상 위에 위치 / 언어 / 단축키 매핑 / 업데이트 확인
        aif = ttk.Frame(col2)
        aif.pack(anchor="w", fill="x", pady=(0, 2))
        import ai_ui
        ttk.Checkbutton(aif, text=ai_ui.T(self, "opt_ai"), variable=self.opt_ai,
                        command=self._toggle_ai).pack(side="left")
        RoundButton(aif, text=ai_ui.T(self, "btn_ai_settings"), kind="secondary",
                    icon="settings", padx=8, pady=2, command=self._open_ai_settings).pack(
                        side="left", padx=(6, 0))
        ttk.Checkbutton(col2, text=self.t("opt_on_top"),
                        variable=self.opt_on_top,
                        command=self._toggle_topmost).pack(anchor="w", pady=(0, 4))
        langf = ttk.Frame(col2)
        langf.pack(anchor="w", fill="x")
        ttk.Label(langf, text=self.t("lbl_language")).pack(side="left")
        self.lang_cb = ttk.Combobox(langf, width=10, state="readonly",
                                    values=[n for _, n in LANGS])
        cur_name = dict(LANGS).get(self.cfg.get("lang", "ko"), "한국어")
        self.lang_cb.set(cur_name)
        self.lang_cb.pack(side="left", padx=(6, 0))
        self.lang_cb.bind("<<ComboboxSelected>>", self._on_lang)
        # 단축키 매핑 버튼 (언어 밑)
        RoundButton(col2, text=self.t("btn_hotkeys"), kind="secondary", icon="keyboard",
                    command=self._open_hotkeys).pack(anchor="w", pady=(6, 0))
        # 기본값 복원 버튼 (업데이트 확인 위) — 모든 옵션을 기본값으로
        RoundButton(col2, text=self.t("btn_reset_all"), kind="secondary", icon="rotate-ccw",
                    command=self._reset_all).pack(anchor="w", pady=(4, 0))
        if GITHUB_REPO and updater is not None:
            RoundButton(col2, text=self.t("btn_check_update"), kind="secondary",
                        icon="refresh-cw", command=self._check_update_manual).pack(anchor="w", pady=(4, 0))

        # 스크롤 속도 (옵션 영역 내)
        ttk.Checkbutton(body, text=self.t("opt_speed"), variable=self.opt_speed,
                        command=self._on_speed_toggle).pack(anchor="w", pady=(8, 0))
        spd = ttk.Frame(body)
        spd.pack(fill="x", pady=(2, 0))
        ttk.Label(spd, text=self.t("lbl_speed")).pack(side="left")
        self.speed_lbl = ttk.Label(spd, width=4, style="Primary.TLabel")
        self.speed_lbl.pack(side="left", padx=(6, 6))
        ttk.Label(spd, text=self.t("speed_hint"),
                  style="Muted.TLabel").pack(side="left")
        self.speed_scale = SpeedSlider(
            body, SPEED_VALUES, self.speed_idx, on_change=self._on_speed,
            height=14)
        self.speed_scale.pack(fill="x", pady=(4, 0))
        # 배속 눈금 라벨(가독성) — 슬라이더 아래 균등 배치, 현재 값은 강조
        self.speed_ticks = ttk.Frame(body)
        self.speed_ticks.pack(fill="x")
        self._tick_lbls = []
        for i, v in enumerate(SPEED_VALUES):
            lb = ttk.Label(self.speed_ticks, text=("%gx" % v),
                           style="Muted.TLabel", anchor="center")
            lb.pack(side="left", expand=True, fill="x")
            self._tick_lbls.append(lb)
        self._update_speed_label()

        # 실행·업데이트
        sysf = ttk.Frame(body)
        sysf.pack(fill="x", pady=(10, 0))
        ttk.Checkbutton(sysf, text=self.t("opt_tray"), variable=self.opt_tray,
                        command=self._save_cfg).pack(anchor="w")
        ttk.Checkbutton(sysf, text=self.t("opt_autostart"), variable=self.opt_autostart,
                        command=self._toggle_autostart).pack(anchor="w")
        ttk.Checkbutton(sysf, text=self.t("opt_auto_update"), variable=self.opt_auto_update,
                        command=self._save_cfg).pack(anchor="w")
        ttk.Label(sysf, text=f"{APP_TITLE} v{APP_VERSION}", style="Muted.TLabel").pack(
            anchor="w", pady=(6, 0))


    # ---------- 옵션 콜백 ----------
    def _speed(self):
        i = max(0, min(len(SPEED_VALUES) - 1, self.speed_idx.get()))
        return SPEED_VALUES[i]

    def _update_speed_label(self):
        v = self._speed()
        try:
            self.speed_lbl.config(text=("%gx" % v))
        except (AttributeError, tk.TclError):      # 설정 창이 닫혀 있음
            return
        # 현재 배속 눈금만 강조(파란색), 나머지는 흐린 회색
        idx = self.speed_idx.get()
        for i, lb in enumerate(getattr(self, "_tick_lbls", [])):
            try:
                lb.config(style="Primary.TLabel" if i == idx else "Muted.TLabel")
            except Exception:
                pass

    def _on_speed(self, _=None):
        self._update_speed_label()
        if not self.opt_speed.get():          # 설정 창에서 속도를 고르면 사용으로
            self.opt_speed.set(True)
            self._layout_adjust()
        self._save_cfg()

    def _on_speed_scale(self, v):
        """ttk.Scale(연속값)을 정수 인덱스로 스냅."""
        i = max(0, min(len(SPEED_VALUES) - 1, int(round(float(v)))))
        if i != self.speed_idx.get():
            self.speed_idx.set(i)
        if abs(float(v) - i) > 1e-6:
            self.speed_scale.set(i)          # 눈금에 딱 맞춤
        self._update_speed_label()
        self._save_cfg()

    def _reset_speed(self):
        self.speed_idx.set(SPEED_DEFAULT_IDX)
        self._update_speed_label()
        self._save_cfg()

    def _reset_all(self):
        """옵션의 모든 값(체크박스·스크롤 속도·단축키·언어)을 기본값으로 복원."""
        if not messagebox.askyesno(self.t("info_title"), self.t("confirm_reset")):
            return
        d = DEFAULT_CFG
        self.opt_scroll_top.set(d["scroll_top"])
        self.opt_multi.set(d["multi_monitor"])
        self.opt_hide.set(d["hide_app"])
        self.opt_sticky.set(d["sticky"])
        self.opt_horiz.set(d["horizontal"])
        self.opt_hide_mouse.set(d["hide_mouse"])
        self.opt_auto_copy.set(d["auto_copy"])
        self.opt_split_enabled.set(d["split_enabled"])
        self.split_height_var.set(str(d["split_height"]))
        self.opt_on_top.set(d["on_top"])
        self.opt_expanded.set(d["options_expanded"])
        self.speed_idx.set(SPEED_DEFAULT_IDX)
        self.opt_speed.set(False)
        self.cfg["panel_pos"] = d["panel_pos"]   # 떠 있는 패널 위치도 초기화
        self.cfg["lang"] = d["lang"]
        self.cfg["hotkeys"] = {}                 # 단축키도 기본값으로
        self.hotkeys = self._load_hotkeys()
        self._save_cfg()
        self._apply_hotkeys()
        self.root.attributes("-topmost", self.opt_on_top.get())
        self._build_ui()                         # 언어 등 즉시 반영
        self.refresh_list()
        self.status.set(self.t("reset_done"))

    def _on_lang(self, _=None):
        name = self.lang_cb.get()
        code = next((c for c, n in LANGS if n == name), "ko")
        if code == self.cfg.get("lang"):
            return
        self.cfg["lang"] = code
        save_cfg(self.cfg)
        self.status.set(self.t("status_ready"))
        reopen = getattr(self, "_settings_win", None) is not None
        self._settings_win = None
        self._build_ui()          # 즉시 반영(재시작 불필요)
        self._set_new_window_menu()
        self.refresh_list()
        if reopen:
            self._open_settings()

    def set_status(self, text):
        def apply():
            self.status.set(text)
            p = getattr(self, "_panel", None)
            if p is not None and not (self._ctl and (self._ctl.stop.is_set()
                                                     or self._ctl.cancel.is_set())):
                p.set_info(text)
        self.root.after(0, apply)

    def change_dir(self):
        d = filedialog.askdirectory(initialdir=self.save_dir.get())
        if d:
            self.save_dir.set(d)
            self._save_cfg()
            self.refresh_list()

    def open_dir(self):
        d = self.save_dir.get()
        os.makedirs(d, exist_ok=True)
        open_path(d)

    # ---------- 캡처 ----------
    def _set_busy(self, busy):
        self.busy = busy
        for b in self.cap_buttons:
            try:
                b.set_enabled(not busy)
            except Exception:
                pass

    def _show_progress(self, show):
        """진행 바 표시/숨김 (프로그램을 숨기지 않는 모드에서 사용)."""
        if show:
            self._set_progress(0)
            self.prog_frame.pack(fill="x", after=self.btn_bar)
            self.progress.pack(side="left", fill="x", expand=True)
            self.pct_lbl.pack(side="right", padx=(8, 0))
        else:
            self.prog_frame.pack_forget()

    def _set_progress(self, pct):
        pct = max(0, min(100, int(pct)))
        try:
            self.prog_var.set(pct)
            self.pct_lbl.config(text=f"{pct:02d}%")
        except Exception:
            pass

    def _on_progress(self, pct):
        self.root.after(0, lambda: self._set_progress(pct))

    def start_capture(self, mode):
        if self.busy or self._starting:
            return
        self._starting = True
        try:
            self._start_capture(mode)
        finally:
            self._starting = False

    def _pick_target(self, mode, frozen):
        """캡처 대상 선택(영역/모니터/창/전체) → (region, hwnd)."""
        region = None
        hwnd = None
        if mode in ("scroll_region", "shot_region"):
            region = RegionSelector(self.root, multi=self.opt_multi.get(),
                                    guide=self.t("guide_region"),
                                    frozen=frozen).result
        elif mode in ("scroll_display", "shot_display"):
            if self.opt_multi.get():
                region = MonitorPicker(self.root,
                                       guide=self.t("guide_monitor")).result
            else:
                region = primary_screen()
        elif mode in ("scroll_window", "shot_window"):
            wp = WindowPicker(self.root, guide=self.t("guide_window"))
            region, hwnd = wp.result, wp.hwnd
        elif mode == "shot_all":
            region = virtual_screen()
        return region, hwnd

    def _start_capture(self, mode):
        self._cap_kind = mode.split("_")[0]        # scroll / shot (로그용)
        try:          # 트레이(창 숨김 상태)에서 시작한 캡처는 끝나도 창을 띄우지 않는다
            self._from_tray = self.root.state() == "withdrawn"
        except tk.TclError:
            self._from_tray = False
        req = getattr(self, "_ai_req", None)       # AI 어시스턴트 요청(대상·옵션)
        self._ai_req = None
        preset = (req or {}).get("preset")
        # AI 가 시작한 캡처는 채팅 창이 대상을 가리지 않도록 항상 숨긴다
        self._hidden = self.opt_hide.get() or req is not None
        # 캡처를 누른 '그 순간'의 화면을 가장 먼저 고정한다(마우스 오버 메뉴·영상 프레임 유지).
        # 앱 창은 숨기면 지연이 생기므로, 찍는 순간에만 캡처에서 제외한다.
        frozen = None
        excl = self._hidden and self.root.state() == "normal" and preset is None
        try:
            if preset is None:
                if excl:
                    set_main_capture_excluded(self.root, True)
                    time.sleep(0.05)
                frozen = freeze_screen()
        except Exception:
            frozen = None
        finally:
            if excl:
                set_main_capture_excluded(self.root, False)
        if IS_MAC:   # 단축키로 백그라운드에서 호출돼도 오버레이가 클릭을 받도록
            pm.activate_self()
        if self._hidden:
            self.root.withdraw()
            self.root.update()
        time.sleep(0.15 if frozen is None or mode.startswith("scroll_") else 0.05)

        # ---- 대상 영역 선택 ----  (선택 중 Esc 는 전역 키로도 받아 취소)
        if preset is not None:
            region, hwnd = preset
            if hwnd:
                ensure_foreground(hwnd)
                time.sleep(0.3)
        else:
            self._apply_hotkeys(capturing=True)
            try:
                region, hwnd = self._pick_target(mode, frozen)
            finally:
                self._apply_hotkeys()

        if not region:
            if self._hidden:
                self._restore_after_capture()
            self.status.set(self.t("status_cancelled"))
            self._ai_finish({"ok": False, "cancelled": True})
            return

        self._set_busy(True)

        # ---- 즉시 캡처(스크롤 없음) ----
        if mode.startswith("shot_"):
            self.status.set(self.t("status_capturing"))
            threading.Thread(target=self._worker_shot,
                             args=(region, hwnd, frozen), daemon=True).start()
            return

        # ---- 스크롤 캡처 ----
        self.status.set(self.t("status_preparing"))
        if not self._hidden:
            self._show_progress(True)   # 노출 모드: 진행 바 표시
        opts = {
            "auto_top": self.opt_scroll_top.get(),
            "handle_sticky": self.opt_sticky.get(),
            "horizontal": bool(self.opt_horiz.get()),
            "hide_mouse": self.opt_hide_mouse.get(),
            "speed": self._capture_speed(),
            "progress_cb": self._on_progress,
            "processing_cb": self._on_processing,
            "strings": {k: self.t(k) for k in (
                "status_moving_top", "status_detecting", "status_capturing",
                "status_capturing_fmt", "err_small_region", "err_no_scroll")},
        }
        if IS_MAC:
            opts["strings"]["err_no_scroll"] = self.t("err_no_scroll_mac")
        ov = (req or {}).get("overrides") or {}
        if ov.get("sticky") is not None:
            opts["handle_sticky"] = bool(ov["sticky"])
        if ov.get("from_current"):
            opts["auto_top"] = False
        if ov.get("speed"):
            opts["speed"] = max(0.5, min(3.0, float(ov["speed"])))
        if ov.get("max_height"):
            opts["max_height"] = int(ov["max_height"])
        if ov.get("horizontal") is not None:
            opts["horizontal"] = bool(ov["horizontal"])
        # 중지/취소: 떠 있는 패널 + 전역 Esc
        self._ctl = CaptureControl()
        opts["control"] = self._ctl
        try:
            self._panel = CapturePanel(
                self.root, self.t, region, self._panel_stop, self._panel_cancel,
                pos=self.cfg.get("panel_pos"), on_moved=self._panel_moved)
        except Exception:
            self._panel = None
        self._apply_hotkeys(capturing=True)
        threading.Thread(target=self._worker, args=(region, opts),
                         daemon=True).start()

    # ---------- 캡처 중지 / 취소 ----------
    def _panel_stop(self):
        ctl = getattr(self, "_ctl", None)
        if ctl is None or ctl.cancel.is_set():
            return
        ctl.stop.set()
        if self._panel:
            self._panel.lock(self.t("status_stopping"))
        self.status.set(self.t("status_stopping"))

    def _panel_cancel(self):
        ctl = getattr(self, "_ctl", None)
        if ctl is None:
            return
        ctl.cancel.set()
        if self._panel:
            self._panel.lock(self.t("status_cancelling"))
        self.status.set(self.t("status_cancelling"))

    def _panel_moved(self, x, y):
        self.cfg["panel_pos"] = [int(x), int(y)]
        save_cfg(self.cfg)

    def _end_capture_controls(self):
        """패널 닫기 + Esc 전역 키 해제 (여러 번 불려도 안전)."""
        p = getattr(self, "_panel", None)
        self._panel = None
        if p is not None:
            p.close()
        if getattr(self, "_ctl", None) is not None:
            self._ctl = None
            self._apply_hotkeys()

    def _cancelled(self, early_stop=False):
        self._log("capture", True, "cancelled")
        self._end_capture_controls()
        self._close_busy()
        self._set_busy(False)
        if getattr(self, "_hidden", True):
            self._restore_after_capture()
        else:
            self._show_progress(False)
        # 준비 단계(맨 위 이동/고정 영역 감지)에서 [중지] → 이어붙인 결과가 없어 저장 안 함
        self.status.set(self.t("status_stopped_early" if early_stop
                               else "status_cancelled"))
        self._ai_finish({"ok": False, "cancelled": True})

    def _worker(self, region, opts):
        try:
            time.sleep(0.2)
            img = capture_scrolling_region(region, self.set_status, opts)
            ctl = opts.get("control")
            stopped = bool(ctl is not None and ctl.stopped)
            if self.opt_split_enabled.get():
                paths = save_png_split(img, self.save_dir.get(), self._split_height())
                self.root.after(0, lambda: self._done_split(paths, img, stopped))
            else:
                path = save_png(img, self.save_dir.get())
                self.root.after(0, lambda: self._done(path, stopped, img))
        except CaptureCancelled:
            ctl = opts.get("control")
            early = bool(ctl is not None and ctl.stop.is_set()
                         and not ctl.cancel.is_set())
            self.root.after(0, lambda: self._cancelled(early))
        except Exception as e:
            m = str(e)
            self.root.after(0, lambda: self._error(m))

    def _worker_shot(self, region, hwnd=None, frozen=None):
        """스크롤 없이 한 번만 캡처(디스플레이/윈도우/영역/전체).
        캡처를 누른 순간의 정지 화면이 있으면 거기서 잘라낸다(그 순간 그대로)."""
        try:
            img = None
            if frozen is not None:
                try:
                    img = crop_frozen(frozen, region)
                except Exception:
                    img = None
            if img is None:
                time.sleep(0.2)
            if img is None and hwnd and IS_MAC:   # macOS: 창만 직접 캡처
                img = pm.grab_window(hwnd)
            if img is None:
                if hwnd:                   # 윈도우 캡처: 대상 창을 앞으로
                    ensure_foreground(hwnd)
                    time.sleep(0.35)
                with screen_grabber() as sct:
                    img = grab(sct, region)
            path = save_png(img, self.save_dir.get())
            self.root.after(0, lambda: self._done(path, False, img))
        except Exception as e:
            m = str(e)
            self.root.after(0, lambda: self._error(m))

    # 캡처 종료(그랩 끝) → 합성/저장 중 '진행중' 오버레이 표시
    def _on_processing(self):
        self.root.after(0, self._show_busy)

    def _show_busy(self):
        self._end_capture_controls()      # 합성/저장 단계부터는 중지·취소 불가
        if getattr(self, "_busy_overlay", None) is None:
            try:
                self._busy_overlay = BusyOverlay(self.root, self.t("please_wait"))
            except Exception:
                self._busy_overlay = None

    def _close_busy(self):
        ov = getattr(self, "_busy_overlay", None)
        if ov is not None:
            ov.close()
            self._busy_overlay = None

    def _finish_ui(self):
        self._end_capture_controls()
        self._close_busy()
        self._set_busy(False)
        if getattr(self, "_hidden", True):
            self._restore_after_capture()
        else:
            # 노출 모드: 진행 바를 100%로 채우고 잠시 후 숨김
            self._set_progress(100)
            self.root.after(3000, lambda: self._show_progress(False))

    def _done(self, path, stopped=False, img=None):
        self._finish_ui()
        self._log_capture([path], img, stopped)
        done = self.t("status_stopped_fmt" if stopped else "status_done_fmt",
                      name=os.path.basename(path))
        self.status.set(done)
        self._prepend_files([path], img)            # 목록: 새 파일만 맨 위에 추가
        if self.root.state() == "withdrawn" and self.tray is not None:
            self.tray.notify(APP_TITLE, self.t("tray_done", name=os.path.basename(path)))
        if self.opt_auto_copy.get():                 # 클립보드 복사(옵션)
            self._copy_async(done, path=path, img=img)
        self._ai_last = path
        h_, w_ = img.shape[:2] if img is not None else (0, 0)
        self._ai_finish({"ok": True, "files": [path], "width": w_, "height": h_,
                         "img": img, "stopped": stopped})

    def _done_split(self, paths, img=None, stopped=False):
        """높이 분할 자르기로 여러 파일이 생성된 경우의 완료 처리.
        클립보드에는 분할 전 '원본 전체' 이미지를 복사한다."""
        self._finish_ui()
        if paths:
            self._log_capture(paths, img, stopped)
        done = self.t("status_stopped_split_fmt" if stopped
                      else "status_done_split_fmt", n=len(paths))
        self.status.set(done)
        self._prepend_files(list(reversed(paths)), None)
        if img is not None and self.opt_auto_copy.get():
            self._copy_async(done, img=img)
        if paths:
            self._ai_last = paths[0]
        h_, w_ = img.shape[:2] if img is not None else (0, 0)
        self._ai_finish({"ok": True, "files": paths, "width": w_, "height": h_,
                         "img": None, "stopped": stopped})

    def _copy_async(self, done_text, path=None, img=None):
        """클립보드 복사. 큰 이미지는 변환·전달에 시간이 걸리므로 Windows 는
        백그라운드 스레드에서 처리(창이 멈추지 않게). macOS 는 메인 스레드(빠름)."""
        def work():
            ok = (copy_ndarray_to_clipboard(img) if img is not None
                  else copy_image_to_clipboard(path))
            return ok

        def finish(ok):
            if ok and self.status.get() == done_text:
                self.status.set(f"{done_text}  ·  {self.t('copied_status')}")

        if IS_MAC:
            finish(work())
            return

        def bg():
            ok = work()
            try:
                self.root.after(0, lambda: finish(ok))
            except Exception:
                pass

        threading.Thread(target=bg, daemon=True).start()

    def _log_capture(self, paths, img, stopped=False):
        size = f" {img.shape[1]}×{img.shape[0]}" if img is not None else ""
        kind = self._log_text(getattr(self, "_cap_kind", "shot"))
        more = f" (+{len(paths) - 1})" if len(paths) > 1 else ""
        applog.log("capture", True, f"{kind} {os.path.basename(paths[0])}{more}{size}"
                   + (f" {self._log_text('stopped')}" if stopped else ""))

    def _error(self, msg):
        applog.log("capture", False, f"{self._log_text(getattr(self, '_cap_kind', 'shot'))} {msg}")
        self._end_capture_controls()
        self._close_busy()
        self._set_busy(False)
        if getattr(self, "_hidden", True):
            self._restore_after_capture()
        else:
            self._show_progress(False)
        self.status.set(self.t("status_error"))
        if self._ai_cb is not None:        # AI 요청이면 채팅에 알림(대화 상자 없이)
            self._ai_finish({"ok": False, "error": msg})
            return
        messagebox.showwarning(self.t("info_title"), msg)

    # ---------- 파일 목록 ----------
    LIST_MAX = 60
    THUMB_SIZE = (120, 80)

    def _thumb_cached(self, path):
        """캐시된 썸네일(PIL) — 파일이 바뀌지 않았으면 다시 읽지 않는다."""
        try:
            mt = os.path.getmtime(path)
        except OSError:
            return None
        v = self._thumb_cache.get(path)
        return v[1] if (v and v[0] == mt) else None

    def _thumb_make(self, path, img=None):
        """썸네일 생성(캐시 저장). img(BGR 배열)가 있으면 파일을 다시 읽지 않음."""
        try:
            mt = os.path.getmtime(path)
            if img is not None:
                h, w = img.shape[:2]
                k = max(1, int(max(w / self.THUMB_SIZE[0], h / self.THUMB_SIZE[1])))
                small = img[::k, ::k]
                im = Image.fromarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
            else:
                im = Image.open(path)
                im.draft("RGB", self.THUMB_SIZE)
            im.thumbnail(self.THUMB_SIZE)
            im = im.convert("RGB")
            self._thumb_cache[path] = (mt, im)
            return im
        except Exception:
            return None

    def _load_thumbs_async(self, pending):
        """캐시에 없는 썸네일을 백그라운드에서 만들고, 다 되면 화면에 반영."""
        if not pending:
            return
        gen = self._list_gen

        def bg():
            made = [(p, lbl, self._thumb_make(p)) for p, lbl in pending]

            def apply():
                if gen != self._list_gen:        # 그사이 목록이 다시 그려짐
                    return
                for p, lbl, im in made:
                    if im is None:
                        continue
                    try:
                        photo = ImageTk.PhotoImage(im)
                        self._thumbs.append(photo)
                        lbl.config(image=photo, text="", width=0, height=0)
                    except Exception:
                        pass
            try:
                self.root.after(0, apply)
            except Exception:
                pass

        threading.Thread(target=bg, daemon=True).start()

    def _prepend_files(self, paths, img=None):
        """새로 저장된 파일만 목록 맨 위에 추가(전체 다시 읽기 없음)."""
        rows = [w for w in self.list_inner.winfo_children()
                if getattr(w, "_sc_row", False)]
        if not rows:                 # 비어 있음/폴더 없음 안내 상태 → 새로 그림
            self.refresh_list()
            return
        if img is not None and len(paths) == 1:
            self._thumb_make(paths[0], img)
        pending = []
        for path in paths:
            lbl = self._add_row(path, top=True)
            if lbl is not None:
                pending.append((path, lbl))
        self._load_thumbs_async(pending)
        # 최대 개수 초과분(화면 맨 아래 = 가장 오래된 것) 제거
        # (winfo_children 은 '만든 순서'라 방금 넣은 항목이 맨 뒤 → 화면 순서인 pack_slaves 사용)
        rows = [w for w in self.list_inner.pack_slaves()
                if getattr(w, "_sc_row", False)]
        for r in rows[self.LIST_MAX:]:
            try:
                r._sc_sep.destroy()
                r.destroy()
            except Exception:
                pass

    def refresh_list(self):
        self._list_gen = getattr(self, "_list_gen", 0) + 1
        if not hasattr(self, "_thumb_cache"):
            self._thumb_cache = {}
        for w in self.list_inner.winfo_children():
            w.destroy()
        self._thumbs.clear()
        d = self.save_dir.get()
        if not os.path.isdir(d):
            tk.Label(self.list_inner, text=self.t("folder_missing"),
                     bg=MC["bg"], fg=MC["muted"], font=self.f_text).pack(
                         anchor="w", padx=6, pady=6)
            return
        files = [os.path.join(d, f) for f in os.listdir(d)
                 if f.lower().endswith(".png")]
        files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        if not files:
            tk.Label(self.list_inner, text=self.t("no_files"),
                     bg=MC["bg"], fg=MC["muted"], font=self.f_text).pack(
                         anchor="w", padx=6, pady=6)
            return
        pending = []
        for path in files[:self.LIST_MAX]:
            lbl = self._add_row(path)
            if lbl is not None:
                pending.append((path, lbl))
        self._load_thumbs_async(pending)       # 썸네일은 백그라운드에서

    def _add_row(self, path, top=False):
        """목록 한 줄 추가. 썸네일이 캐시에 없으면 자리만 만들고 그 Label 을 돌려준다
        (나중에 백그라운드에서 채움). top=True 면 목록 맨 위에 넣는다."""
        C = MC
        if not hasattr(self, "_thumb_cache"):
            self._thumb_cache = {}
        kids = self.list_inner.pack_slaves()     # 화면에 보이는 순서
        first = kids[0] if (top and kids) else None
        row = tk.Frame(self.list_inner, bg=C["white"])
        if first is not None:
            row.pack(fill="x", before=first)
        else:
            row.pack(fill="x")
        row._sc_row = True
        row._sc_path = path
        inner = tk.Frame(row, bg=C["white"])
        inner.pack(fill="x", padx=4, pady=4)
        pending = None
        im = self._thumb_cached(path)
        if im is not None:
            photo = ImageTk.PhotoImage(im)
            self._thumbs.append(photo)
            thumb = tk.Label(inner, image=photo, bg=C["white"])
        else:
            thumb = tk.Label(inner, text="…", width=12, height=4, bg=C["white"],
                             fg=C["muted"])
            pending = thumb
        thumb.pack(side="left")
        # 열기/복사 버튼(오른쪽 먼저 배치해 폭을 확보 → 파일명이 침범 못 함)
        btns = tk.Frame(inner, bg=C["white"])
        btns.pack(side="right")
        obtn = RoundButton(btns, text=self.t("btn_open_item"), kind="secondary",
                           icon="external-link",
                           min_width=52, command=lambda p=path: open_path(p))
        obtn.pack(anchor="e")
        copy_btn = RoundButton(btns, text=self.t("btn_copy"), kind="secondary", icon="copy",
                               min_width=52)
        copy_btn.command = (lambda p=path, b=copy_btn: self._copy_image(p, b))
        copy_btn.pack(anchor="e", pady=(4, 0))
        del_btn = RoundButton(btns, text=self.t("btn_delete"), kind="danger", icon="trash-2",
                              min_width=52,
                              command=lambda p=path: self._delete_image(p))
        del_btn.pack(anchor="e", pady=(4, 0))
        # 파일 정보(남은 공간) — 파일명은 .png 앞에서 말줄임
        try:
            with Image.open(path) as im2:
                w, h = im2.size
        except Exception:
            w = h = 0
        mtime = datetime.fromtimestamp(os.path.getmtime(path)).strftime(
            "%Y-%m-%d %H:%M:%S")
        info = tk.Frame(inner, bg=C["white"])
        info.pack(side="left", fill="x", expand=True, padx=10)
        fullname = os.path.basename(path)
        l1 = tk.Label(info, text=fullname, bg=C["white"], fg=C["text"],
                      font=self.f_bold, anchor="w")
        l1.pack(anchor="w", fill="x")
        l1.bind("<Configure>",
                lambda e, lb=l1, nm=fullname: self._fit_name(lb, nm))
        l2 = tk.Label(info, text=f"{w} x {h} px", bg=C["white"],
                      fg=C["muted"], font=self.f_cap, anchor="w")
        l2.pack(anchor="w")
        l3 = tk.Label(info, text=mtime, bg=C["white"], fg=C["muted"],
                      font=self.f_cap, anchor="w")
        l3.pack(anchor="w")

        # 하단 구분선
        sep = tk.Frame(self.list_inner, bg=C["border"], height=1)
        sep.pack(fill="x", after=row)
        row._sc_sep = sep

        # Hover(연블루) — 항목의 tk 위젯 배경 전환(라운드 버튼 여백도 함께)
        hover_widgets = [row, inner, thumb, info, l1, l2, l3, btns,
                         obtn, copy_btn, del_btn]

        def set_bg(color):
            for wd in hover_widgets:
                try:
                    wd.config(bg=color)
                except Exception:
                    pass

        for wd in (row, inner, thumb, info, l1, l2, l3):
            wd.bind("<Enter>", lambda e: set_bg(C["list_hover"]))
            wd.bind("<Leave>", lambda e: set_bg(C["white"]))
            # 항목(버튼 제외) 어디를 눌러도 자체 뷰어로 열기
            wd.bind("<Button-1>", lambda e, p=path: self.open_viewer(p))
            wd.configure(cursor="hand2")
        return pending

    def _fit_name(self, label, fullname):
        """이름 표시 폭에 맞춰, 넘칠 때만 확장자(.png)는 남기고 … 로 줄임.
        창 가로가 넓어지면 원래 이름 전체가 다시 보인다."""
        try:
            avail = label.winfo_width()
        except Exception:
            return
        if avail <= 1:
            return
        f = tkfont.Font(font=label.cget("font"))
        if f.measure(fullname) <= avail:
            if label.cget("text") != fullname:
                label.config(text=fullname)
            return
        root, ext = os.path.splitext(fullname)
        ell = "…"
        best = ell + ext
        lo, hi = 0, len(root)
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = root[:mid] + ell + ext
            if f.measure(cand) <= avail:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        if label.cget("text") != best:
            label.config(text=best)

    def open_viewer(self, path):
        """자체 파일 뷰어(보기·선 그리기·저장). 같은 파일이 열려 있으면 그 창을 앞으로."""
        viewers = self.__dict__.setdefault("_viewers", {})
        v = viewers.get(path)
        if v is not None:
            try:
                v.top.deiconify()
                v.top.lift()
                v.top.focus_force()
                return v
            except tk.TclError:
                viewers.pop(path, None)
        try:
            v = ImageViewer(self, path, on_saved=self._viewer_saved,
                            on_close=lambda vw: [viewers.pop(k, None) for k, x in
                                                 list(viewers.items()) if x is vw])
        except Exception:
            messagebox.showwarning(self.t("info_title"), self.t("viewer_open_fail"))
            return None
        viewers[path] = v
        return v

    def _viewer_saved(self, path):
        getattr(self, "_thumb_cache", {}).pop(path, None)
        if os.path.dirname(os.path.abspath(path)) == os.path.abspath(self.save_dir.get()):
            self.refresh_list()

    def _copy_image(self, path, btn):
        ok = copy_image_to_clipboard(path)
        if ok:
            btn.set_text(self.t("copied_mark"))
            self.root.after(3000, lambda: self._restore_copy_btn(btn))
        else:
            messagebox.showwarning(self.t("info_title"), self.t("copy_fail"))

    def _delete_image(self, path):
        name = os.path.basename(path)
        if not messagebox.askyesno(self.t("info_title"),
                                   self.t("confirm_delete_fmt", name=name)):
            return
        try:
            os.remove(path)
        except Exception:
            messagebox.showwarning(self.t("info_title"), self.t("delete_fail"))
        getattr(self, "_thumb_cache", {}).pop(path, None)
        self.refresh_list()

    def _restore_copy_btn(self, btn):
        try:
            btn.set_text(self.t("btn_copy"))
        except Exception:
            pass

    # ---------- 업데이트 확인 ----------
    def _auto_check_update(self):
        """시작 시 백그라운드로 조용히 확인 + 주기적 재확인."""
        if not (GITHUB_REPO and updater is not None):
            return

        def work():
            info = updater.check_latest(GITHUB_REPO, APP_VERSION)
            if info and info.get("newer"):
                self.root.after(0, lambda: self._on_update_found(info))

        threading.Thread(target=work, daemon=True).start()
        # 6시간마다 재확인
        self.root.after(6 * 3600 * 1000, self._auto_check_update)

    def _on_update_found(self, info):
        self._update_info = info
        self._show_update_banner(info)
        if (self.opt_auto_update.get() and info.get("download_url")
                and not self._pending_update and not os.environ.get("SCROLLCAPTURE_SELFTEST")):
            self._download_update(info, then="ask")

    def _show_update_banner(self, info):
        try:
            ver = info.get("tag") or ".".join(map(str, info.get("version", ())))
            self.update_lbl.config(text=self.t("update_avail_fmt", ver=ver))
            self.update_bar.pack(fill="x", before=self.btn_bar)
        except Exception:
            pass

    def _open_update(self):
        """[업데이트]: 확인 후 내려받아 설치하고 다시 시작."""
        info = self._update_info or {}
        if not info.get("download_url"):
            url = info.get("html_url")
            if url:
                webbrowser.open(url)
            return
        self.update_now(info, ask=True)

    def update_now(self, info, ask=True, done_cb=None):
        """새 버전으로 업데이트(AI Assistant·CLI 와 같은 흐름). ask=True 면 먼저 확인."""
        ver = info.get("tag") or ".".join(map(str, info.get("version", ())))
        if ask:
            q = self.t("upd_confirm_mac" if IS_MAC else "upd_confirm", ver=ver)
            if not messagebox.askyesno(self.t("info_title"), q, parent=self.root):
                if done_cb:
                    done_cb({"ok": False, "cancelled": True})
                return
        if self._pending_update:
            self._install_update(self._pending_update, done_cb)
            return
        self._download_update(info, then="install", done_cb=done_cb)

    def _download_update(self, info, then="ask", done_cb=None):
        if self._updating:
            return
        self._updating = True
        ver = info.get("tag") or ""

        def prog(got, total):
            pct = int(got * 100 / total) if total else 0
            self.root.after(0, lambda: self.status.set(self.t("upd_downloading", pct=pct)))

        def work():
            try:
                path = updater.download(info, progress_cb=prog)
            except Exception as e:
                msg = str(e)

                def fail():
                    self._updating = False
                    self._log("program", False, "upd_fail", msg=msg)
                    self.status.set(self.t("upd_failed", msg=msg))
                    if done_cb:
                        done_cb({"ok": False, "error": msg})
                self.root.after(0, fail)
                return

            def ok():
                self._updating = False
                self._pending_update = path
                self._log("program", True, "upd_got", ver=ver)
                if then == "install":
                    self._install_update(path, done_cb)
                    return
                self.status.set(self.t("upd_ready", ver=ver))
                if then == "ask":
                    q = self.t("upd_confirm_mac" if IS_MAC else "upd_confirm", ver=ver)
                    if messagebox.askyesno(self.t("info_title"), q, parent=self.root):
                        self._install_update(path, done_cb)
            self.root.after(0, ok)

        threading.Thread(target=work, daemon=True).start()

    def _install_update(self, path, done_cb=None):
        try:
            updater.install(path)
        except Exception as e:
            self._log("program", False, "upd_fail", msg=e)
            self.status.set(self.t("upd_failed", msg=str(e)))
            if done_cb:
                done_cb({"ok": False, "error": str(e)})
            return
        self.status.set(self.t("upd_installing"))
        self._log("program", True, "upd_install", ver=os.path.basename(path))
        if done_cb:
            done_cb({"ok": True, "installing": True})
        self._updating = True              # quit_app 에서 다시 설치하지 않게
        self.root.after(800, self.quit_app)

    def _check_update_manual(self):
        if not (GITHUB_REPO and updater is not None):
            return

        def work():
            info = updater.check_latest(GITHUB_REPO, APP_VERSION)
            self.root.after(0, lambda: self._manual_result(info))

        threading.Thread(target=work, daemon=True).start()

    def _manual_result(self, info):
        if info is None:
            msg = self.t("update_fail")
            why = getattr(updater, "last_error", "")
            if why:
                msg = f"{msg}\n\n({why})"
            messagebox.showwarning(self.t("info_title"), msg)
        elif info.get("newer"):
            self._on_update_found(info)
            ver = info.get("tag") or ".".join(map(str, info.get("version", ())))
            messagebox.showinfo(self.t("info_title"),
                                self.t("update_avail_fmt", ver=ver))
        else:
            messagebox.showinfo(self.t("info_title"), self.t("update_latest"))

    def run(self):
        self.root.mainloop()


def copy_image_to_clipboard(path):
    """PNG 파일을 클립보드에 이미지(CF_DIB)로 복사."""
    if IS_MAC:
        try:
            with open(path, "rb") as f:
                return pm.copy_png_bytes(f.read())
        except Exception:
            return False
    try:
        img = Image.open(path).convert("RGB")
        out = io.BytesIO()
        img.save(out, "BMP")
        data = out.getvalue()[14:]  # BMP 파일 헤더(14바이트) 제거 → DIB
        out.close()
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:
        return False


def copy_ndarray_to_clipboard(img_bgr):
    """메모리의 이미지(BGR ndarray)를 클립보드에 이미지(CF_DIB)로 복사.
    분할 저장 시 파일로 나뉜 원본 '전체'를 그대로 복사하는 데 사용."""
    if IS_MAC:
        ok, buf = cv2.imencode(".png", img_bgr)
        big = img_bgr.shape[0] * img_bgr.shape[1] > 12_000_000
        return bool(ok) and pm.copy_png_bytes(buf.tobytes(), with_tiff=not big)
    try:
        rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        out = io.BytesIO()
        Image.fromarray(rgb).save(out, "BMP")
        data = out.getvalue()[14:]  # BMP 파일 헤더 제거 → DIB
        out.close()
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:
        return False


class _SelftestLog(list):
    """자체 점검 결과: 한 줄 추가할 때마다 파일에 즉시 기록(멈추거나 죽어도 남도록)."""

    def __init__(self, path):
        super().__init__()
        self.path = path

    def append(self, line):
        super().append(line)
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write("\n".join(self) + "\n")
        except Exception:
            pass
        print(line, flush=True)


def _selftest(app, out_path):
    """빌드 검증용(CI): UI 생성 후 플랫폼 기능을 점검하고 결과를 기록한 뒤 종료.
    SCROLLCAPTURE_SELFTEST=<결과 파일 경로> 환경변수로 실행."""
    lines, failed = _SelftestLog(out_path), False

    def check(name, fn):
        nonlocal failed
        try:
            lines.append(f"OK   {name}: {fn()}")
        except Exception as e:
            failed = True
            lines.append(f"FAIL {name}: {type(e).__name__}: {e}")

    check("platform", lambda: sys.platform)
    check("monitors", get_monitors)
    check("primary", primary_screen)
    check("virtual", virtual_screen)

    def _grab():
        x, y, w, h = primary_screen()
        with screen_grabber() as sct:
            img = grab(sct, (x + 10, y + 40, 200, 120))
        return img.shape

    check("grab", _grab)

    def _freeze():
        x, y, w, h = primary_screen()
        return crop_frozen(freeze_screen(), (x + 10, y + 40, 200, 120)).shape

    check("freeze_crop", _freeze)
    check("icons", lambda: len(app._icon_imgs))
    check("list_rows", lambda: len(app.list_inner.winfo_children()))

    def _list_prepend():
        # 목록이 가득 찬 상태(LIST_MAX 초과)에서도 새 파일이 맨 위에 나타나는지
        import shutil
        import tempfile
        saved = app.save_dir.get()
        tmp = tempfile.mkdtemp(prefix="sc_list_")
        try:
            n = app.LIST_MAX + 2
            for i in range(n):
                p = os.path.join(tmp, f"old_{i:03d}.png")
                Image.new("RGB", (4, 4)).save(p)
                os.utime(p, (1000000 + i, 1000000 + i))
            app.save_dir.set(tmp)
            app.refresh_list()
            for name in ("new_1.png", "new_2.png"):
                p = os.path.join(tmp, name)
                Image.new("RGB", (4, 4)).save(p)
                app._prepend_files([p])
            rows = [w for w in app.list_inner.pack_slaves()
                    if getattr(w, "_sc_row", False)]
            names = [os.path.basename(r._sc_path) for r in rows]
            if names[:2] != ["new_2.png", "new_1.png"] or len(names) != app.LIST_MAX:
                raise RuntimeError(f"{len(names)} rows, top={names[:3]}")
            return names[:2]
        finally:
            app.save_dir.set(saved)
            app.refresh_list()
            shutil.rmtree(tmp, ignore_errors=True)

    check("list_prepend", _list_prepend)

    def _viewer():
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="sc_view_")
        try:
            p = os.path.join(tmp, "v.png")
            Image.new("RGB", (400, 3000), (255, 255, 255)).save(p)
            v = app.open_viewer(p)
            app.root.update()
            v.set_mode("draw")
            v.add_stroke(("#E53935", 6, [(50, 100), (350, 100), (350, 2900)]))
            app.root.update()
            v.set_zoom(1.0)
            app.root.update()
            v.undo()
            v.add_stroke(("#1E88E5", 6, [(20, 20), (380, 2980)]))
            if not v.save():
                raise RuntimeError("save failed")
            v.close()
            with Image.open(p) as im:
                px = im.convert("RGB").getpixel((200, 1500))
                red = im.convert("RGB").getpixel((200, 100))
            if px[2] < 150 or px[0] > 120 or red != (255, 255, 255):
                raise RuntimeError(f"pixels {px} {red}")
            return px
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    check("viewer_draw_save", _viewer)

    def _viewer_edit():
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="sc_view2_")
        try:
            p = os.path.join(tmp, "e.png")
            Image.new("RGB", (600, 2000), (255, 255, 255)).save(p)
            v = app.open_viewer(p)
            app.root.update()
            v.set_tool("rect")
            v.fill = "#FFFF00"
            v.add_op({"kind": "rect", "color": "#FF0000", "width": 4, "fill": "#FFFF00",
                      "p0": (100, 100), "p1": (300, 300)})
            for k in ("tri", "oval"):
                v.add_op({"kind": k, "color": "#0000FF", "width": 3, "fill": None,
                          "p0": (320, 100), "p1": (500, 300)})
            for k in ("line", "arrow_l", "arrow_r", "arrow_b"):
                v.add_op({"kind": k, "color": "#00B050", "width": 5,
                          "p0": (50, 500), "p1": (550, 700)})
            app.root.update()
            v.set_crop((50, 50, 450, 450))
            if not v.apply_crop():
                raise RuntimeError("crop failed")
            v.undo()                                    # 자르기 되돌리기 → 도형 복원
            if v.img.size != (600, 2000) or len(v.shapes) != 7:
                raise RuntimeError(f"undo crop {v.img.size} {len(v.shapes)}")
            v.set_crop((50, 50, 450, 450))
            v.apply_crop()
            v.add_op({"kind": "pen", "color": "#000000", "width": 3,
                      "pts": [(10, 380), (390, 380)]})
            if not v.save():
                raise RuntimeError("save failed")
            v.close()
            with Image.open(p) as im:
                im = im.convert("RGB")
                size = im.size
                inside = im.getpixel((150, 150))      # 노란 면(자른 뒤 좌표)
                edge = im.getpixel((50, 100))         # 빨간 테두리
                pen = im.getpixel((200, 380))
            if (size != (400, 400) or inside != (255, 255, 0) or edge[0] < 200
                    or edge[1] > 80 or pen != (0, 0, 0)):
                raise RuntimeError(f"pixels {size} {inside} {edge} {pen}")
            return size
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    check("viewer_shapes_crop", _viewer_edit)

    # ---- AI 어시스턴트 ----
    def _ai_panel():
        import ai_ui
        if app.chat is not None:          # 설정에서 이미 켜져 있으면 끄고 시작
            app.opt_ai.set(False)
            app._toggle_ai()
            app.root.update()
        app.root.update_idletasks()
        w0 = app.root.winfo_width()
        app.opt_ai.set(True)
        app._toggle_ai()
        app.root.update()
        w1 = app.root.winfo_width()
        ch = app.chat
        if ch is None or not ch.winfo_ismapped():
            raise RuntimeError("chat panel not shown")
        if w1 - w0 < ai_ui.CHAT_W - 20:
            raise RuntimeError(f"window not widened {w0}->{w1}")
        if ch.winfo_height() < app.root.winfo_height() - 20:
            raise RuntimeError("chat panel is not full height")
        ch.set_input("/")
        app.root.update()
        n = len(ch.popup.items)
        tip = ch.popup.tip is not None
        ch.set_input("/cr")
        app.root.update()
        one = list(ch.popup.items)
        ch.popup.close()
        ch.set_input("")
        if n != len(ai_ui.SLASH) or not tip or one != ["crop"]:
            raise RuntimeError(f"slash popup {n} {tip} {one}")
        return f"{w0}->{w1} slash={n}"

    check("ai_panel_slash", _ai_panel)

    def _ai_slash_parse():
        import ai_ui
        cases = {
            "/scroll": {"cmd": "pick", "pick": "window", "scroll": True},
            "/scroll chrome --sticky": {"cmd": "scroll", "window": "chrome",
                                        "sticky": True},
            "/shot monitor 2": {"cmd": "shot", "monitor": "2"},
            "/scroll region --from-current": {"cmd": "pick", "pick": "region",
                                              "scroll": True, "from_current": True},
            "/crop --top 120": {"cmd": "crop", "file": "last", "trim_top": 120},
        }
        for s, want in cases.items():
            got = ai_ui.parse_slash(s)[0]
            if got != want:
                raise RuntimeError(f"{s}: {got}")
        if ai_ui.parse_slash("/nope") is not None:
            raise RuntimeError("unknown command accepted")
        return len(cases)

    check("ai_slash_parse", _ai_slash_parse)

    def _ai_chat_flow():
        # 가짜 AI: 질문에는 답만(캡처 실행 없음), '/monitors' 는 AI 없이 실행,
        # 대화 맥락은 패널을 껐다 켜도 유지, 여러 창 후보는 채팅에서 고르기
        ch = app.chat
        os.environ["SC_AI_FAKE"] = "1"
        try:
            ch.clear()
            ch.set_input("모니터 자동 선택은 안되니?")
            ch.send()
            t0 = time.time()
            while ch.busy and time.time() - t0 < 10:
                app.root.update()
                time.sleep(0.05)
            txt = ch.text.get("1.0", "end")
            if "답변" not in txt or getattr(ch, "groups", {}):
                raise RuntimeError(f"question not answered / ran tools: {txt[-200:]!r}")
            if len(app._ai_history) != 2:
                raise RuntimeError(f"history {app._ai_history}")
            ch.set_input("/monitors")
            ch.send()
            app.root.update()
            txt = ch.text.get("1.0", "end")
            if "1:" not in txt:
                raise RuntimeError(f"monitors not listed: {txt[-200:]!r}")
            # 패널을 껐다 켜도 대화가 남는지
            app.opt_ai.set(False)
            app._toggle_ai()
            app.opt_ai.set(True)
            app._toggle_ai()
            app.root.update()
            ch = app.chat
            txt = ch.text.get("1.0", "end")
            if "모니터 자동 선택은 안되니?" not in txt or len(app._ai_history) != 2:
                raise RuntimeError(f"context lost: {txt[-200:]!r}")
            # 후보 창 고르기(미리보기 포함)
            import capture_api as api
            ws = [w for w in api.list_windows()["windows"] if not w["minimized"]][:2]
            if ws:
                n0 = len(ch._imgs)
                ch.run_actions([{"cmd": "choose", "choices": [str(w["id"]) for w in ws],
                                 "scroll": False}])
                app.root.update()
                txt = ch.text.get("1.0", "end")
                if ws[0]["app"] not in txt:
                    raise RuntimeError(f"choices not shown: {txt[-200:]!r}")
                thumbs = len(ch._imgs) - n0
            else:
                thumbs = "no windows"
            # '/' 목록에서 고른 뒤 선택 표시가 남지 않는지
            ch.set_input("/scroll ")
            app.root.update()
            app.root.after(60)
            app.root.update()
            sel = ch.input.tag_ranges("sel")
            if sel:
                raise RuntimeError("input text left selected")
            ch.set_input("")
            return f"answered, context kept, choices thumbs={thumbs}"
        finally:
            os.environ.pop("SC_AI_FAKE", None)

    check("ai_chat_flow", _ai_chat_flow)

    def _ai_secrets():
        import ai_assist as A
        old = A.load_secrets()
        try:
            A.set_api_key("anthropic", "sk-ant-selftest-0123456789")
            with open(A._secrets_path(), "rb") as f:
                raw = f.read()
            if b"sk-ant" in raw or b"selftest" in raw:
                raise RuntimeError("secret stored as plain text")
            if A.get_api_key("anthropic") != "sk-ant-selftest-0123456789":
                raise RuntimeError("round trip failed")
            return f"{len(raw)} bytes encrypted"
        finally:
            A.save_secrets(old)

    check("ai_secrets_encrypted", _ai_secrets)

    def _ai_profiles():
        # 여러 AI 연결 등록 → 선택한 것만 사용, 키는 프로필마다 따로
        import ai_assist as A
        cfg = {"ai": {"active": "p2", "profiles": [
            {"id": "p1", "name": "A", "mode": "api", "provider": "anthropic"},
            {"id": "p2", "name": "B", "mode": "api", "provider": "openai"},
            {"id": "p3", "name": "", "mode": "sub", "provider": "codex"}]}}
        old = A.load_secrets()
        try:
            A.set_api_key("p1", "key-one-0000000000")
            A.set_api_key("p2", "key-two-0000000000")
            if A.active_profile(cfg)["name"] != "B":
                raise RuntimeError("active profile")
            if A.get_api_key("p1") == A.get_api_key("p2"):
                raise RuntimeError("keys not separate")
            if not A.is_configured(cfg):
                raise RuntimeError("active profile with key not ready")
            cfg["ai"]["active"] = "gone"
            if A.active_profile(cfg)["id"] != "p1":
                raise RuntimeError("fallback to first profile")
            A.prune_keys(["p1"])
            if A.get_api_key("p2"):
                raise RuntimeError("deleted profile key kept")
            return A.profile_label(cfg["ai"]["profiles"][2])
        finally:
            A.save_secrets(old)

    check("ai_profiles", _ai_profiles)

    def _ai_tool_groups():
        import tempfile
        # 채팅의 도구 사용 묶음: 처음엔 접힘, 누르면 펼침, 상태(완료/실패) 갱신
        ch = app.chat if app.chat is not None else None
        if ch is None:
            raise RuntimeError("chat panel missing")
        ch.clear()
        ch.run_actions([{"cmd": "list_monitors"},
                        {"cmd": "crop", "file": os.path.join(
                            tempfile.gettempdir(), "no_such_sc.png"), "trim_top": 5}])
        t0 = time.time()
        while (ch.busy or ch.queue) and time.time() - t0 < 5:
            app.root.update()
            time.sleep(0.02)
        app.root.update()
        g = max(ch.groups)
        if not ch.text.tag_cget(f"gd{g}", "elide"):
            raise RuntimeError("group not collapsed")
        head = ch.text.get(*ch.text.tag_ranges(f"gs{g}"))
        ch._toggle_group(g)
        opened = str(ch.text.tag_cget(f"gd{g}", "elide")) in ("0", "False", "")
        detail = ch.text.get(*ch.text.tag_ranges(f"gd{g}"))
        if "sccap monitors" not in detail or "sccap crop" not in detail or not opened:
            raise RuntimeError(f"detail {detail!r} opened={opened}")
        return f"{head} / {len(detail.strip().splitlines())} lines"

    def _usage_log_trim():
        import shutil
        import tempfile
        import usage_log
        tmpd = tempfile.mkdtemp(prefix="sc_ulog_")
        os.environ["SC_USAGE_LOG"] = os.path.join(tmpd, "u.jsonl")
        os.environ["SC_USAGE_LOG_MAX"] = "20000"
        try:
            for i in range(400):
                usage_log.log("cli", "scroll", args=["--window", str(i)], ok=True,
                              api_key="should-not-appear")
            size = os.path.getsize(usage_log.log_path())
            with open(usage_log.log_path(), encoding="utf-8") as f:
                txt = f.read()
            last = usage_log.tail(1)[0]
            if size > 20000 or '"0"]' in txt or last["args"][1] != "399":
                raise RuntimeError(f"size {size} last {last}")
            if "should-not-appear" in txt:
                raise RuntimeError("secret logged")
            return f"{size} bytes, oldest dropped"
        finally:
            os.environ.pop("SC_USAGE_LOG", None)
            os.environ.pop("SC_USAGE_LOG_MAX", None)
            shutil.rmtree(tmpd, ignore_errors=True)

    if app.chat is None:
        app.opt_ai.set(True)
        app._toggle_ai()
    check("ai_tool_groups", _ai_tool_groups)
    check("usage_log_trim", _usage_log_trim)

    def _ai_off():
        w1 = app.root.winfo_width()
        app.opt_ai.set(False)
        app._toggle_ai()
        app.root.update()
        if app.chat is not None:
            raise RuntimeError("chat still open")
        return f"{w1}->{app.root.winfo_width()}"

    check("ai_panel_off", _ai_off)

    def _cli_parse():
        import sccap
        ap = sccap.build_parser()
        a = ap.parse_args(["scroll", "--window", "chrome", "--sticky",
                           "--max-height", "5000"])
        if not (a.window == "chrome" and a.sticky and a.max_height == 5000):
            raise RuntimeError(str(a))
        txt = sccap.skill_text()
        if "{{SCCAP}}" in txt or "name: scroll-capture" not in txt:
            raise RuntimeError("skill text")
        return sccap.cli_command()

    check("cli_parse_skill", _cli_parse)

    def _ai_sdk():
        # 배포본에 API 연결용 SDK 가 들어 있는지(실제 호출은 하지 않음)
        import anthropic
        c = anthropic.Anthropic(api_key="sk-ant-selftest")
        return f"anthropic {anthropic.__version__} {type(c.messages).__name__}"

    check("ai_sdk_bundled", _ai_sdk)

    # ---- 메인 화면 아이콘 토글 / 설정 창 / Lucide ----
    def _lucide():
        import lucide
        im = lucide.icon("settings", 24, "#000000")
        a_ = im.getchannel("A")
        n = sum(1 for v in a_.getdata() if v > 128)
        if n < 30:
            raise RuntimeError(f"icon empty ({n})")
        return f"{len(os.listdir(lucide._base_dir()))} files, settings={n}px"

    check("lucide_icons", _lucide)

    def _toggles():
        tg = app.opt_toggles
        if len(tg) != 10 or "speed" not in tg or list(tg)[0] != "horizontal":
            raise RuntimeError(f"{len(tg)} toggles, first {list(tg)[:1]}")
        app.root.update()
        row_w = tg["horizontal"].master.winfo_width()
        right = max(t_.winfo_x() + t_.winfo_width() for t_ in tg.values())
        if right > row_w + 1:
            raise RuntimeError(f"toggles overflow {right} > {row_w}")
        # 가로 아이콘: 켜면 설정(horizontal)에 저장, 다시 끄면 세로
        hz = tg["horizontal"]
        hz.update()
        e0 = type("E", (), {"x": 5, "y": 5})()
        hz._click(e0)
        app.root.update()
        h_on = bool(load_cfg().get("horizontal"))
        hz._click(e0)
        app.root.update()
        if not h_on or load_cfg().get("horizontal") is not False:
            raise RuntimeError("horizontal toggle not saved")
        if not app.settings_btn.winfo_ismapped():
            raise RuntimeError("settings button not in the options title")
        before = app.opt_sticky.get()
        t = tg["sticky"]
        t.update()
        ev = type("E", (), {"x": 5, "y": 5})()
        t._click(ev)                               # 누르면 켜짐/꺼짐
        app.root.update()
        after = app.opt_sticky.get()
        t._click(ev)
        app.root.update()
        if after == before or app.opt_sticky.get() != before:
            raise RuntimeError("toggle did not flip")
        app._open_settings()
        app.root.update()
        w = app._settings_win
        n = n_radio = 0
        stack = [w]
        while stack:
            x = stack.pop()
            stack.extend(x.winfo_children())
            n += x.winfo_class() == "TCheckbutton"
            n_radio += x.winfo_class() == "TRadiobutton"
        geo = (w.winfo_width(), w.winfo_height())
        w.destroy()
        app._settings_win = None
        if n < 10 or n_radio != 2:
            raise RuntimeError(f"settings has {n} checkboxes, {n_radio} direction radios")
        return f"10 toggles (first: horizontal, fits {right}/{row_w}px), settings {geo} {n} options + direction"

    check("option_toggles_settings", _toggles)

    def _adjust():
        # 속도·높이 분할 아이콘을 켜면 아래에 조절 막대(하나면 전체 폭, 둘이면 반씩)
        saved = (app.opt_speed.get(), app.opt_split_enabled.get(), app.speed_idx.get(),
                 app.split_height_var.get())
        ev = type("E", (), {"x": 5, "y": 5})
        try:
            app.opt_speed.set(False)
            app.opt_split_enabled.set(False)
            app._layout_adjust()
            app.root.update()
            if app.adj.winfo_ismapped():
                raise RuntimeError("adjust area shown with both off")
            if app._capture_speed() != 1.0:
                raise RuntimeError("speed off but not 1x")
            app.opt_toggles["speed"]._click(ev())
            app.root.update()
            full = app.speed_tick.winfo_width()
            if not app.speed_tick.winfo_ismapped() or full < app.adj.winfo_width() - 10:
                raise RuntimeError(f"speed slider not full width {full}")
            app.opt_toggles["split"]._click(ev())
            app.root.update()
            half = app.split_tick.winfo_width()
            if not (app.adj.winfo_width() * 0.35 < half < app.adj.winfo_width() * 0.6):
                raise RuntimeError(f"split slider not half width {half}/{app.adj.winfo_width()}")
            sl = app.split_tick
            x0, x1, _ = sl._geom()
            X = lambda v: sl.x_of(v, x0, x1)
            cases = {X(2000) + 4: 2000,                      # 눈금 가까이 → 눈금
                     (X(1000) + X(2000)) / 2: 1500,          # 1,000~5,000: 500 단위
                     X(100) + (X(500) - X(100)) / 4: 200,    # 100~1,000: 100 단위
                     X(5000) + (X(10000) - X(5000)) * 0.4: 7000,   # 5,000~: 1,000 단위
                     -50: 100, 10 ** 5: 10000}               # 범위 밖은 끝값
            bad = {round(x): (sl.value_at(x), v) for x, v in cases.items()
                   if sl.value_at(x) != v}
            if bad:
                raise RuntimeError(f"split snap {bad}")
            e = ev()
            e.x = X(3000)
            sl._drag(e)
            if app._split_height() != 3000:
                raise RuntimeError(f"drag -> {app._split_height()}")
            app.speed_idx.set(3)
            if app._capture_speed() != SPEED_VALUES[3]:
                raise RuntimeError("speed on but not applied")
            return f"full {full}px, half {half}px, snap ok"
        finally:
            app.opt_speed.set(saved[0])
            app.opt_split_enabled.set(saved[1])
            app.speed_idx.set(saved[2])
            app.split_height_var.set(saved[3])
            app._layout_adjust()
            app._save_cfg()

    check("option_adjust_sliders", _adjust)

    def _viewer_select():
        # 선택 도구: 잡고 끌면 잘라서 이동(원래 자리 흰색) · 지우기 · 되돌리기 · 붙여넣기
        # 자르기: 모서리 손잡이로 크기 조절, 바깥을 끌면 새로 선택 / 이전·다음 이미지
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="sc_view3_")
        try:
            paths = []
            for i in range(3):
                q = os.path.join(tmp, f"n{i}.png")
                im = Image.new("RGB", (400, 300), (255, 255, 255))
                im.paste((255, 0, 0), (50, 50, 150, 150))
                im.save(q)
                os.utime(q, (time.time() - 100 * i, time.time() - 100 * i))
                paths.append(q)
            v = app.open_viewer(paths[1])
            app.root.update()
            v.set_zoom(1.0)
            app.root.update()

            def ev(ix, iy):
                e = type("E", (), {})()
                e.x = ix * v.scale - v.cv.canvasx(0)
                e.y = iy * v.scale - v.cv.canvasy(0)
                e.state = 0
                return e
            v.set_selection((50, 50, 150, 150))
            v._on_press(ev(100, 100))                 # 안을 잡고
            v._on_drag(ev(200, 100))
            v._on_drag(ev(300, 100))                  # 오른쪽으로 200px
            v._on_release(ev(300, 100))
            if v.float_box is None or round(v.float_box[0]) != 250:
                raise RuntimeError(f"move {v.float_box}")
            v.set_mode("view")                        # 내려놓기
            moved = v.img.getpixel((300, 100)), v.img.getpixel((100, 100))
            if moved != ((255, 0, 0), (255, 255, 255)):
                raise RuntimeError(f"moved pixels {moved}")
            v.set_selection((250, 50, 300, 100))
            v.sel_delete()
            if v.img.getpixel((260, 60)) != (255, 255, 255):
                raise RuntimeError("delete did not fill white")
            v.undo()
            if v.img.getpixel((260, 60)) != (255, 0, 0):
                raise RuntimeError("undo delete")
            v.paste_image(Image.new("RGB", (30, 30), (0, 0, 255)))
            if v.tool != "select" or v.float_img is None:
                raise RuntimeError("paste is not a movable object")
            bx = v.float_box
            v._on_press(ev(bx[0] + 10, bx[1] + 10))
            v._on_drag(ev(15, 215))
            v._on_release(ev(15, 215))
            v._commit_float()
            if v.img.getpixel((10, 210)) != (0, 0, 255):
                raise RuntimeError(f"paste+move pixels {v.float_box}")
            copied = "skipped"
            if os.environ.get("CI"):                  # 사용자 PC 의 클립보드는 건드리지 않음
                v.set_selection((0, 200, 40, 240))
                copied = v.sel_copy()
            # 자르기 손잡이
            v.set_crop((10, 10, 100, 100))
            v._on_press(ev(100, 100))                 # 오른쪽 아래 모서리
            v._on_drag(ev(200, 150))
            v._on_release(ev(200, 150))
            if v.crop_box != (10, 10, 200, 150):
                raise RuntimeError(f"crop handle {v.crop_box}")
            v._on_press(ev(300, 250))                 # 바깥을 끌면 새로
            v._on_drag(ev(350, 290))
            v._on_release(ev(350, 290))
            if v.crop_box != (300, 250, 350, 290):
                raise RuntimeError(f"crop new {v.crop_box}")
            v.set_mode("view")
            if not v.save():
                raise RuntimeError("save failed")
            # 이전/다음
            v._nav_on = True
            v._nav_list = v._siblings()
            v._draw_nav()
            items = [v.cv.itemcget(i, "text") for i in v.cv.find_withtag("nav")
                     if v.cv.type(i) == "text"]
            # 저장하면 최신 파일이 되어 맨 앞(메인 목록과 같은 순서): n1, n0, n2
            if v.nav(1) is not True or os.path.basename(v.path) != "n0.png":
                raise RuntimeError(f"next -> {v.path}")
            app.root.update()
            items2 = [v.cv.itemcget(i, "text") for i in v.cv.find_withtag("nav")
                      if v.cv.type(i) == "text"]
            if not v.nav(1) or v.nav(1) or not v.nav(-1)                     or os.path.basename(v.path) != "n0.png":
                raise RuntimeError(f"nav bounds {v.path}")
            v.close()
            with Image.open(paths[1]) as im:
                saved_px = im.convert("RGB").getpixel((10, 210))
            if saved_px != (0, 0, 255) or items != ["1/3"] or items2 != ["2/3"]:
                raise RuntimeError(f"saved {saved_px} counter {items} {items2}")
            return f"move/delete/undo/paste/crop handles ok, copy={copied}, counter {items}"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    check("viewer_select_crop_nav", _viewer_select)

    def _viewer_objects():
        """객체 선택: 선 2개 → 상자 → 첫 선 옮기기 → 상자 대각선 크기 조절 → 둘째 선 지우기,
        Ctrl/Shift 여러 개 고르기 · 비율 유지 크기 조절 · 되돌리기 · 저장."""
        import tempfile
        import shutil
        tmp = tempfile.mkdtemp(prefix="sc_obj_")
        try:
            q = os.path.join(tmp, "o.png")
            Image.new("RGB", (600, 400), (255, 255, 255)).save(q)
            v = app.open_viewer(q)
            app.root.update()
            v.set_zoom(1.0)
            app.root.update()

            def ev(ix, iy, state=0):
                e = type("E", (), {})()
                e.x = ix * v.scale - v.cv.canvasx(0)
                e.y = iy * v.scale - v.cv.canvasy(0)
                e.state = state
                return e

            def drag(a, b, state=0):
                v._on_press(ev(*a, state))
                v._on_drag(ev((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, state))
                v._on_drag(ev(*b, state))
                v._on_release(ev(*b, state))
            v.set_tool("line")
            drag((50, 50), (150, 50))                 # 첫 번째 선
            drag((50, 300), (150, 300))               # 두 번째 선
            v.set_tool("rect")
            drag((300, 100), (400, 200))              # 상자
            if len(v.shapes) != 3:
                raise RuntimeError(f"draw {len(v.shapes)}")
            l1, l2, box = (op for op, _ in v.shapes)
            v.set_tool("object")
            if v.TOOLS[0] != "object":
                raise RuntimeError("object tool is not first")
            drag((100, 51), (100, 151))               # 첫 선 잡고 아래로 100
            if [round(c) for c in l1["p0"] + l1["p1"]] != [50, 150, 150, 150]:
                raise RuntimeError(f"move line {l1['p0']} {l1['p1']}")
            v._on_press(ev(350, 100))                 # 상자 선택(윗변)
            v._on_release(ev(350, 100))
            drag((400, 200), (450, 260))              # 오른쪽 아래 손잡이 → 대각선
            g = [round(c) for c in v._op_geom(box)]
            if g != [300, 100, 450, 260]:
                raise RuntimeError(f"resize box {g}")
            v._on_press(ev(100, 300))                 # 둘째 선 선택 후 Delete
            v._on_release(ev(100, 300))
            v.sel_delete()
            if any(op is l2 for op, _ in v.shapes) or len(v.shapes) != 2:
                raise RuntimeError("delete line")
            # 여러 개: 빈 곳 클릭 → 해제, Ctrl+클릭 추가, Shift+클릭 제외/추가
            v._on_press(ev(550, 380))
            v._on_release(ev(550, 380))
            v._on_press(ev(100, 150))
            v._on_release(ev(100, 150))
            v._on_press(ev(350, 100, 0x0004))        # Ctrl: 추가
            v._on_release(ev(350, 100))
            n_ctrl = len(v.obj_sel)
            v._on_press(ev(350, 100, 0x0004))        # Ctrl 다시: 그대로(추가만)
            v._on_release(ev(350, 100))
            n_ctrl2 = len(v.obj_sel)
            v._on_press(ev(350, 100, 0x0001))        # Shift: 제외
            v._on_release(ev(350, 100))
            n_shift = len(v.obj_sel)
            v._on_press(ev(350, 100, 0x0001))        # Shift: 다시 추가
            v._on_release(ev(350, 100))
            if (n_ctrl, n_ctrl2, n_shift, len(v.obj_sel)) != (2, 2, 1, 2):
                raise RuntimeError(f"multi {(n_ctrl, n_ctrl2, n_shift, len(v.obj_sel))}")
            gb = v._group_box()                       # (50,100)-(450,260)
            drag((300, 300), (300, 300))              # 상자 안 빈 곳(아래) — 아무것도 아님
            v.obj_select([0, 1])
            gb = v._group_box()
            drag(gb[2:], (gb[2] + 200, gb[3] + 40))   # 모서리: 비율 유지(가로 기준 1.5배)
            gb2 = v._group_box()
            r0 = (gb[2] - gb[0]) / (gb[3] - gb[1])
            r1 = (gb2[2] - gb2[0]) / (gb2[3] - gb2[1])
            if abs(r0 - r1) > 0.01 or abs((gb2[2] - gb2[0]) / (gb[2] - gb[0]) - 1.5) > 0.01:
                raise RuntimeError(f"ratio {gb} -> {gb2}")
            dx0 = v._group_box()
            v.obj_select([0, 1])
            v._on_press(ev(*[(a + b) / 2 for a, b in zip(l1["p0"], l1["p1"])]))
            v._on_drag(ev(*[(a + b) / 2 + 10 for a, b in zip(l1["p0"], l1["p1"])]))
            v._on_release(ev(0, 0))
            g3 = v._group_box()
            if [round(a - b) for a, b in zip(g3, dx0)] != [10, 10, 10, 10]:
                raise RuntimeError(f"group move {dx0} -> {g3}")
            v.undo()                                  # 함께 옮긴 것 되돌리기
            v.obj_select([0, 1])
            if [round(c) for c in v._group_box()] != [round(c) for c in dx0]:
                raise RuntimeError("undo group move")
            # 색 바꾸기(고른 것만) · 영역 선택은 걸친 것만 그림으로
            v.obj_select([1])
            v._set_color("#0000FF")
            ops = [op for op, _ in v.shapes]
            if ops[1]["color"] != "#0000FF" or ops[0]["color"] == "#0000FF":
                raise RuntimeError("color selected")
            v.set_tool("select")
            gl = v._op_bbox(ops[0])
            v.set_selection((int(gl[0]) - 2, int(gl[1]) - 2, int(gl[2]) + 2, int(gl[3]) + 2))
            v.sel_delete()
            if len(v.shapes) != 1 or v.shapes[0][0]["kind"] != "rect":
                raise RuntimeError(f"area delete flattened {len(v.shapes)}")
            v.set_mode("view")
            if not v.save():
                raise RuntimeError("save")
            bx = [round(c) for c in v._op_geom(ops[1])] if v.shapes else None
            v.close()
            with Image.open(q) as im:
                im = im.convert("RGB")
                px_box = im.getpixel((int(ops[1]["p0"][0]), int((ops[1]["p0"][1]
                                                                 + ops[1]["p1"][1]) / 2)))
            if px_box != (0, 0, 255):
                raise RuntimeError(f"saved box pixel {px_box} {bx}")
            return "move/resize/delete/ctrl/shift/ratio/undo/color ok"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    check("viewer_objects", _viewer_objects)

    def _ai_custom():
        # 커스텀 AI: OpenAI 호환 주소(로컬 가짜 서버) — 모델 목록·연결 시험·형식 미지원 서버 재시도
        import json as _j
        import ai_assist as A
        from http.server import BaseHTTPRequestHandler, HTTPServer
        seen = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                b = _j.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                self._send(200, {"data": [{"id": "local-a"}, {"id": "local-b"}]})

            def do_POST(self):
                body = _j.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append(("response_format" in body, body.get("model")))
                if "response_format" in body:
                    return self._send(400, {"error": "unsupported"})
                self._send(200, {"choices": [{"message": {
                    "content": '{"reply":"ok","actions":[{"cmd":"shot","monitor":1}]}'}}]})
        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            prof = {"id": "p_test", "mode": "api", "provider": "custom",
                    "url": f"http://127.0.0.1:{srv.server_address[1]}/v1", "model": "local-b"}
            ms = A.fetch_models(prof)
            r = A.test_connection(prof)
            if ms != ["local-a", "local-b"] or r["plan"]["actions"][0]["cmd"] != "shot":
                raise RuntimeError(f"{ms} {r}")
            if seen != [(True, "local-b"), (False, "local-b")] or not A.profile_ready(prof):
                raise RuntimeError(f"requests {seen}")
            # 설정 창: 커스텀이면 모델 자리에 URL
            import ai_ui
            dlg = ai_ui.AISettingsDialog(app)
            try:
                dlg._add("api")
                dlg.prov.current(dlg.prov_keys.index("custom"))
                dlg._prov_changed()
                app.root.update()
                shown = dlg.url.winfo_ismapped() and not dlg.key_link.winfo_ismapped()
                dlg.url.insert(0, "http://localhost:11434/v1")
                dlg._store()
                url = dlg.profiles[dlg.sel].get("url")
            finally:
                dlg.close()
            if not shown or url != "http://localhost:11434/v1":
                raise RuntimeError(f"dialog url row shown={shown} url={url}")
            return f"models {ms}, retry without response_format, dialog ok"
        finally:
            srv.shutdown()

    check("ai_custom_endpoint", _ai_custom)

    def _bubble():
        if app.chat is None:
            app.opt_ai.set(True)
            app._toggle_ai()
            app.root.update()
        ch = app.chat
        n0 = len(ch._bubbles)
        ch.add("user", "말풍선 시험")
        app.root.update()
        lb = ch._bubbles[-1]
        txt = ch.text.get("1.0", "end")
        just = ch.text.tag_cget("user", "justify")
        if len(ch._bubbles) != n0 + 1 or "말풍선 시험" not in txt or just != "right" \
                or str(lb.cget("bg")).upper() != "#E1F5FE" or lb.winfo_width() > ch.text.winfo_width() - 40:
            raise RuntimeError(f"bubble {just} {lb.cget('bg')} {lb.winfo_width()}")
        return f"bubble {lb.winfo_width()}px of {ch.text.winfo_width()}px, right-aligned"

    check("ai_user_bubble", _bubble)

    def _ai_login_model():
        """/login: 가짜 명령줄 도구(주소 출력 → 코드 입력)로 앱 안 로그인 · 코드가 기록에
        남지 않음 · API 키 카드(암호화 저장) · /model 목록과 바꾸기 · 설정 API ai_model."""
        import tempfile
        import shutil
        import ai_assist as A
        import ai_ui
        import capture_api as api
        opened = app.chat is None
        if opened:
            app.opt_ai.set(True)
            app._toggle_ai()
            app.root.update()
        ch = app.chat
        tmp = tempfile.mkdtemp(prefix="sc_login_")
        saved = (A.find_cli, A.login_status, A.test_connection, dict(app.cfg.get("ai") or {}))
        try:
            if IS_MAC:
                fake = os.path.join(tmp, "claude")
                with open(fake, "w") as f:
                    f.write('#!/bin/sh\necho "Opening browser to sign in..."\n'
                            'echo "https://claude.ai/oauth/authorize?code=true&x=1"\n'
                            'printf "Paste code here if prompted > "\nread C\n'
                            '[ "$C" = "GOODCODE" ] && exit 0\nexit 1\n')
                os.chmod(fake, 0o755)
            else:
                fake = os.path.join(tmp, "claude.cmd")
                with open(fake, "w") as f:
                    f.write('@echo off\r\necho Opening browser to sign in...\r\n'
                            'echo https://claude.ai/oauth/authorize?code=true^&x=1\r\n'
                            'set /p C=Paste code here if prompted ^> \r\n'
                            'if "%C%"=="GOODCODE" exit /b 0\r\nexit /b 1\r\n')
            status = {"ok": False}
            A.find_cli = lambda p: fake
            A.login_status = lambda p: {"ok": status["ok"], "text": "claude.ai · max",
                                        "installed": True}
            A.test_connection = lambda prof, api_key=None: {"ok": True, "elapsed": 0.1}
            app.cfg["ai"] = {"enabled": True, "active": "t1", "profiles": [
                {"id": "t1", "name": "", "mode": "sub", "provider": "claude", "model": ""},
                {"id": "t2", "name": "", "mode": "api", "provider": "anthropic",
                 "model": ""}]}
            save_cfg(app.cfg)
            if ai_ui.parse_slash("/login") != [{"cmd": "_login"}] or \
                    ai_ui.parse_slash("/model opus") != [{"cmd": "_model", "model": "opus"}]:
                raise RuntimeError("slash parse")
            if "login" not in ai_ui.SLASH or "model" not in ai_ui.SLASH:
                raise RuntimeError("slash list")
            ch.clear()
            ch.set_input("/login")
            ch.send()

            def wait(cond, t=10):
                t0 = time.time()
                while not cond() and time.time() - t0 < t:
                    app.root.update()
                    time.sleep(0.03)
                return cond()
            if not wait(lambda: getattr(app, "_ai_login", None) is not None
                        and "oauth" in app._ai_login.buf):
                raise RuntimeError("login url not shown")
            # 카드 안의 코드 입력칸을 찾아 코드를 넣고 Enter
            ents = []

            def walk(w):
                for c_ in w.winfo_children():
                    if isinstance(c_, tk.Entry):
                        ents.append(c_)
                    walk(c_)
            walk(ch.text)
            if not ents:
                raise RuntimeError("no code entry")
            sess = app._ai_login
            status["ok"] = True
            ents[-1].insert(0, "GOODCODE")
            ch._login_send()
            if not wait(lambda: not sess.running() and getattr(app, "_ai_login", 1) is None):
                raise RuntimeError(f"login not finished: {sess.buf[-200:]!r}")
            wait(lambda: "claude.ai · max" in ch.text.get("1.0", "end"), 5)
            txt = ch.text.get("1.0", "end")
            if "claude.ai · max" not in txt:
                raise RuntimeError(f"login done not shown: {txt[-200:]!r}")
            alltext = txt + repr(app._ai_transcript) + repr(app._ai_history)
            if "GOODCODE" in alltext:
                raise RuntimeError("login code leaked into chat/history")
            # 이미 로그인 → 다시 로그인할지 묻기
            ch.run_actions([{"cmd": "_login"}])
            wait(lambda: ch.t("login_again") in repr(
                [b.text for b in ch.text.winfo_children()
                 for b in b.winfo_children() if hasattr(b, "text")]), 5)
            # /model
            ch.run_actions([{"cmd": "_model", "model": "opus"}])
            app.root.update()
            m1 = A.active_model(app.cfg)
            v_api = api.config_get("ai_model")["value"]
            ch.run_actions([{"cmd": "_model"}])
            wait(lambda: "✓ opus" in ch.text.get("1.0", "end"), 10)
            listed = "✓ opus" in ch.text.get("1.0", "end")
            api.config_set("ai_model", "default")
            ch.run_actions([{"cmd": "_model", "model": "default"}])
            app.root.update()
            if (m1, v_api, listed, A.active_model(app.cfg)) != ("opus", "opus", True, ""):
                raise RuntimeError(f"model {(m1, v_api, listed, A.active_model(app.cfg))}")
            # API 연결: 키 입력 카드
            app.cfg["ai"]["active"] = "t2"
            save_cfg(app.cfg)
            entry, save = ch._login_key(A.active_profile(app.cfg))
            entry.insert(0, "sk-test-KEY-123")
            save()
            wait(lambda: "0.1" in ch.text.get("1.0", "end") or False, 3)
            alltext = ch.text.get("1.0", "end") + repr(app._ai_transcript)
            if A.get_api_key("t2") != "sk-test-KEY-123" or "sk-test-KEY" in alltext:
                raise RuntimeError("api key not stored or leaked")
            with open(os.path.join(os.path.dirname(A._secrets_path()), "settings.json")
                      if False else A._secrets_path(), "rb") as f:
                if b"sk-test-KEY" in f.read():
                    raise RuntimeError("api key stored in plaintext")
            return "cli login (code) ok, code hidden, model list/set + config api, key card ok"
        finally:
            sess_ = getattr(app, "_ai_login", None)
            if sess_ is not None:
                sess_.cancel()
            A.find_cli, A.login_status, A.test_connection = saved[:3]
            A.set_api_key("t2", "")
            app.cfg["ai"] = saved[3]
            save_cfg(app.cfg)
            # 시험이 직접 쓴 설정 파일을 '외부 변경'으로 다시 읽지 않게(뒤 시험의 저장 폴더 유지)
            app._cfg_mtime = app._cfg_stamp()
            if opened:                              # 열었던 AI 패널을 원래대로(뒤 시험 화면 유지)
                app.opt_ai.set(False)
                app._toggle_ai()
                app.root.update()
            shutil.rmtree(tmp, ignore_errors=True)

    check("ai_login_model", _ai_login_model)

    def _pump(sec=0.3, until=None):
        t0 = time.time()
        while time.time() - t0 < sec and not (until and until()):
            app.root.update()
            time.sleep(0.02)

    def _schedule_ui():
        # 등록 화면 → 저장 → 목록 → 실제 캡처 → 중지 → 수정 → 로그 창(실시간) → 삭제
        import glob
        import re
        import scheduler as S
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="sc_sched_")
        saved = app.save_dir.get()
        ask = messagebox.askyesno
        sid = None
        try:
            w = app.open_schedules()
            _pump()
            w.add()
            f = w.form
            f.v_name.set("자체 점검 스케줄")
            f.dir = os.path.join(tmp, "자체 점검 스케줄")
            f.cb_unit.current(f.units.index("second"))
            f._show_period()
            f.v_n.set("1")
            f.guide.show(True)
            _pump()
            if f.guide.tip is None or not f.guide.pinned:
                raise RuntimeError("guide not shown")
            f.guide.close()
            f.save()
            if f.alive():
                raise RuntimeError("form did not save")
            it = S.items()[-1]
            sid = it["id"]
            if it["name"] != "자체 점검 스케줄" or not re.fullmatch(r"S\d{5}", sid):
                raise RuntimeError(f"saved {it}")
            _pump(0.8)
            if sid not in w.rows or w.rows[sid]["toggle"].icon != "circle-stop":
                raise RuntimeError("row not shown")
            log = app.open_log("schedule", sid)
            _pump(12, lambda: len(glob.glob(os.path.join(f.dir, sid + "_*.png"))) >= 2)
            pngs = glob.glob(os.path.join(f.dir, sid + "_*.png"))
            if len(pngs) < 2:
                raise RuntimeError(f"no scheduled capture: {S.get(sid)}")
            w.toggle(sid)
            _pump(1.2)
            if S.status(S.get(sid)) != "stopped" or w.rows[sid]["toggle"].icon != "play":
                raise RuntimeError("stop failed")
            w.edit(sid)
            w.form.v_name.set("이름 변경")
            w.form.save()
            if S.get(sid)["name"] != "이름 변경":
                raise RuntimeError("edit failed")
            _pump(1.2)
            rows = [log.tree.item(i, "values")[3] for i in log.tree.get_children()]
            if "수정" not in rows[0] and "Edited" not in rows[0]:
                raise RuntimeError(f"log not live/newest first: {rows[:3]}")
            if not all(r.startswith(f"[{sid}]") for r in rows):
                raise RuntimeError(f"log filter: {rows}")
            messagebox.askyesno = lambda *a, **k: True
            w.edit(sid)
            w.form.delete()
            _pump(0.8)
            if sid in [i["id"] for i in S.items()] or sid in w.rows:
                raise RuntimeError("delete failed")
            if not os.path.isfile(pngs[0]):
                raise RuntimeError("files must stay after delete")
            log.close()
            w.close()
            return f"{sid}: {len(pngs)} captures, {len(rows)} log lines"
        finally:
            messagebox.askyesno = ask
            app.save_dir.set(saved)
            if sid and sid in [i["id"] for i in S.items()]:
                S.delete(sid)
            shutil.rmtree(tmp, ignore_errors=True)

    check("schedule_ui", _schedule_ui)

    def _schedule_ai():
        # AI 로 추가 · 수정 · 중지 · 시작(삭제는 목록에 없음)
        import scheduler as S
        import ai_assist as A
        ch = app.chat
        sid = None
        os.environ["SC_AI_FAKE"] = "1"
        try:
            ch.clear()
            ch.set_input("모니터를 스케줄로 찍어줘")
            n = len(S.items())
            ch.send()
            _pump(10, lambda: len(S.items()) > n and not ch.busy)
            it = S.items()[-1]
            sid = it["id"]
            ch.run_actions([{"cmd": "schedule_update", "schedule": sid, "every": "2 hours",
                             "at": "15:00"}])
            _pump(0.3)
            p = S.get(sid)["period"]
            if (p["kind"], p["every"]) != ("hour", 2):
                raise RuntimeError(f"update {p}")
            ch.run_actions([{"cmd": "schedule_stop", "schedule": sid}])
            _pump(0.3)
            if S.get(sid)["active"]:
                raise RuntimeError("stop")
            ch.run_actions([{"cmd": "schedule_start", "schedule": sid}])
            _pump(0.3)
            if not S.get(sid)["active"]:
                raise RuntimeError("start")
            if "schedule_delete" in A.CMDS or A.validate_plan(
                    {"reply": "", "actions": [{"cmd": "schedule_delete"}]})["actions"]:
                raise RuntimeError("AI must not delete")
            if sid not in A.build_system([], [], None):
                raise RuntimeError("schedules not in prompt")
            return S.describe(p)
        finally:
            os.environ.pop("SC_AI_FAKE", None)
            if sid:
                import shutil
                d = S.folder(S.get(sid))
                S.delete(sid)
                shutil.rmtree(d, ignore_errors=True)

    check("schedule_ai", _schedule_ai)

    def _new_window():
        items = [i[0] for i in app._tray_items() if i]
        if items.index(app.t("tray_log")) != items.index(app.t("btn_settings")) + 1:
            raise RuntimeError(f"tray menu {items}")
        if IS_MAC:
            instance.set_dock_menu(app.t("new_window"))
            from AppKit import NSApplication
            d = NSApplication.sharedApplication()
            d = d.delegate() or d
            m = d.applicationDockMenu_(None)
            return f"dock menu: {m.itemAtIndex_(0).title()}"
        aid = "ScrollCapture.SelfTest"
        instance.set_jump_list(app.t("new_window") + "(N)", "", app_id=aid)
        instance.delete_jump_list(aid)
        return "jump list ok: " + " ".join(instance.new_window_command())

    check("new_window_menu", _new_window)

    def _gc_thread():
        # 버려진 Tk 이미지가 있을 때 작업 스레드가 많이 할당해도 화면 스레드와 엇물려 멈추지 않는지
        c = {"img": ImageTk.PhotoImage(Image.new("RGB", (8, 8)))}
        c["me"] = c
        del c

        def work():
            for _ in range(20000):
                a = []
                a.append(a)
        th = threading.Thread(target=work, daemon=True)
        th.start()
        th.join(8)                                  # 화면 스레드는 기다리는 중
        if th.is_alive():
            raise RuntimeError("worker blocked by garbage collection")
        n = gc.collect()
        return f"collected {n} on the main thread"

    check("gc_main_thread", _gc_thread)

    def _log_file():
        import applog as L
        L.log("program", False, "self-test api_key=sk-abcdefghijklmnopqrstuvwxyz123456")
        e = L.search(category="program", result="error", text="self-test", limit=1)[0]
        if "abcdefghij" in e["message"]:
            raise RuntimeError("secret in log")
        old = os.path.join(L.log_dir(), "ScrollCapture_2020-01-01.log")
        with open(old, "w", encoding="utf-8") as f:
            f.write("2020-01-01 00:00:00 프로그램 완료 old\n")
        L._last_clean[0] = None                     # (하루 한 번만 정리하므로)
        L.cleanup()
        if os.path.exists(old):
            raise RuntimeError("old log not deleted")
        return e["message"]

    check("log_file", _log_file)

    def _tray():
        if app.tray is None or not app.tray.running:
            raise RuntimeError("tray not running")
        items = [i for i in app._tray_items() if i]
        app.opt_tray.set(True)
        app._on_close()                            # 닫기 → 트레이로(계속 실행)
        app.root.update()
        st = app.root.state()
        app.show_main()
        app.root.update()
        if st != "withdrawn" or app.root.state() == "withdrawn":
            raise RuntimeError(f"close->tray state {st}")
        return f"{len(items)} menu items, close -> {st}"

    check("tray_close_to_tray", _tray)

    def _autostart():
        if not os.environ.get("CI"):               # 사용자 PC 의 시작 프로그램은 건드리지 않음
            return "skipped (not CI)"
        import autostart
        was = autostart.is_enabled()
        try:
            autostart.set_enabled(True)
            on = autostart.is_enabled()
            autostart.set_enabled(False)
            off = autostart.is_enabled()
        finally:
            autostart.set_enabled(was)
        if not on or off:
            raise RuntimeError(f"on={on} off={off}")
        return "on/off ok"

    check("autostart", _autostart)

    def _config_api():
        import capture_api as api
        old = app.opt_sticky.get()
        try:
            api.config_set("sticky", "off" if old else "on")
            app._reload_cfg()
            if app.opt_sticky.get() == old:
                raise RuntimeError("app did not pick up config change")
            try:
                api.config_set("api_key", "x")
                raise RuntimeError("secret option accepted")
            except api.ApiError as e:
                if e.code != "bad_args":
                    raise
            return f"sticky {old} -> {app.opt_sticky.get()}"
        finally:
            api.config_set("sticky", "on" if old else "off")
            app._reload_cfg()

    check("config_api", _config_api)

    def _update_confirm():
        # 설치는 사용자 확인(--yes) 없이는 거부, 채팅은 먼저 묻는 카드
        import capture_api as api
        saved = api.sc.APP_VERSION
        api.sc.APP_VERSION = "0.0.1"
        try:
            try:
                api.update(install=True, yes=False)
                code = "no error"
            except api.ApiError as e:
                code = e.code
        finally:
            api.sc.APP_VERSION = saved
        if code not in ("confirm_required", "network"):
            raise RuntimeError(f"install without --yes: {code}")
        if app.chat is None:
            app.opt_ai.set(True)
            app._toggle_ai()
        ch = app.chat
        n0 = len(ch.text.window_names())
        ch._update_card({"newer": True, "tag": "v9.9.9"}, "1.0.0")
        app.root.update()
        if len(ch.text.window_names()) <= n0 or "9.9.9" not in ch.text.get("1.0", "end"):
            raise RuntimeError("no confirm card")
        return f"no --yes -> {code}, chat asks first"

    check("update_confirm", _update_confirm)
    check("hotkeys", lambda: {m: v[2] for m, v in app.hotkeys.items() if v})

    def _panel():
        pnl = CapturePanel(app.root, app.t, (0, 0, 200, 200),
                           lambda: None, lambda: None)
        geo = (pnl.top.winfo_width(), pnl.top.winfo_height())
        pnl.close()
        return geo

    check("capture_panel", _panel)

    def _esc_hotkey():
        app._ctl = CaptureControl()
        app._apply_hotkeys(capturing=True)
        n = len(app.hotkeys_mgr.bindings)
        app._end_capture_controls()
        return f"{n} -> {len(app.hotkeys_mgr.bindings)}"

    check("esc_hotkey(bind)", _esc_hotkey)
    check("region_backdrop", lambda: RegionSelector._backdrop(
        RegionSelector.__new__(RegionSelector), app.root,
        *primary_screen())[1] is not None)
    if IS_MAC:
        check("hotkeys_registered", lambda: len(app.hotkeys_mgr._refs))
        check("permissions(screen,ax)", pm.permissions_status)
        check("window_at_center", lambda: pm.window_at_point(
            primary_screen()[2] // 2, primary_screen()[3] // 2))
        check("clipboard", lambda: copy_ndarray_to_clipboard(
            np.full((20, 30, 3), 200, np.uint8)))

    # 업데이트 확인용 HTTPS 접속(인증서 검증). 기본 컨텍스트 결과는 참고용(INFO)
    def _https(ctx):
        import urllib.request
        with urllib.request.urlopen("https://github.com", timeout=10,
                                    context=ctx) as r:
            return r.status

    if updater is not None:
        import ssl
        try:
            lines.append("INFO https(default ssl): "
                         f"{_https(ssl.create_default_context())}")
        except Exception as e:
            lines.append(f"INFO https(default ssl): {type(e).__name__}: "
                         f"{str(e)[:120]}")
        check("https(updater ssl)", lambda: _https(updater.ssl_context()))
        p = ssl.get_default_verify_paths()
        lines.append(f"INFO ssl default cafile: {p.openssl_cafile} "
                     f"exists={os.path.exists(p.openssl_cafile)}")
        check("update_check", lambda: (lambda i: i["tag"] if i else
                                       updater.last_error)(
            updater.check_latest(GITHUB_REPO, APP_VERSION)))

    # 사용 중인 PC 에서는 마우스/키 입력을 흉내 내는 점검을 건너뛸 수 있음
    if os.environ.get("SCROLLCAPTURE_SELFTEST_NOINPUT"):
        lines.append("INFO input tests skipped (SCROLLCAPTURE_SELFTEST_NOINPUT)")
        _selftest_finish(app, out_path, lines, failed)
        return

    # 실제 키(F19)를 보내 전역 단축키 → 메인 루프 처리까지 확인
    # (예전 macOS 크래시: 단축키 콜백에서 Tk 호출 → 다음 after 콜백에서 abort)
    got = []
    app._selftest_hook = lambda: got.append(1)
    try:
        binds = {m: (v[0], v[1]) for m, v in app.hotkeys.items() if v}
        binds[SELFTEST_MODE] = SELFTEST_HOTKEY
        app.hotkeys_mgr.set_bindings(binds)
    except Exception as e:
        lines.append(f"FAIL hotkey_bind: {e}")
        failed = True

    def send_key():
        try:
            if IS_MAC:
                pm.post_key(SELFTEST_HOTKEY[1])
            else:
                win32api.keybd_event(SELFTEST_HOTKEY[1], 0, 0, 0)
                time.sleep(0.03)
                win32api.keybd_event(SELFTEST_HOTKEY[1], 0,
                                     win32con.KEYEVENTF_KEYUP, 0)
        except Exception as e:
            lines.append(f"FAIL hotkey_send: {e}")

    def wait_key(n=0):
        if not got and n < 40:
            app.root.after(100, lambda: wait_key(n + 1))
            return
        # 단축키 처리 뒤에도 after 콜백이 정상 동작하는지(크래시 재현 지점)
        app.root.after(10, lambda: app.root.after(10, finish))

    def finish():
        check("hotkey_fired(F19)", lambda: bool(got) or (_ for _ in ()).throw(
            RuntimeError("hotkey not received")))
        app.root.after(200, region_drag_test)

    # ---- 영역 지정: 실제 마우스 이동·드래그 → 저장 파일 크기 확인 ----
    import tempfile
    import glob
    tmp = tempfile.mkdtemp(prefix="sc_selftest_")
    app.save_dir.set(tmp)
    app.opt_auto_copy.set(False)
    app.opt_multi.set(False)
    app.opt_hide.set(True)
    px, py, _pw, _ph = primary_screen()
    X1, Y1, X2, Y2 = px + 200, py + 200, px + 500, py + 400

    def mouse(kind, x, y):
        if IS_MAC:
            pm.post_mouse(kind, x, y)
            return
        win32api.SetCursorPos((x, y))
        if kind == "down":
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        elif kind == "up":
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

    def press_esc():
        if IS_MAC:
            pm.post_key(53)
        else:
            win32api.keybd_event(0x1B, 0, 0, 0)
            time.sleep(0.03)
            win32api.keybd_event(0x1B, 0, win32con.KEYEVENTF_KEYUP, 0)

    def force_close():          # 선택 화면이 반응하지 않을 때의 안전장치
        lines.append("FAIL overlay: did not respond (forced close)")
        if _ACTIVE_OVERLAY[0]:
            _ACTIVE_OVERLAY[0]()

    def region_drag_test():
        def drive():
            time.sleep(2.0)
            for _ in range(80):                     # 선택 화면이 뜬 뒤 시작(느린 CI)
                if _ACTIVE_OVERLAY[0] is not None:
                    break
                time.sleep(0.1)
            time.sleep(0.5)
            mouse("move", X1, Y1)
            time.sleep(0.3)
            mouse("down", X1, Y1)
            time.sleep(0.2)
            for i in range(1, 11):
                mouse("drag", X1 + (X2 - X1) * i // 10, Y1 + (Y2 - Y1) * i // 10)
                time.sleep(0.05)
            time.sleep(0.3)
            mouse("up", X2, Y2)

        # 앞 시험이 쓴 설정 파일을 감시가 다시 읽어 저장 폴더가 바뀌지 않도록
        app._cfg_mtime = app._cfg_stamp()
        app.save_dir.set(tmp)
        threading.Thread(target=drive, daemon=True).start()
        guard = app.root.after(12000, force_close)
        lines.append(f"STEP region_drag: start busy={app.busy} starting={app._starting}")
        app.start_capture("shot_region")          # 선택이 끝날 때까지 대기
        app.root.after_cancel(guard)
        lines.append("STEP region_drag: selection returned")
        lines.append(f"INFO overlay: {dict(LAST_OVERLAY_INFO)}")
        wait_file()

    def wait_file(n=0):
        files = glob.glob(os.path.join(tmp, "*.png"))
        if not files and n < 50:
            app.root.after(200, lambda: wait_file(n + 1))
            return

        def size():
            if not files:
                raise RuntimeError(
                    f"no file saved (status={app.status.get()!r}, "
                    f"save_dir={'tmp' if app.save_dir.get() == tmp else app.save_dir.get()!r}, "
                    f"region={LAST_OVERLAY_INFO.get('result')})")
            with Image.open(files[0]) as im:
                w, h = im.size
            sc = max(1, round(w / float(X2 - X1)))
            if abs(w - (X2 - X1) * sc) > 2 * sc or abs(h - (Y2 - Y1) * sc) > 2 * sc:
                raise RuntimeError(f"unexpected size {w}x{h} "
                                   f"(region={LAST_OVERLAY_INFO.get('result')})")
            return f"{w}x{h} (scale {sc})"

        check("region_drag_capture", size)
        app.root.after(500, esc_test)

    # ---- 영역 지정 중 Esc → 취소(파일 없음) ----
    def esc_test():
        n_before = len(glob.glob(os.path.join(tmp, "*.png")))
        t0 = time.time()

        def drive():                       # 선택 화면이 뜬 뒤에 누름(느린 CI 에서 먼저 눌려 무시되지 않게)
            time.sleep(1.0)
            for _ in range(80):
                if _ACTIVE_OVERLAY[0] is not None:
                    break
                time.sleep(0.1)
            lines.append(f"INFO esc: overlay up after {time.time() - t0:.1f}s")
            time.sleep(1.0)
            press_esc()
        threading.Thread(target=drive, daemon=True).start()
        guard = app.root.after(12000, force_close)
        lines.append("STEP esc: start")
        app.start_capture("shot_region")
        app.root.after_cancel(guard)
        dt = time.time() - t0
        n_after = len(glob.glob(os.path.join(tmp, "*.png")))
        lines.append(f"INFO esc: via={LAST_OVERLAY_INFO.get('esc_via')} "
                     f"hk_err={getattr(pm, 'LAST_HOTKEY_ERRORS', {}).get(CANCEL_MODE) if IS_MAC else '-'}")
        check("esc_cancel", lambda: f"{dt:.1f}s" if (n_after == n_before and dt < 11.5)
              else (_ for _ in ()).throw(RuntimeError(f"not cancelled ({dt:.1f}s)")))
        _selftest_finish(app, out_path, lines, failed)

    app.root.after(300, send_key)
    app.root.after(400, wait_key)


def _selftest_finish(app, out_path, lines, failed):
    failed = failed or any(ln.startswith("FAIL") for ln in lines)
    try:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass
    app.hotkeys_mgr.stop()
    app.root.destroy()
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    # 다른 모듈(capture_api, ai_ui)이 'import scroll_capture' 할 때 이 모듈을 그대로 쓰게
    sys.modules.setdefault("scroll_capture", sys.modules[__name__])
    if len(sys.argv) > 1 and sys.argv[1] == "cli":   # 같은 실행 파일로 CLI(macOS 앱 등)
        import sccap
        sys.exit(sccap.main(sys.argv[2:]))
    _st = os.environ.get("SCROLLCAPTURE_SELFTEST")
    if _st:
        os.environ["SCROLLCAPTURE_NO_PERM_PROMPT"] = "1"
        import faulthandler           # 멈추거나 죽으면 호출 위치를 출력
        try:                          # 창 모드 exe 는 stderr 가 없으므로 파일로
            _fh = sys.stderr if sys.stderr is not None else open(
                _st + ".fault.txt", "w", encoding="utf-8")
            faulthandler.enable(_fh)
            faulthandler.dump_traceback_later(150, exit=True, file=_fh)
        except Exception:
            pass
    app = App()
    if _st:
        app.root.after(2500, lambda: _selftest(app, _st))
    app.run()
