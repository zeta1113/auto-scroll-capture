# -*- coding: utf-8 -*-
"""
AI 어시스턴트 백엔드(화면 없음): 자연어 → 캡처 동작(JSON) 계획.

연결 방식
  - API   : Anthropic(Claude, 공식 SDK) / OpenAI / Google Gemini — API 키 사용
  - 구독  : 이 PC 에 설치·로그인된 AI 명령줄 도구(Claude Code, Codex, Gemini CLI,
            GitHub Copilot CLI, Cursor CLI)를 그대로 사용(추가 비용·키 없음)
비밀 값(API 키)은 평문으로 저장하지 않는다.
  - Windows: DPAPI(현재 사용자 계정으로 암호화) → ai_secrets.bin
  - macOS  : 키체인에 둔 무작위 키로 암호화(HMAC-SHA256 스트림 + 무결성 태그) → ai_secrets.bin
AI 는 정해진 동작(JSON)만 돌려주고, 실제 실행은 앱이 검사한 뒤 한다(AI 가 명령을 직접 실행하지 않음).
"""

import os
import sys
import json
import time
import hmac
import shutil
import hashlib
import tempfile
import subprocess
import threading
import urllib.request
import urllib.error

IS_MAC = sys.platform == "darwin"

# ------------------------------------------------------------------
# 제공자 목록
# ------------------------------------------------------------------
API_PROVIDERS = {
    "anthropic": {"name": "Claude (Anthropic)",
                  "models": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
                  "key_url": "https://platform.claude.com/settings/keys"},
    "openai": {"name": "ChatGPT (OpenAI)",
               "models": ["gpt-5-mini", "gpt-5", "gpt-4.1-mini"],
               "key_url": "https://platform.openai.com/api-keys"},
    "gemini": {"name": "Gemini (Google)",
               "models": ["gemini-2.5-flash", "gemini-2.5-pro"],
               "key_url": "https://aistudio.google.com/apikey"},
    # 커스텀: OpenAI 호환 엔드포인트(Ollama · LM Studio · vLLM · OpenRouter 등). 키는 선택
    "custom": {"name": "Custom (OpenAI compatible)", "models": [], "key_url": None,
               "custom": True},
}


def custom_urls(url):
    """커스텀 엔드포인트 주소 → (채팅 주소, 모델 목록 주소).
    'http://localhost:11434/v1' 처럼 기본 주소나 '.../chat/completions' 전체 주소 모두 받는다."""
    u = (url or "").strip().rstrip("/")
    if not u.lower().startswith(("http://", "https://")):
        raise AIError("endpoint URL must start with http:// or https://", "not_configured")
    if u.endswith("/chat/completions"):
        base = u[:-len("/chat/completions")]
        return u, base + "/models"
    return u + "/chat/completions", u + "/models"


def _custom_headers(key):
    return {"Authorization": f"Bearer {key}"} if key else {}

# 구독형: 대표 AI 5종(설치된 명령줄 도구를 로그인 상태 그대로 사용)
SUB_PROVIDERS = {
    "claude": {"name": "Claude Code (Claude Pro/Max)", "exe": ["claude"],
               "models": ["sonnet", "opus", "haiku", "claude-opus-5-5",
                          "claude-sonnet-5-5", "claude-haiku-5-5"],
               "login": "claude  →  /login",
               "help": "https://code.claude.com/docs/en/quickstart"},
    "codex": {"name": "Codex CLI (ChatGPT Plus/Pro)", "exe": ["codex"],
              "models": ["gpt-5", "gpt-5-codex", "gpt-5-mini"],
              "login": "codex login",
              "help": "https://developers.openai.com/codex/cli"},
    "gemini": {"name": "Gemini CLI (Google)", "exe": ["gemini"],
               "models": ["gemini-2.5-pro", "gemini-2.5-flash"],
               "login": "gemini  →  Login with Google",
               "help": "https://geminicli.com/docs/"},
    "copilot": {"name": "GitHub Copilot CLI", "exe": ["copilot"],
                "models": ["claude-sonnet-4.5", "gpt-5"],
                "login": "copilot  →  /login",
                "help": "https://docs.github.com/copilot/how-tos/copilot-cli"},
    "cursor": {"name": "Cursor CLI (Cursor Pro)", "exe": ["cursor-agent"],
               "models": ["auto", "sonnet-4.5", "gpt-5"],
               "login": "cursor-agent login",
               "help": "https://cursor.com/docs/cli/overview"},
}

# 설정(settings.json 의 "ai"): 여러 AI 연결(프로필)을 등록하고 하나를 골라 쓴다.
#   {"enabled": bool, "active": "p1",
#    "profiles": [{"id": "p1", "name": "...", "mode": "api"|"sub",
#                  "provider": "anthropic"|"openai"|"gemini" 또는 구독 키, "model": "..."}]}
# API 키는 프로필 id 별로 ai_secrets.bin 에 암호화 저장(settings.json 에는 없음).
DEFAULT_AI_CFG = {"enabled": False, "active": None, "profiles": []}


def ai_cfg(cfg):
    d = dict(DEFAULT_AI_CFG)
    d.update(cfg.get("ai") or {})
    d["profiles"] = [dict(p) for p in (d.get("profiles") or []) if isinstance(p, dict)]
    return d


def profile_label(p):
    if p.get("mode") == "sub":
        kind = SUB_PROVIDERS.get(p.get("provider"), {}).get("name", "?")
    else:
        kind = API_PROVIDERS.get(p.get("provider"), {}).get("name", "?")
    name = (p.get("name") or "").strip()
    return name or kind.split(" (")[0]


def new_profile_id(profiles):
    n = 1
    ids = {p.get("id") for p in profiles}
    while f"p{n}" in ids:
        n += 1
    return f"p{n}"


