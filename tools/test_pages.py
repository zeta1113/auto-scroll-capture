# -*- coding: utf-8 -*-
"""
엔진 시험용 웹페이지(실제 Chrome 에서 '창 전체' 캡처) + 결과 검사.

  python tools/engine_test.py out.png --page wp_tall [--opt-sticky]

페이지
  wp_tall   : WordPress 관리자형 — 고정 상단 바, 고정 어두운 왼쪽 배경, 화면보다 긴 메뉴
              (페이지와 함께 스크롤), 회색 여백 + 흰 상자 본문
  wp_short  : 위와 같고 메뉴가 짧아 고정(position: fixed)
  wp_pin    : 긴 메뉴가 함께 스크롤되다 끝이 화면 아래에 닿으면 그 자리에 고정(실제 WordPress 동작)
  inner     : 시작 위치 화면 가운데(와 중간)에 '안쪽 스크롤 상자'가 있는 페이지
  center    : 상단·좌·우가 고정이고 가운데 영역만 스크롤되는 앱형 페이지(본문 스크롤 없음)

본문 줄마다 '빨간 칸 + 흑백 8칸(줄 번호 2진수)', 메뉴 항목마다 '초록 칸 + 6칸(번호)',
안쪽 상자 줄마다 '파란 칸 + 8칸' 표식을 넣어 결과에서 빠짐·중복을 읽어 낸다.
"""

CELL = 20          # 본문 표식 한 칸(px)
MCELL = 12         # 메뉴 표식 한 칸(px)
SIDEBAR = 160      # WordPress 메뉴 폭
MARGIN = 20        # 메뉴와 본문 사이 회색 여백
N_MAIN = 110
TITLE = "ScrollCapture Engine Test"


def _bits(i, n=8):
    return [(i >> (n - 1 - k)) & 1 for k in range(n)]


def _line(i, start="r", text="abcdefghij"):
    cells = f'<i class="{start}"></i>' + "".join(
        '<i class="k"></i>' if b else '<i class="w"></i>' for b in _bits(i))
    return f'<div class="l">{cells}<span>{i:04d} ' + text * (i % 5 + 1) + "</span></div>"


_BASE_CSS = (
    "body{margin:0;font:14px Arial,sans-serif;color:#1d2327}"
    ".l{display:flex;height:28px;align-items:center;white-space:nowrap;overflow:hidden}"
    f".l i{{display:block;width:{CELL}px;height:24px;flex:none}}"
    ".r{background:#ff0000}.b{background:#0000ff}.k{background:#000}.w{background:#fff}"
    ".l span{margin-left:12px}"
)


