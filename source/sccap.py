# -*- coding: utf-8 -*-
"""
sccap — ScrollCapture 명령줄 도구(에이전트·스크립트용).

결과는 항상 JSON 한 줄(stdout). 성공: {"ok": true, ...} / 실패: {"ok": false, "error": {...}}
종료 코드: 0 성공, 1 기타 오류, 2 잘못된 인자, 3 대상 없음, 4 권한 없음, 5 취소, 6 다른 캡처 중, 7 스크롤 안 됨

  sccap windows [--filter 텍스트]
  sccap monitors                       (번호: 왼쪽 → 오른쪽)
  sccap doctor
  sccap shot   (--window W | --monitor N | --region x,y,w,h | --all) [--out 경로] [--format png|jpg] [--clipboard]
  sccap scroll (대상 동일) [--horizontal|--vertical] [--sticky|--no-sticky] [--from-current] [--speed 1] [--point x,y]
               [--max-height px] [--timeout 초] [--split px] [--out 경로] [--clipboard] [--log 파일]
  sccap crop 파일 (--box x,y,w,h | --top N --bottom N --left N --right N) [--out 경로]
  sccap info 파일
  sccap config list | get 이름 | set 이름 값     (앱 옵션 — API 키 등 비밀 값 제외)
  sccap update [--download | --install --yes]  (설치는 사용자 확인 후 --yes)
  sccap skill install [--dir 폴더] | sccap skill path | sccap skill show
  sccap version
"""

import os
import sys
import json
import time
import argparse


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _ArgError(message, self.format_usage())


class _ArgError(Exception):
    def __init__(self, message, usage=""):
        super().__init__(message)
        self.usage = usage.strip()


def _add_target(p):
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--window", "-w", help="window id, part of its title, or app name")
    g.add_argument("--monitor", "-m", type=int, help="monitor number (1, 2, ...)")
    g.add_argument("--region", "-r", help="screen region x,y,w,h")
    g.add_argument("--all", action="store_true", help="all monitors")
    p.add_argument("--content-only", action="store_true",
                   help="browser window: only the web page area (no tabs / address bar)")


def _add_save(p):
    p.add_argument("--out", "-o", help="output file (.png/.jpg) or folder")
    p.add_argument("--format", "-f", choices=["png", "jpg"])
    p.add_argument("--split", type=int, default=0, help="split into files of this height (px)")
    p.add_argument("--clipboard", "-c", action="store_true", help="also copy to clipboard")


