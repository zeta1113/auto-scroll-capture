# -*- coding: utf-8 -*-
"""
스케줄 캡처 화면: 스케줄 목록(ScheduleWindow) · 등록/수정(ScheduleForm) · 로그 창(LogWindow).
데이터·실행은 scheduler.py, 로그 파일은 applog.py. 다른 곳(sccap·AI)에서 바꾼 것도 1초 안에 반영.
"""

import os
import re
import tkinter as tk
from datetime import datetime, date, timedelta
from tkinter import ttk, messagebox, filedialog

import scroll_capture as sc
import scheduler as S
import applog

MC = sc.MC
RoundButton = sc.RoundButton

STR = {
    "ko": {
        "title": "스케줄 캡처", "add": "추가", "log": "로그", "edit": "수정",
        "start": "시작", "stop": "중지", "open": "열기", "save": "저장", "cancel": "취소",
        "delete": "삭제", "change": "변경",
        "h_status": "상태", "h_id": "일련번호", "h_name": "스케줄명", "h_period": "주기",
        "h_target": "대상", "h_last": "마지막 캡처 일시", "h_manage": "관리",
        "st_running": "진행중", "st_done": "완료", "st_stopped": "중지", "st_error": "에러",
        "empty": "등록된 스케줄이 없습니다. [추가]를 눌러 등록하세요.",
        "note": "스케줄은 프로그램이 실행 중일 때(트레이 포함) 동작합니다.",
        "next": "다음 캡처: {t}", "err_tip": "마지막 오류",
        "form_add": "스케줄 등록", "form_edit": "스케줄 수정",
        "f_id": "스케줄 일련번호", "f_id_auto": "{id}  (저장할 때 자동 생성)",
        "f_name": "스케줄명", "f_name_h": "한글·영문·띄어쓰기 가능 — 폴더 이름으로 사용됩니다",
        "f_target": "대상", "monitor": "모니터", "window": "창", "primary": "주 모니터",
        "window_h": "다른 창에 가려져 있거나 최소화돼 있어도 그 창만 찍습니다",
        "saved_win": "저장된 창", "reload": "새로고침",
        "f_period": "주기", "p_every": "반복", "p_week": "요일", "p_once": "특정 날짜·시간",
        "every": "매", "u_day": "일", "u_hour": "시간", "u_minute": "분", "u_second": "초",
        "at": "시각", "hour": "시", "min": "분", "sec": "초",
        "days": "월 화 수 목 금 토 일", "date": "날짜",
        "f_dir": "저장 위치", "f_pattern": "파일 형식", "example": "예: {n}",
        "guide": "파일 이름 형식 안내",
        "guide_text": (
            "중괄호 { } 안의 변수가 캡처할 때 실제 값으로 바뀝니다.\n\n"
            "{id}\t스케줄 일련번호 (S00001)\n"
            "{name}\t스케줄명\n"
            "{target}\t대상 (monitor1, chrome …)\n"
            "{yyyymmdd}\t날짜 (20261229)\n"
            "{HHiiss}\t시각 (시·분·초, 153000)\n"
            "{w} {h}\t이미지 너비·높이\n\n"
            "yyyy 년 · yy 년(2자리) · mm 월 · dd 일 · HH 시 · ii 분 · ss 초\n"
            "한 중괄호 안에서 섞어 쓸 수 있습니다: {yyyy-mm-dd}, {HH.ii}\n\n"
            "확장자 .png 또는 .jpg 로 이미지 형식을 정합니다.\n"
            "같은 이름이 있으면 _2, _3 … 이 붙습니다."),
        "del_ask": "[{id}] {name} 스케줄을 삭제할까요?\n\n스케줄 정보만 삭제되고, 로그와 저장 폴더·파일은 그대로 남습니다.",
        "past": "이미 지난 날짜·시간입니다. [수정]에서 날짜·시간을 바꾼 뒤 시작하세요.",
        "bad_name": "스케줄명을 확인해 주세요.\n\n· 비워 둘 수 없습니다\n· 폴더 이름으로 쓰이므로 \\ / : * ? \" < > | 와 끝의 마침표는 쓸 수 없습니다",
        "bad_period": "주기의 숫자·날짜·시간을 확인해 주세요.",
        "bad_days": "요일을 하나 이상 고르세요.",
        "bad_target": "대상을 고르세요.",
        "bad_pattern": "파일 형식을 확인해 주세요. [?]를 누르면 쓸 수 있는 변수가 나옵니다.\n\n{msg}",
        "bad_dir": "저장 위치를 만들 수 없습니다.\n\n{msg}",
        "log_title": "로그", "l_time": "일시", "l_cat": "구분", "l_res": "결과", "l_msg": "내용",
        "l_date": "날짜", "all": "전체", "l_sched": "스케줄", "search": "검색", "reset": "초기화",
        "l_live": "실시간 · 최신순 · {n}건", "l_more": "실시간 · 최신순 · 최근 {n}건만 표시",
        "bad_date": "날짜는 2026-12-29 처럼 입력하세요.", "folder": "로그 폴더",
        "cat_program": "프로그램", "cat_capture": "캡처", "cat_ai": "AI", "cat_schedule": "스케줄",
        "res_ok": "완료", "res_error": "에러",
        "tip": "정해 둔 시간에 모니터나 창을 자동으로 캡처해 저장합니다",
    },
    "en": {
        "title": "Scheduled captures", "add": "Add", "log": "Log", "edit": "Edit",
        "start": "Start", "stop": "Stop", "open": "Open", "save": "Save", "cancel": "Cancel",
        "delete": "Delete", "change": "Change",
        "h_status": "Status", "h_id": "No.", "h_name": "Name", "h_period": "Repeats",
        "h_target": "Target", "h_last": "Last capture", "h_manage": "Manage",
        "st_running": "Running", "st_done": "Done", "st_stopped": "Stopped", "st_error": "Error",
        "empty": "No schedules yet. Click [Add] to create one.",
        "note": "Schedules run while the app is running (including in the tray).",
        "next": "Next capture: {t}", "err_tip": "Last error",
        "form_add": "Add schedule", "form_edit": "Edit schedule",
        "f_id": "Schedule no.", "f_id_auto": "{id}  (assigned when saved)",
        "f_name": "Name", "f_name_h": "Letters and spaces — also used as the folder name",
        "f_target": "Target", "monitor": "Monitor", "window": "Window", "primary": "primary",
        "window_h": "Captured even when covered by other windows or minimized",
        "saved_win": "saved window", "reload": "Refresh",
        "f_period": "Repeats", "p_every": "Interval", "p_week": "Weekdays",
        "p_once": "Date and time",
        "every": "Every", "u_day": "days", "u_hour": "hours", "u_minute": "minutes",
        "u_second": "seconds",
        "at": "at", "hour": "h", "min": "m", "sec": "s",
        "days": "Mon Tue Wed Thu Fri Sat Sun", "date": "Date",
        "f_dir": "Save to", "f_pattern": "File name", "example": "e.g. {n}",
        "guide": "File name format",
        "guide_text": (
            "Variables in braces { } are replaced when capturing.\n\n"
            "{id}\tschedule no. (S00001)\n"
            "{name}\tschedule name\n"
            "{target}\ttarget (monitor1, chrome …)\n"
            "{yyyymmdd}\tdate (20261229)\n"
            "{HHiiss}\ttime (hour, minute, second: 153000)\n"
            "{w} {h}\timage width, height\n\n"
            "yyyy year · yy 2-digit year · mm month · dd day · HH hour · ii minute · ss second\n"
            "Mix them inside one pair of braces: {yyyy-mm-dd}, {HH.ii}\n\n"
            "The extension .png or .jpg sets the image format.\n"
            "If the file exists, _2, _3 … is added."),
        "del_ask": "Delete schedule [{id}] {name}?\n\nOnly the schedule is deleted. Its log, folder and files are kept.",
        "past": "That date and time has passed. Change it with [Edit], then start.",
        "bad_name": "Check the name.\n\n· It cannot be empty\n· It is used as a folder name: \\ / : * ? \" < > | and a trailing period are not allowed",
        "bad_period": "Check the numbers, date and time.",
        "bad_days": "Choose at least one weekday.", "bad_target": "Choose a target.",
        "bad_pattern": "Check the file name. Click [?] to see the variables.\n\n{msg}",
        "bad_dir": "Cannot create the folder.\n\n{msg}",
        "log_title": "Log", "l_time": "Time", "l_cat": "Category", "l_res": "Result",
        "l_msg": "Message", "l_date": "Date", "all": "All", "l_sched": "Schedule",
        "search": "Search", "reset": "Reset",
        "l_live": "Live · newest first · {n}", "l_more": "Live · newest first · latest {n} only",
        "bad_date": "Enter dates like 2026-12-29.", "folder": "Log folder",
        "cat_program": "Program", "cat_capture": "Capture", "cat_ai": "AI",
        "cat_schedule": "Schedule", "res_ok": "Done", "res_error": "Error",
        "tip": "Captures a monitor or a window automatically at set times",
    },
}
STR["ja"] = dict(STR["en"], **{
    "title": "スケジュールキャプチャ", "add": "追加", "log": "ログ", "edit": "編集", "start": "開始",
    "stop": "停止", "open": "開く", "save": "保存", "cancel": "キャンセル", "delete": "削除",
    "change": "変更", "h_status": "状態", "h_id": "番号", "h_name": "名前", "h_period": "周期",
    "h_target": "対象", "h_last": "最終キャプチャ", "h_manage": "管理", "st_running": "実行中",
    "st_done": "完了", "st_stopped": "停止", "st_error": "エラー",
    "empty": "スケジュールがありません。[追加]で登録してください。",
    "note": "スケジュールはアプリの実行中(トレイを含む)に動作します。",
    "next": "次のキャプチャ: {t}", "form_add": "スケジュール登録", "form_edit": "スケジュール編集",
    "f_id": "番号", "f_name": "名前", "f_target": "対象", "monitor": "モニター", "window": "ウィンドウ",
    "reload": "更新", "f_period": "周期", "p_every": "繰り返し", "p_week": "曜日",
    "p_once": "日時指定", "every": "毎", "u_day": "日", "u_hour": "時間", "u_minute": "分",
    "u_second": "秒", "at": "時刻", "hour": "時", "min": "分", "sec": "秒",
    "days": "月 火 水 木 金 土 日", "date": "日付", "f_dir": "保存先", "f_pattern": "ファイル名",
    "example": "例: {n}", "log_title": "ログ", "l_time": "日時", "l_cat": "区分", "l_res": "結果",
    "l_msg": "内容", "l_date": "日付", "all": "すべて", "l_sched": "スケジュール", "search": "検索",
    "reset": "リセット", "cat_program": "プログラム", "cat_capture": "キャプチャ",
    "cat_schedule": "スケジュール", "res_ok": "完了", "res_error": "エラー", "folder": "ログフォルダー",
    "tip": "決めた時刻にモニターやウィンドウを自動でキャプチャします",
})
STR["zh"] = dict(STR["en"], **{
    "title": "定时截图", "add": "添加", "log": "日志", "edit": "编辑", "start": "开始",
    "stop": "停止", "open": "打开", "save": "保存", "cancel": "取消", "delete": "删除",
    "change": "更改", "h_status": "状态", "h_id": "编号", "h_name": "名称", "h_period": "周期",
    "h_target": "目标", "h_last": "上次截图", "h_manage": "管理", "st_running": "进行中",
    "st_done": "完成", "st_stopped": "停止", "st_error": "错误",
    "empty": "还没有定时任务。点击[添加]创建。",
    "note": "定时截图在程序运行时(包括托盘)工作。",
    "next": "下次截图: {t}", "form_add": "添加定时截图", "form_edit": "编辑定时截图",
    "f_id": "编号", "f_name": "名称", "f_target": "目标", "monitor": "显示器", "window": "窗口",
    "reload": "刷新", "f_period": "周期", "p_every": "重复", "p_week": "星期",
    "p_once": "指定日期时间", "every": "每", "u_day": "天", "u_hour": "小时", "u_minute": "分钟",
    "u_second": "秒", "at": "时间", "hour": "时", "min": "分", "sec": "秒",
    "days": "一 二 三 四 五 六 日", "date": "日期", "f_dir": "保存位置", "f_pattern": "文件名",
    "example": "例: {n}", "log_title": "日志", "l_time": "时间", "l_cat": "分类", "l_res": "结果",
    "l_msg": "内容", "l_date": "日期", "all": "全部", "l_sched": "定时任务", "search": "搜索",
    "reset": "重置", "cat_program": "程序", "cat_capture": "截图", "cat_schedule": "定时任务",
    "res_ok": "完成", "res_error": "错误", "folder": "日志文件夹",
    "tip": "在设定的时间自动截取显示器或窗口",
})