def active_profile(cfg):
    a = ai_cfg(cfg)
    for p in a["profiles"]:
        if p.get("id") == a.get("active"):
            return p
    return a["profiles"][0] if a["profiles"] else None


# ------------------------------------------------------------------
# 비밀 값 저장(평문 금지)
# ------------------------------------------------------------------
def _secrets_path():
    if IS_MAC:
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "ScrollCapture")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "ai_secrets.bin")


if not IS_MAC:
    import ctypes
    from ctypes import wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _blob(data):
        buf = ctypes.create_string_buffer(data, len(data))
        return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    _ENTROPY = b"ScrollCapture.ai.v1"

    def _protect(data):
        inp, _b1 = _blob(data)
        ent, _b2 = _blob(_ENTROPY)
        out = _BLOB()
        if not ctypes.windll.crypt32.CryptProtectData(
                ctypes.byref(inp), "ScrollCapture", ctypes.byref(ent), None, None,
                0x1, ctypes.byref(out)):               # UI_FORBIDDEN
            raise OSError("CryptProtectData failed")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(out.pbData)

    def _unprotect(data):
        inp, _b1 = _blob(data)
        ent, _b2 = _blob(_ENTROPY)
        out = _BLOB()
        if not ctypes.windll.crypt32.CryptUnprotectData(
                ctypes.byref(inp), None, ctypes.byref(ent), None, None,
                0x1, ctypes.byref(out)):
            raise OSError("CryptUnprotectData failed")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(out.pbData)
