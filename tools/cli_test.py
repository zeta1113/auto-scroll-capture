# -*- coding: utf-8 -*-
"""
CLI(sccap)·AI 어시스턴트 실제 화면 시험 — CI(실제 Chrome)에서 실행.

  python tools/cli_test.py <이름> [--page wp_tall]          # sccap 명령 시험
  python tools/cli_test.py <이름> --ai [--page wp_tall]     # AI 채팅(가짜 AI) → 캡처 시험

시험 페이지(test_pages)를 Chrome 으로 열고 명령/채팅으로 캡처한 뒤 줄 표식으로 빠짐·중복을 검사한다.
"""

import os
import sys
import json
import time
import tempfile
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, "..", "source"))
sys.path.insert(0, HERE)
IS_MAC = sys.platform == "darwin"

import engine_test   # noqa: E402
import test_pages    # noqa: E402


def sccap(*args, timeout=400):
    # macOS 는 앱과 같은 진입점(scroll_capture.py cli)으로, Windows 는 sccap.py 로 실행
    cmd = ([sys.executable, os.path.join(SRC, "scroll_capture.py"), "cli"] if IS_MAC
           else [sys.executable, os.path.join(SRC, "sccap.py")])
    r = subprocess.run(cmd + list(args), capture_output=True, text=True, timeout=timeout)
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        res = {"ok": False, "raw": r.stdout[-500:], "stderr": r.stderr[-800:]}
    return r.returncode, res


PROBLEMS = []


def expect(name, cond, info=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  ({info})" if info else ""), flush=True)
    if not cond:
        PROBLEMS.append(name)


def load(path):
    import numpy as np
    import cv2
    return cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)


def cli_tests(out, page):
    code, r = sccap("version")
    expect("version", code == 0 and r.get("ok"), r.get("version"))
    code, r = sccap("monitors")
    expect("monitors", code == 0 and len(r.get("monitors", [])) >= 1,
           str(r.get("monitors"))[:120])
    code, r = sccap("windows", "--filter", test_pages.TITLE)
    wins = r.get("windows") or []
    expect("windows --filter", code == 0 and len(wins) >= 1,
           "; ".join(f"{w['id']} {w['app']} {w['title'][:40]}" for w in wins[:3]))
    if not wins:
        return
    wid = str(wins[0]["id"])

    # 스크롤 캡처(고정 메뉴 처리) → 줄 표식 검사
    png = f"{out}_scroll.png"
    code, r = sccap("scroll", "--window", wid, "--sticky", "--out", png,
                    "--log", f"{out}_scroll_log.txt")
    print("scroll:", json.dumps({k: v for k, v in r.items() if k != "methods"})[:400],
          flush=True)
    expect("scroll ok", code == 0 and r.get("ok") and os.path.isfile(png),
           f"exit {code} {r.get('error')}")
    if code == 0 and os.path.isfile(png):
        img = load(png)
        scale = img.shape[1] / float(r["region"][2])
        probs = test_pages.check(page, img, scale, log=lambda m: print(m, flush=True))
        expect("scroll image lines/menu", not probs, " / ".join(probs))
        expect("scroll json size", r["width"] == img.shape[1] and r["height"] == img.shape[0])

        # 자르기 / 정보
        code, c = sccap("crop", png, "--top", "50", "--left", "10")
        ok = code == 0 and c.get("ok")
        expect("crop", ok and c["height"] == img.shape[0] - 50
               and c["width"] == img.shape[1] - 10, str(c)[:200])
        if ok:
            code, i = sccap("info", c["files"][0])
            expect("info", code == 0 and i["height"] == img.shape[0] - 50)

    # 한 장 캡처
    shot = f"{out}_shot.png"
    code, r = sccap("shot", "--window", wid, "--out", shot)
    ok = code == 0 and r.get("ok") and os.path.isfile(shot)
    expect("shot", ok, str(r.get("error") or r.get("region")))
    if ok:
        im = load(shot)
        sc_ = im.shape[1] / float(r["region"][2])
        expect("shot size", abs(im.shape[0] - r["region"][3] * sc_) < 4 * sc_ + 2,
               f"{im.shape[1]}x{im.shape[0]} region {r['region']}")

    # 최대 높이
    mh = f"{out}_maxh.png"
    code, r = sccap("scroll", "--window", wid, "--max-height", "1500", "--out", mh)
    expect("scroll --max-height", code == 0 and r.get("height", 0) <= 1500
           and "cut at max_height" in " ".join(r.get("warnings", [])), str(r)[:200])

    # 오류 코드
    code, r = sccap("scroll", "--window", "no-such-window-xyz")
    expect("error window_not_found", code == 3 and
           r.get("error", {}).get("code") == "window_not_found", f"exit {code}")
    code, r = sccap("scroll")
    expect("error bad_args", code == 2 and r.get("error", {}).get("code") == "bad_args",
           f"exit {code}")
    code, r = sccap("skill", "show")
    expect("skill show", code == 0 and "scroll-capture" in r.get("text", "")
           and "{{SCCAP}}" not in r.get("text", ""))


