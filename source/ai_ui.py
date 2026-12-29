# -*- coding: utf-8 -*-
"""
AI 어시스턴트 화면: 오른쪽 채팅 패널, '/' 기능 목록(툴팁), AI 설정 창.
자연어 → ai_assist.plan() → 동작(JSON) → 앱 브리지(App.ai_*)로 실행.
'/' 명령은 AI 연결 없이도 바로 실행된다.
"""

import os
import time
import shlex
import threading
import webbrowser
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

import scroll_capture as sc
import ai_assist as A

MC = sc.MC
UI_FONT = sc.UI_FONT
CHAT_W = 400          # 채팅 패널 폭(px)

# ------------------------------------------------------------------
# 문자열(ko/en/ja/zh)
# ------------------------------------------------------------------
S = {
    "ko": {
        "opt_ai": "AI Assistant 사용",
        "btn_ai_settings": "설정",
        "title": "AI Assistant",
        "need_setup": "AI를 설정해 주세요.",
        "need_setup_hint": "API 키 또는 PC에 설치된 AI(구독)를 연결하면 말로 캡처를 시킬 수 있어요. '/' 명령은 설정 없이도 쓸 수 있습니다.",
        "placeholder": "캡처할 내용을 말해 주세요  ( / 로 기능 보기 )",
        "send": "보내기",
        "thinking": "생각하는 중…",
        "running": "실행 중…",
        "welcome": "무엇을 캡처할까요? 예) \"크롬 창 전체를 스크롤 캡처해줘\", \"오른쪽 모니터 한 장\", \"전체 화면\". 궁금한 것도 물어보세요. '/' 를 입력하면 기능 목록이 나옵니다.",
        "refused": "캡처 관련 요청만 도와드릴 수 있어요.",
        "done": "완료: {name} ({w}×{h})",
        "done_n": "완료: {n}개 파일 ({w}×{h})",
        "open": "열기",
        "folder": "폴더",
        "copy": "복사",
        "copied": "클립보드에 복사했습니다.",
        "cancelled": "캡처를 취소했습니다.",
        "error": "오류: {msg}",
        "no_last": "아직 캡처한 파일이 없습니다.",
        "windows_title": "열린 창 ({n}개) — 눌러서 스크롤 캡처",
        "monitors_title": "모니터",
        "ai_err_auth": "AI 연결이 안 됩니다(로그인/키 확인 필요).",
        "ai_err_install": "선택한 AI 앱이 이 PC에 설치되어 있지 않습니다.",
        "ai_err": "AI 응답 오류",
        "help_link": "도움말 열기",
        "login_hint": "'/login' 으로 이 창에서 로그인할 수 있습니다 (터미널: {cmd})",
        "settings_title": "AI 설정",
        "mode_api": "API 키 사용",
        "mode_sub": "구독 사용 (이 PC에 설치·로그인된 AI)",
        "provider": "AI",
        "model": "모델",
        "api_key": "API 키",
        "key_saved": "저장된 키: {k}  (바꿀 때만 입력)",
        "key_link": "키 발급 페이지",
        "key_note": "API 키는 이 PC 사용자 계정으로 암호화해 저장하며, 평문으로 남기지 않습니다.",
        "privacy_note": "요청할 때 열린 창의 제목 목록이 선택한 AI로 함께 전송됩니다.",
        "installed": "설치됨",
        "not_installed": "설치 안 됨",
        "test": "연결 시험",
        "registered": "등록된 AI",
        "add_api": "+ API 추가",
        "add_sub": "+ 구독 추가",
        "delete": "삭제",
        "use_this": "이 AI 사용",
        "in_use": "사용 중",
        "name": "이름",
        "type_api": "API",
        "type_sub": "구독",
        "sub_app": "AI 앱",
        "no_profiles": "등록된 AI가 없습니다. [+ API 추가] 또는 [+ 구독 추가]를 누르세요.",
        "switch_tip": "사용할 AI 선택",
        "save": "저장",
        "cancel": "취소",
        "testing": "시험 중…",
        "test_ok": "연결 성공 ({s}초)",
        "test_fail": "연결 실패: {msg}",
        "saved": "AI 설정을 저장했습니다.",
        "need_key": "API 키를 입력해 주세요.",
        "custom_name": "커스텀 (직접 입력한 LLM 주소)",
        "endpoint": "URL",
        "endpoint_hint": "OpenAI 호환 주소 예: http://localhost:11434/v1 (…/chat/completions 도 가능)",
        "model_opt": "모델(선택)",
        "need_url": "LLM 엔드포인트 URL을 입력해 주세요 (http:// 또는 https:// 로 시작).",
        "key_optional": "API 키(선택)",
        "c_scroll": "스크롤 캡처",
        "c_scroll_h": "대상의 스크롤 내용 전체를 한 장으로.\n대상: 창 제목·프로그램명·#번호 / region(영역 선택) / display(모니터 선택) / 없으면 마우스로 창 선택\n옵션: --horizontal(가로)/--vertical(세로) --sticky(고정 메뉴) --from-current(현재 위치부터) --max-height 8000",
        "c_scroll_u": "/scroll chrome --sticky",
        "c_shot": "한 장 캡처",
        "c_shot_h": "스크롤 없이 보이는 그대로 한 장.\n대상: 창 제목·프로그램명·#번호 / region / display / monitor 1 / all",
        "c_shot_u": "/shot monitor 1",
        "c_windows": "창 목록",
        "c_windows_h": "열린 창 목록을 보여 줍니다. 항목을 누르면 그 창을 스크롤 캡처합니다.",
        "c_windows_u": "/windows chrome",
        "c_monitors": "모니터 목록",
        "c_monitors_h": "연결된 모니터 번호와 크기.",
        "c_monitors_u": "/monitors",
        "c_crop": "자르기",
        "c_crop_h": "마지막 캡처를 잘라 새 파일로 저장(원본 유지).\n--top/--bottom/--left/--right N 또는 --box x,y,w,h",
        "c_crop_u": "/crop --top 120",
        "c_open": "열기",
        "c_open_h": "마지막 캡처를 뷰어(편집 가능)로 엽니다.",
        "c_open_u": "/open",
        "c_copy": "복사",
        "c_copy_h": "마지막 캡처를 클립보드에 복사합니다.",
        "c_copy_u": "/copy",
        "c_folder": "저장 폴더",
        "c_folder_h": "캡처 저장 폴더를 엽니다.",
        "c_folder_u": "/folder",
        "c_settings": "AI 설정",
        "c_settings_h": "AI 연결 방식(API/구독)을 설정합니다.",
        "c_settings_u": "/settings",
        "c_clear": "대화 지우기",
        "c_clear_h": "채팅 내용을 지웁니다.",
        "c_clear_u": "/clear",
        "c_help": "도움말",
        "c_help_h": "사용 방법과 명령 목록.",
        "c_help_u": "/help",
        "c_login": "로그인",
        "c_login_h": "지금 쓰는 AI 에 로그인합니다(터미널 없이). 구독형은 브라우저 로그인, API 는 키 입력.",
        "c_login_u": "/login",
        "c_model": "모델",
        "c_model_h": "지금 쓰는 AI 의 모델을 고릅니다. 이름을 붙이면 바로 바꿈(default = 기본).",
        "c_model_u": "/model sonnet",
        "login_checking": "로그인 상태를 확인하는 중…",
        "login_already": "이미 로그인되어 있습니다{info}. 다시 로그인할까요?",
        "login_again": "다시 로그인", "login_keep": "그대로",
        "login_kept": "로그인 상태를 그대로 둡니다.",
        "login_title": "{name} 로그인",
        "login_hint_code": "브라우저에서 로그인한 뒤 화면에 보이는 코드를 아래에 붙여 넣고 [확인]을 누르세요. (로그인 후 자동으로 끝나면 붙여 넣지 않아도 됩니다)",
        "login_hint_browser": "브라우저에서 로그인을 마치면 자동으로 끝납니다.",
        "login_hint_device": "브라우저에서 아래 코드를 입력하세요.",
        "login_open": "브라우저에서 열기",
        "login_code_ph": "코드",
        "login_ok_btn": "확인", "login_cancel": "취소",
        "login_waiting": "로그인 주소를 받는 중…",
        "login_sent": "코드를 보냈습니다. 확인하는 중…",
        "login_done": "로그인되었습니다{info}.",
        "login_cancelled": "로그인을 취소했습니다.",
        "login_fail": "로그인하지 못했습니다.",
        "login_timeout": "시간이 지나 로그인을 멈췄습니다.",
        "key_title": "{name} API 키 입력",
        "key_hint": "키는 이 PC 에 암호화해 저장하며 화면·대화 기록에 남지 않습니다.",
        "key_get": "키 발급 페이지",
        "key_save": "저장",
        "key_stored": "API 키를 저장했습니다. 연결을 시험하는 중…",
        "key_test_ok": "연결되었습니다 ({sec}초).",
        "key_empty": "키를 입력해 주세요.",
        "model_cur": "지금 모델: {model}",
        "model_loading": "모델 목록을 불러오는 중…",
        "model_pick": "모델을 고르세요(누르면 바로 바뀜):",
        "model_set": "모델을 '{model}'(으)로 바꿨습니다.",
        "model_none": "모델 목록을 받지 못했습니다. '/model 이름' 으로 직접 지정하세요.",
        "help_text": "말로 요청하거나 '/' 명령을 쓰세요.\n• 크롬 창 전체를 스크롤 캡처해줘\n• 카톡 대화 지금 위치부터 캡처, 고정 메뉴 처리\n• 모니터 2 한 장 찍어줘\n• 방금 캡처한 거 위 100px 잘라줘\n캡처 중 Esc 를 누르면 취소됩니다.",
        "unknown_cmd": "알 수 없는 명령입니다. '/' 를 입력해 목록을 보세요.",
        "choose_title": "어느 창을 캡처할까요? (눌러서 선택)",
        "upd_checking": "새 버전을 확인하는 중…",
        "upd_ask": "새 버전 {ver} 이(가) 있습니다 (지금 {cur}). 업데이트하고 다시 시작할까요?",
        "upd_yes": "업데이트", "upd_no": "나중에",
        "upd_later": "업데이트를 미뤘습니다.",
        "upd_latest": "최신 버전입니다 (v{cur}).",
        "upd_started": "업데이트를 설치합니다. 잠시 후 다시 시작됩니다.",
        "opt_changed": "{name} = {value}",
        "sched_done": "[{id}] {name} — {what}\n{period} · {target}\n다음 캡처: {next}",
        "sched_add": "스케줄을 등록했습니다", "sched_update": "스케줄을 수정했습니다",
        "sched_start": "스케줄을 시작했습니다", "sched_stop": "스케줄을 중지했습니다",
        "sched_open": "스케줄 목록",
        "c_update": "업데이트", "c_update_h": "새 버전을 확인하고, 물어본 뒤 설치합니다.",
        "c_update_u": "/update",
        "win_not_found": "'{q}' 창을 찾지 못했습니다.",
        "show_windows": "창 목록 보기",
        "model_default": "(기본값)",
        "load_models": "목록",
        "loading_models": "모델 목록을 불러오는 중…",
        "models_loaded": "모델 {n}개",
        "tools_head": "도구 사용 {n}개",
        "tools_running": "실행 중",
        "tools_done": "완료",
        "tools_fail": "실패 {n}",
        "st_wait": "대기",
        "st_run": "실행 중…",
        "st_ok": "완료",
        "st_cancel": "취소",
        "pick_desc": "마우스로 {what} 선택 후 {kind}",
        "what_region": "영역", "what_window": "창", "what_display": "모니터",
        "kind_scroll": "스크롤 캡처", "kind_shot": "한 장 캡처",
    },
    "en": {
        "opt_ai": "Use AI Assistant",
        "btn_ai_settings": "Settings",
        "title": "AI Assistant",
        "need_setup": "Please set up AI.",
        "need_setup_hint": "Connect an API key or an AI installed on this PC (subscription) to capture by asking in words. '/' commands work without setup.",
        "placeholder": "Say what to capture  ( / for commands )",
        "send": "Send",
        "thinking": "Thinking…",
        "running": "Running…",
        "welcome": "What should I capture? e.g. \"scroll-capture the whole Chrome window\", \"take a shot of monitor 1\". Type '/' for commands.",
        "refused": "I can only help with capture requests.",
        "done": "Done: {name} ({w}×{h})",
        "done_n": "Done: {n} files ({w}×{h})",
        "open": "Open", "folder": "Folder", "copy": "Copy",
        "copied": "Copied to clipboard.",
        "cancelled": "Capture cancelled.",
        "error": "Error: {msg}",
        "no_last": "No capture yet.",
        "windows_title": "Open windows ({n}) — click to scroll-capture",
        "monitors_title": "Monitors",
        "ai_err_auth": "Cannot connect to the AI (check login / key).",
        "ai_err_install": "The selected AI app is not installed on this PC.",
        "ai_err": "AI error",
        "help_link": "Open help",
        "login_hint": "Sign in here with '/login' (terminal: {cmd})",
        "settings_title": "AI Settings",
        "mode_api": "Use an API key",
        "mode_sub": "Use a subscription (AI installed and logged in on this PC)",
        "provider": "AI", "model": "Model", "api_key": "API key",
        "key_saved": "Saved key: {k}  (type only to change)",
        "key_link": "Get a key",
        "key_note": "The API key is stored encrypted for this PC user account, never as plain text.",
        "privacy_note": "Titles of open windows are sent to the selected AI with each request.",
        "installed": "installed", "not_installed": "not installed",
        "test": "Test", "save": "Save", "cancel": "Cancel",
        "registered": "Registered AI", "add_api": "+ Add API", "add_sub": "+ Add subscription",
        "delete": "Delete", "use_this": "Use this AI", "in_use": "in use", "name": "Name",
        "type_api": "API", "type_sub": "Subscription", "sub_app": "AI app",
        "no_profiles": "No AI registered. Click [+ Add API] or [+ Add subscription].",
        "switch_tip": "Choose the AI to use",
        "testing": "Testing…", "test_ok": "Connected ({s}s)", "test_fail": "Failed: {msg}",
        "saved": "AI settings saved.", "need_key": "Please enter an API key.",
        "custom_name": "Custom (your own LLM URL)", "endpoint": "URL",
        "endpoint_hint": "OpenAI-compatible URL, e.g. http://localhost:11434/v1 (…/chat/completions also works)",
        "model_opt": "Model (optional)",
        "need_url": "Please enter the LLM endpoint URL (starting with http:// or https://).",
        "key_optional": "API key (optional)",
        "c_scroll": "Scrolling capture",
        "c_scroll_h": "Whole scrolling content in one image.\nTarget: window title / app / #id, region, display, or none to pick a window\nOptions: --horizontal / --vertical --sticky --from-current --max-height 8000",
        "c_scroll_u": "/scroll chrome --sticky",
        "c_shot": "Single shot", "c_shot_h": "Capture once, no scrolling.\nTarget: window / region / display / monitor 1 / all",
        "c_shot_u": "/shot monitor 1",
        "c_windows": "Windows", "c_windows_h": "List open windows. Click one to scroll-capture it.",
        "c_windows_u": "/windows chrome",
        "c_monitors": "Monitors", "c_monitors_h": "Monitor numbers and sizes.", "c_monitors_u": "/monitors",
        "c_crop": "Crop", "c_crop_h": "Crop the last capture into a new file.\n--top/--bottom/--left/--right N or --box x,y,w,h",
        "c_crop_u": "/crop --top 120",
        "c_open": "Open", "c_open_h": "Open the last capture in the viewer.", "c_open_u": "/open",
        "c_copy": "Copy", "c_copy_h": "Copy the last capture to the clipboard.", "c_copy_u": "/copy",
        "c_folder": "Folder", "c_folder_h": "Open the save folder.", "c_folder_u": "/folder",
        "c_settings": "AI settings", "c_settings_h": "Choose how to connect AI (API / subscription).",
        "c_settings_u": "/settings",
        "c_clear": "Clear", "c_clear_h": "Clear the chat.", "c_clear_u": "/clear",
        "c_help": "Help", "c_help_h": "How to use and command list.", "c_help_u": "/help",
        "c_login": "Log in",
        "c_login_h": "Sign in to the AI in use (no terminal). Subscription: browser sign-in, API: enter a key.",
        "c_login_u": "/login",
        "c_model": "Model",
        "c_model_h": "Choose the model of the AI in use. Add a name to switch at once (default = default).",
        "c_model_u": "/model sonnet",
        "login_checking": "Checking sign-in status…",
        "login_already": "Already signed in{info}. Sign in again?",
        "login_again": "Sign in again", "login_keep": "Keep",
        "login_kept": "Kept the current sign-in.",
        "login_title": "Sign in to {name}",
        "login_hint_code": "Sign in in the browser, then paste the code it shows below and press [OK]. (If it finishes by itself, no need to paste.)",
        "login_hint_browser": "Finish signing in in the browser; this completes automatically.",
        "login_hint_device": "Enter the code below in the browser.",
        "login_open": "Open in browser",
        "login_code_ph": "Code",
        "login_ok_btn": "OK", "login_cancel": "Cancel",
        "login_waiting": "Getting the sign-in address…",
        "login_sent": "Code sent. Checking…",
        "login_done": "Signed in{info}.",
        "login_cancelled": "Sign-in cancelled.",
        "login_fail": "Could not sign in.",
        "login_timeout": "Sign-in stopped (timed out).",
        "key_title": "Enter the {name} API key",
        "key_hint": "The key is stored encrypted on this PC and never shown in the chat or its history.",
        "key_get": "Get a key",
        "key_save": "Save",
        "key_stored": "API key saved. Testing the connection…",
        "key_test_ok": "Connected ({sec}s).",
        "key_empty": "Please enter a key.",
        "model_cur": "Current model: {model}",
        "model_loading": "Loading the model list…",
        "model_pick": "Choose a model (click to switch):",
        "model_set": "Model changed to '{model}'.",
        "model_none": "Could not get the model list. Use '/model name' to set one.",
        "help_text": "Ask in words or use '/' commands.\n• scroll-capture the whole Chrome window\n• capture the chat from the current position, handle fixed menus\n• take a shot of monitor 2\n• crop 100px off the top of the last capture\nPress Esc during a capture to cancel.",
        "unknown_cmd": "Unknown command. Type '/' to see the list.",
        "choose_title": "Which window? (click to choose)",
        "upd_checking": "Checking for a new version…",
        "upd_ask": "Version {ver} is available (you have {cur}). Update and restart?",
        "upd_yes": "Update", "upd_no": "Later", "upd_later": "Update postponed.",
        "upd_latest": "You have the latest version (v{cur}).",
        "upd_started": "Installing the update. The app will restart shortly.",
        "opt_changed": "{name} = {value}",
        "sched_done": "[{id}] {name} — {what}\n{period} · {target}\nNext capture: {next}",
        "sched_add": "schedule added", "sched_update": "schedule changed",
        "sched_start": "schedule started", "sched_stop": "schedule stopped",
        "sched_open": "Schedules",
        "c_update": "Update", "c_update_h": "Check for a new version and install it after asking.",
        "c_update_u": "/update",
        "win_not_found": "No window matches '{q}'.", "show_windows": "Show windows",
        "model_default": "(default)", "load_models": "List",
        "loading_models": "Loading models…", "models_loaded": "{n} models",
        "tools_head": "Used {n} tool(s)", "tools_running": "running", "tools_done": "done",
        "tools_fail": "{n} failed", "st_wait": "waiting", "st_run": "running…",
        "st_ok": "done", "st_cancel": "cancelled",
        "pick_desc": "pick {what} with the mouse, then {kind}",
        "what_region": "a region", "what_window": "a window", "what_display": "a monitor",
        "kind_scroll": "scrolling capture", "kind_shot": "single shot",
    },
}
# 일본어·중국어: 화면 문구만 번역, 설명은 영어 재사용
S["ja"] = dict(S["en"], **{
    "opt_ai": "AI Assistant を使用", "btn_ai_settings": "設定",
    "need_setup": "AIを設定してください。", "placeholder": "キャプチャ内容を入力  ( / でコマンド )",
    "send": "送信", "thinking": "考え中…", "running": "実行中…",
    "refused": "キャプチャに関するご依頼のみお手伝いできます。",
    "settings_title": "AI 設定", "mode_api": "APIキーを使用",
    "mode_sub": "サブスクリプションを使用(このPCにインストール・ログイン済みのAI)",
    "test": "接続テスト", "save": "保存", "cancel": "キャンセル",
    "installed": "インストール済み", "not_installed": "未インストール",
})
S["zh"] = dict(S["en"], **{
    "opt_ai": "使用 AI 助手", "btn_ai_settings": "设置",
    "need_setup": "请设置 AI。", "placeholder": "说出要截取的内容  ( / 查看命令 )",
    "send": "发送", "thinking": "思考中…", "running": "执行中…",
    "refused": "我只能帮助处理截图相关的请求。",
    "settings_title": "AI 设置", "mode_api": "使用 API 密钥",
    "mode_sub": "使用订阅(本机已安装并登录的 AI)",
    "test": "测试连接", "save": "保存", "cancel": "取消",
    "installed": "已安装", "not_installed": "未安装",
})