def T(app, key, **kw):
    s = STR.get(app.cfg.get("lang", "ko"), STR["en"])[key]
    return s.format(**kw) if kw else s


def _lang(app):
    return "ko" if app.cfg.get("lang", "ko") == "ko" else "en"


def _window(app, title, w, h, minw, minh, over=None):
    """새 창(앱 창이 트레이에 숨어 있어도 뜨도록 부모에 묶지 않는다)."""
    top = tk.Toplevel(app.root)
    top.title(title)
    top.configure(bg=MC["bg"])
    try:
        ico = sc.resource_path("icon.ico")
        if os.path.isfile(ico) and not sc.IS_MAC:
            top.iconbitmap(ico)
    except tk.TclError:
        pass
    base = over or (app.root if app.root.state() != "withdrawn" else None)
    vx, vy, vw, vh = sc.primary_screen()
    if base is not None:
        x, y = base.winfo_rootx() + 30, base.winfo_rooty() + 30
        for mx, my, mw, mh in sc.get_monitors():
            if mx <= base.winfo_rootx() + 10 < mx + mw and my <= y < my + mh:
                vx, vy, vw, vh = mx, my, mw, mh
    else:
        x, y = vx + (vw - w) // 2, vy + (vh - h) // 3
    h = min(h, vh - 110)
    x = max(vx + 8, min(x, vx + vw - w - 16))
    y = max(vy + 8, min(y, vy + vh - h - 90))
    top.geometry(f"{w}x{h}+{x}+{y}")
    top.minsize(minw, min(minh, h))
    return top