def build_parser(prog="sccap"):
    ap = _Parser(prog=prog, description="ScrollCapture command line (JSON output)")
    ap.add_argument("--pretty", action="store_true", help="indented JSON")
    sub = ap.add_subparsers(dest="cmd", parser_class=_Parser)

    p = sub.add_parser("windows", help="list open windows")
    p.add_argument("--filter", help="only windows whose title/app contains this")
    sub.add_parser("monitors", help="list monitors")
    sub.add_parser("doctor", help="version, permissions and save folder")
    sub.add_parser("version", help="print version")

    p = sub.add_parser("shot", help="capture once (no scrolling)")
    _add_target(p)
    _add_save(p)

    p = sub.add_parser("scroll", help="scrolling capture")
    _add_target(p)
    _add_save(p)
    s = p.add_mutually_exclusive_group()
    s.add_argument("--sticky", dest="sticky", action="store_const", const=True,
                   default=None, help="handle fixed (sticky) menus/headers")
    s.add_argument("--no-sticky", dest="sticky", action="store_const", const=False)
    d = p.add_mutually_exclusive_group()
    d.add_argument("--horizontal", dest="horizontal", action="store_const", const=True,
                   default=None, help="scroll left -> right (default: app setting)")
    d.add_argument("--vertical", dest="horizontal", action="store_const", const=False,
                   help="scroll top -> bottom")
    p.add_argument("--from-current", action="store_true",
                   help="start from the current position (do not scroll to top)")
    p.add_argument("--speed", type=float, help="0.5 .. 3 (default: app setting)")
    p.add_argument("--point", help="x,y screen point inside the area to scroll")
    p.add_argument("--max-height", type=int, default=0, help="stop at this height (px)")
    p.add_argument("--timeout", type=float, default=300, help="seconds (default 300)")
    p.add_argument("--log", help="write a diagnostic log to this file")
    p.add_argument("--verbose", "-v", action="store_true", help="progress on stderr")

    p = sub.add_parser("crop", help="crop an image (saved as a new file)")
    p.add_argument("file")
    p.add_argument("--box", help="x,y,w,h in image pixels")
    for k in ("top", "bottom", "left", "right"):
        p.add_argument(f"--{k}", type=int, default=0, help=f"cut this many px from the {k}")
    p.add_argument("--out", "-o")
    p.add_argument("--format", "-f", choices=["png", "jpg"])

    p = sub.add_parser("info", help="image size")
    p.add_argument("file")

    p = sub.add_parser("config", help="app options (list / get NAME / set NAME VALUE)")
    p.add_argument("action", choices=["list", "get", "set"])
    p.add_argument("name", nargs="?")
    p.add_argument("value", nargs="?")

    p = sub.add_parser("update", help="check for a new version / download / install")
    p.add_argument("--download", action="store_true", help="download the installer")
    p.add_argument("--install", action="store_true",
                   help="download and install (needs --yes: ask the user first)")
    p.add_argument("--yes", action="store_true", help="the user confirmed the install")

    p = sub.add_parser("log", help="recent usage log entries")
    p.add_argument("--tail", type=int, default=20)

    p = sub.add_parser("skill", help="agent skill (SKILL.md) for Claude Code etc.")
    p.add_argument("action", choices=["install", "path", "show"])
    p.add_argument("--dir", help="skills folder (default ~/.claude/skills)")
    return ap


# ------------------------------------------------------------------
# 스킬
# ------------------------------------------------------------------
SKILL_NAME = "scroll-capture"


def skill_source():
    """번들된 SKILL.md 경로(설치본: 실행 파일 옆 resources, 개발: 저장소 skills/)."""
    cands = []
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        cands.append(os.path.join(base, "skills", SKILL_NAME, "SKILL.md"))
    here = os.path.dirname(os.path.abspath(__file__))
    cands.append(os.path.join(here, "..", "skills", SKILL_NAME, "SKILL.md"))
    for c in cands:
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


def cli_command():
    """에이전트가 실행할 명령(이 설치본 기준)."""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        if sys.platform == "darwin":
            return f'"{exe}" cli'
        d = os.path.dirname(exe)
        cand = os.path.join(d, "sccap.exe")
        return f'"{cand}"' if os.path.isfile(cand) else f'"{exe}" cli'
    return f'"{sys.executable}" "{os.path.abspath(__file__)}"'


def skill_text():
    src = skill_source()
    if not src:
        raise RuntimeError("SKILL.md not found in this installation")
    with open(src, encoding="utf-8") as f:
        text = f.read()
    return text.replace("{{SCCAP}}", cli_command())


def skill_install(dest_root=None):
    root = dest_root or os.path.join(os.path.expanduser("~"), ".claude", "skills")
    d = os.path.join(root, SKILL_NAME)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "SKILL.md")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(skill_text())
    return {"ok": True, "command": "skill install", "path": path}