def _wp(tall, pin=False):
    n_menu = 36 if tall else 14
    items = []
    for k in range(1, n_menu + 1):
        cells = '<i class="g"></i>' + "".join(
            '<i class="mw"></i>' if b else '<i class="mk"></i>' for b in _bits(k, 6))
        items.append(f'<div class="mi">{cells}<span>메뉴 {k:02d}</span></div>')
    body = []
    # 실제 글쓰기 화면처럼: 짧은 입력 상자들 + 화면보다 긴 상자(편집기 등)가 틈 없이 이어짐
    groups = [("plain", 6), ("box", 4), ("box", 4), ("box", 30), ("box", 26), ("plain", 6),
              ("box", 34)]
    i = 1
    for kind, n in groups:
        j1 = min(i + n, N_MAIN + 1)
        blk = "".join(_line(j) for j in range(i, j1))
        if kind == "box":                            # 흰 상자(테두리) 안의 줄
            body.append(f'<div class="box"><div class="bh">상자 제목 {i}</div>{blk}</div>')
        else:
            body.append(blk)
        i = j1
    pos = "absolute" if tall else "fixed"
    # WordPress 관리자 메뉴: 화면보다 길면 함께 스크롤되다가 메뉴 끝이 화면 아래에 닿으면
    # 그 자리에 고정(아래쪽 고정) — wp-admin common.js setPinMenu 와 같은 동작
    js = ("<script>(function(){var m=document.getElementById('menu');"
          "function f(){var h=m.offsetHeight,y=window.scrollY,v=window.innerHeight;"
          "if(y+v>32+h){m.style.position='fixed';m.style.top=(v-h)+'px';}"
          "else{m.style.position='absolute';m.style.top='32px';}}"
          "window.addEventListener('scroll',f);f();})();</script>") if pin else ""
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{TITLE}</title><style>"
        + _BASE_CSS +
        "html{background:#f0f0f1}"
        "#bar{position:fixed;top:0;left:0;right:0;height:32px;background:#1d2327;"
        "color:#ddd;line-height:32px;padding-left:12px;z-index:10}"
        f"#back{{position:fixed;top:0;bottom:-120px;left:0;width:{SIDEBAR}px;"
        "background:#1d2327;z-index:1}"
        f"#menu{{position:{pos};top:32px;left:0;width:{SIDEBAR}px;z-index:2}}"
        ".mi{display:flex;align-items:center;height:34px;color:#f0f0f1}"
        f".mi i{{display:block;width:{MCELL}px;height:14px;flex:none}}"
        ".g{background:#00c000;margin-left:8px}.mw{background:#fff}.mk{background:#646970}"
        ".mi span{margin-left:6px;font-size:12px}"
        f"#wpc{{margin-left:{SIDEBAR}px;padding:44px 300px 60px {MARGIN}px}}"
        ".box{background:#fff;border:1px solid #c3c4c7;margin:14px 0;padding:0 0 8px 10px}"
        ".bh{height:36px;line-height:36px;font-weight:bold}"
        "</style></head><body><div id='bar'>내 사이트 · 새로 추가</div><div id='back'></div>"
        f"<div id='menu'>{''.join(items)}</div><div id='wpc'><h2>새 글 작성</h2>"
        + "".join(body) + "</div>" + js + "</body></html>")


def _inner():
    def box(n):
        rows = "".join(_line(k, "b", "inner") for k in range(1, n + 1))
        return (f"<div class='ib'>{rows}</div>")
    body = []
    for i in range(1, N_MAIN + 1):
        if i == 4 or i == 70:
            body.append(box(40))
        body.append(_line(i))
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{TITLE}</title><style>"
        + _BASE_CSS +
        "body{background:#fff;padding:10px 20px}"
        ".ib{height:420px;width:560px;overflow-y:auto;border:2px solid #888;"
        "margin:8px 0 8px 260px;background:#eef6ff}"
        "</style></head><body><h2>안쪽 스크롤 상자 시험</h2>"
        + "".join(body) + "<div style='height:60px'></div></body></html>")


def _center():
    nav = "".join(f"<div class='n'>탐색 {k}</div>" for k in range(1, 18))
    side = "".join(f"<div class='n'>정보 {k}</div>" for k in range(1, 12))
    rows = "".join(_line(i) for i in range(1, N_MAIN + 1))
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{TITLE}</title><style>"
        + _BASE_CSS +
        "html,body{height:100%;overflow:hidden;background:#fafafa}"
        "#hd{position:fixed;top:0;left:0;right:0;height:56px;background:#24292f;color:#fff;"
        "line-height:56px;padding-left:16px}"
        "#nav{position:fixed;top:56px;bottom:0;left:0;width:240px;background:#f3f4f6;"
        "border-right:1px solid #ddd}"
        "#side{position:fixed;top:56px;bottom:0;right:0;width:240px;background:#f3f4f6;"
        "border-left:1px solid #ddd}"
        ".n{height:30px;line-height:30px;padding-left:14px;color:#333}"
        "#main{position:fixed;top:56px;bottom:0;left:241px;right:241px;overflow-y:auto;"
        "background:#fff;padding-left:16px}"
        "</style></head><body><div id='hd'>앱 머리글</div>"
        f"<div id='nav'>{nav}</div><div id='side'>{side}</div>"
        f"<div id='main'><h2>가운데만 스크롤</h2>{rows}<div style='height:40px'></div></div>"
        "</body></html>")