else:
    _KC_SERVICE = "ScrollCapture AI"
    _KC_ACCOUNT = "secrets-key"

    def _master_key():
        """키체인의 무작위 32바이트 키(없으면 만든다)."""
        try:
            r = subprocess.run(["security", "find-generic-password", "-s", _KC_SERVICE,
                                "-a", _KC_ACCOUNT, "-w"], capture_output=True,
                               text=True, timeout=10)
            if r.returncode == 0 and len(r.stdout.strip()) == 64:
                return bytes.fromhex(r.stdout.strip())
        except Exception:
            pass
        key = os.urandom(32)
        r = subprocess.run(["security", "add-generic-password", "-U", "-s", _KC_SERVICE,
                            "-a", _KC_ACCOUNT, "-w", key.hex()],
                           capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            raise OSError("keychain: " + (r.stderr or "").strip())
        return key

    def _stream(key, nonce, n):
        out = bytearray()
        i = 0
        while len(out) < n:
            out += hmac.new(key, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest()
            i += 1
        return bytes(out[:n])

    def _protect(data):
        mk = _master_key()
        ek = hmac.new(mk, b"enc", hashlib.sha256).digest()
        ak = hmac.new(mk, b"auth", hashlib.sha256).digest()
        nonce = os.urandom(16)
        ct = bytes(a ^ b for a, b in zip(data, _stream(ek, nonce, len(data))))
        tag = hmac.new(ak, nonce + ct, hashlib.sha256).digest()
        return b"SCK1" + nonce + tag + ct

    def _unprotect(blob):
        if blob[:4] != b"SCK1":
            raise OSError("bad secrets file")
        mk = _master_key()
        ek = hmac.new(mk, b"enc", hashlib.sha256).digest()
        ak = hmac.new(mk, b"auth", hashlib.sha256).digest()
        nonce, tag, ct = blob[4:20], blob[20:52], blob[52:]
        if not hmac.compare_digest(tag, hmac.new(ak, nonce + ct, hashlib.sha256).digest()):
            raise OSError("secrets file was modified")
        return bytes(a ^ b for a, b in zip(ct, _stream(ek, nonce, len(ct))))


def load_secrets():
    try:
        with open(_secrets_path(), "rb") as f:
            blob = f.read()
        return json.loads(_unprotect(blob).decode("utf-8"))
    except FileNotFoundError:
        return {}
    except Exception:
        return {}


def save_secrets(d):
    blob = _protect(json.dumps(d).encode("utf-8"))
    tmp = _secrets_path() + ".tmp"
    with open(tmp, "wb") as f:
        f.write(blob)
    os.replace(tmp, _secrets_path())


def get_api_key(profile_id):
    """프로필 id 의 API 키(없으면 '')."""
    return (load_secrets().get("api_keys") or {}).get(profile_id) or ""


def set_api_key(profile_id, key):
    """키 저장(빈 값이면 삭제)."""
    d = load_secrets()
    keys = d.setdefault("api_keys", {})
    if key:
        keys[profile_id] = key
    else:
        keys.pop(profile_id, None)
    save_secrets(d)


def prune_keys(profile_ids):
    """삭제된 프로필의 키를 지운다."""
    d = load_secrets()
    keys = d.get("api_keys") or {}
    gone = [k for k in keys if k not in set(profile_ids)]
    if gone:
        for k in gone:
            keys.pop(k, None)
        save_secrets(d)


def mask_key(k):
    return (k[:4] + "…" + k[-4:]) if k and len(k) > 12 else ("•" * len(k or ""))


# ------------------------------------------------------------------
# 구독형: 설치된 명령줄 도구 찾기·실행
# ------------------------------------------------------------------
def _extra_dirs():
    h = os.path.expanduser("~")
    if IS_MAC:
        return [os.path.join(h, ".local", "bin"), "/opt/homebrew/bin", "/usr/local/bin",
                os.path.join(h, ".npm-global", "bin"), os.path.join(h, ".cursor", "bin")]
    ad = os.environ.get("APPDATA", "")
    la = os.environ.get("LOCALAPPDATA", "")
    return [os.path.join(h, ".local", "bin"), os.path.join(ad, "npm"),
            os.path.join(la, "Programs", "cursor-agent"),
            os.path.join(la, "cursor-agent"), os.path.join(h, ".cursor", "bin")]


def find_cli(provider):
    """설치된 실행 파일 경로(없으면 None)."""
    info = SUB_PROVIDERS[provider]
    for exe in info["exe"]:
        p = shutil.which(exe)
        if p:
            return p
        for d in _extra_dirs():
            for ext in ([""] if IS_MAC else [".exe", ".cmd", ".bat", ""]):
                c = os.path.join(d, exe + ext)
                if os.path.isfile(c):
                    return c
    return None


def _no_window():
    return {} if IS_MAC else {"creationflags": 0x08000000}   # CREATE_NO_WINDOW


class AIError(Exception):
    def __init__(self, message, kind="error", help_url=None):
        super().__init__(message)
        self.kind = kind            # not_configured / not_installed / auth / error
        self.help_url = help_url


def _run_cli(provider, prompt, timeout=180, model=None):
    exe = find_cli(provider)
    info = SUB_PROVIDERS[provider]
    if not exe:
        raise AIError(f"{info['name']} not installed", "not_installed", info["help"])
    work = tempfile.mkdtemp(prefix="sc_ai_")     # 빈 작업 폴더(파일 접근 범위 최소화)
    out_file = os.path.join(work, "answer.txt")
    stdin = prompt
    if provider == "claude":
        args = [exe, "-p", "--output-format", "text"]
    elif provider == "codex":
        args = [exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only",
                "--color", "never", "-o", out_file, "-"]
    elif provider == "gemini":
        args = [exe, "-p", "Follow the instructions given on standard input.",
                "--output-format", "json"]
    elif provider == "copilot":
        args = [exe, "-s"]
    else:   # cursor: 요청을 파일로 두고 읽게 한다(표준입력 미지원 대비)
        with open(os.path.join(work, "request.md"), "w", encoding="utf-8") as f:
            f.write(prompt)
        args = [exe, "-p", "--output-format", "text",
                "Read request.md in the current folder and answer exactly as it says."]
        stdin = ""
    model = (model or "").strip()
    if model and all(c.isalnum() or c in "-._:/" for c in model):   # 모델 지정(선택)
        if provider == "codex":
            args[2:2] = ["-m", model]          # codex exec -m <model> ...
        else:
            args[1:1] = ["-m" if provider == "gemini" else "--model", model]
    env = dict(os.environ)
    env.setdefault("NO_COLOR", "1")
    try:
        r = subprocess.run(args, input=stdin, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", cwd=work,
                           timeout=timeout, env=env, **_no_window())
    except subprocess.TimeoutExpired:
        raise AIError(f"{info['name']}: no answer in {timeout}s")
    except OSError as e:
        raise AIError(f"{info['name']}: {e}", "not_installed", info["help"])
    out = r.stdout or ""
    if provider == "codex" and os.path.isfile(out_file):
        with open(out_file, encoding="utf-8", errors="replace") as f:
            out = f.read()
    if provider == "gemini":
        try:
            out = json.loads(out).get("response", out)
        except Exception:
            pass
    shutil.rmtree(work, ignore_errors=True)
    if r.returncode != 0 or not out.strip():
        err = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()
        low = err.lower()
        kind = "auth" if any(k in low for k in (
            "login", "log in", "logged", "auth", "credential", "api key", "unauthorized",
            "401", "subscription", "sign in")) else "error"
        raise AIError(f"{info['name']}: {err[-600:] or 'exit ' + str(r.returncode)}",
                      kind, info["help"])
    return out


# ------------------------------------------------------------------
# API 호출
# ------------------------------------------------------------------
def _ssl_ctx():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _post_json(url, body, headers, timeout=90):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers=dict(headers, **{"Content-Type": "application/json"}),
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:600]
        kind = "auth" if e.code in (401, 403) else "error"
        raise AIError(f"HTTP {e.code}: {msg}", kind)
    except urllib.error.URLError as e:
        raise AIError(f"network: {e.reason}")


def _call_anthropic(key, model, system, messages, schema):
    try:
        import anthropic
    except ImportError:
        raise AIError("anthropic package missing")
    client = anthropic.Anthropic(api_key=key, timeout=120.0, max_retries=2)
    oc = {"format": {"type": "json_schema", "schema": schema}}
    if model in API_PROVIDERS["anthropic"]["models"]:
        oc["effort"] = "low"             # 짧은 명령 해석 — 빠르게
    try:
        try:
            resp = client.messages.create(model=model, max_tokens=16000, system=system,
                                          messages=messages, output_config=oc)
        except anthropic.BadRequestError:
            # 모델이 구조화 출력/effort 를 지원하지 않으면 프롬프트 지시만으로 다시
            resp = client.messages.create(model=model, max_tokens=16000, system=system,
                                          messages=messages)
    except anthropic.AuthenticationError:
        raise AIError("Claude API key is invalid", "auth",
                      API_PROVIDERS["anthropic"]["key_url"])
    except anthropic.PermissionDeniedError as e:
        raise AIError(f"Claude API: permission denied ({e.message})", "auth")
    except anthropic.NotFoundError:
        raise AIError(f"Claude API: model '{model}' not found")
    except anthropic.RateLimitError:
        raise AIError("Claude API: rate limited — try again shortly")
    except anthropic.APIStatusError as e:
        raise AIError(f"Claude API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        raise AIError("Claude API: network error")
    try:
        _LAST_USAGE.update(input_tokens=resp.usage.input_tokens,
                           output_tokens=resp.usage.output_tokens)
    except Exception:
        pass
    if resp.stop_reason == "refusal":
        return json.dumps({"reply": "", "refused": True, "actions": []})
    return next((b.text for b in resp.content if b.type == "text"), "")


def _call_openai(key, model, system, messages, schema):
    body = {"model": model,
            "messages": [{"role": "system", "content": system}] + messages,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "capture_plan", "strict": True,
                                                "schema": schema}}}
    r = _post_json("https://api.openai.com/v1/chat/completions", body,
                   {"Authorization": f"Bearer {key}"})
    try:
        u = r.get("usage") or {}
        _LAST_USAGE.update(input_tokens=u.get("prompt_tokens"),
                           output_tokens=u.get("completion_tokens"))
        return r["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError):
        raise AIError("OpenAI: unexpected response")


def _call_gemini(key, model, system, messages, schema):
    contents = [{"role": "model" if m["role"] == "assistant" else "user",
                 "parts": [{"text": m["content"]}]} for m in messages]
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "generationConfig": {"responseMimeType": "application/json"}}
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           f"{model}:generateContent")
    r = _post_json(url, body, {"x-goog-api-key": key})
    try:
        u = r.get("usageMetadata") or {}
        _LAST_USAGE.update(input_tokens=u.get("promptTokenCount"),
                           output_tokens=u.get("candidatesTokenCount"))
        return "".join(p.get("text", "") for p in
                       r["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError):
        raise AIError("Gemini: unexpected response")


def _call_custom(key, model, system, messages, schema, url):
    chat_url, _m = custom_urls(url)
    body = {"messages": [{"role": "system", "content": system}] + messages,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "capture_plan", "strict": True,
                                                "schema": schema}}}
    if model:
        body["model"] = model
    try:
        r = _post_json(chat_url, body, _custom_headers(key), timeout=180)
    except AIError as e:
        if e.kind == "auth" or "HTTP 4" not in str(e):
            raise
        # JSON 형식 지정을 지원하지 않는 서버: 형식 없이 다시(지시문이 JSON 을 요구함)
        body.pop("response_format", None)
        r = _post_json(chat_url, body, _custom_headers(key), timeout=180)
    try:
        u = r.get("usage") or {}
        _LAST_USAGE.update(input_tokens=u.get("prompt_tokens"),
                           output_tokens=u.get("completion_tokens"))
        return r["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise AIError("custom endpoint: unexpected response (OpenAI chat format expected)")


def fetch_models(prof, api_key=None):
    """선택한 연결에서 쓸 수 있는 모델 목록. API 는 제공자에게 물어보고,
    구독형은 알려진 후보(명령줄 도구 기본값은 빈 값)."""
    prov = prof.get("provider")
    if prof.get("mode") == "sub":
        return list(SUB_PROVIDERS.get(prov, {}).get("models", []))
    if prov == "custom":
        _c, murl = custom_urls(prof.get("url"))
        key = api_key or get_api_key(prof.get("id"))
        r = _get_json(murl, _custom_headers(key))
        data = r.get("data") or r.get("models") or []
        return sorted({(m.get("id") or m.get("name") or "") for m in data
                       if isinstance(m, dict)} - {""})
    key = api_key or get_api_key(prof.get("id"))
    if not key:
        raise AIError("API key is not set", "not_configured")
    if prov == "anthropic":
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=key, timeout=30.0)
            return [m.id for m in client.models.list()]
        except ImportError:
            raise AIError("anthropic package missing")
        except Exception as e:
            raise AIError(f"Claude API: {e}", "auth" if "401" in str(e) else "error")
    if prov == "openai":
        r = _get_json("https://api.openai.com/v1/models", {"Authorization": f"Bearer {key}"})
        ids = sorted(m["id"] for m in r.get("data", []))
        return [i for i in ids if i.startswith(("gpt", "o1", "o3", "o4", "chatgpt"))] or ids
    if prov == "gemini":
        r = _get_json("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                      {"x-goog-api-key": key})
        return [m["name"].split("/", 1)[-1] for m in r.get("models", [])
                if "generateContent" in (m.get("supportedGenerationMethods") or [])]
    return []


def _get_json(url, headers, timeout=30):
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise AIError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}",
                      "auth" if e.code in (401, 403) else "error")
    except urllib.error.URLError as e:
        raise AIError(f"network: {e.reason}")