def _front(top):
    try:
        top.deiconify()
        top.lift()
        top.focus_force()
        return True
    except tk.TclError:
        return False


def _wheel_break(top, canvas):
    """이 창의 휠은 이 창 목록만 움직인다(메인 창 목록이 따라 움직이지 않게)."""
    def wheel(e):
        if canvas.winfo_height() < (canvas.bbox("all") or (0, 0, 0, 0))[3]:
            canvas.yview_scroll(-e.delta if sc.IS_MAC else int(-e.delta / 120), "units")
        return "break"
    top.bind("<MouseWheel>", wheel)


def open_folder(path):
    """폴더 열기. 아직 없으면 가장 가까운 위 폴더."""
    p = os.path.abspath(path)
    while not os.path.isdir(p) and os.path.dirname(p) != p:
        p = os.path.dirname(p)
    sc.open_path(p)


# ------------------------------------------------------------------
# 스케줄 목록
# ------------------------------------------------------------------
class ScheduleWindow:
    COLS = ("status", "id", "name", "period", "target", "last", "manage")
    CHIP = {"running": ("#E1F5FE", "#0277BD"), "done": ("#E8F5E9", "#2E7D32"),
            "stopped": ("#EEEEEE", "#616161"), "error": ("#FDECEA", "#C62828")}

    def __init__(self, app):
        self.app = app
        self.form = None
        self.top = top = _window(app, self.t("title"), 1140, 460, 1040, 300)
        hd = tk.Frame(top, bg=MC["bg"])
        hd.pack(fill="x", padx=16, pady=(14, 8))
        tk.Label(hd, text=self.t("title"), bg=MC["bg"], fg=MC["text"],
                 font=app.f_title).pack(side="left")
        self.b_log = RoundButton(hd, text=self.t("log"), icon="file-text",
                                 command=lambda: app.open_log("schedule", over=self.top))
        self.b_log.pack(side="right")
        self.b_add = RoundButton(hd, text=self.t("add"), icon="plus", kind="primary",
                                 command=self.add)
        self.b_add.pack(side="right", padx=(0, 6))
        tk.Label(top, text=self.t("note"), bg=MC["bg"], fg=MC["muted"], font=app.f_cap,
                 anchor="w").pack(side="bottom", fill="x", padx=16, pady=(6, 12))
        box = tk.Frame(top, bg=MC["bg"], highlightthickness=1,
                       highlightbackground="#E5E5E5")
        box.pack(fill="both", expand=True, padx=14)
        self.canvas = cv = tk.Canvas(box, bg=MC["bg"], highlightthickness=0, bd=0)
        vsb = ttk.Scrollbar(box, orient="vertical", command=cv.yview,
                            style="Thin.Vertical.TScrollbar")
        cv.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        self.grid = tk.Frame(cv, bg=MC["bg"])
        win = cv.create_window((0, 0), window=self.grid, anchor="nw")
        self.grid.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        _wheel_break(top, cv)
        for i, wt in enumerate((0, 0, 3, 2, 4, 0, 0)):
            self.grid.columnconfigure(i, weight=wt, minsize=(0, 0, 150, 150, 170, 0, 0)[i])
        top.bind("<Escape>", lambda e: self.close())
        top.protocol("WM_DELETE_WINDOW", self.close)
        self.rows = {}
        self._stamp = None
        self._poll()

    def t(self, k, **kw):
        return T(self.app, k, **kw)

    def close(self):
        try:
            self.top.destroy()
        except tk.TclError:
            pass

    def alive(self):
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def _poll(self):
        if not self.alive():
            return
        st = S.stamp()
        if st != self._stamp:
            try:
                self._fill(S.items())
                self._stamp = st
            except S.ApiError as e:
                self.app.status.set(e.message)
        self.top.after(500, self._poll)

    # ---------- 줄 ----------
    def _fill(self, items):
        ids = [it["id"] for it in items]
        if ids != list(self.rows) or not ids:
            for w in self.grid.winfo_children():
                w.destroy()
            self.rows = {}
            for c, k in enumerate(self.COLS):
                tk.Label(self.grid, text=self.t("h_" + k), bg=MC["surface"], fg=MC["muted"],
                         font=self.app.f_cap, anchor="w", padx=8, pady=7).grid(
                             row=0, column=c, sticky="nsew")
            if not items:
                tk.Label(self.grid, text=self.t("empty"), bg=MC["bg"], fg=MC["muted"],
                         font=self.app.f_text, pady=50).grid(row=1, column=0, columnspan=7)
            for i, it in enumerate(items):
                self.rows[it["id"]] = self._row(1 + i * 2, it)
        for it in items:
            self._show(self.rows[it["id"]], it)

    def _row(self, r, it):
        g, sid = self.grid, it["id"]
        w = {}
        cell = tk.Frame(g, bg=MC["bg"])
        cell.grid(row=r, column=0, sticky="w", padx=8, pady=8)
        w["status"] = tk.Label(cell, font=self.app.f_cap, padx=8, pady=2, width=6)
        w["status"].pack()
        for c, k in enumerate(self.COLS[1:6], start=1):
            w[k] = tk.Label(g, bg=MC["bg"], fg=MC["text"], font=self.app.f_cap,
                            anchor="w", justify="left", padx=8)
            w[k].grid(row=r, column=c, sticky="ew")
            if k in ("name", "period", "target"):   # 긴 글은 칸 안에서 줄바꿈
                w[k].bind("<Configure>", lambda e: e.widget.configure(
                    wraplength=max(60, e.width - 18)))
        w["name"].configure(font=(self.app.f_cap[0], self.app.f_cap[1], "bold"))
        w["tip"] = {"title": "", "hint": ""}
        for k in ("status", "last"):
            sc.Tooltip(w[k], lambda: w["tip"]["title"], lambda: w["tip"]["hint"])
        bar = tk.Frame(g, bg=MC["bg"])
        bar.grid(row=r, column=6, sticky="e", padx=8)
        for k, icon, cmd in (("log", "file-text", lambda: self.app.open_log(
                                 "schedule", sid, over=self.top)),
                             ("edit", "pencil", lambda: self.edit(sid)),
                             ("toggle", "circle-stop", lambda: self.toggle(sid)),
                             ("open", "folder-open", lambda: self.open(sid))):
            b = RoundButton(bar, text=self.t("stop" if k == "toggle" else k), icon=icon,
                            padx=8, pady=4, command=cmd)
            b.pack(side="left", padx=2)
            w[k] = b
        tk.Frame(g, bg="#EEEEEE", height=1).grid(row=r + 1, column=0, columnspan=7,
                                                 sticky="ew")
        return w

    def _show(self, w, it):
        lg, st = _lang(self.app), S.status(it)
        bg, fg = self.CHIP[st]
        w["status"].configure(text=self.t("st_" + st), bg=bg, fg=fg)
        w["id"].configure(text=it["id"])
        w["name"].configure(text=it["name"])
        w["period"].configure(text=S.describe(it["period"], lg))
        w["target"].configure(text=S.describe_target(it["target"], lg)[:120])
        w["last"].configure(text=it.get("last") or "-")
        tip = [self.t("next", t=it["next"])] if it.get("next") else []
        if it.get("error"):
            tip.append(f"{self.t('err_tip')}: {it['error']['code']} {it['error']['message']}")
        w["tip"].update(title=f"[{it['id']}] {self.t('st_' + st)}",
                        hint="\n".join(tip) or it["name"])
        on = bool(it.get("active"))
        if w["toggle"].icon != ("circle-stop" if on else "play"):
            w["toggle"].icon = "circle-stop" if on else "play"
        w["toggle"].set_text(self.t("stop" if on else "start"))

    # ---------- 동작 ----------
    def _refresh(self):
        self._stamp = None
        if self.alive():
            self._fill(S.items())

    def add(self):
        self._form(None)

    def edit(self, sid):
        try:
            self._form(S.get(sid))
        except S.ApiError:
            self._refresh()

    def _form(self, it):
        if self.form is not None and self.form.alive():
            if self.form.sid == (it or {}).get("id"):
                _front(self.form.top)
                return
            self.form.close()
        self.form = ScheduleForm(self.app, it, over=self.top, on_done=self._refresh)

    def toggle(self, sid):
        try:
            (S.stop if S.get(sid).get("active") else S.start)(sid)
        except S.ApiError as e:
            messagebox.showwarning(self.app.t("info_title"),
                                   self.t("past") if e.code == "bad_args" else e.message,
                                   parent=self.top)
        self._refresh()

    def open(self, sid):
        try:
            d = S.folder(S.get(sid))
            os.makedirs(d, exist_ok=True)
        except S.ApiError:
            self._refresh()
            return
        except OSError:
            pass
        open_folder(d)