SLASH = ["scroll", "shot", "windows", "monitors", "crop", "open", "copy", "folder",
         "update", "login", "model", "settings", "clear", "help"]


def T(app, key, **kw):
    lang = app.cfg.get("lang", "ko")
    s = S.get(lang, S["en"]).get(key) or S["ko"].get(key, key)
    return s.format(**kw) if kw else s


# ------------------------------------------------------------------
# '/' 명령 해석 → 동작(dict, AI 동작과 같은 형식)
# ------------------------------------------------------------------
def parse_slash(text):
    """'/scroll chrome --sticky' → [action]. 알 수 없으면 None."""
    try:
        parts = shlex.split(text[1:], posix=True)
    except ValueError:
        parts = text[1:].split()
    if not parts:
        return None
    cmd, rest = parts[0].lower(), parts[1:]
    opts, words = {}, []
    i = 0
    while i < len(rest):
        a = rest[i]
        if a.startswith("--"):
            k = a[2:].replace("-", "_")
            if k in ("sticky", "from_current", "horizontal", "vertical"):
                opts[k] = True
            elif i + 1 < len(rest):
                opts[k] = rest[i + 1]
                i += 1
        else:
            words.append(a)
        i += 1
    if cmd in ("scroll", "shot"):
        act = {"cmd": cmd}
        w0 = words[0].lower() if words else ""
        if not words:
            act = {"cmd": "pick", "pick": "window", "scroll": cmd == "scroll"}
        elif w0 in ("region", "영역", "area"):
            act = {"cmd": "pick", "pick": "region", "scroll": cmd == "scroll"}
        elif w0 in ("display", "screen", "화면", "모니터선택"):
            act = {"cmd": "pick", "pick": "display", "scroll": cmd == "scroll"}
        elif w0 in ("monitor", "모니터") and len(words) > 1:
            act["monitor"] = words[1]
        elif w0 == "all" and cmd == "shot":
            act["all"] = True
        else:
            act["window"] = " ".join(words).lstrip("#")
        for k in ("sticky", "from_current", "horizontal"):
            if opts.get(k):
                act[k] = True
        if opts.get("vertical"):
            act["horizontal"] = False
        for k in ("max_height", "speed", "monitor"):
            if k in opts:
                try:
                    act[k] = float(opts[k]) if k == "speed" else int(opts[k])
                except ValueError:
                    pass
        if "window" in opts:
            act["window"] = str(opts["window"]).lstrip("#")
        if "region" in opts:
            act["region"] = [int(v) for v in str(opts["region"]).split(",") if v]
        return [act]
    if cmd == "windows":
        return [{"cmd": "list_windows", "filter": " ".join(words)}]
    if cmd == "monitors":
        return [{"cmd": "list_monitors"}]
    if cmd == "crop":
        act = {"cmd": "crop", "file": words[0] if words else "last"}
        if "box" in opts:
            act["box"] = [int(v) for v in str(opts["box"]).split(",") if v]
        for k in ("top", "bottom", "left", "right"):
            if k in opts:
                try:
                    act["trim_" + k] = int(opts[k])
                except ValueError:
                    pass
        return [act]
    if cmd in ("open", "copy"):
        return [{"cmd": cmd, "file": words[0] if words else "last"}]
    if cmd == "folder":
        return [{"cmd": "open_folder"}]
    if cmd == "update":
        return [{"cmd": "update"}]
    if cmd in ("settings", "clear", "help", "login"):
        return [{"cmd": "_" + cmd}]
    if cmd == "model":
        return [{"cmd": "_model", "model": " ".join(words).strip()}]
    return None