# ------------------------------------------------------------------
# 계획(자연어 → 동작)
# ------------------------------------------------------------------
CMDS = ["scroll", "shot", "pick", "choose", "list_windows", "list_monitors", "crop",
        "open", "open_folder", "copy", "update", "set_option",
        "schedule_list", "schedule_add", "schedule_update", "schedule_start", "schedule_stop"]
SCHEDULE_KEYS = ("name", "every", "at", "weekdays", "once", "dir", "pattern")


def _nul(t):
    return {"type": [t, "null"]}


ACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "cmd": {"type": "string", "enum": CMDS},
        "window": _nul("string"),
        "monitor": _nul("integer"),
        "all": _nul("boolean"),
        "region": {"type": ["array", "null"], "items": {"type": "integer"}},
        "choices": {"type": ["array", "null"], "items": {"type": "string"}},
        "content_only": _nul("boolean"),
        "option": _nul("string"),
        "value": _nul("string"),
        "pick": _nul("string"),
        "scroll": _nul("boolean"),
        "sticky": _nul("boolean"),
        "from_current": _nul("boolean"),
        "horizontal": _nul("boolean"),
        "speed": _nul("number"),
        "max_height": _nul("integer"),
        "file": _nul("string"),
        "box": {"type": ["array", "null"], "items": {"type": "integer"}},
        "trim_top": _nul("integer"),
        "trim_bottom": _nul("integer"),
        "trim_left": _nul("integer"),
        "trim_right": _nul("integer"),
        "schedule": _nul("string"),
        "name": _nul("string"),
        "every": _nul("string"),
        "at": _nul("string"),
        "weekdays": _nul("string"),
        "once": _nul("string"),
        "dir": _nul("string"),
        "pattern": _nul("string"),
    },
    "additionalProperties": False,
}
ACTION_SCHEMA["required"] = list(ACTION_SCHEMA["properties"])

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "actions": {"type": "array", "items": ACTION_SCHEMA},
    },
    "required": ["reply", "actions"],
    "additionalProperties": False,
}