# ------------------------------------------------------------------
def run(argv):
    ap = build_parser()
    args = ap.parse_args(argv)
    if not args.cmd:
        raise _ArgError("missing command", ap.format_usage())

    if args.cmd == "log":
        import usage_log
        return {"ok": True, "command": "log", "path": usage_log.log_path(),
                "entries": usage_log.tail(max(1, min(500, args.tail)))}
    if args.cmd == "skill":
        if args.action == "install":
            return skill_install(args.dir)
        if args.action == "path":
            return {"ok": True, "command": "skill path", "source": skill_source(),
                    "install_dir": os.path.join(args.dir or os.path.join(
                        os.path.expanduser("~"), ".claude", "skills"), SKILL_NAME)}
        return {"ok": True, "command": "skill show", "text": skill_text()}

    if args.cmd == "version":
        try:
            from version import __version__ as ver
        except Exception:
            ver = "dev"
        return {"ok": True, "command": "version", "version": ver}
    import capture_api as api            # (무거운 모듈은 필요할 때만)
    if args.cmd == "doctor":
        return api.doctor()
    if args.cmd == "config":
        if args.action == "list":
            return api.config_list()
        if not args.name:
            raise _ArgError("config get/set needs an option name")
        if args.action == "get":
            return api.config_get(args.name)
        if args.value is None:
            raise _ArgError("config set needs a value")
        return api.config_set(args.name, args.value)
    if args.cmd == "update":
        if args.install or args.download:
            return api.update(download=args.download, install=args.install, yes=args.yes)
        return api.update_check()[0]
    if args.cmd == "windows":
        r = api.list_windows()
        if args.filter:
            f = args.filter.lower()
            r["windows"] = [w for w in r["windows"]
                            if f in w["title"].lower() or f in w["app"].lower()]
        return r
    if args.cmd == "monitors":
        return api.list_monitors()
    if args.cmd in ("shot", "scroll"):
        target = {"window": args.window, "monitor": args.monitor,
                  "region": args.region, "all": args.all,
                  "content_only": args.content_only}
        if args.cmd == "shot":
            return api.shot(target, args.out, args.format, args.clipboard, args.split)
        cb = None
        if args.verbose:
            def cb(m):
                print(m, file=sys.stderr, flush=True)
        return api.scroll(target, args.out, args.format, args.clipboard, args.split,
                          sticky=args.sticky, from_current=args.from_current,
                          speed=args.speed, point=args.point,
                          max_height=args.max_height, timeout=args.timeout,
                          log=args.log, status_cb=cb, horizontal=args.horizontal)
    if args.cmd == "crop":
        trim = {k: getattr(args, k) for k in ("top", "bottom", "left", "right")}
        if not args.box and not any(trim.values()):
            raise _ArgError("crop needs --box or --top/--bottom/--left/--right")
        return api.crop(args.file, box=args.box, trim=None if args.box else trim,
                        out=args.out, fmt=args.format)
    if args.cmd == "info":
        return api.image_info(args.file)
    raise _ArgError(f"unknown command {args.cmd}")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pretty = "--pretty" in argv
    argv = [a for a in argv if a != "--pretty"]
    code = 0
    t0 = time.time()
    try:
        res = run(argv)
    except SystemExit as e:             # --help
        return int(e.code or 0)
    except _ArgError as e:
        res = {"ok": False, "error": {"code": "bad_args", "message": str(e),
                                      "usage": e.usage}}
        code = 2
    except Exception as e:
        try:
            import capture_api as api
            if isinstance(e, api.ApiError):
                res = e.to_dict()
                code = api.EXIT_CODES.get(e.code, 1)
            else:
                raise
        except ImportError:
            res = {"ok": False, "error": {"code": "internal", "message": str(e)}}
            code = 1
        except Exception:
            res = {"ok": False, "error": {"code": "internal",
                                          "message": f"{type(e).__name__}: {e}"}}
            code = 1
    if not argv or argv[0] not in ("log", "-h", "--help"):    # 사용 기록
        try:
            import usage_log
            err = res.get("error") or {}
            usage_log.log("cli", argv[0] if argv else "", args=argv[1:],
                          ok=bool(res.get("ok")), exit=code, error=err.get("code"),
                          message=err.get("message"), files=res.get("files"),
                          size=[res.get("width"), res.get("height")]
                          if res.get("width") else None,
                          elapsed=round(time.time() - t0, 2))
        except Exception:
            pass
    # 콘솔 코드 페이지와 무관하게 깨지지 않도록 ASCII JSON(\\uXXXX)
    out = json.dumps(res, ensure_ascii=True, indent=2 if pretty else None)
    try:
        sys.stdout.write(out + "\n")
        sys.stdout.flush()
    except Exception:
        pass
    return code


if __name__ == "__main__":
    sys.exit(main())
