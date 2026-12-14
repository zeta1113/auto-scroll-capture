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

    # 브라우저 페이지 영역만(탭·주소창 제외) — Windows 만(Chromium 페이지 자식 창)
    if not IS_MAC:
        code, r = sccap("shot", "--window", wid, "--content-only", "--out", f"{out}_content.png")
        ok = code == 0 and r.get("ok")
        win_h = wins[0]["h"]
        expect("shot --content-only", ok and 0 < r.get("height", 0) < win_h - 40,
               f"height {r.get('height')} window {win_h} {r.get('error')}")

    # 최대 높이(고정 메뉴 처리 끔/켬)
    for extra in ([], ["--sticky"]):
        tag = "maxh" + ("_sticky" if extra else "")
        mh = f"{out}_{tag}.png"
        code, r = sccap("scroll", "--window", wid, "--max-height", "1500", "--out", mh,
                        "--log", f"{out}_{tag}_log.txt", *extra)
        expect(f"scroll --max-height {' '.join(extra)}".strip(),
               code == 0 and 1400 <= r.get("height", 0) <= 1500
               and "cut at max_height" in " ".join(r.get("warnings", [])),
               str({k: r.get(k) for k in ("height", "warnings", "elapsed", "error")}))
        if code == 0 and os.path.isfile(mh):
            img = load(mh)
            scale = img.shape[1] / float(r["region"][2])
            logs = []
            test_pages.check(page, img, scale, log=logs.append)
            # 잘린 결과: 줄 1번부터 빠짐 없이 이어져야 한다(뒤쪽만 없음)
            import re
            m = next((re.search(r"main lines: (\d+) \(\[(\d+)\]\.\.\[(\d+)\]\)", x)
                      for x in logs if x.startswith("main lines")), None)
            ok = bool(m) and m.group(2) == "1" and m.group(1) == m.group(3)
            expect(f"{tag} image lines continuous from 1", ok,
                   m.group(0) if m else "no lines")

    # 오류 코드
    code, r = sccap("scroll", "--window", "no-such-window-xyz")
    expect("error window_not_found", code == 3 and
           r.get("error", {}).get("code") == "window_not_found", f"exit {code}")
    code, r = sccap("scroll")
    expect("error bad_args", code == 2 and r.get("error", {}).get("code") == "bad_args",
           f"exit {code}")
    # 옵션 API(비밀 값 제외) / 업데이트 확인
    code, r = sccap("config", "get", "sticky")
    old = r.get("value")
    code2, r2 = sccap("config", "set", "sticky", "off" if old else "on")
    sccap("config", "set", "sticky", "on" if old else "off")
    expect("config get/set", code == 0 and code2 == 0 and r2.get("value") == (not old),
           f"{old} -> {r2.get('value')}")
    code, r = sccap("config", "set", "api_key", "x")
    expect("config refuses unknown/secret option", code == 2)
    code, r = sccap("update")
    if (r.get("error") or {}).get("code") == "network":     # GitHub API 한도 등(코드 문제 아님)
        print("SKIP update check (network: " + str(r["error"].get("hint"))[:120] + ")")
    else:
        expect("update check", code == 0 and "newer" in r,
               str({k: r.get(k) for k in ("current", "latest", "newer", "error")}))
    code, r = sccap("skill", "show")
    expect("skill show", code == 0 and "scroll-capture" in r.get("text", "")
           and "{{SCCAP}}" not in r.get("text", ""))

    # 가로 스크롤 캡처(--horizontal): 넓은 시험 페이지를 왼쪽→오른쪽으로 → 열 표식 검사
    hproc, hreg = engine_test.start_chrome(horizontal=True)
    if hreg is None:
        print("SKIP horizontal (Chrome not available)")
        return
    try:
        hp = f"{out}_horizontal.png"
        code, r = sccap("scroll", "--region", ",".join(str(v) for v in hreg), "--horizontal",
                        "--out", hp, "--log", f"{out}_horizontal_log.txt")
        print("horizontal:", json.dumps({k: v for k, v in r.items() if k != "methods"})[:400],
              flush=True)
        ok = code == 0 and r.get("ok") and os.path.isfile(hp)
        expect("scroll --horizontal", ok and r.get("direction") == "horizontal"
               and r.get("width", 0) > hreg[2] * 3, f"exit {code} {r.get('error')}")
        if ok:
            import numpy as np
            img = load(hp)
            t = np.ascontiguousarray(img.transpose(1, 0, 2))
            scale = t.shape[1] / float(hreg[3])
            probs, seq, bar_rows = engine_test.check_lines(t, engine_test.CELL * scale)
            print(f"horizontal columns: {len(seq)} ({seq[:1]}..{seq[-1:]}) "
                  f"sticky bar cols={bar_rows}", flush=True)
            if bar_rows > 40 * scale:
                probs.append(f"sticky bar repeated ({bar_rows} cols)")
            expect("horizontal image columns 1..N", not probs, " / ".join(probs))
    finally:
        try:
            hproc.kill()
        except Exception:
            pass


def _restore(path, text):
    try:
        if text is None:
            os.remove(path)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
    except OSError:
        pass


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
    try:                                  # 끝나면 원래 설정으로(다음 시험에 영향 없게)
        with open(cfgp, encoding="utf-8") as f:
            saved_cfg = f.read()
    except OSError:
        saved_cfg = None
    import atexit
    atexit.register(lambda: _restore(cfgp, saved_cfg))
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
        scale = max(1, round(img.shape[1] / float(w)))      # Windows 1, Retina 2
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