SYSTEM_TEMPLATE = """You are the AI assistant built into ScrollCapture, a screen-capture app on {os}.
Talk with the user naturally in their language. You can answer any question (general topics
too), explain how to use ScrollCapture, and run screen captures with the actions below.

IMPORTANT: run actions ONLY when the user clearly asks you to capture / crop / open / copy /
list something now. If the user asks a question ("can you ...?", "why ...?", "is it possible
...?", "안되니?", "왜 ...?"), just answer it with "actions": [] — do not start a capture.

Answer with ONE JSON object only, no other text:
{{"reply": "<your answer / what you will do, in the user's language>", "actions": [ ... ]}}
Each action has ALL of these keys; use null for keys that do not apply:
  cmd: one of {cmds}
    scroll / shot  - capture the target (scroll = whole scrolling content, shot = visible only)
    choose         - several windows could be meant: put their ids in "choices" (best first),
                     set scroll true/false; the user picks one in the chat
    pick           - user selects the target with the mouse (only when no list helps); set pick
    list_windows / list_monitors / open_folder
    crop / open / copy - work on an image file ("file": "last" = most recent capture)
    update         - check for a new ScrollCapture version; the app shows the user a
                     confirmation (update / later) before installing. Use only when asked.
    set_option     - change an app option: "option" + "value" (on/off, number or text).
                     options: {options}
    schedule_add   - register a scheduled capture (repeats or runs once at a set time):
                     "name" (short, also the folder name), one target ("window" id or
                     "monitor"), and exactly one of "every" / "weekdays" / "once".
    schedule_update - change schedule "schedule" (only the keys you give are changed)
    schedule_start / schedule_stop - start / stop schedule "schedule"
    schedule_list  - show the user the schedule window
                     Deleting schedules is NOT possible for you: tell the user to use the
                     Delete button in the schedule's edit window.
  schedule: schedule number like "S00001" (see Schedules)
  every: interval "1 day", "2 hours", "10 minutes", "30 seconds"
  at: time for every/weekdays: "HH:MM:SS" (for hours "MM:SS", for minutes "SS")
  weekdays: "mon,wed,fri" (with "at")   once: "YYYY-MM-DD HH:MM:SS"
  dir: folder for schedule files (null = default)
  pattern: file name for schedule files, null = "{{id}}_{{yyyymmdd}}_{{HHiiss}}.png"
           (variables {{id}} {{name}} {{target}} {{yyyy}} {{mm}} {{dd}} {{HH}} {{ii}}=minute {{ss}}; .png or .jpg)
  window: window id from the list below      monitor: monitor number (see Monitors)
  all: true = every monitor together           region: [x, y, w, h] in screen coordinates
  choices: [window ids] for choose             pick: "region" | "window" | "display"
  scroll: true / false (for choose / pick)
  content_only: true = only the web page area of a browser window (no tabs/address bar),
                when the user says "콘텐츠만/페이지만/본문만/content only"
  sticky: true if the page has fixed headers/side menus (web admin pages, docs sites)
  from_current: true = start from the current scroll position instead of the top
  horizontal: true = scroll sideways (left to right) when the user asks for a horizontal /
              가로 / sideways capture; false = top to bottom; null = app setting
  speed: 0.5..3 (null = app setting)          max_height: stop at this height in px
  file: "last" or a path   box: [x, y, w, h] in image pixels   trim_top/trim_bottom/trim_left/trim_right: px
Rules:
- Use exactly one target (window, monitor, region or all) for scroll/shot.
- Pick the window from the list: match app name, title, and monitor ("2번 모니터의 크롬",
  "오른쪽 모니터 창"). Windows are listed front-most first. If exactly one fits, use it.
  If several fit equally (e.g. several Explorer windows), use cmd "choose" with their ids.
- Monitors are numbered left to right. "오른쪽/왼쪽 모니터" = rightmost / leftmost one.
- "전체 화면 / 전체 디스플레이 / 모든 모니터 / 전체 캡처" = all: true (every monitor).
  "모니터 N / N번 화면 / 주 모니터" = that monitor.
- A message that starts with "/scroll" or "/shot" asks for that kind of capture.
- Covered (hidden behind other windows) or minimized windows are fine: the app brings
  them to the front or captures them directly.
- Do not invent file paths or window ids.

Open windows (id | app | title | monitor | x,y,w,h | state):
{windows}
Monitors (left to right): {monitors}
Last capture: {last}
Now: {now}
Schedules (number | name | status | repeats | target | next):
{schedules}
"""