# ------------------------------------------------------------------
# 안내 툴팁([?] — 마우스를 올리면 떴다 사라지고, 누르면 x 로 닫을 때까지 유지)
# ------------------------------------------------------------------
class GuideTip:
    def __init__(self, widget, title, text, font):
        self.widget, self.title, self.text, self.font = widget, title, text, font
        self.tip = None
        self.pinned = False
        widget.bind("<Enter>", lambda e: self.show(False), add="+")
        widget.bind("<Leave>", lambda e: None if self.pinned else self.close(), add="+")
        widget.bind("<Destroy>", lambda e: self.close(), add="+")

    def show(self, pin):
        if self.tip is not None:
            if self.pinned or not pin:
                return
            self.close()
        self.pinned = pin
        bg = "#2b2b2b"
        self.tip = tw = tk.Toplevel(self.widget)
        tw.withdraw()
        tw.wm_overrideredirect(True)
        tw.attributes("-topmost", True)
        f = tk.Frame(tw, bg=bg, highlightbackground="#555", highlightthickness=1)
        f.pack()
        hd = tk.Frame(f, bg=bg)
        hd.pack(fill="x", padx=12, pady=(9, 3))
        tk.Label(hd, text=self.title, bg=bg, fg="white",
                 font=(self.font[0], self.font[1], "bold")).pack(side="left")
        if pin:
            x = tk.Label(hd, text="✕", bg=bg, fg="#cfcfcf", cursor="hand2", padx=4,
                         font=self.font)
            x.pack(side="right")
            x.bind("<Button-1>", lambda e: self.close())
            self.x_btn = x
        tb = tk.Frame(f, bg=bg)
        tb.pack(anchor="w", padx=12, pady=(0, 10))
        for i, ln in enumerate(self.text.split("\n")):
            if "\t" in ln:
                a, b = ln.split("\t", 1)
                tk.Label(tb, text=a, bg=bg, fg="#8fb7ff", font=self.font, anchor="w").grid(
                    row=i, column=0, sticky="w", padx=(0, 14))
                tk.Label(tb, text=b, bg=bg, fg="#e6e6e6", font=self.font, anchor="w").grid(
                    row=i, column=1, sticky="w")
            else:
                tk.Label(tb, text=ln, bg=bg, fg="#cfcfcf", font=self.font, anchor="w",
                         pady=0 if ln else 0).grid(row=i, column=0, columnspan=2, sticky="w")
        tw.update_idletasks()
        w, h = tw.winfo_reqwidth(), tw.winfo_reqheight()
        rx, ry = self.widget.winfo_rootx(), self.widget.winfo_rooty()
        mon = next((m for m in sc.get_monitors() if m[0] <= rx < m[0] + m[2]
                    and m[1] <= ry < m[1] + m[3]), sc.primary_screen())
        x = max(mon[0] + 4, min(rx - w + self.widget.winfo_width(), mon[0] + mon[2] - w - 4))
        y = ry - h - 6                         # 위에 띄움(아래에는 저장 버튼), 좁으면 아래
        if y < mon[1] + 4:
            y = ry + self.widget.winfo_height() + 6
        tw.geometry(f"+{x}+{y}")
        tw.deiconify()

    def toggle(self):
        if self.pinned:
            self.close()
        else:
            self.show(True)

    def close(self):
        tip, self.tip, self.pinned = self.tip, None, False
        if tip is not None:
            try:
                tip.destroy()
            except tk.TclError:
                pass