# ------------------------------------------------------------------
# '/' 기능 목록 팝업(툴팁 포함)
# ------------------------------------------------------------------
class SlashPopup:
    def __init__(self, panel):
        self.panel = panel
        self.app = panel.app
        self.top = None
        self.tip = None
        self.items = []
        self.sel = 0

    def is_open(self):
        return self.top is not None

    def update(self, prefix):
        prefix = prefix.lower()
        items = [c for c in SLASH if c.startswith(prefix)]
        if not items:
            self.close()
            return
        if items != self.items or self.top is None:
            self.items = items
            self.sel = 0
            self._build()
        self._highlight()

    def _build(self):
        self.close(keep_items=True)
        inp = self.panel.input
        self.top = t = tk.Toplevel(inp)
        t.wm_overrideredirect(True)
        t.attributes("-topmost", True)
        t.configure(bg=MC["border"])
        body = tk.Frame(t, bg="white")
        body.pack(padx=1, pady=1, fill="both")
        self.rows = []
        for i, c in enumerate(self.items):
            r = tk.Frame(body, bg="white", cursor="hand2")
            r.pack(fill="x")
            a = tk.Label(r, text="/" + c, bg="white", fg=MC["primary_hover"],
                         font=(UI_FONT, 10, "bold"), anchor="w", width=10)
            a.pack(side="left", padx=(8, 4), pady=3)
            b = tk.Label(r, text=T(self.app, "c_" + c), bg="white", fg=MC["text"],
                         font=(UI_FONT, 9), anchor="w")
            b.pack(side="left", fill="x", expand=True, padx=(0, 8))
            for w in (r, a, b):
                w.bind("<Enter>", lambda e, k=i: self._hover(k))
                w.bind("<Button-1>", lambda e, k=i: self._choose(k))
            self.rows.append((r, a, b))
        t.update_idletasks()
        w = max(CHAT_W - 24, t.winfo_reqwidth())
        h = t.winfo_reqheight()
        x = inp.winfo_rootx()
        y = inp.winfo_rooty() - h - 4
        t.geometry(f"{w}x{h}+{x}+{y}")
        self._pos = (x, y, w)

    def _hover(self, k):
        self.sel = k
        self._highlight()

    def _highlight(self):
        if not self.top:
            return
        for i, (r, a, b) in enumerate(self.rows):
            bg = MC["list_hover"] if i == self.sel else "white"
            for wdg in (r, a, b):
                wdg.configure(bg=bg)
        self._show_tip()

    def _show_tip(self):
        """선택한 명령의 설명·사용 예(목록 왼쪽 또는 위)."""
        if self.tip is not None:
            try:
                self.tip.destroy()
            except tk.TclError:
                pass
            self.tip = None
        if not self.top or not self.items:
            return
        c = self.items[self.sel]
        self.tip = tw = tk.Toplevel(self.top)
        tw.wm_overrideredirect(True)
        tw.attributes("-topmost", True)
        frm = tk.Frame(tw, bg="#2b2b2b")
        frm.pack()
        tk.Label(frm, text=f"/{c} — {T(self.app, 'c_' + c)}", bg="#2b2b2b", fg="white",
                 font=(UI_FONT, 9, "bold")).pack(anchor="w", padx=10, pady=(6, 0))
        tk.Label(frm, text=T(self.app, f"c_{c}_h"), bg="#2b2b2b", fg="#cfcfcf",
                 font=(UI_FONT, 8), justify="left", wraplength=280).pack(
                     anchor="w", padx=10, pady=(2, 2))
        tk.Label(frm, text=T(self.app, f"c_{c}_u"), bg="#2b2b2b", fg="#8fb7ff",
                 font=("Consolas" if not sc.IS_MAC else "Menlo", 9)).pack(
                     anchor="w", padx=10, pady=(0, 7))
        tw.update_idletasks()
        r = self.rows[self.sel][0]
        px, py, pw = self._pos            # 팝업 위치(아직 화면에 안 그려졌어도 정확)
        x = px - tw.winfo_reqwidth() - 6
        if x < 0:
            x = px + pw + 6
        y = py + r.winfo_y() + 1
        tw.geometry(f"+{x}+{y}")

    def move(self, d):
        if self.items:
            self.sel = (self.sel + d) % len(self.items)
            self._highlight()

    def accept(self):
        if self.items:
            self._choose(self.sel)

    def _choose(self, k):
        c = self.items[k]
        self.close()
        self.panel.set_input("/" + c + " ")

    def close(self, keep_items=False):
        for w in (self.tip, self.top):
            if w is not None:
                try:
                    w.destroy()
                except tk.TclError:
                    pass
        self.tip = self.top = None
        if not keep_items:
            self.items = []