PAGES = {"wp_tall": lambda: _wp(True), "wp_short": lambda: _wp(False),
         "wp_pin": lambda: _wp(True, pin=True),
         "inner": _inner, "center": _center}


# ------------------------------------------------------------------
# 결과 검사
# ------------------------------------------------------------------
def _decode(img, cell, start, nbits, x_lo=0, x_hi=None, on=None, off=None, dark_left=False):
    """행마다 start 색 칸 + nbits 칸 표식을 읽어 (번호 순서, 번호별 행 수, 첫 칸 x 최솟값)."""
    import numpy as np
    H, W = img.shape[:2]
    x_hi = W if x_hi is None else x_hi
    b, g, r = (img[:, x_lo:x_hi, k].astype(int) for k in range(3))
    m = start(b, g, r)
    seq, counts, rows_of, xs0 = [], {}, {}, []
    for y in range(H):
        xs = np.flatnonzero(m[y])
        if xs.size < cell * 0.5:
            continue
        x0 = xs[0]
        if dark_left and (x0 < 4 or int(img[y, x_lo + x0 - 4].max()) > 90):
            continue                         # 메뉴 칸은 어두운 메뉴 배경 위(창 단추 등 제외)
        val, ok = 0, True
        for k in range(nbits):
            x = int(x0 + cell * (k + 1) + cell / 2)
            if x >= x_hi - x_lo:
                ok = False
                break
            v = (r[y, x] + g[y, x] + b[y, x]) / 3.0
            if on(v):
                bit = 1
            elif off(v):
                bit = 0
            else:
                ok = False
                break
            val = val * 2 + bit
        if not ok or val == 0:
            continue
        counts[val] = counts.get(val, 0) + 1
        rows_of.setdefault(val, []).append(y)
        xs0.append(int(x0 + x_lo))
        if not seq or seq[-1] != val:
            seq.append(val)
    # 줄 시작 x: 여러 행에서 반복되는 위치 중 가장 왼쪽(창 단추 등 우연한 칸 하나에 휘둘리지 않게)
    xmin = None
    if xs0:
        vals, cnt = np.unique(np.array(xs0), return_counts=True)
        ok = vals[cnt >= cell * 2]               # 줄 두 개 이상(창 단추 같은 작은 칸 제외)
        xmin = int(ok.min()) if ok.size else int(vals[np.argmax(cnt)])
    return seq, counts, xmin, rows_of