# ------------------------------------------------------------------
# 등록 / 수정
# ------------------------------------------------------------------
class ScheduleForm:
    def __init__(self, app, it=None, over=None, on_done=None):
        self.app, self.it, self.on_done = app, it, on_done
        self.sid = it["id"] if it else None
        title = self.t("form_edit" if it else "form_add")
        self.top = top = _window(app, title, 640, 600, 600, 520, over=over)
        if over is not None:
            top.transient(over)
        bar = tk.Frame(top, bg=MC["bg"])
        bar.pack(side="bottom", fill="x", padx=20, pady=(8, 16))
        self.b_del = None
        if it:                                      # 삭제: 맨 왼쪽
            self.b_del = RoundButton(bar, text=self.t("delete"), kind="danger",
                                     icon="trash-2", command=self.delete)
            self.b_del.pack(side="left")
        RoundButton(bar, text=self.t("cancel"), icon="x", command=self.close).pack(side="right")
        self.b_save = RoundButton(bar, text=self.t("save"), kind="primary", icon="save",
                                  command=self.save)
        self.b_save.pack(side="right", padx=(0, 6))
        tk.Label(top, text=title, bg=MC["bg"], fg=MC["text"], font=app.f_title,
                 anchor="w").pack(fill="x", padx=20, pady=(16, 8))
        self.body = f = tk.Frame(top, bg=MC["bg"])
        f.pack(fill="both", expand=True, padx=20)
        f.columnconfigure(1, weight=1)
        self._r = 0
        self._build(it)
        top.bind("<Escape>", lambda e: self.close())
        top.protocol("WM_DELETE_WINDOW", self.close)
        top.bind("<MouseWheel>", lambda e: "break")
        (self.e_name if not it else top).focus_set()

    def t(self, k, **kw):
        return T(self.app, k, **kw)

    def alive(self):
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def close(self):
        try:
            self.top.destroy()
        except tk.TclError:
            pass

    def _line(self, key):
        """왼쪽 제목 + 오른쪽 내용 칸."""
        tk.Label(self.body, text=self.t(key), bg=MC["bg"], fg=MC["text"],
                 font=self.app.f_bold, anchor="nw").grid(
                     row=self._r, column=0, sticky="nw", pady=(11, 6), padx=(0, 18))
        c = tk.Frame(self.body, bg=MC["bg"])
        c.grid(row=self._r, column=1, sticky="ew", pady=5)
        self._r += 1
        return c

    def _hint(self, parent, text="", var=None):
        lb = tk.Label(parent, text=text, textvariable=var, bg=MC["bg"], fg=MC["muted"],
                      font=self.app.f_cap, anchor="w", justify="left", wraplength=440)
        lb.pack(fill="x", pady=(2, 0))
        return lb

    def _spin(self, parent, var, lo, hi, width=3, fmt="%02.0f"):
        s = ttk.Spinbox(parent, textvariable=var, from_=lo, to=hi, width=width, wrap=True,
                        format=fmt, font=self.app.f_text)
        s.pack(side="left")
        return s

    def _lab(self, parent, text, pad=(4, 10)):
        lb = ttk.Label(parent, text=text)
        lb.pack(side="left", padx=pad)
        return lb

    # ---------- 화면 ----------
    def _build(self, it):
        t, app = self.t, self.app
        # 일련번호
        c = self._line("f_id")
        tk.Label(c, text=self.sid or t("f_id_auto", id=S.next_id()), bg=MC["bg"],
                 fg=MC["muted"], font=app.f_text, anchor="w").pack(fill="x", pady=(6, 0))
        # 스케줄명
        c = self._line("f_name")
        self.v_name = tk.StringVar(value=(it or {}).get("name", ""))
        self.e_name = ttk.Entry(c, textvariable=self.v_name)
        self.e_name.pack(fill="x")
        self._hint(c, t("f_name_h"))
        # 대상
        c = self._line("f_target")
        tg = (it or {}).get("target") or {"type": "monitor", "monitor": 1}
        self.v_type = tk.StringVar(value=tg["type"])
        r = tk.Frame(c, bg=MC["bg"])
        r.pack(fill="x", pady=(5, 4))
        for v in ("monitor", "window"):
            ttk.Radiobutton(r, text=t(v), value=v, variable=self.v_type,
                            command=self._fill_targets).pack(side="left", padx=(0, 16))
        r = tk.Frame(c, bg=MC["bg"])
        r.pack(fill="x")
        RoundButton(r, text=t("reload"), icon="refresh-cw",
                    command=lambda: self._fill_targets(keep=True)).pack(side="right",
                                                                       padx=(6, 0))
        self.cb_target = ttk.Combobox(r, state="readonly", font=app.f_cap)
        self.cb_target.pack(side="left", fill="x", expand=True)
        self.cb_target.bind("<<ComboboxSelected>>", lambda e: self._preview())
        self.h_target = self._hint(c)
        self._targets = []
        self._chosen = tg if it else None
        # 주기
        self._build_period(self._line("f_period"), (it or {}).get("period")
                           or {"kind": "day", "every": 1, "time": "09:00:00"})
        # 저장 위치
        c = self._line("f_dir")
        r = tk.Frame(c, bg=MC["bg"])
        r.pack(fill="x")
        self.dir = (it or {}).get("dir") or ""        # "" = 기본 저장 폴더 > 스케줄명
        RoundButton(r, text=t("open"), icon="folder-open",
                    command=lambda: open_folder(self.v_dir.get())).pack(side="right",
                                                                       padx=(4, 0))
        RoundButton(r, text=t("change"), icon="folder-pen",
                    command=self.change_dir).pack(side="right", padx=(6, 0))
        self.v_dir = tk.StringVar()
        self.e_dir = ttk.Entry(r, textvariable=self.v_dir, state="readonly")
        self.e_dir.pack(side="left", fill="x", expand=True)
        # 파일 형식
        c = self._line("f_pattern")
        r = tk.Frame(c, bg=MC["bg"])
        r.pack(fill="x")
        self.b_guide = RoundButton(r, icon="circle-help", padx=8,
                                   command=lambda: self.guide.toggle())
        self.b_guide.pack(side="right", padx=(6, 0))
        self.guide = GuideTip(self.b_guide, t("guide"), t("guide_text"), app.f_cap)
        self.v_pat = tk.StringVar(value=(it or {}).get("pattern") or S.DEFAULT_PATTERN)
        ttk.Entry(r, textvariable=self.v_pat).pack(side="left", fill="x", expand=True)
        self.v_example = tk.StringVar()
        self._hint(c, var=self.v_example)
        for v in (self.v_name, self.v_pat):
            v.trace_add("write", lambda *a: self._preview())
        self._fill_targets()

    def _build_period(self, c, p):
        t = self.t
        kind = p["kind"]
        self.v_mode = tk.StringVar(value=kind if kind in ("week", "once") else "every")
        r = tk.Frame(c, bg=MC["bg"])
        r.pack(fill="x", pady=(5, 5))
        for v in ("every", "week", "once"):
            ttk.Radiobutton(r, text=t("p_" + v), value=v, variable=self.v_mode,
                            command=self._pick_mode).pack(side="left", padx=(0, 16))
        box = tk.Frame(c, bg=MC["bg"], height=34)
        box.pack(fill="x")
        now = datetime.now()
        at = datetime.strptime(p["at"], S.FMT) if kind == "once" else now + timedelta(minutes=10)
        hms = p["time"].split(":") if "time" in p else [f"{at:%H}", f"{at:%M}", "00"]
        if kind == "once":
            hms = at.strftime("%H:%M:%S").split(":")
        self.v_h, self.v_m, self.v_s = (tk.StringVar(value=x) for x in hms)
        # 반복: 매 [N] [일|시간|분|초]
        self.fr = {k: tk.Frame(box, bg=MC["bg"]) for k in ("every", "week", "once", "time")}
        f = self.fr["every"]
        self._lab(f, t("every"), (0, 6))
        self.v_n = tk.StringVar(value=str(p.get("every", 1)))
        self._spin(f, self.v_n, 1, 9999, 5, "%.0f")
        self.units = ("day", "hour", "minute", "second")
        self.v_unit = tk.StringVar()
        cb = ttk.Combobox(f, state="readonly", width=8, textvariable=self.v_unit,
                          values=[t("u_" + u) for u in self.units])
        cb.current(self.units.index(kind) if kind in self.units else 0)
        cb.bind("<<ComboboxSelected>>", lambda e: self._show_period())
        cb.pack(side="left", padx=(6, 12))
        self.cb_unit = cb
        # 요일
        f = self.fr["week"]
        days = p.get("days") if kind == "week" else [0, 1, 2, 3, 4]
        self.v_days = []
        for i, d in enumerate(t("days").split()):
            v = tk.BooleanVar(value=i in days)
            ttk.Checkbutton(f, text=d, variable=v, command=self._preview).pack(
                side="left", padx=(0, 6))
            self.v_days.append(v)
        # 특정 날짜
        f = self.fr["once"]
        self._lab(f, t("date"), (0, 6))
        self.v_date = tk.StringVar(value=at.strftime("%Y-%m-%d"))
        ttk.Entry(f, textvariable=self.v_date, width=11).pack(side="left", padx=(0, 12))
        # 시각(시·분·초) — 단위에 따라 필요한 칸만
        f = self.fr["time"]
        self.parts = {}
        for k, v, hi, u in (("h", self.v_h, 23, "hour"), ("m", self.v_m, 59, "min"),
                            ("s", self.v_s, 59, "sec")):
            pf = tk.Frame(f, bg=MC["bg"])
            self._spin(pf, v, 0, hi)
            self._lab(pf, t(u), (3, 8))
            self.parts[k] = pf
        self.v_next = tk.StringVar()
        self._hint(c, var=self.v_next)
        for v in (self.v_h, self.v_m, self.v_s, self.v_n, self.v_date):
            v.trace_add("write", lambda *a: self._preview())
        self._show_period()

    def _pick_mode(self):
        """'특정 날짜·시간'을 고르면 지난 시각 대신 10분 뒤로 채워 둔다."""
        if self.v_mode.get() == "once":
            try:
                past = S.next_run(self.period(), datetime.now()) is None
            except S.ApiError:
                past = True
            if past:
                t = datetime.now() + timedelta(minutes=10)
                self.v_date.set(f"{t:%Y-%m-%d}")
                self.v_h.set(f"{t:%H}")
                self.v_m.set(f"{t:%M}")
                self.v_s.set("00")
        self._show_period()

    def _show_period(self):
        mode = self.v_mode.get()
        for f in list(self.fr.values()) + list(self.parts.values()):
            f.pack_forget()
        unit = self.units[self.cb_unit.current()]
        need = ("hms" if mode != "every" else
                {"day": "hms", "hour": "ms", "minute": "s", "second": ""}[unit])
        # 요일은 7개라 시각을 다음 줄에
        self.fr[mode].pack(side="top" if mode == "week" else "left", anchor="w")
        if need:
            for k in need:
                self.parts[k].pack(side="left")
            self.fr["time"].pack(side="left", anchor="w", pady=(4 if mode == "week" else 0, 0))
        self._preview()

    # ---------- 대상 ----------
    def _fill_targets(self, keep=False):
        lg = _lang(self.app)
        cur = self._target() if keep else self._chosen
        out = []
        if self.v_type.get() == "monitor":
            for m in S.api.list_monitors()["monitors"]:
                out.append(({"type": "monitor", "monitor": m["index"]},
                            f"{self.t('monitor')} {m['index']}  ({m['w']}×{m['h']})"
                            + (f"  · {self.t('primary')}" if m["primary"] else "")))
        else:
            own = os.getpid()
            for w in S.api.list_windows()["windows"]:
                if w["pid"] != own:
                    tg = S.window_target(w)
                    out.append((tg, S.describe_target(tg, lg)[:110]))
        i = 0
        if cur and cur["type"] == self.v_type.get():
            same = [k for k, (x, _l) in enumerate(out)
                    if (x["monitor"] == cur["monitor"] if x["type"] == "monitor"
                        else x["id"] == cur["id"] and x["app"] == cur["app"])]
            if same:
                i = same[0]
            else:                                # 저장된 대상이 지금은 없음 → 그대로 유지
                out.insert(0, (cur, f"({self.t('saved_win')}) "
                               f"{S.describe_target(cur, lg)[:100]}"))
        self._targets = out
        self.cb_target.configure(values=[x[1] for x in out])
        if out:
            self.cb_target.current(i)
        else:
            self.cb_target.set("")
        self.h_target.configure(text=self.t("window_h"))
        if self.v_type.get() == "window":
            self.h_target.pack(fill="x", pady=(2, 0))
        else:
            self.h_target.pack_forget()
        self._preview()

    def _target(self):
        i = self.cb_target.current()
        return self._targets[i][0] if 0 <= i < len(self._targets) else None

    # ---------- 값 ----------
    def period(self):
        """화면 값 → period(잘못됐으면 ApiError)."""
        def num(v, hi):
            x = v.get().strip()
            if not x.isdigit() or int(x) > hi:
                raise S.ApiError("bad_args", "time")
            return int(x)
        mode = self.v_mode.get()
        unit = self.units[self.cb_unit.current()]
        need = ("hms" if mode != "every" else
                {"day": "hms", "hour": "ms", "minute": "s", "second": ""}[unit])
        tm = "%02d:%02d:%02d" % tuple(
            num(v, hi) if k in need else 0
            for k, v, hi in (("h", self.v_h, 23), ("m", self.v_m, 59), ("s", self.v_s, 59)))
        if mode == "week":
            days = [i for i, v in enumerate(self.v_days) if v.get()]
            if not days:
                raise S.ApiError("bad_days", "days")
            return S.check_period({"kind": "week", "days": days, "time": tm})
        if mode == "once":
            return S.check_period({"kind": "once", "at": f"{self.v_date.get().strip()} {tm}"})
        return S.check_period({"kind": unit, "every": self.v_n.get().strip(), "time": tm})

    def _preview(self):
        """다음 캡처 시각 · 저장 위치 · 파일 이름 예시를 바로 보여 준다."""
        if not hasattr(self, "v_example"):
            return
        try:
            p = self.period()
            keep = self.it and self.it["period"] == p
            nx = S.next_run(p, datetime.now(),
                            date.fromisoformat(self.it["anchor"]) if keep else None)
            self.v_next.set(self.t("next", t=nx.strftime(S.FMT)) if nx
                            else self.t("past").split(". ")[0] + ".")
        except S.ApiError:
            self.v_next.set(self.t("bad_period"))
        name = " ".join(self.v_name.get().split())
        self.v_dir.set(self.dir or S.default_dir(re.sub(r'[\\/:*?"<>|]', "_", name)
                                                 or f"({self.t('f_name')})"))
        self.top.after_idle(lambda: self.alive() and self.e_dir.xview_moveto(1))  # 끝(스케줄명)이 보이게
        try:
            n = S.file_name(S.check_pattern(self.v_pat.get()),
                            {"id": self.sid or S.next_id(), "name": name or self.t("f_name"),
                             "target": self._target() or {"type": "monitor", "monitor": 1}},
                            datetime.now())
            self.v_example.set(self.t("example", n=n))
        except S.ApiError as e:
            self.v_example.set("⚠ " + e.message)

    def change_dir(self):
        cur = self.v_dir.get()
        while not os.path.isdir(cur) and os.path.dirname(cur) != cur:
            cur = os.path.dirname(cur)
        d = filedialog.askdirectory(initialdir=cur, parent=self.top)
        if d:
            self.dir = os.path.abspath(d)
            self._preview()

    # ---------- 저장 / 삭제 ----------
    def _warn(self, msg):
        messagebox.showwarning(self.app.t("info_title"), msg, parent=self.top)

    def save(self):
        try:
            name = S.check_name(self.v_name.get())
        except S.ApiError:
            return self._warn(self.t("bad_name"))
        target = self._target()
        if target is None:
            return self._warn(self.t("bad_target"))
        try:
            period = self.period()
        except S.ApiError as e:
            return self._warn(self.t("bad_days" if e.code == "bad_days" else "bad_period"))
        try:
            pat = S.check_pattern(self.v_pat.get())
        except S.ApiError as e:
            return self._warn(self.t("bad_pattern", msg=e.message))
        try:
            if self.it:
                new = dict(name=name, target=target, period=period, dir=self.dir, pattern=pat)
                diff = {k: v for k, v in new.items() if v != (self.it.get(k) or "")}
                if diff:
                    S.update(self.sid, **diff)
            else:
                S.add(name, target, period, self.dir, pat)
        except S.ApiError as e:
            return self._warn(self.t("bad_dir", msg=e.message) if e.code == "io_error"
                              else self.t("past").split(". ")[0] + "."
                              if e.code == "bad_args" else e.message)
        self.close()
        if self.on_done:
            self.on_done()

    def delete(self):
        if not messagebox.askyesno(self.t("delete"), self.t(
                "del_ask", id=self.sid, name=self.it["name"]), parent=self.top,
                icon="warning", default="no"):
            return
        try:
            S.delete(self.sid)
        except S.ApiError:
            pass
        self.close()
        if self.on_done:
            self.on_done()