def ai_test(out, page):
    """앱을 띄우고 채팅(가짜 AI)으로 '시험 페이지 창 스크롤 캡처, 고정 메뉴 처리' 요청."""
    tmp = tempfile.mkdtemp(prefix="sc_ai_ci_")
    if not IS_MAC:
        os.environ["APPDATA"] = tmp
    os.environ["SC_AI_FAKE"] = "1"
    os.environ["SCROLLCAPTURE_NO_PERM_PROMPT"] = "1"
    os.environ["SC_LOG"] = f"{out}_ai_log.txt"
    sys.path.insert(0, SRC)
    import scroll_capture as sc
    cfgp = sc.config_path()
    cfg = sc.load_cfg()
    cfg.update({"lang": "ko", "save_dir": tmp, "auto_copy": False,
                "ai": {"enabled": True, "profiles": [], "active": None}})
    with open(cfgp, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    app = sc.App()
    state = {"t0": time.time(), "sent": False, "done": False}

    def tick():
        ch = app.chat
        if not state["sent"]:
            ch.set_input(f"{test_pages.TITLE} 창을 고정 메뉴 처리해서 스크롤 캡처해줘")
            ch.send()
            state["sent"] = True
        elif not ch.busy and not ch.queue and app._ai_last:
            state["done"] = True
            app.root.after(500, app.root.destroy)
            return
        if time.time() - state["t0"] > 300:
            app.root.destroy()
            return
        app.root.after(300, tick)

    app.root.after(1500, tick)
    app.run()
    txt = ""
    try:
        txt = app.chat.text.get("1.0", "end")
    except Exception:
        pass
    print("chat:", " | ".join(x for x in txt.splitlines() if x.strip())[-400:], flush=True)
    path = app._ai_last
    expect("ai chat capture finished", state["done"] and path and os.path.isfile(path),
           f"{path}")
    if path and os.path.isfile(path):
        import shutil
        shutil.copy(path, f"{out}_ai.png")
        img = load(path)
        # 창 전체 영역 기준 배율(Retina=2)
        x, y, w, h = engine_test._find_chrome_window()
        scale = img.shape[1] / float(w)
        probs = test_pages.check(page, img, scale, log=lambda m: print(m, flush=True))
        expect("ai capture image lines/menu", not probs, " / ".join(probs))
        try:
            with open(os.environ["SC_LOG"], encoding="utf-8") as f:
                head = f.readline()
        except OSError:
            head = ""
        expect("ai used sticky option", "sticky=True" in head, head.strip()[:120])


def main():
    out = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") \
        else os.path.join(HERE, "cli")
    page = "wp_tall"
    if "--page" in sys.argv:
        page = sys.argv[sys.argv.index("--page") + 1]
    proc, region = engine_test.start_chrome_page(page)
    if region is None:
        print("SKIP: Chrome not available")
        return 0
    print("chrome window:", region, flush=True)
    try:
        if "--ai" in sys.argv:
            ai_test(out, page)
        else:
            cli_tests(out, page)
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
    print("FAIL: " + ", ".join(PROBLEMS) if PROBLEMS else "ALL PASS", flush=True)
    return 1 if PROBLEMS else 0


if __name__ == "__main__":
    sys.exit(main())