def _seq_problems(name, seq, counts, expect_n):
    exp = list(range(1, expect_n + 1))
    out = []
    seq = [v for v in seq if 1 <= v <= expect_n]        # 범위 밖(창 단추 등 우연한 표식) 무시
    counts = {k: c for k, c in counts.items() if 1 <= k <= expect_n}
    if not seq:
        return [f"{name}: no markers"]
    if seq != exp:
        seen = set()
        dups = sorted({v for v in seq if v in seen or seen.add(v)})
        missing = sorted(set(exp) - set(seq))
        out.append(f"{name}: missing={missing[:10]} dups={dups[:10]}")
    med = sorted(counts.values())[len(counts) // 2]
    thin = [v for v, c in counts.items() if c < med * 0.6 and v not in (1, expect_n)]
    if thin:
        out.append(f"{name}: partly lost {sorted(thin)[:10]}")
    return out


def check(page, img, scale, log=print):
    """페이지별 검사 — 문제 목록(비면 통과)."""
    import numpy as np
    cell = CELL * scale
    red = lambda b, g, r: (r > 170) & (g < 100) & (b < 100)            # noqa: E731
    blue = lambda b, g, r: (b > 170) & (g < 100) & (r < 100)           # noqa: E731
    seq, counts, xmin, _ = _decode(img, cell, red, 8, on=lambda v: v < 90,
                                   off=lambda v: v > 165)
    if xmin is not None:     # 본문 시작 위치부터만 다시 읽기(창 도구 막대 등 바깥의 빨간 칸 제외)
        seq, counts, _x, _r = _decode(img, cell, red, 8, x_lo=max(0, xmin - int(4 * scale)),
                                      on=lambda v: v < 90, off=lambda v: v > 165)
    probs = _seq_problems("main", seq, counts, N_MAIN)
    log(f"main lines: {len(seq)} ({seq[:1]}..{seq[-1:]})")
    if page.startswith("wp_") and xmin is not None:
        # 본문 첫 칸(여백 바로 뒤) 위치로 페이지 왼쪽 끝을 찾는다
        off = int(round(xmin - (SIDEBAR + MARGIN) * scale))
        green = lambda b, g, r: (g > 150) & (r < 90) & (b < 90)        # noqa: E731
        mseq, mcounts, _x, mrows = _decode(
            img, MCELL * scale, green, 6, x_lo=max(0, off), x_hi=off + int(SIDEBAR * scale),
            on=lambda v: v > 200, off=lambda v: v < 150, dark_left=True)
        n_menu = 14 if page == "wp_short" else 36
        probs += _seq_problems("menu", mseq, mcounts, n_menu)
        log(f"menu items: {len(mseq)} ({mseq[:1]}..{mseq[-1:]})")
        # 메뉴와 본문 사이 회색 여백이 끝까지 깨끗한지(반복 조각·어두운 덮개 없음)
        rws = _decode(img, cell, red, 8, on=lambda v: v < 90, off=lambda v: v > 165)[3]
        # 1번 줄 표식 위치부터(창 단추 등이 우연히 표식처럼 읽혀도 무시)
        def _start(rr):          # 표식 행들 중 가장 큰 연속 덩어리의 시작(창 단추 등 작은 덩어리 제외)
            rr = sorted(rr)
            best, cur = [rr[0]], [rr[0]]
            for y in rr[1:]:
                cur = cur + [y] if y - cur[-1] <= 2 else [y]
                if len(cur) > len(best):
                    best = cur
            return best[0]
        y0 = _start(rws[1]) if 1 in rws else min(min(v) for k, v in rws.items() if 1 <= k <= N_MAIN)
        y1 = img.shape[0] - int(70 * scale)
        x0m, x1m = off + int((SIDEBAR + 4) * scale), off + int((SIDEBAR + MARGIN - 4) * scale)
        mg = img[y0:y1, x0m:x1m].astype(int)
        bg = (np.abs(mg - np.array([241, 240, 240])).max(axis=2) < 14).mean(axis=1) > 0.9
        bad = int((~bg).sum())
        br = np.where(~bg)[0] + y0
        log(f"margin rows not page-bg: {bad} / {mg.shape[0]}"
            + (f" (rows {br[:3].tolist()}..{br[-3:].tolist()}, sample {mg[br[0] - y0, 0].tolist()})"
               if bad else ""))
        if bad > 6 * scale:
            probs.append(f"margin broken ({bad} rows)")
        # 메뉴 아래 왼쪽 띠는 어두운 배경이 끝까지
        if mrows:
            last_menu = max(max(v) for v in mrows.values()) + int(30 * scale)
            sb = img[last_menu:y1, off + int(4 * scale):off + int((SIDEBAR - 4) * scale)]
            sb = sb.astype(int)
            dark = (sb.max(axis=2) < 60).mean(axis=1) > 0.97
            nd = int((~dark).sum())
            log(f"sidebar rows below menu not dark: {nd} / {sb.shape[0]}")
            if nd > 6 * scale:
                probs.append(f"sidebar below menu not dark ({nd} rows)")
    if page == "inner":
        bseq, bcounts, _x, _r = _decode(img, cell, blue, 8, on=lambda v: v < 90,
                                        off=lambda v: v > 165)
        log(f"inner box lines: {bseq[:30]}")
        # 상자 두 개 모두 안쪽 스크롤 없이 1번 줄부터 이어진 번호여야 함
        runs, cur = [], []
        for v in bseq:
            if cur and v != cur[-1] + 1:
                runs.append(cur)
                cur = []
            cur.append(v)
        if cur:
            runs.append(cur)
        if len(runs) != 2 or any(r[0] != 1 for r in runs):
            probs.append(f"inner boxes scrolled/broken: runs={[(r[0], r[-1]) for r in runs]}")
    return probs