# ------------------------------------------------------------------
# 채팅 패널
# ------------------------------------------------------------------
class ChatPanel(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=MC["bg"], width=CHAT_W,
                         highlightthickness=1, highlightbackground="#E5E5E5")
        self.app = app
        # 대화 맥락·화면 기록은 앱에 둔다 → 패널을 껐다 켜거나 언어를 바꿔도 프로그램을
        # 닫기 전까지 유지
        if not hasattr(app, "_ai_history"):
            app._ai_history = []
            app._ai_transcript = []
            app._ai_notes = []
        self._replaying = False
        self.busy = False
        self.queue = []            # 실행 대기 동작
        self._imgs = []
        self._link_n = 0
        self.pack_propagate(False)
        self._build()

    def t(self, key, **kw):
        return T(self.app, key, **kw)

    @property
    def history(self):
        return self.app._ai_history

    @history.setter
    def history(self, v):
        self.app._ai_history[:] = v

    def _build(self):
        f = self.app.f_text
        head = tk.Frame(self, bg=MC["bg"])
        head.pack(fill="x", padx=12, pady=(10, 4))
        self.head = head
        tk.Label(head, text=self.t("title"), bg=MC["bg"], fg=MC["text"],
                 font=self.app.f_title).pack(side="left")
        sc.RoundButton(head, text=self.t("btn_ai_settings"), kind="secondary",
                       icon="settings", command=self.open_settings).pack(side="right")
        self.prof_cb = ttk.Combobox(head, state="readonly", width=18)
        self.prof_cb.pack(side="right", padx=(0, 6))
        self.prof_cb.bind("<<ComboboxSelected>>", self._switch_profile)
        sc.Tooltip(self.prof_cb, self.t("switch_tip"), "")

        # 설정 안내(연결 안 됨)
        self.setup_box = tk.Frame(self, bg="#FFF8E1", highlightthickness=1,
                                  highlightbackground="#FFE082")
        tk.Label(self.setup_box, text=self.t("need_setup"), bg="#FFF8E1", fg="#E65100",
                 font=self.app.f_bold, anchor="w").pack(fill="x", padx=10, pady=(8, 2))
        tk.Label(self.setup_box, text=self.t("need_setup_hint"), bg="#FFF8E1",
                 fg=MC["text"], font=self.app.f_cap, justify="left", anchor="w",
                 wraplength=CHAT_W - 50).pack(fill="x", padx=10)
        b = sc.RoundButton(self.setup_box, text=self.t("btn_ai_settings"), kind="primary",
                           command=self.open_settings)
        b.configure(bg="#FFF8E1")
        b.pack(anchor="w", padx=10, pady=(6, 10))

        # 입력(아래)
        bottom = tk.Frame(self, bg=MC["bg"])
        bottom.pack(side="bottom", fill="x", padx=10, pady=(4, 10))
        self.status = tk.Label(bottom, bg=MC["bg"], fg=MC["primary_hover"],
                               font=self.app.f_cap, anchor="w")
        self.status.pack(fill="x", pady=(0, 3))
        box = tk.Frame(bottom, bg="white", highlightthickness=1,
                       highlightbackground=MC["border"], highlightcolor=MC["primary"])
        box.pack(fill="x")
        # 보내기 버튼을 먼저 배치(입력칸이 남은 폭을 차지)
        self.send_btn = sc.RoundButton(box, text=self.t("send"), kind="primary",
                                       icon="send", command=self.send)
        self.send_btn.configure(bg="white")
        self.send_btn.pack(side="right", anchor="s", padx=6, pady=6)
        self.input = tk.Text(box, height=3, wrap="word", bd=0, font=f,
                             fg=MC["text"], bg="white", insertbackground=MC["text"],
                             padx=8, pady=6, undo=True)
        self.input.pack(side="left", fill="both", expand=True)
        self.ph = tk.Label(box, text=self.t("placeholder"), bg="white", fg=MC["muted"],
                           font=self.app.f_cap)
        self.ph.place(x=10, y=8)
        self.ph.bind("<Button-1>", lambda e: self.input.focus_set())
        self.input.bind("<KeyRelease>", self._on_key)
        self.input.bind("<Return>", self._on_enter)
        self.input.bind("<KP_Enter>", self._on_enter)
        self.input.bind("<Up>", lambda e: self._popup_move(-1))
        self.input.bind("<Down>", lambda e: self._popup_move(1))
        self.input.bind("<Tab>", self._on_tab)
        self.input.bind("<Escape>", lambda e: self.popup.close())
        self.input.bind("<FocusOut>", lambda e: self.after(200, self._focus_lost))

        # 대화(가운데, 세로 전체)
        mid = tk.Frame(self, bg=MC["bg"])
        mid.pack(side="top", fill="both", expand=True, padx=(10, 4), pady=(2, 2))
        self.mid = mid
        self.text = tk.Text(mid, wrap="word", bd=0, bg=MC["bg"], fg=MC["text"],
                            font=f, padx=4, pady=4, cursor="arrow",
                            highlightthickness=0, spacing1=2, spacing3=2)
        vsb = tk.Scrollbar(mid, orient="vertical", command=self.text.yview, width=10,
                           bd=0, relief="flat", troughcolor=MC["surface"],
                           bg=MC["thumb"], highlightthickness=0, elementborderwidth=0)
        self.text.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        tx = self.text
        tx.tag_configure("user", justify="right", lmargin1=56, lmargin2=56, rmargin=6,
                         spacing1=8, spacing3=6)
        tx.tag_configure("userhide", elide=True)
        self._bubbles = []
        tx.bind("<Configure>", self._wrap_bubbles, add="+")
        tx.tag_configure("bot", lmargin1=6, lmargin2=6, rmargin=40, spacing1=8)
        tx.tag_configure("sys", lmargin1=6, lmargin2=6, foreground=MC["muted"],
                         font=self.app.f_cap)
        tx.tag_configure("err", lmargin1=6, lmargin2=6, foreground="#D32F2F")
        tx.tag_configure("mono", lmargin1=14, lmargin2=14, font=self.app.f_cap)
        tx.tag_configure("link", foreground=MC["primary_hover"], underline=True)
        tx.tag_configure("toolh", lmargin1=6, lmargin2=6, foreground=MC["muted"],
                         font=self.app.f_cap, spacing1=6)
        tx.tag_configure("toold", lmargin1=22, lmargin2=34, foreground=MC["text"],
                         font=self.app.f_cap, background=MC["surface"])
        tx.tag_configure("tcmd", font=("Consolas" if not sc.IS_MAC else "Menlo", 9))
        tx.tag_configure("tok", foreground="#2E7D32")
        tx.tag_configure("tbad", foreground="#D32F2F")
        tx.tag_bind("link", "<Enter>", lambda e: tx.configure(cursor="hand2"))
        tx.tag_bind("link", "<Leave>", lambda e: tx.configure(cursor="arrow"))
        tx.configure(state="disabled")
        # 휠: 메인 창의 bind_all 이 목록을 스크롤하므로 채팅 위에서는 채팅을 스크롤
        for w in (tx,):
            w.bind("<MouseWheel>", self._wheel)
        self.popup = SlashPopup(self)
        self.refresh_state()
        if self.app._ai_transcript:            # 이전 대화 다시 표시
            self._replaying = True
            try:
                for kind, text in self.app._ai_transcript:
                    self.add(kind, text)
            finally:
                self._replaying = False
        else:
            self.add("bot", self.t("welcome"))

    # ---------- 표시 ----------
    def _wheel(self, e):
        d = -e.delta if sc.IS_MAC else int(-e.delta / 120)
        self.text.yview_scroll(d, "units")
        return "break"

    def refresh_state(self):
        cfg = self.app.cfg
        ok = A.is_configured(cfg)
        a = A.ai_cfg(cfg)
        self._profiles = a["profiles"]
        cur = A.active_profile(cfg)
        if self._profiles:
            self.prof_cb.configure(values=[A.profile_label(p) for p in self._profiles])
            idx = next((i for i, p in enumerate(self._profiles)
                        if cur and p.get("id") == cur.get("id")), 0)
            self.prof_cb.current(idx)
            if not self.prof_cb.winfo_ismapped():
                self.prof_cb.pack(side="right", padx=(0, 6))
        else:
            self.prof_cb.pack_forget()
        if ok:
            self.setup_box.pack_forget()
        elif not self.setup_box.winfo_ismapped():
            self.setup_box.pack(fill="x", padx=10, pady=(4, 4), after=self.head)

    def _switch_profile(self, _=None):
        i = self.prof_cb.current()
        if 0 <= i < len(self._profiles):
            ai = dict(self.app.cfg.get("ai") or {})
            ai["active"] = self._profiles[i]["id"]
            self.app.cfg["ai"] = ai
            sc.save_cfg(self.app.cfg)
            self.refresh_state()             # 대화 맥락은 그대로 이어서
            self.add("sys", A.profile_label(self._profiles[i]))

    def add(self, kind, text, links=None):
        """kind: user/bot/sys/err/mono. links: [(라벨, 콜백)]"""
        tx = self.text
        if not self._replaying and not links and text and kind in ("user", "bot", "err",
                                                                    "sys"):
            tr_ = self.app._ai_transcript
            if not (kind == "bot" and text == self.t("welcome")):
                tr_.append((kind, text))
                del tr_[:-400]
        tx.configure(state="normal")
        if tx.index("end-1c") != "1.0":
            tx.insert("end", "\n")
        if kind == "user" and not links:
            self._add_bubble(text)
            tx.configure(state="disabled")
            tx.see("end")
            return
        tx.insert("end", text, (kind,))
        for label, cb in (links or []):
            self._link_n += 1
            tag = f"lk{self._link_n}"
            tx.insert("end", "  ", (kind,))
            tx.insert("end", label, (kind, "link", tag))
            tx.tag_bind(tag, "<Button-1>", lambda e, f=cb: f())
        tx.configure(state="disabled")
        tx.see("end")

    def _bubble_wrap(self):
        w = self.text.winfo_width()
        if w <= 1:
            w = CHAT_W - 30
        return max(120, w - 56 - 6 - 2 * 10 - 12)

    def _add_bubble(self, text):
        """사용자 말풍선: 오른쪽 정렬, 글 길이에 맞춘 연한 파란 상자(안의 글은 왼쪽 정렬)."""
        tx = self.text
        lb = tk.Label(tx, text=text, bg="#E1F5FE", fg=MC["text"], font=tx.cget("font"),
                      justify="left", anchor="w", padx=10, pady=6,
                      wraplength=self._bubble_wrap())
        lb.bind("<MouseWheel>", self._wheel)
        start = tx.index("end-1c")
        tx.window_create("end", window=lb)
        tx.insert("end", text, ("userhide",))     # 검색·복사용 원문(화면에는 숨김)
        tx.tag_add("user", start, "end-1c")
        self._bubbles.append(lb)

    def _wrap_bubbles(self, _e=None):
        wl = self._bubble_wrap()
        alive = []
        for lb in self._bubbles:
            try:
                lb.configure(wraplength=wl)
                alive.append(lb)
            except tk.TclError:
                pass
        self._bubbles = alive

    def add_image(self, path, img=None):
        try:
            if img is not None:
                import cv2
                h, w = img.shape[:2]
                k = max(1, int(max(w / 340, h / 220)))
                im = Image.fromarray(cv2.cvtColor(img[::k, ::k], cv2.COLOR_BGR2RGB))
            else:
                im = Image.open(path)
                im.draft("RGB", (340, 220))
            im.thumbnail((340, 220))
            ph = ImageTk.PhotoImage(im.convert("RGB"))
        except Exception:
            return
        self._imgs.append(ph)
        self._imgs = self._imgs[-30:]
        tx = self.text
        tx.configure(state="normal")
        tx.insert("end", "\n", ("bot",))
        self._link_n += 1
        tag = f"im{self._link_n}"
        tx.image_create("end", image=ph, padx=6, pady=4)
        tx.tag_add(tag, "end-2c", "end-1c")
        tx.tag_bind(tag, "<Button-1>", lambda e, p=path: self.app.open_viewer(p))
        tx.configure(state="disabled")
        tx.see("end")

    def clear(self):
        """대화 지우기(/clear): 화면과 대화 맥락 모두."""
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self.history = []
        self.app._ai_transcript[:] = []
        self.app._ai_notes[:] = []
        self._imgs = []
        self._bubbles = []
        self.groups = {}

    # ---------- 도구 사용 묶음(접기/펼치기) ----------
    def _tool_line(self, a):
        """동작 → 같은 일을 하는 sccap 명령(또는 설명)."""
        cmd = a.get("cmd")
        if cmd in ("scroll", "shot"):
            parts = ["sccap", cmd]
            if a.get("window") not in (None, ""):
                w = str(a["window"])
                parts += ["--window", w if " " not in w else f'"{w}"']
            elif a.get("monitor") not in (None, ""):
                parts += ["--monitor", str(a["monitor"])]
            elif a.get("region"):
                parts += ["--region", ",".join(str(v) for v in a["region"])]
            elif a.get("all"):
                parts.append("--all")
            if a.get("content_only"):
                parts.append("--content-only")
            if a.get("sticky"):
                parts.append("--sticky")
            if a.get("from_current"):
                parts.append("--from-current")
            if a.get("speed"):
                parts += ["--speed", str(a["speed"])]
            if a.get("max_height"):
                parts += ["--max-height", str(a["max_height"])]
            return " ".join(parts)
        if cmd == "choose":
            return f"choose {len(a.get('choices') or [])} windows"
        if cmd == "update":
            return "sccap update (ask before install)"
        if cmd == "set_option":
            return f"sccap config set {a.get('option')} {a.get('value')}"
        if str(cmd).startswith("schedule_"):
            sub = {"add": "add", "update": "set"}.get(cmd[9:], cmd[9:])
            parts = ["sccap schedule", sub]
            if a.get("schedule"):
                parts.append(str(a["schedule"]))
            for k in ("window", "monitor") + A.SCHEDULE_KEYS:
                if a.get(k) not in (None, ""):
                    v = str(a[k])
                    parts.append(f"--{k} " + (f'"{v}"' if " " in v else v))
            return " ".join(parts)
        if cmd == "pick":
            kind = "kind_scroll" if a.get("scroll", True) else "kind_shot"
            return self.t("pick_desc", what=self.t("what_" + (a.get("pick") or "window")),
                          kind=self.t(kind))
        if cmd == "list_windows":
            return "sccap windows" + (f" --filter {a['filter']}" if a.get("filter") else "")
        if cmd == "list_monitors":
            return "sccap monitors"
        if cmd == "crop":
            f = a.get("file") or "last"
            parts = ["sccap crop", os.path.basename(f) if f != "last" else "<last>"]
            if a.get("box"):
                parts += ["--box", ",".join(str(v) for v in a["box"])]
            for k in ("top", "bottom", "left", "right"):
                if a.get("trim_" + k):
                    parts += [f"--{k}", str(a["trim_" + k])]
            return " ".join(parts)
        if cmd in ("open", "copy"):
            f = a.get("file") or "last"
            return f"{cmd} {os.path.basename(f) if f != 'last' else '<last>'}"
        if cmd == "open_folder":
            return "open folder"
        return str(cmd)

    def _new_group(self, acts):
        """도구 묶음: 머리줄(▸ 도구 사용 N개 · 상태) + 접힌 상세 줄들."""
        self._gid = getattr(self, "_gid", 0) + 1
        g = self._gid
        tx = self.text
        tx.configure(state="normal")
        if tx.index("end-1c") != "1.0":
            tx.insert("end", "\n")
        hd = f"gh{g}"
        tx.insert("end", "▸ ", ("toolh", hd, f"ga{g}"))
        tx.insert("end", self.t("tools_head", n=len(acts)), ("toolh", hd))
        tx.insert("end", "  ·  ", ("toolh", hd))
        tx.insert("end", self.t("tools_running"), ("toolh", hd, f"gs{g}"))
        tx.tag_configure(f"gd{g}", elide=True)          # 처음엔 접힘
        for i, a in enumerate(acts):
            tx.insert("end", "\n", ("toold", f"gd{g}"))
            tx.insert("end", "• ", ("toold", f"gd{g}"))
            tx.insert("end", self._tool_line(a), ("toold", f"gd{g}", "tcmd"))
            tx.insert("end", "   ", ("toold", f"gd{g}"))
            tx.insert("end", self.t("st_wait"), ("toold", f"gd{g}", f"st{g}_{i}"))
        tx.tag_bind(hd, "<Button-1>", lambda e, gg=g: self._toggle_group(gg))
        tx.tag_bind(hd, "<Enter>", lambda e: tx.configure(cursor="hand2"))
        tx.tag_bind(hd, "<Leave>", lambda e: tx.configure(cursor="arrow"))
        tx.configure(state="disabled")
        tx.see("end")
        self.groups = getattr(self, "groups", {})
        self.groups[g] = {"n": len(acts), "done": 0, "fail": 0, "open": False}
        return g

    def _set_span(self, tag, text, extra=()):
        tx = self.text
        r = tx.tag_ranges(tag)
        if not r:
            return
        tags = [t for t in tx.tag_names(r[0]) if t not in ("tok", "tbad")] + list(extra)
        tx.configure(state="normal")
        tx.delete(r[0], r[1])
        tx.insert(r[0], text, tuple(tags))
        tx.configure(state="disabled")

    def _toggle_group(self, g):
        st = self.groups.get(g)
        if not st:
            return
        st["open"] = not st["open"]
        self.text.tag_configure(f"gd{g}", elide=not st["open"])
        self._set_span(f"ga{g}", "▾ " if st["open"] else "▸ ")

    def _tool_status(self, g, i, state, detail=""):
        """state: run / ok / fail / cancel"""
        if g is None:
            return
        txt = {"run": self.t("st_run"), "ok": "✓ " + self.t("st_ok"),
               "fail": "✗", "cancel": "– " + self.t("st_cancel")}[state]
        if detail:
            txt += " · " + detail
        extra = ("tok",) if state == "ok" else ("tbad",) if state in ("fail", "cancel") else ()
        self._set_span(f"st{g}_{i}", txt, extra)
        st = self.groups.get(g)
        if st is None or state == "run":
            return
        st["done"] += 1
        if state != "ok":
            st["fail"] += 1
        if st["done"] >= st["n"] or state in ("fail", "cancel"):
            summary = (self.t("tools_fail", n=st["fail"]) if st["fail"]
                       else self.t("tools_done"))
            self._set_span(f"gs{g}", summary, ("tbad",) if st["fail"] else ("tok",))

    def set_busy(self, busy, msg=""):
        self.busy = busy
        self.status.configure(text=msg if busy else "")
        try:
            self.send_btn.set_enabled(not busy)
        except Exception:
            pass

    # ---------- 입력 ----------
    def set_input(self, s):
        self.input.delete("1.0", "end")
        self.input.insert("1.0", s)
        self._caret_end()
        self.input.focus_set()
        self._on_key()
        self.after(30, self._caret_end)       # 마우스로 고른 뒤 남는 선택 표시 제거

    def _caret_end(self):
        try:
            self.input.tag_remove("sel", "1.0", "end")
            self.input.mark_set("insert", "end-1c")
            self.input.see("insert")
        except tk.TclError:
            pass

    def _text(self):
        return self.input.get("1.0", "end-1c")

    def _on_key(self, e=None):
        s = self._text()
        if s:
            self.ph.place_forget()
        else:
            self.ph.place(x=10, y=8)
        if e is not None and e.keysym in ("Up", "Down", "Return", "Tab", "Escape"):
            return
        if s.startswith("/") and " " not in s and "\n" not in s:
            self.popup.update(s[1:])
        else:
            self.popup.close()

    def _popup_move(self, d):
        if self.popup.is_open():
            self.popup.move(d)
            return "break"
        return None

    def _on_tab(self, e):
        if self.popup.is_open():
            self.popup.accept()
            return "break"
        return None

    def _on_enter(self, e):
        if e.state & 0x0001:            # Shift+Enter = 줄바꿈
            return None
        if self.popup.is_open():
            self.popup.accept()
            return "break"
        self.send()
        return "break"

    def _focus_lost(self):
        try:
            f = self.focus_get()
        except (KeyError, tk.TclError):
            f = None
        if f is not self.input:
            self.popup.close()

    def send(self):
        s = self._text().strip()
        if not s or self.busy:
            return
        self.input.delete("1.0", "end")
        self._on_key()
        self.popup.close()
        self.add("user", s)
        ai_ok = A.is_configured(self.app.cfg) or bool(os.environ.get("SC_AI_FAKE"))
        if s.startswith("/"):
            acts = parse_slash(s)
            if acts is None:
                if ai_ok:
                    self.ask_ai(s)
                else:
                    self.add("err", self.t("unknown_cmd"))
                return
            a = acts[0]
            if a.get("cmd") in ("scroll", "shot") and a.get("window") \
                    and not str(a["window"]).isdigit():
                import capture_api as api
                hits = api.find_windows(a["window"])
                if len(hits) == 1:
                    a["window"] = str(hits[0][1]["id"])
                elif len(hits) > 1:
                    acts = [dict({k: v for k, v in a.items() if k != "window"},
                                 cmd="choose", scroll=a["cmd"] == "scroll",
                                 choices=[str(i["id"]) for _h, i in hits])]
                elif ai_ok:                    # 창 이름이 아니라 문장 → AI 가 해석
                    self.ask_ai(s)
                    return
                else:
                    self.add("err", self.t("win_not_found", q=a["window"]),
                             links=[(self.t("show_windows"),
                                     lambda: self.run_actions([{"cmd": "list_windows"}]))])
                    return
            self.run_actions(acts)
            return
        if not ai_ok:
            self.add("err", self.t("need_setup"),
                     links=[(self.t("btn_ai_settings"), self.open_settings)])
            return
        self.ask_ai(s)

    # ---------- AI ----------
    def ask_ai(self, s):
        self.set_busy(True, self.t("thinking"))
        try:
            import capture_api as api
            wins = api.list_windows()["windows"]
            mons = api.list_monitors()["monitors"]
        except Exception:
            wins, mons = [], []
        last = self.app.ai_last_file()
        cfg = dict(self.app.cfg)
        hist = list(self.history)
        notes = self.app._ai_notes
        if notes:                     # '/' 명령 등 AI 밖에서 실행한 결과도 알려 줌
            s_ctx = "[Results of earlier commands: " + "; ".join(notes[-10:]) + "]\n" + s
            notes[:] = []
        else:
            s_ctx = s

        def work():
            try:
                if os.environ.get("SC_AI_FAKE"):
                    p = A.fake_plan(s, wins)
                else:
                    p = A.plan(cfg, hist, s_ctx, wins, mons, last)
                self.after(0, lambda: self._ai_answer(s_ctx, p))
            except A.AIError as e:
                self.after(0, lambda err=e: self._ai_error(err))
            except Exception as e:
                err = A.AIError(f"{type(e).__name__}: {e}")
                self.after(0, lambda: self._ai_error(err))

        threading.Thread(target=work, daemon=True).start()

    def _ai_answer(self, q, p):
        self.set_busy(False)
        reply = p.get("reply") or ""
        if reply:
            self.add("bot", reply)
        acts = p.get("actions") or []
        note = (" [actions: " + ", ".join(self._tool_line(a) for a in acts) + "]") if acts else ""
        self.history = (self.history + [{"role": "user", "content": q},
                                        {"role": "assistant",
                                         "content": (reply or "(ok)") + note}])[-200:]
        if acts:
            self.run_actions(acts, from_ai=True)

    def _ai_error(self, e):
        self.set_busy(False)
        prof = A.active_profile(self.app.cfg) or {}
        links = []
        if e.kind == "auth":
            msg = self.t("ai_err_auth")
        elif e.kind == "not_installed":
            msg = self.t("ai_err_install")
        elif e.kind == "not_configured":
            msg = self.t("need_setup")
        else:
            msg = self.t("ai_err")
        self.add("err", msg)
        detail = str(e).strip()
        if detail:
            self.add("sys", detail[:400])
        if prof.get("mode") == "sub" and e.kind in ("auth", "not_installed"):
            info = A.SUB_PROVIDERS.get(prof.get("provider"), {})
            if info.get("login") and e.kind == "auth":
                self.add("sys", self.t("login_hint", cmd=info["login"]))
        if e.kind == "auth":                       # 앱 안에서 바로 로그인 / 키 입력
            links.append(("/login", self.start_login))
        if e.help_url:
            links.append((self.t("help_link"), lambda u=e.help_url: webbrowser.open(u)))
        links.append((self.t("btn_ai_settings"), self.open_settings))
        self.add("sys", "", links=links)

    # ---------- 동작 실행(순서대로) ----------
    def run_actions(self, acts, from_ai=False):
        self._from_ai = from_ai
        tools = [a for a in acts if not str(a.get("cmd", "")).startswith("_")]
        g = self._new_group(tools) if tools else None
        i = 0
        for a in acts:
            if str(a.get("cmd", "")).startswith("_"):
                self.queue.append((a, None, None))
            else:
                self.queue.append((a, g, i))
                i += 1
        if not self.busy:
            self._next()

    def _next(self):
        if not self.queue:
            self.set_busy(False)
            return
        a, g, i = self.queue.pop(0)
        self._cur = (a, g, i, time.time())
        self._tool_status(g, i, "run")
        try:
            self._run(a)
        except Exception as e:
            msg = getattr(e, "message", None) or str(e)
            self._tool_done(False, msg)
            self.add("err", self.t("error", msg=msg))
            self.after(0, self._next)

    def _tool_done(self, ok, detail="", cancelled=False, files=None):
        cur = getattr(self, "_cur", None)
        if not cur:
            return
        a, g, i, t0 = cur
        self._cur = None
        el = f"{time.time() - t0:.1f}s"
        state = "cancel" if cancelled else ("ok" if ok else "fail")
        self._tool_status(g, i, state, f"{detail} · {el}" if detail else el)
        if g is not None:
            res = (f"{self._tool_line(a)} -> {state}"
                   + (f" {detail}" if detail else "")
                   + (f" file={os.path.basename(files[0])}" if files else ""))
            h = self.history
            if h and h[-1]["role"] == "assistant" and getattr(self, "_from_ai", False):
                h[-1] = dict(h[-1], content=h[-1]["content"] + "\n[result] " + res)
            else:
                self.app._ai_notes.append(res)
                del self.app._ai_notes[:-20]
        if g is not None:
            try:
                import usage_log
                usage_log.log("chat", "tool", cmd=a.get("cmd"),
                              args={k: v for k, v in a.items() if k != "cmd"},
                              ok=bool(ok), cancelled=cancelled,
                              message=None if ok else detail, files=files,
                              elapsed=round(time.time() - t0, 2))
                if getattr(self, "_from_ai", False) and not cancelled:
                    import applog
                    applog.log("ai", ok, ("동작 " if applog.lang() == "ko" else "Action ")
                               + self._tool_line(a) + (f" {detail}" if detail else ""))
            except Exception:
                pass

    def _last_or(self, f):
        if f and f != "last":
            return f
        return self.app.ai_last_file()

    def _run(self, a):
        import capture_api as api
        cmd = a.get("cmd")
        if cmd in ("scroll", "shot", "pick"):
            kind = cmd if cmd != "pick" else ("scroll" if a.get("scroll", True) else "shot")
            if cmd == "pick":
                target = {"pick": a.get("pick") or "window"}
            else:
                target = {k: a[k] for k in ("window", "monitor", "region", "all")
                          if a.get(k) not in (None, "", [], False)}
                if a.get("content_only") and "window" in target:
                    target["content_only"] = True
                if not target:
                    target = {"pick": "window"}
            ov = {k: a[k] for k in ("sticky", "from_current", "speed", "max_height",
                                    "horizontal")
                  if a.get(k) is not None}
            self.set_busy(True, self.t("running"))
            self.app.ai_capture(kind, target, ov, self._capture_done)
            return
        ok, detail, files = True, "", None
        if cmd == "update":
            self._check_update_card()
            ok, detail = True, ""
        elif cmd == "set_option":
            ok, detail = self._set_option(a.get("option"), a.get("value"))
        elif str(cmd).startswith("schedule_"):
            ok, detail = self._schedule(cmd[9:], a)
        elif cmd == "choose":
            ok, detail = self._show_choices(a)
        elif cmd == "list_windows":
            wins = api.list_windows()["windows"]
            flt = (a.get("filter") or "").lower()
            if flt:
                wins = [w for w in wins if flt in w["title"].lower()
                        or flt in w["app"].lower()]
            detail = f"{len(wins)}"
            self.add("bot", self.t("windows_title", n=len(wins)))
            for w in wins[:30]:
                self.add("mono", "", links=[(f"#{w['id']}  {w['app']} — {w['title'][:48]}",
                                             lambda i=w["id"]: self.run_actions(
                                                 [{"cmd": "scroll", "window": str(i)}]))])
        elif cmd == "list_monitors":
            mons = api.list_monitors()["monitors"]
            detail = f"{len(mons)}"
            self.add("bot", self.t("monitors_title"))
            for m in mons:
                self.add("mono", f"{m['index']}: {m['w']}×{m['h']}  ({m['x']},{m['y']})"
                         + ("  ★" if m["primary"] else ""))
        elif cmd == "crop":
            f = self._last_or(a.get("file"))
            if not f:
                ok, detail = False, self.t("no_last")
                self.add("err", self.t("no_last"))
            else:
                trim = {k: a.get("trim_" + k) or 0 for k in ("top", "bottom", "left", "right")}
                r = api.crop(f, box=a.get("box"), trim=None if a.get("box") else trim)
                self.app.ai_files_added(r["files"])
                files, detail = r["files"], f"{r['width']}×{r['height']}"
                self._show_result(r)
        elif cmd == "open":
            f = self._last_or(a.get("file"))
            if f:
                self.app.open_viewer(f)
            else:
                ok, detail = False, self.t("no_last")
                self.add("err", self.t("no_last"))
        elif cmd == "copy":
            f = self._last_or(a.get("file"))
            if f and sc.copy_image_to_clipboard(f):
                self.add("sys", self.t("copied"))
            else:
                ok, detail = False, self.t("no_last")
                self.add("err", self.t("no_last"))
        elif cmd == "open_folder":
            self.app.open_dir()
        elif cmd == "_settings":
            self.open_settings()
        elif cmd == "_clear":
            self.clear()
        elif cmd == "_help":
            self.add("bot", self.t("help_text"))
        elif cmd == "_login":
            self.start_login()
        elif cmd == "_model":
            self.model_cmd(a.get("model") or "")
        self._tool_done(ok, detail, files=files)
        self.after(0, self._next)

    def _capture_done(self, res):
        """앱의 캡처 완료 콜백: {'ok', 'files', 'width', 'height', 'img', 'error', 'cancelled'}"""
        if res.get("cancelled"):
            self._tool_done(False, cancelled=True)
            self.add("sys", self.t("cancelled"))
            self._drop_queue()
        elif not res.get("ok"):
            self._tool_done(False, str(res.get("error", ""))[:120])
            self.add("err", self.t("error", msg=res.get("error", "")))
            self._drop_queue()
        else:
            self._tool_done(True, f"{res.get('width')}×{res.get('height')}",
                            files=res.get("files"))
            self._show_result(res)
        self.after(0, self._next)

    # ---------- /login · /model (터미널 없이) ----------
    def _later(self, fn, *a):
        try:
            self.after(0, lambda: fn(*a))
        except (tk.TclError, RuntimeError):
            pass

    def _embed(self, w):
        tx = self.text
        tx.configure(state="normal")
        tx.insert("end", "\n", ("bot",))
        tx.window_create("end", window=w, padx=6, pady=4)
        tx.configure(state="disabled")
        tx.see("end")

    def _card(self, title, hint):
        card = tk.Frame(self.text, bg="white", highlightthickness=1,
                        highlightbackground=MC["border"])
        wl = max(160, self._bubble_wrap() + 20)
        tk.Label(card, text=title, bg="white", fg=MC["text"], font=self.app.f_bold,
                 anchor="w").pack(fill="x", padx=10, pady=(8, 2))
        tk.Label(card, text=hint, bg="white", fg=MC["muted"], font=self.app.f_cap,
                 justify="left", anchor="w", wraplength=wl).pack(fill="x", padx=10)
        st = tk.Label(card, text="", bg="white", fg=MC["primary_hover"], font=self.app.f_cap,
                      justify="left", anchor="w", wraplength=wl)
        st.pack(fill="x", padx=10, pady=(4, 0))
        card.bind("<MouseWheel>", self._wheel)
        return card, st

    def _btn(self, parent, text, kind, icon, cmd):
        b = sc.RoundButton(parent, text=text, kind=kind, icon=icon, command=cmd)
        b.configure(bg="white")
        return b

    def start_login(self):
        """지금 쓰는 AI 에 로그인: 구독형은 그 도구의 로그인을 앱 안에서, API 는 키 입력."""
        prof = A.active_profile(self.app.cfg)
        if not prof:
            self.add("err", self.t("need_setup"),
                     links=[(self.t("btn_ai_settings"), self.open_settings)])
            return
        if prof.get("mode") != "sub":
            self._login_key(prof)
            return
        prov = prof.get("provider")
        info = A.SUB_PROVIDERS.get(prov, {})
        if not A.find_cli(prov):
            self.add("err", self.t("ai_err_install"),
                     links=[(info.get("name", prov),
                             lambda u=info.get("help"): u and webbrowser.open(u))])
            return
        self.add("sys", self.t("login_checking"))

        def work():
            st = A.login_status(prov)
            self._later(self._login_checked, prof, st)
        threading.Thread(target=work, daemon=True).start()

    def _login_checked(self, prof, st):
        if st.get("ok"):
            info = f" ({st['text']})" if st.get("text") else ""
            self.ask_card(self.t("login_already", info=info),
                          [(self.t("login_again"), "primary", "log-in",
                            lambda: self._login_cli(prof)),
                           (self.t("login_keep"), "secondary", "x",
                            lambda: self.add("sys", self.t("login_kept")))])
        else:
            self._login_cli(prof)

    def _login_cli(self, prof):
        import re
        prov = prof.get("provider")
        old = getattr(self.app, "_ai_login", None)
        if old is not None:
            old.cancel()
        name = A.SUB_PROVIDERS[prov]["name"].split(" (")[0]
        kind = A.LOGIN_KIND.get(prov, "browser")
        card, st = self._card(self.t("login_title", name=name), self.t("login_hint_" + kind))
        st.configure(text=self.t("login_waiting"))
        state = {"url": None, "code": None, "end": False, "timeout": False}
        row = tk.Frame(card, bg="white")
        row.pack(fill="x", padx=10, pady=(6, 8))
        entry = ok_b = None
        if kind == "code":
            erow = tk.Frame(card, bg="white")
            erow.pack(fill="x", padx=10, pady=(0, 8), before=row)
            entry = tk.Entry(erow, width=30, font=self.app.f_text, relief="solid", bd=1)
            entry.pack(side="left", fill="x", expand=True, ipady=3)
            ok_b = self._btn(erow, self.t("login_ok_btn"), "primary", "check",
                             lambda: send())
            ok_b.pack(side="left", padx=(6, 0))
            entry.bind("<Return>", lambda e: (send(), "break")[1])
        open_b = self._btn(row, self.t("login_open"), "secondary", "external-link",
                           lambda: state["url"] and webbrowser.open(state["url"]))
        open_b.pack(side="left")
        open_b.set_enabled(False)
        cancel_b = self._btn(row, self.t("login_cancel"), "secondary", "x",
                             lambda: sess.cancel())
        cancel_b.pack(side="left", padx=(6, 0))
        self._embed(card)

        def send():
            if entry is None or state["end"]:
                return
            code = entry.get().strip()
            entry.delete(0, "end")                # 코드는 화면·기록에 남기지 않음
            if code and sess.send_code(code):
                st.configure(text=self.t("login_sent"))

        def on_output(buf):
            try:
                _on_output(buf)
            except tk.TclError:              # 카드가 지워짐(/clear·패널 닫기) — 로그인은 계속
                pass

        def _on_output(buf):
            if state["end"]:
                return
            urls = A.find_urls(buf)
            if urls and state["url"] is None:
                state["url"] = urls[0]
                open_b.set_enabled(True)
                st.configure(text="")
                if kind == "device":               # 기기 코드 방식은 앱이 주소를 열어 줌
                    webbrowser.open(state["url"])
            if kind == "device" and state["code"] is None:
                m = re.search(r"\b[A-Z0-9]{4}-[A-Z0-9]{4}\b", buf)
                if m:
                    state["code"] = m.group(0)
                    st.configure(text=state["code"], font=(sc.UI_FONT, 16, "bold"))
            if entry is not None and state["url"]:
                try:
                    entry.focus_set()
                except tk.TclError:
                    pass

        def on_done(rc, buf):
            state["end"] = True
            if getattr(self.app, "_ai_login", None) is sess:
                self.app._ai_login = None
            try:
                _on_done(rc, buf)
            except tk.TclError:
                pass

        def w_(fn):                          # 카드 위젯만 고치기(지워졌으면 건너뜀)
            try:
                fn()
            except tk.TclError:
                pass

        def _on_done(rc, buf):
            for b in (open_b, cancel_b, ok_b):
                if b is not None:
                    w_(lambda b=b: b.set_enabled(False))
            if entry is not None:
                w_(lambda: entry.configure(state="disabled"))
            if rc == -1:
                msg = self.t("login_timeout" if state["timeout"] else "login_cancelled")
                w_(lambda: st.configure(text=msg, fg=MC["muted"]))
                self.add("sys", msg)
                return
            if rc != 0:
                w_(lambda: st.configure(text=self.t("login_fail"), fg="#D32F2F"))
                self.app._log("ai", False, "login", name=name)
                tail = [ln for ln in (buf or "").strip().splitlines() if ln.strip()
                        and "http" not in ln][-3:]
                self.add("err", self.t("login_fail") + ("\n" + "\n".join(tail) if tail else ""))
                return

            def check():
                s_ = A.login_status(prov)
                self._later(done_ok, s_)
            threading.Thread(target=check, daemon=True).start()

        def done_ok(s_):
            try:
                _done_ok(s_)
            except tk.TclError:
                pass

        def _done_ok(s_):
            info = f" ({s_['text']})" if s_.get("ok") and s_.get("text") else ""
            self.app._log("ai", s_.get("ok") is not False, "login", name=name)
            if s_.get("ok") is False:
                w_(lambda: st.configure(text=self.t("login_fail"), fg="#D32F2F"))
                self.add("err", self.t("login_fail"))
                return
            w_(lambda: st.configure(text=self.t("login_done", info=info), fg="#2E7D32"))
            self.add("sys", self.t("login_done", info=info))
            self.refresh_state()

        self._login_send = send                     # [확인] 과 같은 동작(자체 점검용)
        sess = A.CliLogin(prov, lambda b: self._later(on_output, b),
                          lambda rc, b: self._later(on_done, rc, b))
        try:
            sess.start()
        except (A.AIError, OSError) as e:
            state["end"] = True
            st.configure(text=self.t("login_fail"), fg="#D32F2F")
            self.add("err", self.t("error", msg=str(e)))
            return
        self.app._ai_login = sess

        def stop_late():
            if sess.running():
                state["timeout"] = True
                sess.cancel()
        self.after(10 * 60 * 1000, stop_late)       # 10분 안에 끝나지 않으면 멈춤
        return sess

    def _login_key(self, prof):
        """API 연결: 채팅 안 카드에서 키 입력(가려서 표시, 암호화 저장)."""
        prov = prof.get("provider")
        info = A.API_PROVIDERS.get(prov, {})
        card, st = self._card(self.t("key_title", name=A.profile_label(prof)),
                              self.t("key_hint"))
        erow = tk.Frame(card, bg="white")
        erow.pack(fill="x", padx=10, pady=(6, 4))
        entry = tk.Entry(erow, width=30, show="•", font=self.app.f_text, relief="solid", bd=1)
        entry.pack(side="left", fill="x", expand=True, ipady=3)
        row = tk.Frame(card, bg="white")
        row.pack(fill="x", padx=10, pady=(2, 8))

        def save():
            key = entry.get().strip()
            if not key and prov != "custom":
                st.configure(text=self.t("key_empty"), fg="#D32F2F")
                return
            entry.delete(0, "end")                 # 키는 화면·기록에 남기지 않음
            A.set_api_key(prof.get("id"), key)
            entry.configure(state="disabled")
            save_b.set_enabled(False)
            st.configure(text=self.t("key_stored"), fg=MC["primary_hover"])
            self.refresh_state()

            def work():
                try:
                    r = A.test_connection(prof, key or None)
                    self._later(lambda: st.configure(
                        text=self.t("key_test_ok", sec=r.get("elapsed")), fg="#2E7D32"))
                except Exception as e:
                    m = str(e)[:200]
                    self._later(lambda: (st.configure(text=self.t("login_fail"), fg="#D32F2F"),
                                         self.add("err", self.t("ai_err_auth") + "\n" + m)))
            threading.Thread(target=work, daemon=True).start()
        save_b = self._btn(erow, self.t("key_save"), "primary", "key-round", save)
        save_b.pack(side="left", padx=(6, 0))
        entry.bind("<Return>", lambda e: (save(), "break")[1])
        if info.get("key_url"):
            self._btn(row, self.t("key_get"), "secondary", "external-link",
                      lambda u=info["key_url"]: webbrowser.open(u)).pack(side="left")
        self._embed(card)
        entry.focus_set()
        return entry, save

    def model_cmd(self, name=""):
        """/model: 목록에서 고르기 · '/model 이름' 바로 바꾸기."""
        prof = A.active_profile(self.app.cfg)
        if not prof:
            self.add("err", self.t("need_setup"),
                     links=[(self.t("btn_ai_settings"), self.open_settings)])
            return
        name = (name or "").strip()
        if name:
            self._set_model("" if name.lower() in ("default", "기본") else name)
            return
        cur = A.active_model(self.app.cfg) or self.t("model_default")
        self.add("sys", self.t("model_cur", model=cur) + "  ·  " + self.t("model_loading"))

        def work():
            try:
                ms = A.model_choices(prof)
            except Exception:
                ms = []
            self._later(self._model_list, ms)
        threading.Thread(target=work, daemon=True).start()

    def _model_list(self, ms):
        if not ms:
            self.add("err", self.t("model_none"))
            return
        cur = A.active_model(self.app.cfg)
        self.add("bot", self.t("model_pick"))
        links = [(("✓ " if not cur else "") + self.t("model_default"),
                  lambda: self._set_model(""))]
        for m in ms[:40]:
            links.append((("✓ " if m == cur else "") + m, lambda m=m: self._set_model(m)))
        self.add("mono", "", links=links)

    def _set_model(self, m):
        try:
            A.set_active_model(self.app.cfg, m)
        except A.AIError as e:
            self.add("err", self.t("error", msg=str(e)))
            return False
        sc.save_cfg(self.app.cfg)
        self.refresh_state()
        self.app._log("ai", True, "option", name="ai_model", value=m or "default")
        self.add("sys", self.t("model_set", model=m or self.t("model_default")))
        return True

    # ---------- 업데이트(묻고 나서) / 옵션 변경 ----------
    def _check_update_card(self):
        import updater
        self.add("sys", self.t("upd_checking"))
        cur = sc.APP_VERSION

        def work():
            info = updater.check_latest(sc.GITHUB_REPO, cur)
            self.after(0, lambda: self._update_card(info, cur))
        threading.Thread(target=work, daemon=True).start()

    def _update_card(self, info, cur):
        if info is None:
            import updater
            self.add("err", self.t("error", msg=getattr(updater, "last_error", "") or "network"))
            return
        if not info.get("newer"):
            self.add("bot", self.t("upd_latest", cur=cur))
            return
        ver = (info.get("tag") or "").lstrip("vV")
        self.ask_card(self.t("upd_ask", ver=ver, cur=cur),
                      [(self.t("upd_yes"), "primary", "download",
                        lambda: self._do_update(info)),
                       (self.t("upd_no"), "secondary", "x",
                        lambda: self.add("sys", self.t("upd_later")))])

    def _do_update(self, info):
        def done(r):
            if r.get("ok"):
                self.add("bot", self.t("upd_started"))
            elif not r.get("cancelled"):
                self.add("err", self.t("error", msg=r.get("error", "")))
        self.app.update_now(info, ask=False, done_cb=done)

    def ask_card(self, question, options):
        """질문 + 선택 버튼(한 번만 누를 수 있음) — 실행 전에 사용자에게 확인."""
        self.add("bot", question)
        tx = self.text
        row = tk.Frame(tx, bg=MC["bg"])
        btns = []

        def pick(cb):
            for b in btns:
                b.set_enabled(False)
            cb()
        for label, kind, icon, cb in options:
            b = sc.RoundButton(row, text=label, kind=kind, icon=icon,
                               command=lambda c=cb: pick(c))
            b.pack(side="left", padx=(0, 6))
            btns.append(b)
        tx.configure(state="normal")
        tx.insert("end", "\n", ("bot",))
        tx.window_create("end", window=row, padx=8, pady=4)
        tx.configure(state="disabled")
        tx.see("end")

    def _set_option(self, name, value):
        import capture_api as api
        try:
            r = api.config_set(str(name or ""), value)
        except api.ApiError as e:
            self.add("err", self.t("error", msg=e.message))
            return False, e.message
        try:
            self.app._reload_cfg()          # 앱에 바로 반영
        except Exception:
            pass
        self.add("sys", self.t("opt_changed", name=name, value=r.get("value")))
        return True, f"{name}={r.get('value')}"

    def _schedule(self, op, a):
        """AI 의 스케줄 추가·수정·시작·중지(삭제는 앱 화면에서 사용자만)."""
        import scheduler as sched
        lg = "ko" if self.app.cfg.get("lang", "ko") == "ko" else "en"
        link = [(self.t("sched_open"), self.app.open_schedules)]
        if op == "list":
            self.app.open_schedules()
            return True, f"{len(sched.items())}"
        try:
            it = sched.command(op, a.get("schedule"), a)
        except sched.ApiError as e:
            self.add("err", self.t("error", msg=e.message), links=link)
            return False, e.message
        self.add("bot", self.t("sched_done", id=it["id"], name=it["name"],
                               what=self.t("sched_" + op),
                               period=sched.describe(it["period"], lg),
                               target=sched.describe_target(it["target"], lg)[:80],
                               next=it.get("next") or "-"), links=link)
        return True, it["id"]

    def _show_choices(self, a):
        """여러 창 중 고르기: 창마다 이름(눌러서 캡처)과 미리보기(가려진 창도 직접 캡처)."""
        import capture_api as api
        wins = {str(w["id"]): w for w in api.list_windows()["windows"]}
        cands = [wins[c] for c in a.get("choices", []) if c in wins][:8]
        if not cands:
            return False, self.t("win_not_found", q=",".join(a.get("choices", [])))
        kind = "scroll" if a.get("scroll", True) else "shot"
        base = {k: a[k] for k in ("sticky", "from_current", "speed", "max_height", "horizontal",
                                  "content_only") if a.get(k) is not None}
        self.add("bot", self.t("choose_title"))
        for w in cands:
            act = dict(base, cmd=kind, window=str(w["id"]))
            mon = f" · {self.t('monitors_title')} {w['monitor']}" if w.get("monitor") else ""
            self.add("mono", "", links=[(f"{w['app']} — {w['title'][:44]}{mon}",
                                         lambda act=act: self.run_actions([act]))])
            try:
                th = api.window_thumbnail(w["id"], 200, 120)
            except Exception:
                th = None
            if th is not None:
                self._add_thumb(th, lambda act=act: self.run_actions([act]))
        return True, f"{len(cands)}"

    def _add_thumb(self, img_bgr, on_click):
        import cv2
        try:
            im = Image.fromarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB))
            ph = ImageTk.PhotoImage(im)
        except Exception:
            return
        self._imgs.append(ph)
        self._imgs = self._imgs[-40:]
        tx = self.text
        tx.configure(state="normal")
        tx.insert("end", "\n", ("mono",))
        self._link_n += 1
        tag = f"th{self._link_n}"
        tx.image_create("end", image=ph, padx=14, pady=2)
        tx.tag_add(tag, "end-2c", "end-1c")
        tx.tag_bind(tag, "<Button-1>", lambda e: on_click())
        tx.tag_bind(tag, "<Enter>", lambda e: tx.configure(cursor="hand2"))
        tx.tag_bind(tag, "<Leave>", lambda e: tx.configure(cursor="arrow"))
        tx.configure(state="disabled")
        tx.see("end")

    def _drop_queue(self):
        """앞 동작이 실패/취소되면 남은 동작은 취소로 표시."""
        for a, g, i in self.queue:
            self._tool_status(g, i, "cancel")
        self.queue.clear()

    def _show_result(self, r):
        files = r.get("files") or []
        if not files:
            return
        if len(files) == 1:
            msg = self.t("done", name=os.path.basename(files[0]), w=r["width"], h=r["height"])
        else:
            msg = self.t("done_n", n=len(files), w=r["width"], h=r["height"])
        f0 = files[0]
        self.add("bot", msg, links=[
            (self.t("open"), lambda p=f0: self.app.open_viewer(p)),
            (self.t("copy"), lambda p=f0: self._copy(p)),
            (self.t("folder"), self.app.open_dir)])
        self.add_image(f0, r.get("img"))

    def _copy(self, p):
        if sc.copy_image_to_clipboard(p):
            self.add("sys", self.t("copied"))

    def open_settings(self):
        AISettingsDialog(self.app, on_saved=self.refresh_state)


