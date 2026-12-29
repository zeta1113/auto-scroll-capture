# -*- coding: utf-8 -*-
"""
스케줄 캡처 · 앱 하나만 실행 · 로그 실제 시험 — CI(실제 Chrome)에서 실행.

  python tools/schedule_test.py <이름> --part app|window [--tk]   # --tk: Chrome 대신 Tk 창(로컬)

별도 설정 폴더에서 앱을 트레이로 띄워 두고(두 부분은 서로 독립)
 1) 다시 실행하면 새로 뜨지 않고 그 앱 창이 뜨는지, --new-window 는 새로 뜨는지
 2) 1초마다 바뀌는 시계 페이지를 '보임 / 완전히 가려짐 / 최소화' 상태에서 스케줄로 찍어
    찍힌 시각이 캡처 시각과 맞는지(옛 화면이 찍히지 않는지)
 3) 로그 검색·시작/중지·삭제 거부
를 검사한다. 시계는 초를 12비트 흑백 칸으로 그려 이미지에서 다시 읽는다.
"""

import os
import sys
import json
import time
import tempfile
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, "..", "source"))
IS_MAC = sys.platform == "darwin"
OUT = sys.argv[1]
TK = "--tk" in sys.argv
PART = sys.argv[sys.argv.index("--part") + 1]
HOME = tempfile.mkdtemp(prefix="sc_sched_")
if IS_MAC:
    os.environ["SC_REAL_HOME"] = os.path.expanduser("~")
    os.environ["HOME"] = HOME
else:
    os.environ["APPDATA"] = HOME
os.environ["SCROLLCAPTURE_NO_PERM_PROMPT"] = "1"
sys.path.insert(0, HERE)
sys.path.insert(0, SRC)

import instance          # noqa: E402
import engine_test       # noqa: E402

CFG = instance.data_dir()
SAVE = os.path.join(HOME, "captures")
with open(os.path.join(CFG, "settings.json"), "w", encoding="utf-8") as fp:
    json.dump({"lang": "ko", "save_dir": SAVE, "tray": True, "ai": {"enabled": False}}, fp)

PROBLEMS = []
TITLE = "SC Clock Page"
PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>SC Clock Page</title><style>
body{margin:0;font:28px sans-serif;background:#eef3f8}#b{background:#f0f;padding:10px;display:inline-flex}
#b i{width:30px;height:40px;display:block}#t{font-size:90px;margin:30px}</style></head><body>
<div id="b"></div><div id="t"></div><p style="margin:30px">가려진 창 시험 페이지</p><script>
const b=document.getElementById('b');for(let i=0;i<12;i++)b.appendChild(document.createElement('i'));
function d(){const s=Math.floor(Date.now()/1000);for(let i=0;i<12;i++)
b.children[i].style.background=(s>>(11-i))&1?'#fff':'#000';
document.getElementById('t').textContent=new Date().toLocaleTimeString()}
d();setInterval(d,200)</script></body></html>"""
TK_CLOCK = r"""
import tkinter as tk, time
r=tk.Tk(); r.title("SC Clock Page"); r.geometry("900x600+80+80"); r.configure(bg="#eef3f8")
f=tk.Frame(r,bg="#f0f"); f.pack(anchor="nw")
c=[tk.Frame(f,width=30,height=40) for _ in range(12)]
[x.pack(side="left",pady=10,padx=(10 if i==0 else 0,10 if i==11 else 0)) for i,x in enumerate(c)]
t=tk.Label(r,font=("Arial",60),bg="#eef3f8"); t.pack(pady=30)
def d():
    s=int(time.time())
    for i,x in enumerate(c): x.configure(bg="#ffffff" if (s>>(11-i))&1 else "#000000")
    t.configure(text=time.strftime("%H:%M:%S")); r.after(200,d)
d(); r.mainloop()
"""
COVER = r"""
import tkinter as tk
r=tk.Tk(); r.title("SC Cover"); r.configure(bg="#204080")
w,h=r.winfo_screenwidth(),r.winfo_screenheight()
r.geometry(f"{w}x{h-90}+0+0"); r.lift()
import sys
if sys.platform=="darwin":          # 보통 창으로 덮고 그 앱을 쓰는 중인 상태
    def act():
        from AppKit import NSApplication
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True); r.lift()
    r.after(300,act)