# ------------------------------------------------------------------
# 로그
# ------------------------------------------------------------------
class LogWindow:
    LIMIT = 1000

    def __init__(self, app, category=None, schedule=None, over=None):
        self.app = app
        self.top = top = _window(app, self.t("log_title"), 980, 560, 760, 320, over=over)
        hd = tk.Frame(top, bg=MC["bg"])
        hd.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(hd, text=self.t("log_title"), bg=MC["bg"], fg=MC["text"],
                 font=app.f_title).pack(side="left")
        self.v_count = tk.StringVar()
        tk.Label(hd, textvariable=self.v_count, bg=MC["bg"], fg=MC["primary_hover"],
                 font=app.f_cap).pack(side="left", padx=12)
        RoundButton(hd, text=self.t("folder"), icon="folder-open",
                    command=lambda: sc.open_path(applog.log_dir())).pack(side="right")
        # 조건
        f = tk.Frame(top, bg=MC["bg"])
        f.pack(fill="x", padx=16, pady=(0, 8))
        self.v_a, self.v_b, self.v_text = tk.StringVar(), tk.StringVar(), tk.StringVar()

        f2 = tk.Frame(top, bg=MC["bg"])
        f2.pack(fill="x", padx=16, pady=(0, 8))

        def lab(k, f=f):
            tk.Label(f, text=self.t(k), bg=MC["bg"], fg=MC["muted"],
                     font=app.f_cap).pack(side="left", padx=(0, 4))
        lab("l_date")
        ttk.Entry(f, textvariable=self.v_a, width=11, font=app.f_cap).pack(side="left")
        tk.Label(f, text="~", bg=MC["bg"], fg=MC["muted"]).pack(side="left", padx=3)
        ttk.Entry(f, textvariable=self.v_b, width=11, font=app.f_cap).pack(
            side="left", padx=(0, 10))
        lab("l_cat")
        self.cats = [None] + list(applog.CATEGORIES)
        self.cb_cat = self._combo(f, [self.t("all")] + [self.t("cat_" + c)
                                                        for c in self.cats[1:]], 9)
        lab("l_sched")
        self.cb_sched = self._combo(f, [], 18)
        lab("l_res")
        self.ress = [None] + list(applog.RESULTS)
        self.cb_res = self._combo(f, [self.t("all")] + [self.t("res_" + r)
                                                        for r in self.ress[1:]], 6)
        RoundButton(f2, text=self.t("reset"), icon="rotate-ccw", padx=8,
                    command=self.reset).pack(side="right")
        RoundButton(f2, text=self.t("search"), icon="search", kind="primary", padx=8,
                    command=self.reload).pack(side="right", padx=(6, 4))
        lab("l_msg", f2)
        ttk.Entry(f2, textvariable=self.v_text, font=app.f_cap, width=8).pack(
            side="left", fill="x", expand=True)
        # 목록
        box = tk.Frame(top, bg=MC["bg"], highlightthickness=1, highlightbackground="#E5E5E5")
        box.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        st = app.style
        st.configure("Log.Treeview", font=app.f_cap, rowheight=26, background=MC["bg"],
                     fieldbackground=MC["bg"], foreground=MC["text"], borderwidth=0)
        st.configure("Log.Treeview.Heading", font=app.f_cap, background=MC["surface"],
                     foreground=MC["muted"], relief="flat", padding=(6, 5))
        st.map("Log.Treeview", background=[("selected", MC["list_hover"])],
               foreground=[("selected", MC["text"])])
        self.tree = tv = ttk.Treeview(box, style="Log.Treeview", show="headings",
                                      columns=("time", "cat", "res", "msg"))
        for c, w, stretch in (("time", 150, False), ("cat", 80, False), ("res", 60, False),
                              ("msg", 600, True)):
            tv.heading(c, text=self.t("l_" + c), anchor="w")
            tv.column(c, width=w, stretch=stretch, anchor="w")
        vsb = ttk.Scrollbar(box, orient="vertical", command=tv.yview,
                            style="Thin.Vertical.TScrollbar")
        tv.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        tv.pack(side="left", fill="both", expand=True)
        tv.tag_configure("error", foreground="#C62828")
        top.bind("<MouseWheel>", lambda e: "break")
        top.bind("<Return>", lambda e: self.reload())
        top.bind("<Escape>", lambda e: self.close())
        top.protocol("WM_DELETE_WINDOW", self.close)
        self.show(category, schedule)
        self._poll()

    def t(self, k, **kw):
        return T(self.app, k, **kw)

    def _combo(self, parent, values, width):
        cb = ttk.Combobox(parent, state="readonly", width=width, values=values,
                          font=self.app.f_cap)
        if values:
            cb.current(0)
        cb.pack(side="left", padx=(0, 10))
        cb.bind("<<ComboboxSelected>>", lambda e: self._picked(cb))
        return cb

    def _picked(self, cb):
        if cb is self.cb_sched and cb.current() > 0:      # 스케줄을 고르면 구분도 스케줄
            self.cb_cat.current(self.cats.index("schedule"))
        elif cb is self.cb_cat and self.cats[cb.current()] != "schedule":
            self.cb_sched.current(0)
        self.reload()

    def _fill_sched(self, keep=None):
        try:
            its = S.items()
        except S.ApiError:
            its = []
        self.sids = [None] + [i["id"] for i in its]
        names = [self.t("all")] + [f"{i['id']} {i['name']}" for i in its]
        if keep and keep not in self.sids:                # 삭제된 스케줄의 로그
            self.sids.append(keep)
            names.append(keep)
        self.cb_sched.configure(values=names)
        self.cb_sched.current(self.sids.index(keep) if keep else 0)

    def show(self, category=None, schedule=None):
        """조건을 새로 정해 보여 준다(이미 열린 창을 다시 쓸 때도)."""
        self.v_a.set("")
        self.v_b.set("")
        self.v_text.set("")
        self.cb_res.current(0)
        self.cb_cat.current(self.cats.index("schedule" if schedule else category))
        self._fill_sched(schedule)
        self.reload()

    def reset(self):
        self.show()

    def close(self):
        try:
            self.top.destroy()
        except tk.TclError:
            pass

    def alive(self):
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def _row(self, e):
        return ((e["time"], self.t("cat_" + e["category"]), self.t("res_" + e["result"]),
                 e["message"]), ("error",) if e["result"] == "error" else ())

    def reload(self):
        try:
            flt = applog.Filter(self.v_a.get(), self.v_b.get(),
                                self.cats[self.cb_cat.current()],
                                self.ress[self.cb_res.current()], self.v_text.get(),
                                self.sids[self.cb_sched.current()])
        except ValueError:
            messagebox.showwarning(self.app.t("info_title"), self.t("bad_date"),
                                   parent=self.top)
            return
        self.flt = flt
        self.follow = applog.Follower()          # 먼저 위치를 잡고 읽어야 사이의 줄을 놓치지 않음
        rows = applog.search(flt, self.LIMIT)
        self.tree.delete(*self.tree.get_children())
        for e in rows:
            v, tags = self._row(e)
            self.tree.insert("", "end", values=v, tags=tags)
        self._count()

    def _count(self):
        n = len(self.tree.get_children())
        self.v_count.set(self.t("l_more" if n >= self.LIMIT else "l_live", n=n))

    def _poll(self):
        if not self.alive():
            return
        new = [e for e in self.follow.poll() if self.flt.ok(e)]
        if new:
            at_top = self.tree.yview()[0] <= 0.0
            for e in new:                        # 새 로그가 맨 위로
                v, tags = self._row(e)
                self.tree.insert("", 0, values=v, tags=tags)
            for iid in self.tree.get_children()[self.LIMIT:]:
                self.tree.delete(iid)
            if at_top:
                self.tree.yview_moveto(0)
            self._count()
        self.top.after(500, self._poll)
