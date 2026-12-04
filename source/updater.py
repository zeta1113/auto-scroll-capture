# -*- coding: utf-8 -*-
"""
GitHub 릴리즈 기반 업데이트 확인.
표준 라이브러리만 사용(urllib) — 추가 의존성 없음.

check_latest(repo, current_version) -> dict 또는 None
  repo            : "owner/name"
  current_version : "1.1.0"
  반환: {
    'tag': 'v1.2.0',
    'version': (1,2,0),
    'newer': True/False,
    'download_url': 설치 파일(.exe / macOS .dmg) 직접 다운로드 URL(있으면),
    'html_url': 릴리즈 페이지 URL,
    'notes': 릴리즈 노트(본문),
  }
"""

import re
import ssl
import sys
import json
import platform
import urllib.request


def parse_version(s):
    s = (s or "").strip().lstrip("vV")
    nums = re.findall(r"\d+", s)[:3]
    nums = [int(x) for x in nums]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def _asset_matches(name):
    """현재 OS/CPU 에 맞는 설치 파일인지 (Windows: .exe, macOS: 아키텍처별 .dmg)."""
    if sys.platform == "darwin":
        arch = platform.machine().lower()          # arm64 / x86_64
        return name.endswith(".dmg") and arch in name
    return name.endswith(".exe")


last_error = ""   # 마지막 확인 실패 이유


def ssl_context():
    """HTTPS 인증서 검증용 컨텍스트.
    macOS 앱에 포함된 python.org Python 은 시스템 인증서를 읽지 못하므로
    함께 묶은 certifi 인증서 묶음을 사용한다(없으면 기본값)."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def check_latest(repo, current_version, timeout=6):
    if not repo or "/" not in repo:
        return None
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "ScrollCapture-Updater",
    })
    global last_error
    last_error = ""
    try:
        with urllib.request.urlopen(req, timeout=timeout,
                                    context=ssl_context()) as r:
            data = json.load(r)
    except Exception as e:
        last_error = f"{type(e).__name__}: {e}"[:200]   # 실패 이유(안내창 표시용)
        return None

    tag = data.get("tag_name") or data.get("name") or ""
    latest = parse_version(tag)
    cur = parse_version(current_version)

    download_url = None
    asset = {}
    for a in data.get("assets", []) or []:
        name = (a.get("name") or "").lower()
        if _asset_matches(name):
            download_url = a.get("browser_download_url")
            asset = a
            break

    return {
        "tag": tag,
        "version": latest,
        "newer": latest > cur,
        "download_url": download_url,
        "asset_name": asset.get("name"),
        "asset_size": asset.get("size"),
        "asset_digest": asset.get("digest"),     # "sha256:..." (GitHub 제공 시)
        "html_url": data.get("html_url"),
        "notes": data.get("body") or "",
    }


# ------------------------------------------------------------------
# 내려받기 · 설치(자동 업데이트)
# ------------------------------------------------------------------
import os
import hashlib
import tempfile
import subprocess


class UpdateError(Exception):
    pass


def download(info, progress_cb=None, cancel=None, dest_dir=None, timeout=30):
    """새 버전 설치 파일을 임시 폴더로 내려받아 경로를 돌려준다.
    크기와(제공되면) SHA-256 을 확인한다. progress_cb(받은 바이트, 전체 바이트)."""
    url = (info or {}).get("download_url")
    if not url:
        raise UpdateError("no installer for this platform in the latest release")
    name = os.path.basename(info.get("asset_name") or url.split("/")[-1])
    d = dest_dir or os.path.join(tempfile.gettempdir(), "ScrollCapture_update")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name)
    want = int(info.get("asset_size") or 0)
    digest = (info.get("asset_digest") or "")
    if os.path.isfile(path) and want and os.path.getsize(path) == want and _sha_ok(path, digest):
        return path                                    # 이미 받아 둠
    req = urllib.request.Request(url, headers={"User-Agent": "ScrollCapture-Updater"})
    tmp = path + ".part"
    h = hashlib.sha256()
    got = 0
    with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r, \
            open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or want or 0)
        while True:
            if cancel is not None and cancel.is_set():
                raise UpdateError("cancelled")
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if progress_cb:
                progress_cb(got, total)
    if want and got != want:
        os.remove(tmp)
        raise UpdateError(f"size mismatch ({got} != {want})")
    if digest.startswith("sha256:") and h.hexdigest() != digest.split(":", 1)[1].lower():
        os.remove(tmp)
        raise UpdateError("checksum mismatch")
    os.replace(tmp, path)
    return path


def _sha_ok(path, digest):
    if not digest.startswith("sha256:"):
        return True
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest() == digest.split(":", 1)[1].lower()


def install(path, wait_pid=None):
    """내려받은 설치 파일 실행 → 호출한 쪽은 곧바로 종료해야 한다.
    Windows: 설치 프로그램을 조용히(/SILENT) 실행 — Windows 의 관리자 승인 창은 사용자가
             직접 확인해야 진행된다(몰래 권한을 얻지 않음). 설치가 끝나면 앱을 다시 실행.
    macOS  : 앱이 끝나기를 기다린 뒤 DMG 의 앱으로 /Applications 의 앱을 바꾸고 다시 실행."""
    if sys.platform == "darwin":
        return _install_mac(path, wait_pid or os.getpid())
    import ctypes
    params = "/SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS"
    r = ctypes.windll.shell32.ShellExecuteW(None, "open", path, params, None, 1)
    if r <= 32:
        raise UpdateError(f"could not start installer (code {r})")
    return True


def _app_bundle():
    exe = sys.executable
    i = exe.find(".app/")
    return exe[:i + 4] if i > 0 else "/Applications/ScrollCapture.app"


def _install_mac(dmg, wait_pid):
    app = _app_bundle()
    script = os.path.join(tempfile.gettempdir(), "scrollcapture_update.sh")
    with open(script, "w") as f:
        f.write(f"""#!/bin/bash
# ScrollCapture 업데이트: 앱 종료를 기다렸다가 새 앱으로 바꾸고 다시 실행
while kill -0 {int(wait_pid)} 2>/dev/null; do sleep 0.5; done
pkill -x ScrollCapture 2>/dev/null; sleep 1
MNT=$(mktemp -d /tmp/scupd.XXXX)
hdiutil attach -nobrowse -quiet -mountpoint "$MNT" "{dmg}" || exit 1
SRC=$(ls -d "$MNT"/*.app | head -1)
DEST="{app}"
rm -rf "$DEST.new" && ditto "$SRC" "$DEST.new" && rm -rf "$DEST" && mv "$DEST.new" "$DEST"
hdiutil detach -quiet "$MNT"
xattr -dr com.apple.quarantine "$DEST" 2>/dev/null
open "$DEST"
""")
    os.chmod(script, 0o755)
    subprocess.Popen(["/bin/bash", script], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True