else: r.attributes("-topmost",True)
tk.Label(r,text="COVER",font=("Arial",80),bg="#204080",fg="white").pack(expand=True)
r.mainloop()
"""


def expect(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info != "" else ""), flush=True)
    if not cond:
        PROBLEMS.append(name)
    return cond


def sccap(*args):
    cmd = ([sys.executable, os.path.join(SRC, "scroll_capture.py"), "cli"] if IS_MAC
           else [sys.executable, os.path.join(SRC, "sccap.py")])
    r = subprocess.run(cmd + list(args), capture_output=True, timeout=120)
    try:
        return r.returncode, json.loads(r.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
    except Exception:
        return r.returncode, {"ok": False, "raw": r.stdout[-300:], "err": r.stderr[-600:]}


def app(*args):
    return subprocess.Popen([sys.executable, os.path.join(SRC, "scroll_capture.py")] + list(args))


def wait(cond, sec=30):
    t0 = time.time()
    while time.time() - t0 < sec:
        if cond():
            return True
        time.sleep(0.2)
    return False


def visible(pid):
    """그 프로세스의 큰 창이 화면에 있는지."""
    import capture_api as api
    return any(i["pid"] == pid and i["w"] > 300 and i["h"] > 300 and not i.get("minimized")
               for _h, i in api._raw_windows())


def screenshot(name):
    import scroll_capture as sc
    import cv2
    with sc.screen_grabber() as s:
        cv2.imwrite(f"{OUT}_{name}.png", sc.grab(s, sc.primary_screen()))


def clock(path):
    """이미지의 12비트 시계 값(못 읽으면 None)."""
    import cv2
    import numpy as np
    im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR).astype(int)
    m = (im[..., 0] > 180) & (im[..., 1] < 110) & (im[..., 2] > 180)
    if m.sum() < 500:
        return None
    ys, xs = np.where(m)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    s = (x1 - x0) / 380.0                       # 10 + 12*30 + 10
    v = 0
    for i in range(12):
        px = im[(y0 + y1) // 2, int(x0 + (10 + 30 * i + 15) * s)]
        v = v * 2 + int(px.mean() > 127)
    return v


def files(d):
    try:
        return sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith(".png"))
    except OSError:
        return []


def check_clock(name, d, n=2, sec=25):
    """새로 찍힌 n장의 시계가 파일 저장 시각과 맞는지, 매번 바뀌는지."""
    old = set(files(d))
    wait(lambda: len([f for f in files(d) if f not in old]) >= n + 1, sec)
    time.sleep(0.5)
    new = [f for f in files(d) if f not in old][:n + 1][1:]   # 첫 장은 상태 전환 중일 수 있음
    lag, vals = [], []
    for f in new:
        v = clock(f)
        vals.append(v)
        lag.append(None if v is None else (int(os.path.getmtime(f)) - v) % 4096)
    expect(name, len(new) >= n and all(x is not None and x <= 3 for x in lag)
           and len(set(vals)) == len(vals), f"files={len(new)} lag={lag}")
    if new:
        import shutil
        shutil.copy(new[-1], f"{OUT}_{name.split()[0]}.png")


def stale_notes():
    r = sccap("log", "--category", "schedule", "--limit", "500")[1]
    return sum("이전 화면" in e["message"] for e in r["entries"])


def foreground():
    if IS_MAC:
        import platform_mac as pm
        return str(pm._front_app().localizedName())
    import win32gui
    return win32gui.GetWindowText(win32gui.GetForegroundWindow())


def watch_screen(sec):
    """화면 가운데(시계 창 자리)가 덮은 창 색인 횟수 / 확인한 횟수."""
    import scroll_capture as sc
    x, y = 200, 300
    good = n = 0
    t0 = time.time()
    with sc.screen_grabber() as s:
        while time.time() - t0 < sec:
            b, g, r = sc.grab(s, (x, y, 40, 40)).reshape(-1, 3).mean(0)
            n += 1
            good += abs(b - 128) < 25 and abs(g - 64) < 25 and abs(r - 32) < 25
            time.sleep(0.03)
    return good, n


def minimize(on):
    import capture_api as api
    if IS_MAC:
        import AppKit
        import ApplicationServices as AS
        pid = clock_pid
        a = AS.AXUIElementCreateApplication(pid)
        _e, ws = AS.AXUIElementCopyAttributeValue(a, "AXWindows", None)
        for w in ws or []:
            AS.AXUIElementSetAttributeValue(w, "AXMinimized", bool(on))
        _ = AppKit
        return bool(ws)
    h = api.find_window(TITLE)[0]
    api.win32gui.ShowWindow(h, 6 if on else 9)
    return True


procs = []


def test_app(a):
    time.sleep(4)
    expect("hidden in tray", not visible(a.pid))
    t0 = time.time()
    b = app()
    procs.append(b)
    try:
        code = b.wait(30)
    except subprocess.TimeoutExpired:
        code = "running"
    expect("second launch exits", code == 0, f"code {code}, {time.time() - t0:.1f}s")
    expect("first app comes up", wait(lambda: visible(a.pid), 10))
    screenshot("second_launch")
    c = app("--new-window")
    procs.append(c)
    expect("--new-window opens another", wait(lambda: visible(c.pid), 40)
           and a.poll() is None and c.poll() is None)
    time.sleep(1)
    screenshot("new_window")

    # 주 앱이 끝나면 새 창이 역할(스케줄·트레이)을 이어받음
    code, r = sccap("schedule", "add", "--name", "모니터", "--monitor", "1", "--every", "1 second")
    d2 = r["schedule"]["dir"]
    expect("monitor schedule", wait(lambda: len(files(d2)) >= 2, 20))
    a.kill()
    a.wait()
    n = len(os.listdir(d2))
    expect("new window takes over", wait(lambda: len(os.listdir(d2)) > n + 1, 25)
           and c.poll() is None)


def test_window():
    global clock_pid
    if TK:
        ck = subprocess.Popen([sys.executable, "-c", TK_CLOCK])
    else:
        page = os.path.join(HOME, "clock.html")
        with open(page, "w", encoding="utf-8") as fp:
            fp.write(PAGE)
        ck = subprocess.Popen([
            engine_test._chrome_path(), f"--user-data-dir={HOME}/profile", "--no-first-run",
            "--no-default-browser-check", "--password-store=basic", "--use-mock-keychain",
            "--window-position=60,60", "--window-size=1000,640", "--new-window",
            "file:///" + page.replace("\\", "/").lstrip("/")],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(ck)
    clock_pid = ck.pid
    win = []

    def find():
        win[:] = sccap("windows", "--filter", TITLE)[1].get("windows") or []
        return bool(win)
    expect("clock window", wait(find, 40), str(win)[:150])
    time.sleep(3)
    code, r = sccap("schedule", "add", "--name", "시계 창", "--window", str(win[0]["id"]),
                    "--every", "2 seconds")
    expect("schedule add", code == 0 and r["schedule"]["id"] == "S00001" and r["app_running"],
           str(r)[:300])
    d = r["schedule"]["dir"]
    expect("folder = save dir > name", os.path.normpath(d) == os.path.normpath(
        os.path.join(SAVE, "시계 창")), d)
    front = foreground()
    check_clock("visible window", d)
    expect("visible window: left alone", stale_notes() == 0 and foreground() == front,
           f"notes {stale_notes()}, {front} -> {foreground()}")
    if IS_MAC:
        import platform_mac as pm
        ref = pm.window_by_id(int(win[0]["id"]))
        expect("visible window is not 'covered'", not pm.window_covered(ref), str(
            [(str(i.get("kCGWindowOwnerName")), int(i.get("kCGWindowLayer", 0)), pm._info_rect(i))
             for i in pm._window_list()])[:700])
    cv = subprocess.Popen([sys.executable, "-c", COVER])
    procs.append(cv)
    time.sleep(4)
    check_clock("covered window", d)
    screenshot("covered_screen")
    front = foreground()
    seen = watch_screen(5)                       # 찍는 동안에도 덮은 창 그대로 보이는지
    if IS_MAC:
        print("INFO cover seen in", seen, flush=True)
    else:
        expect("screen does not change while capturing", seen[0] == seen[1], str(seen))
    expect("focus stays", foreground() == front, f"{front} -> {foreground()}")
    code, r = sccap("shot", "--window", str(win[0]["id"]), "--out", f"{OUT}_shot_covered.png")
    v = clock(f"{OUT}_shot_covered.png") if r.get("ok") else None
    expect("sccap shot covered", v is not None and (int(time.time()) - v) % 4096 <= 4,
           f"clock {v} {r.get('error')}")
    time.sleep(3 if TK else 12)                               # 오래 가려져 있어도 새 화면이 찍히는지
    check_clock("covered_long window", d)
    if minimize(True):                           # 덮은 창이 있는 채로 최소화
        time.sleep(3)
        check_clock("minimized window", d)
        if not IS_MAC:
            import capture_api as api
            wait(lambda: api.win32gui.IsIconic(api.find_window(str(win[0]["id"]))[0]), 5)
            expect("still minimized", api.win32gui.IsIconic(
                api.find_window(str(win[0]["id"]))[0]))
        cv.kill()
        minimize(False)

    # ---------- 3. 명령 · 로그 ----------
    code, r = sccap("schedule", "stop", "S00001")
    expect("schedule stop", code == 0 and r["schedule"]["status"] == "stopped")
    time.sleep(2)
    n = len(files(d))
    time.sleep(5)
    expect("no capture after stop", len(files(d)) == n)
    code, r = sccap("schedule", "set", "1", "--name", "시계 창 2", "--pattern",
                    "{name}_{yyyy-mm-dd}.jpg", "--monitor", "1", "--every", "2 seconds")
    expect("schedule set", code == 0 and r["schedule"]["name"] == "시계 창 2", str(r)[:200])
    code, r = sccap("schedule", "start", "S00001")
    d2 = r["schedule"]["dir"]
    expect("monitor schedule jpg", wait(lambda: os.path.isdir(d2) and len(
        [f for f in os.listdir(d2) if f.endswith(".jpg")]) >= 2, 15), str(os.listdir(d2))[:150])
    code, r = sccap("schedule", "delete", "S00001")
    expect("delete refused", code != 0 and not r["ok"], str(r.get("error"))[:120])
    ck.kill()
    wait(lambda: not find(), 10)
    code, r = sccap("schedule", "add", "--name", "없는 창", "--window", TITLE, "--every", "2 seconds")
    expect("add with missing window refused", code != 0 and not r["ok"], str(r.get("error"))[:120])
    sccap("schedule", "stop", "S00001")
    code, r = sccap("log", "--category", "스케줄", "--result", "완료", "--text", "캡쳐",
                    "--schedule", "S00001", "--from", "today", "--limit", "5")
    es = r.get("entries") or []
    expect("log search", code == 0 and len(es) == 5 and es[0]["time"] >= es[-1]["time"],
           es[0]["message"] if es else str(r)[:300])
    code, r = sccap("log", "--category", "program")
    expect("log program", any("시작" in e["message"] for e in r["entries"]),
           str([e["message"] for e in r["entries"]])[:200])
    code, r = sccap("log", "--result", "error")
    # sccap shot 과 겹친 한 번은 창을 건드리지 않으므로 표시가 남을 수 있음(의도한 동작)
    expect("no 'older picture' notes", stale_notes() <= 1, stale_notes())
    print("errors:", json.dumps(r.get("entries"), ensure_ascii=False)[:800], flush=True)


try:
    a = app("--tray")
    procs.append(a)
    expect("app starts in tray", wait(instance.app_running, 60) and a.poll() is None)
    if PART == "app":
        test_app(a)
    else:
        test_window()
except Exception:
    import traceback
    traceback.print_exc()
    PROBLEMS.append("exception")
finally:
    for p in procs:
        if p.poll() is None:
            p.kill()
print("ALL PASS" if not PROBLEMS else "FAILED: " + ", ".join(PROBLEMS), flush=True)
sys.exit(1 if PROBLEMS else 0)