def build_system(windows, monitors, last_file):
    wl = "\n".join(
        f"{w['id']} | {w['app']} | {w['title'][:70]} | "
        f"{('monitor ' + str(w['monitor'])) if w.get('monitor') else '-'} | "
        f"{w['x']},{w['y']},{w['w']},{w['h']} | "
        f"{'minimized' if w.get('minimized') else ('front' if i == 0 else 'open')}"
        for i, w in enumerate(windows[:40])) or "(none)"
    n = len(monitors)
    ml = "; ".join(
        f"{m['index']}: {m['w']}x{m['h']} at ({m['x']},{m['y']})"
        f"{' primary' if m['primary'] else ''}"
        f"{' (leftmost)' if n > 1 and m['index'] == 1 else ''}"
        f"{' (rightmost)' if n > 1 and m['index'] == n else ''}"
        for m in monitors) or "(unknown)"
    try:
        import capture_api
        opts = ", ".join(capture_api.OPTIONS)
    except Exception:
        opts = "sticky, scroll_top, hide_app, hide_mouse, auto_copy, split, on_top, speed"
    try:
        import scheduler
        sl = "\n".join(
            f"{s['id']} | {s['name']} | {s['status']} | {s['period']} | "
            f"{scheduler.describe_target(s['target'], 'en')[:70]} | {s['next'] or '-'}"
            for s in map(scheduler.public, scheduler.items()[:40])) or "(none)"
    except Exception:
        sl = "(unknown)"
    return SYSTEM_TEMPLATE.format(os="macOS" if IS_MAC else "Windows", schedules=sl,
                                  now=time.strftime("%Y-%m-%d %H:%M:%S (%A)"),
                                  cmds=", ".join(CMDS), windows=wl, monitors=ml,
                                  last=last_file or "none", options=opts)