# ------------------------------------------------------------------
# AI 설정 창
# ------------------------------------------------------------------
class AISettingsDialog:
    """AI 연결 여러 개(API 키 여러 개 + 구독형)를 등록하고 그중 하나를 '사용'으로 고른다."""

    def __init__(self, app, on_saved=None):
        self.app = app
        self.on_saved = on_saved
        cur = getattr(app, "_ai_settings_win", None)
        if cur is not None:
            try:
                cur.lift()
                cur.focus_force()
                return
            except tk.TclError:
                pass
        a = A.ai_cfg(app.cfg)
        self.profiles = a["profiles"]                # 편집 중 사본
        act = A.active_profile(app.cfg)
        self.active = act["id"] if act else None
        self.new_keys = {}                           # 프로필 id → 새로 입력한 키
        self.sel = None
        self.top = top = tk.Toplevel(app.root)
        app._ai_settings_win = top
        top.title(T(app, "settings_title"))
        top.configure(bg=MC["bg"])
        top.resizable(False, False)
        top.transient(app.root)
        top.protocol("WM_DELETE_WINDOW", self.close)
        self._build()
        self._fill_list(0 if self.profiles else None)
        top.update_idletasks()
        top.geometry(f"+{app.root.winfo_rootx() + 60}+{app.root.winfo_rooty() + 40}")
        top.grab_set()

    def t(self, k, **kw):
        return T(self.app, k, **kw)

    # ---------- 화면 ----------
    def _build(self):
        f = tk.Frame(self.top, bg=MC["bg"])
        f.pack(fill="both", padx=18, pady=14)
        tk.Label(f, text=self.t("registered"), bg=MC["bg"], fg=MC["text"],
                 font=self.app.f_bold).pack(anchor="w")
        lf = tk.Frame(f, bg=MC["bg"])
        lf.pack(fill="x", pady=(4, 4))
        self.lb = tk.Listbox(lf, height=5, width=52, activestyle="none",
                             font=self.app.f_text, bd=1, relief="solid",
                             highlightthickness=0, selectbackground=MC["list_hover"],
                             selectforeground=MC["text"], exportselection=False)
        self.lb.pack(side="left", fill="x", expand=True)
        self.lb.bind("<<ListboxSelect>>", self._on_select)
        bf = tk.Frame(f, bg=MC["bg"])
        bf.pack(fill="x", pady=(0, 8))
        self.bf = bf
        sc.RoundButton(bf, text=self.t("add_api"), kind="secondary",
                       command=lambda: self._add("api")).pack(side="left")
        sc.RoundButton(bf, text=self.t("add_sub"), kind="secondary",
                       command=lambda: self._add("sub")).pack(side="left", padx=(4, 0))
        self.del_btn = sc.RoundButton(bf, text=self.t("delete"), kind="danger",
                                      command=self._delete)
        self.del_btn.pack(side="left", padx=(4, 0))
        self.use_btn = sc.RoundButton(bf, text=self.t("use_this"), kind="primary",
                                      command=self._use)
        self.use_btn.pack(side="right")

        # 선택한 연결 편집
        self.form = tk.Frame(f, bg=MC["bg"], highlightthickness=1,
                             highlightbackground="#E5E5E5")
        self.form.pack(fill="x")
        self.empty = tk.Label(f, text=self.t("no_profiles"), bg=MC["bg"], fg=MC["muted"],
                              font=self.app.f_cap, wraplength=420, justify="left")
        g = tk.Frame(self.form, bg=MC["bg"])
        g.pack(fill="x", padx=12, pady=10)
        self.g = g
        tk.Label(g, text=self.t("name"), bg=MC["bg"]).grid(row=0, column=0, sticky="w")
        self.name = ttk.Entry(g, width=31)
        self.name.grid(row=0, column=1, sticky="w", pady=2, padx=(8, 0))
        self.name.bind("<KeyRelease>", lambda e: self._store(refresh=True))
        # API
        self.api_rows = []
        lbl = tk.Label(g, text=self.t("provider"), bg=MC["bg"])
        lbl.grid(row=1, column=0, sticky="w")
        self.prov = ttk.Combobox(g, state="readonly", width=28,
                                 values=[self.t("custom_name") if k == "custom" else v["name"]
                                         for k, v in A.API_PROVIDERS.items()])
        self.prov.grid(row=1, column=1, sticky="w", pady=2, padx=(8, 0))
        self.prov.bind("<<ComboboxSelected>>", lambda e: self._prov_changed())
        self.prov_keys = list(A.API_PROVIDERS)
        # 커스텀: 모델 자리에 LLM 엔드포인트 주소
        self.url_lbl = tk.Label(g, text=self.t("endpoint"), bg=MC["bg"])
        self.url = ttk.Entry(g, width=42)
        self.url.bind("<KeyRelease>", lambda e: self._store())
        self.url_hint = tk.Label(g, text=self.t("endpoint_hint"), bg=MC["bg"],
                                 fg=MC["muted"], font=self.app.f_cap, wraplength=330,
                                 justify="left")
        lbl2 = tk.Label(g, text=self.t("model"), bg=MC["bg"])
        lbl2.grid(row=3, column=0, sticky="w")
        self.model_lbl = lbl2
        self.model = ttk.Combobox(g, width=28)
        self.model.grid(row=3, column=1, sticky="w", pady=2, padx=(8, 0))
        self.list_btn = sc.RoundButton(g, text=self.t("load_models"), kind="secondary",
                                       padx=8, pady=2, command=self._load_models)
        self.list_btn.grid(row=3, column=2, sticky="w", padx=(4, 0))
        self.model.bind("<<ComboboxSelected>>", lambda e: self._store())
        self.model.bind("<KeyRelease>", lambda e: self._store())
        lbl3 = tk.Label(g, text=self.t("api_key"), bg=MC["bg"])
        lbl3.grid(row=4, column=0, sticky="w")
        self.key_lbl = lbl3
        self.key = ttk.Entry(g, width=31, show="•")
        self.key.grid(row=4, column=1, sticky="w", pady=2, padx=(8, 0))
        self.key.bind("<KeyRelease>", lambda e: self._store())
        self.key_info = tk.Label(g, bg=MC["bg"], fg=MC["muted"], font=self.app.f_cap)
        self.key_info.grid(row=5, column=1, sticky="w", padx=(8, 0))
        self.key_link = tk.Label(g, text=self.t("key_link"), bg=MC["bg"],
                                 fg=MC["primary_hover"], cursor="hand2",
                                 font=self.app.f_cap + ("underline",))
        self.key_link.grid(row=6, column=1, sticky="w", padx=(8, 0))
        self.key_link.bind("<Button-1>", lambda e: webbrowser.open(
            A.API_PROVIDERS[self._prov()]["key_url"]))
        note = tk.Label(g, text=self.t("key_note"), bg=MC["bg"], fg=MC["muted"],
                        font=self.app.f_cap, wraplength=400, justify="left")
        note.grid(row=7, column=0, columnspan=3, sticky="w", pady=(4, 0))
        self.api_rows = [lbl, self.prov, lbl2, self.model, self.list_btn, lbl3, self.key,
                         self.key_info, self.key_link, note]
        # 구독
        self.sub_lbl = tk.Label(g, text=self.t("sub_app"), bg=MC["bg"])
        self.sub_f = tk.Frame(g, bg=MC["bg"])
        self.sub = tk.StringVar()
        for k, info in A.SUB_PROVIDERS.items():
            row = tk.Frame(self.sub_f, bg=MC["bg"])
            row.pack(fill="x", pady=1)
            inst = bool(A.find_cli(k))
            ttk.Radiobutton(row, text=info["name"], value=k, variable=self.sub,
                            command=lambda: self._store(refresh=True)).pack(side="left")
            tk.Label(row, text=self.t("installed" if inst else "not_installed"),
                     bg=MC["bg"], fg="#2E7D32" if inst else MC["muted"],
                     font=self.app.f_cap).pack(side="left", padx=(6, 0))
            lk = tk.Label(row, text="?", bg=MC["bg"], fg=MC["primary_hover"],
                          cursor="hand2", font=self.app.f_cap + ("underline",))
            lk.pack(side="left", padx=(6, 0))
            lk.bind("<Button-1>", lambda e, u=info["help"]: webbrowser.open(u))
            sc.Tooltip(lk, info["name"], self.t("login_hint", cmd=info["login"]))
        self.sub_mlbl = tk.Label(g, text=self.t("model"), bg=MC["bg"])
        self.sub_model = ttk.Combobox(g, width=28)
        self.sub_model.bind("<<ComboboxSelected>>", lambda e: self._store())
        self.sub_model.bind("<KeyRelease>", lambda e: self._store())
        self.test_btn = sc.RoundButton(g, text=self.t("test"), kind="secondary",
                                       command=self.test)
        self.test_btn.grid(row=13, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.msg = tk.Label(g, bg=MC["bg"], fg=MC["text"], font=self.app.f_cap,
                            wraplength=400, justify="left")
        self.msg.grid(row=14, column=0, columnspan=3, sticky="w")

        tk.Label(f, text=self.t("privacy_note"), bg=MC["bg"], fg=MC["muted"],
                 font=self.app.f_cap, wraplength=440, justify="left").pack(
                     anchor="w", pady=(8, 6))
        btns = tk.Frame(f, bg=MC["bg"])
        btns.pack(fill="x")
        sc.RoundButton(btns, text=self.t("cancel"), kind="secondary",
                       command=self.close).pack(side="right")
        sc.RoundButton(btns, text=self.t("save"), kind="primary",
                       command=self.save).pack(side="right", padx=(0, 6))

    def _fill_list(self, select=None):
        self.lb.delete(0, "end")
        for p in self.profiles:
            kind = self.t("type_sub" if p.get("mode") == "sub" else "type_api")
            mark = "●  " if p.get("id") == self.active else "    "
            extra = f"  ({self.t('in_use')})" if p.get("id") == self.active else ""
            self.lb.insert("end", f"{mark}{A.profile_label(p)}  ·  {kind}{extra}")
        if select is not None and self.profiles:
            select = max(0, min(select, len(self.profiles) - 1))
            self.lb.selection_clear(0, "end")
            self.lb.selection_set(select)
            self.lb.see(select)
            self._show(select)
        elif not self.profiles:
            self._show(None)

    def _show(self, i):
        self.sel = i
        if i is None:
            self.form.pack_forget()
            self.empty.pack(anchor="w", after=self.bf)
            for b in (self.del_btn, self.use_btn):
                b.set_enabled(False)
            return
        self.empty.pack_forget()
        if not self.form.winfo_ismapped():
            self.form.pack(fill="x", after=self.bf)
        for b in (self.del_btn, self.use_btn):
            b.set_enabled(True)
        p = self.profiles[i]
        self.name.delete(0, "end")
        self.name.insert(0, p.get("name") or "")
        self.msg.configure(text="")
        api = p.get("mode") != "sub"
        for w in self.api_rows:
            if api:
                w.grid()
            else:
                w.grid_remove()
        self._custom_rows(api and p.get("provider") == "custom")
        if api:
            self.sub_lbl.grid_remove()
            self.sub_f.grid_remove()
            self.sub_mlbl.grid_remove()
            self.sub_model.grid_remove()
            prov = p.get("provider") if p.get("provider") in self.prov_keys else "anthropic"
            self.prov.current(self.prov_keys.index(prov))
            models = A.API_PROVIDERS[prov]["models"]
            self.model.configure(values=models)
            self.model.set(p.get("model") or (models[0] if models else ""))
            self.url.delete(0, "end")
            self.url.insert(0, p.get("url") or "")
            self.key.delete(0, "end")
            if p["id"] in self.new_keys:
                self.key.insert(0, self.new_keys[p["id"]])
            k = A.get_api_key(p["id"])
            self.key_info.configure(text=self.t("key_saved", k=A.mask_key(k)) if k else "")
        else:
            self.sub_lbl.grid(row=11, column=0, sticky="nw", pady=(2, 0))
            self.sub_f.grid(row=11, column=1, columnspan=2, sticky="w", padx=(8, 0))
            self.sub.set(p.get("provider") or "claude")
            self.sub_mlbl.grid(row=12, column=0, sticky="w", pady=(6, 0))
            self.sub_model.grid(row=12, column=1, sticky="w", padx=(8, 0), pady=(6, 0))
            self._sub_models()
            self.sub_model.set(p.get("model") or self.t("model_default"))

    def _custom_rows(self, custom):
        """커스텀이면 모델 자리에 URL 입력(모델은 아래 줄에 선택 사항으로), 키는 선택."""
        if custom:
            self.url_lbl.grid(row=2, column=0, sticky="w")
            self.url.grid(row=2, column=1, columnspan=2, sticky="w", pady=2, padx=(8, 0))
            self.url_hint.grid(row=8, column=0, columnspan=3, sticky="w", pady=(2, 0))
            self.key_link.grid_remove()
        else:
            for w in (self.url_lbl, self.url, self.url_hint):
                w.grid_remove()
        self.model_lbl.configure(text=self.t("model_opt" if custom else "model"))
        self.key_lbl.configure(text=self.t("key_optional" if custom else "api_key"))

    def _on_select(self, _=None):
        cs = self.lb.curselection()
        if cs:
            self._show(cs[0])

    def _prov(self):
        return self.prov_keys[max(0, self.prov.current())]

    def _sub_models(self):
        prov = self.sub.get() or "claude"
        self.sub_model.configure(values=[self.t("model_default")]
                                 + A.SUB_PROVIDERS.get(prov, {}).get("models", []))

    def _load_models(self):
        """제공자에게 쓸 수 있는 모델 목록을 물어 선택 상자에 채운다."""
        self._store()
        if self.sel is None:
            return
        prof = dict(self.profiles[self.sel])
        key = self.new_keys.get(prof["id"])
        self.msg.configure(text=self.t("loading_models"), fg=MC["muted"])

        def work():
            try:
                ms = A.fetch_models(prof, api_key=key)
                txt, col = self.t("models_loaded", n=len(ms)), "#2E7D32"
            except A.AIError as e:
                ms, txt, col = None, self.t("test_fail", msg=str(e)[:200]), "#D32F2F"

            def show():
                try:
                    if ms:
                        cur = self.model.get()
                        self.model.configure(values=ms)
                        if cur not in ms:
                            self.model.set(cur or ms[0])
                    self.msg.configure(text=txt, fg=col)
                except tk.TclError:
                    pass
            try:
                self.top.after(0, show)
            except tk.TclError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _prov_changed(self):
        models = A.API_PROVIDERS[self._prov()]["models"]
        self.model.configure(values=models)
        self.model.set(models[0] if models else "")
        self._custom_rows(self._prov() == "custom")
        if self._prov() != "custom":
            self.key_link.grid()
        self._store(refresh=True)

    def _store(self, refresh=False):
        """입력 중인 값을 선택한 프로필에 반영."""
        i = self.sel
        if i is None:
            return
        p = self.profiles[i]
        p["name"] = self.name.get().strip()
        if p.get("mode") == "sub":
            prov_before = p.get("provider")
            p["provider"] = self.sub.get() or "claude"
            m = self.sub_model.get().strip()
            if m == self.t("model_default") or prov_before != p["provider"]:
                m = ""
            p["model"] = m
            if prov_before != p["provider"]:
                self._sub_models()
                self.sub_model.set(self.t("model_default"))
        else:
            p["provider"] = self._prov()
            p["model"] = self.model.get().strip()
            if p["provider"] == "custom":
                p["url"] = self.url.get().strip()
            else:
                p.pop("url", None)
            k = self.key.get().strip()
            if k:
                self.new_keys[p["id"]] = k
            else:
                self.new_keys.pop(p["id"], None)
        if refresh:
            self._fill_list_keep()

    def _fill_list_keep(self):
        i = self.sel
        for j, p in enumerate(self.profiles):
            kind = self.t("type_sub" if p.get("mode") == "sub" else "type_api")
            mark = "●  " if p.get("id") == self.active else "    "
            extra = f"  ({self.t('in_use')})" if p.get("id") == self.active else ""
            txt = f"{mark}{A.profile_label(p)}  ·  {kind}{extra}"
            if self.lb.get(j) != txt:
                self.lb.delete(j)
                self.lb.insert(j, txt)
        if i is not None:
            self.lb.selection_clear(0, "end")
            self.lb.selection_set(i)

    # ---------- 추가/삭제/사용 ----------
    def _add(self, mode):
        self._store()
        pid = A.new_profile_id(self.profiles)
        if mode == "sub":
            prov = next((k for k in A.SUB_PROVIDERS if A.find_cli(k)), "claude")
            p = {"id": pid, "name": "", "mode": "sub", "provider": prov}
        else:
            p = {"id": pid, "name": "", "mode": "api", "provider": "anthropic",
                 "model": A.API_PROVIDERS["anthropic"]["models"][0]}
        self.profiles.append(p)
        if not self.active:
            self.active = pid
        self._fill_list(len(self.profiles) - 1)
        self.name.focus_set()

    def _delete(self):
        i = self.sel
        if i is None:
            return
        p = self.profiles.pop(i)
        self.new_keys.pop(p["id"], None)
        if self.active == p["id"]:
            self.active = self.profiles[0]["id"] if self.profiles else None
        self._fill_list(min(i, len(self.profiles) - 1) if self.profiles else None)

    def _use(self):
        self._store()
        if self.sel is not None:
            self.active = self.profiles[self.sel]["id"]
            self._fill_list(self.sel)

    # ---------- 저장/시험 ----------
    def save(self):
        self._store()
        for p in self.profiles:            # 커스텀은 주소, 나머지 API 는 키가 있어야 저장
            if p.get("mode") != "sub" and p.get("provider") == "custom":
                try:
                    A.custom_urls(p.get("url"))
                except A.AIError:
                    self._fill_list(self.profiles.index(p))
                    self.msg.configure(text=self.t("need_url"), fg="#D32F2F")
                    return
                continue
            if p.get("mode") != "sub" and not (self.new_keys.get(p["id"])
                                              or A.get_api_key(p["id"])):
                self._fill_list(self.profiles.index(p))
                self.msg.configure(text=self.t("need_key"), fg="#D32F2F")
                return
        try:
            for pid, k in self.new_keys.items():
                A.set_api_key(pid, k)
            A.prune_keys([p["id"] for p in self.profiles])
        except Exception as e:
            self.msg.configure(text=str(e), fg="#D32F2F")
            return
        ai = dict(self.app.cfg.get("ai") or {})
        ai = {k: v for k, v in ai.items() if k in ("enabled",)}
        try:
            ai["enabled"] = bool(self.app.opt_ai.get())
        except Exception:
            ai["enabled"] = True
        ai["profiles"] = self.profiles
        ai["active"] = self.active
        self.app.cfg["ai"] = ai
        sc.save_cfg(self.app.cfg)
        self.close()
        if self.on_saved:
            self.on_saved()
        try:
            self.app.status.set(self.t("saved"))
        except Exception:
            pass

    def test(self):
        self._store()
        if self.sel is None:
            return
        prof = dict(self.profiles[self.sel])
        key = self.new_keys.get(prof["id"])
        self.msg.configure(text=self.t("testing"), fg=MC["muted"])
        self.test_btn.set_enabled(False)

        def work():
            try:
                r = A.test_connection(prof, api_key=key)
                txt, col = self.t("test_ok", s=r["elapsed"]), "#2E7D32"
            except A.AIError as e:
                txt, col = self.t("test_fail", msg=str(e)[:300]), "#D32F2F"
            except Exception as e:
                txt, col = self.t("test_fail", msg=f"{type(e).__name__}: {e}"), "#D32F2F"

            def show():
                try:
                    self.msg.configure(text=txt, fg=col)
                    self.test_btn.set_enabled(True)
                except tk.TclError:
                    pass
            try:
                self.top.after(0, show)
            except tk.TclError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def close(self):
        self.app._ai_settings_win = None
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        try:
            self.top.destroy()
        except tk.TclError:
            pass