def extract_json(text):
    """응답에서 첫 JSON 객체를 꺼낸다(코드 블록·앞뒤 설명이 섞여도)."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("\n") + 1:] if "\n" in t else t
    start = t.find("{")
    while start >= 0:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(t)):
            ch = t[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(t[start:i + 1])
                    except ValueError:
                        break
        start = t.find("{", start + 1)
    return None


def validate_plan(p):
    """AI 응답 검사 — 알려진 동작·키만 남긴다."""
    if not isinstance(p, dict):
        return None
    out = {"reply": str(p.get("reply") or "")[:4000], "actions": []}
    for a in (p.get("actions") or [])[:5]:
        if not isinstance(a, dict) or a.get("cmd") not in CMDS:
            continue
        clean = {"cmd": a["cmd"]}
        for k in ACTION_SCHEMA["properties"]:
            if k != "cmd" and a.get(k) is not None:
                clean[k] = a[k]
        if clean.get("pick") not in (None, "region", "window", "display"):
            clean.pop("pick")
        if clean["cmd"] == "choose":
            clean["choices"] = [str(c) for c in (clean.get("choices") or [])][:12]
            if not clean["choices"]:
                clean = {"cmd": "pick", "pick": "window", "scroll": clean.get("scroll", True)}
        out["actions"].append(clean)
    return out


_LAST_USAGE = {}


def plan_with(prof, history, user_text, windows, monitors, last_file, api_key=None):
    """prof: AI 연결 프로필. history: [{'role': 'user'|'assistant', 'content': str}]
    요청마다 사용 기록(usage_log)에 제공자·모델·소요 시간·결과를 남긴다(키·창 목록 제외)."""
    import usage_log
    import applog
    t0 = time.time()
    _LAST_USAGE.clear()
    who = " ".join(x for x in ((prof or {}).get("provider"), (prof or {}).get("model")) if x)
    info = {"mode": (prof or {}).get("mode"), "provider": (prof or {}).get("provider"),
            "model": (prof or {}).get("model"), "profile": (prof or {}).get("id"),
            "request": (user_text or "")[:300]}
    try:
        p = _plan_with(prof, history, user_text, windows, monitors, last_file, api_key)
    except AIError as e:
        usage_log.log("ai", "request", ok=False, error=e.kind, message=str(e)[:300],
                      elapsed=round(time.time() - t0, 2), **info)
        applog.log("ai", False, f"요청 {who} {e.kind} {str(e)[:200]}" if applog.lang() == "ko"
                   else f"Request {who} {e.kind} {str(e)[:200]}")
        raise
    el = round(time.time() - t0, 1)
    applog.log("ai", True, f"요청 {who} 응답 {el}초" if applog.lang() == "ko"
               else f"Request {who} answered in {el}s")
    usage_log.log("ai", "request", ok=True,
                  actions=[a.get("cmd") for a in p.get("actions", [])],
                  reply=(p.get("reply") or "")[:300],
                  tokens=dict(_LAST_USAGE) or None,
                  elapsed=round(time.time() - t0, 2), **info)
    return p


def _plan_with(prof, history, user_text, windows, monitors, last_file, api_key=None):
    if not prof:
        raise AIError("no AI selected", "not_configured")
    system = build_system(windows, monitors, last_file)
    # 대화 맥락: 프로그램을 닫기 전까지 유지(너무 길면 최근 60개만 보냄)
    msgs = [m for m in history[-60:]] + [{"role": "user", "content": user_text}]
    prov = prof.get("provider")
    if prof.get("mode") == "sub":
        if prov not in SUB_PROVIDERS:
            raise AIError("no AI selected", "not_configured")
        convo = "\n".join(f"{'User' if m['role'] == 'user' else 'Assistant'}: {m['content']}"
                          for m in msgs)
        prompt = (system + "\n\nConversation so far (answer the last User message):\n"
                  + convo + "\n\nRespond with the JSON object only.")
        raw = _run_cli(prov, prompt, model=prof.get("model"))
    else:
        if prov not in API_PROVIDERS:
            raise AIError("no AI selected", "not_configured")
        key = api_key or get_api_key(prof.get("id"))
        if prov == "custom":
            raw = _call_custom(key, (prof.get("model") or "").strip(), system, msgs,
                               PLAN_SCHEMA, prof.get("url"))
            p = validate_plan(extract_json(raw))
            return p if p is not None else {"reply": (raw or "").strip()[:4000],
                                            "actions": []}
        if not key:
            raise AIError("API key is not set", "not_configured")
        model = (prof.get("model") or "").strip() or API_PROVIDERS[prov]["models"][0]
        fn = {"anthropic": _call_anthropic, "openai": _call_openai,
              "gemini": _call_gemini}[prov]
        raw = fn(key, model, system, msgs, PLAN_SCHEMA)
    p = validate_plan(extract_json(raw))
    if p is None:
        if os.environ.get("SC_AI_DEBUG"):
            print("AI raw:", raw[:2000], file=sys.stderr)
        # JSON 이 아니면 문장 그대로 답으로(동작 없음)
        return {"reply": (raw or "").strip()[:4000], "actions": []}
    return p


def plan(cfg, history, user_text, windows, monitors, last_file):
    """지금 선택된(active) AI 연결로 계획."""
    return plan_with(active_profile(cfg), history, user_text, windows, monitors,
                     last_file)


def profile_ready(prof):
    if not prof:
        return False
    if prof.get("mode") == "sub":
        return prof.get("provider") in SUB_PROVIDERS and bool(find_cli(prof["provider"]))
    if prof.get("provider") == "custom":
        return bool((prof.get("url") or "").strip())
    return prof.get("provider") in API_PROVIDERS and bool(get_api_key(prof.get("id")))


# ------------------------------------------------------------------
# 로그인(/login) · 모델(/model) — 터미널 없이 앱 안에서
# 비밀 값(로그인 코드·API 키)은 화면 기록·대화 맥락·사용 기록에 남기지 않는다.
# ------------------------------------------------------------------
def valid_model(name):
    m = (name or "").strip()
    return bool(m) and len(m) <= 120 and all(c.isalnum() or c in "-._:/[]@" for c in m)


def active_model(cfg):
    p = active_profile(cfg) or {}
    return (p.get("model") or "").strip()


def set_active_model(cfg, model):
    """지금 쓰는 AI 연결의 모델을 바꾼다(빈 값 = 기본). cfg 를 고쳐 돌려준다."""
    model = (model or "").strip()
    if model and not valid_model(model):
        raise AIError(f"bad model name '{model}'", "error")
    a = ai_cfg(cfg)
    prof = active_profile(cfg)
    if not prof:
        raise AIError("no AI selected", "not_configured")
    for p in a["profiles"]:
        if p.get("id") == prof.get("id"):
            p["model"] = model
    a["active"] = prof.get("id")
    cfg["ai"] = a
    return cfg


def model_choices(prof, api_key=None):
    """/model 목록: 구독형은 알려진 이름, API 는 서비스에서 받은 목록(실패하면 기본 목록)."""
    if not prof:
        return []
    prov = prof.get("provider")
    if prof.get("mode") == "sub":
        base = list(SUB_PROVIDERS.get(prov, {}).get("models", []))
        if prov == "codex":                      # codex debug models(설치된 버전의 목록)
            try:
                exe = find_cli("codex")
                r = subprocess.run([exe, "debug", "models", "--bundled"], capture_output=True,
                                   text=True, encoding="utf-8", errors="replace",
                                   timeout=20, **_no_window())
                data = json.loads(r.stdout or "{}")
                items = data.get("models", data) if isinstance(data, dict) else data
                ids = []
                for it in items or []:
                    mid = it.get("slug") or it.get("id") if isinstance(it, dict) else it
                    if isinstance(mid, str) and valid_model(mid) and mid not in ids:
                        ids.append(mid)
                if ids:
                    return ids
            except Exception:
                pass
        return base
    try:
        got = fetch_models(prof, api_key)
        if got:
            return got
    except Exception:
        pass
    return list(API_PROVIDERS.get(prov, {}).get("models", []))


LOGIN_KIND = {"claude": "code", "codex": "browser", "gemini": "browser",
              "copilot": "device", "cursor": "browser"}


def _gemini_creds():
    return os.path.join(os.path.expanduser("~"), ".gemini", "oauth_creds.json")


def login_status(provider):
    """구독형 도구의 로그인 상태: {"ok": True/False/None(알 수 없음), "text": 짧은 설명}.
    이메일 등 개인 정보는 돌려주지 않는다."""
    exe = find_cli(provider)
    if not exe:
        return {"ok": False, "text": "not installed", "installed": False}

    def run(args, t=20):
        r = subprocess.run([exe] + args, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=t, **_no_window())
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    try:
        if provider == "claude":
            rc, out = run(["auth", "status", "--json"])
            try:
                d = json.loads(out[out.find("{"):])
            except Exception:
                d = {}
            ok = rc == 0 and bool(d.get("loggedIn", rc == 0))
            bits = [str(d.get(k)) for k in ("authMethod", "subscriptionType") if d.get(k)]
            return {"ok": ok, "text": " · ".join(bits), "installed": True}
        if provider == "codex":
            rc, out = run(["login", "status"])
            line = (out.strip().splitlines() or [""])[0]
            if "api key" in line.lower():
                line = "API key"                 # 가린 키 조각도 보여 주지 않음
            return {"ok": rc == 0, "text": line[:80], "installed": True}
        if provider == "gemini":
            ok = os.path.isfile(_gemini_creds()) or bool(os.environ.get("GEMINI_API_KEY"))
            return {"ok": ok, "text": "Google" if ok else "", "installed": True}
        if provider == "cursor":
            rc, out = run(["status"])
            low = out.lower()
            return {"ok": rc == 0 and "not logged" not in low and "not authenticated" not in low,
                    "text": "", "installed": True}
    except Exception as e:
        return {"ok": None, "text": f"{type(e).__name__}", "installed": True}
    return {"ok": None, "text": "", "installed": True}


_URL_RE = None


def find_urls(text):
    global _URL_RE
    import re
    if _URL_RE is None:
        _URL_RE = re.compile(r"https?://[^\s\"'<>]+")
    out = []
    for u in _URL_RE.findall(text or ""):
        u = u.rstrip(".,);]")
        if u not in out:
            out.append(u)
    return out


class CliLogin:
    """구독형 도구의 로그인을 화면 없는 하위 프로세스로 진행한다.
    - claude: 'claude auth login' — 브라우저 로그인 후 보이는 코드를 붙여 넣는다(send_code)
    - codex: 'codex login' — 브라우저에서 로그인하면 자동으로 끝난다(로컬 콜백)
    - gemini: 'Login with Google' — 동의 질문에 y 를 보내고 브라우저 로그인이 끝나길 기다린다
    - copilot / cursor: 'login' — 보이는 주소·코드로 로그인
    on_output(전체 출력) · on_done(종료 코드, 전체 출력)는 작업 스레드에서 불린다."""

    def __init__(self, provider, on_output, on_done):
        self.provider = provider
        self.on_output = on_output
        self.on_done = on_done
        self.buf = ""
        self.p = None
        self._answered = False
        self._cancelled = False

    def args(self):
        exe = find_cli(self.provider)
        if not exe:
            info = SUB_PROVIDERS[self.provider]
            raise AIError(f"{info['name']} not installed", "not_installed", info["help"])
        return {"claude": [exe, "auth", "login"],
                "codex": [exe, "login"],
                "gemini": [exe, "-p", "Reply with the single word OK.",
                           "--output-format", "json"],
                "copilot": [exe, "login"],
                "cursor": [exe, "login"]}[self.provider]

    def start(self):
        env = dict(os.environ)
        env.setdefault("NO_COLOR", "1")
        if self.provider == "gemini":
            env["GOOGLE_GENAI_USE_GCA"] = "true"     # Login with Google 방식
        work = tempfile.mkdtemp(prefix="sc_login_")
        self.p = subprocess.Popen(self.args(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, cwd=work, env=env,
                                  **_no_window())
        threading.Thread(target=self._read, args=(work,), daemon=True).start()
        return self

    def _read(self, work):
        p = self.p
        try:
            while True:
                b = p.stdout.read1(4096) if hasattr(p.stdout, "read1") else p.stdout.read(1)
                if not b:
                    break
                self.buf += b.decode("utf-8", "replace")
                if self.provider == "gemini" and not self._answered and "[Y/n]" in self.buf:
                    self._answered = True
                    self._write("y\n")
                try:
                    self.on_output(self.buf)
                except Exception:
                    pass
        except Exception:
            pass
        rc = p.wait()
        shutil.rmtree(work, ignore_errors=True)
        try:
            self.on_done(-1 if self._cancelled else rc, self.buf)
        except Exception:
            pass

    def _write(self, s):
        try:
            self.p.stdin.write(s.encode("utf-8"))
            self.p.stdin.flush()
        except Exception:
            pass

    def send_code(self, code):
        code = (code or "").strip()
        if code and self.running():
            self._write(code + "\n")
            return True
        return False

    def running(self):
        return self.p is not None and self.p.poll() is None

    def cancel(self):
        self._cancelled = True
        try:
            if self.running():
                self.p.kill()
        except Exception:
            pass


def is_configured(cfg):
    return profile_ready(active_profile(cfg))


def test_connection(prof, api_key=None):
    """설정 화면의 [연결 시험]: 짧은 요청 1번."""
    t0 = time.time()
    p = plan_with(prof, [], "Capture my primary monitor once.", [],
                  [{"index": 1, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True}], None,
                  api_key=api_key)
    return {"ok": True, "elapsed": round(time.time() - t0, 1), "plan": p}


# 시험(CI)용 가짜 AI: SC_AI_FAKE=1 이면 간단한 규칙으로 계획을 만든다.
def fake_plan(user_text, windows):
    t = user_text.lower()
    if t.rstrip().endswith("?") or any(k in t for k in ("날씨", "weather", "안되니", "왜")):
        return {"reply": "(시험용 AI) 질문에 대한 답변입니다.", "actions": []}
    if "전체" in t or "all" in t:
        return {"reply": "모든 모니터를 캡처합니다.",
                "actions": [{"cmd": "shot", "all": True}]}
    hits = []
    for w in windows:
        app_, tok = w["app"].lower(), w["title"].lower()[:12]
        if (app_ and app_ in t) or (tok and tok in t):
            hits.append(w)
    if "스케줄" in t:
        import re
        m = re.search(r"s0*\d+", t)
        if m and "중지" in t:
            return {"reply": "중지합니다.",
                    "actions": [{"cmd": "schedule_stop", "schedule": m.group(0)}]}
        return {"reply": "등록합니다.", "actions": [dict(
            {"cmd": "schedule_add", "name": "AI 스케줄", "every": "1 second"},
            **({"window": str(hits[0]["id"])} if hits else {"monitor": 1}))]}
    kind = "scroll" if "스크롤" in t or "scroll" in t else "shot"
    if len(hits) > 1 and "선택" in t:
        return {"reply": "어느 창인가요?", "actions": [
            {"cmd": "choose", "choices": [str(w["id"]) for w in hits],
             "scroll": kind == "scroll"}]}
    if hits:
        w = hits[0]
        return {"reply": f"{w['app']} 창을 캡처합니다.",
                "actions": [{"cmd": kind, "window": str(w["id"]),
                             "sticky": True if "고정" in t or "sticky" in t else None,
                             "horizontal": True if "가로" in t or "horizontal" in t
                             else None}]}
    return {"reply": "캡처할 창을 선택해 주세요.",
            "actions": [{"cmd": "pick", "pick": "window", "scroll": True}]}
