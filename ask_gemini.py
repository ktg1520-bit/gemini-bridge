#!/usr/bin/env python3
"""gemini-bridge: ask the Gemini API from the shell. One file, standard library only.

Made for AI coding agents (Claude Code, Codex, ...) that want a second opinion from
another model, and for people who want the same thing in a terminal.

Examples
  python3 ask_gemini.py "Which title is better? A: ... B: ..."
  python3 ask_gemini.py -s pricing "Continue from last time: what about the price?"
  python3 ask_gemini.py -f draft.md --role reviewer "Review this draft"
  python3 ask_gemini.py -f screenshot.png "What is wrong with this layout?"
  git diff | python3 ask_gemini.py --role reviewer -
  python3 ask_gemini.py --usage          # today's and this month's usage
  python3 ask_gemini.py --sessions       # saved conversations
  python3 ask_gemini.py --list-models    # models your key can use

Environment
  GEMINI_API_KEY            AI Studio key. If unset, read from GEMINI_KEY_FILE
                            (default: .key in the data folder). Never commit a key.
  GEMINI_BRIDGE_TIER        free (default) | paid. With "free", --confidential input is
                            refused (free-tier input may be used to improve Google products).
  GEMINI_BRIDGE_MODEL       default model (gemini-3.5-flash)
  GEMINI_BRIDGE_HOME        data folder for usage.json, sessions/, roles/, prices.json
                            (default: the folder of this file, or ~/.gemini-bridge
                            when installed with pip)
  GEMINI_BRIDGE_DAILY_REQ   requests allowed per day (200)
  GEMINI_BRIDGE_MONTHLY_USD estimated spend allowed per month in USD (5)
  GEMINI_BRIDGE_LANG        en | ko. Language of messages and built-in roles
                            (default: ko if the locale is Korean, else en)
  GEMINI_BRIDGE_API_BASE    API base URL (for proxies and tests)

Exit codes: 0 ok, 2 usage or configuration error, 3 limit reached (our cap or
Google's 429), 4 API error.
"""
import argparse
import base64
import datetime as dt
import json
import mimetypes
import os
import re
import sys
import time
import urllib.error
import urllib.request

__version__ = "0.2.0"

API = os.environ.get("GEMINI_BRIDGE_API_BASE", "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
HERE = os.path.dirname(os.path.abspath(__file__))
_INSTALLED = "site-packages" in HERE or "dist-packages" in HERE  # installed with pip or pipx
HOME = os.environ.get("GEMINI_BRIDGE_HOME") or (
    os.path.join(os.path.expanduser("~"), ".gemini-bridge") if _INSTALLED else HERE)
USAGE_FILE = os.path.join(HOME, "usage.json")
SESS_DIR = os.path.join(HOME, "sessions")
ROLE_DIR = os.path.join(HOME, "roles")
PRICE_FILE = os.path.join(HOME, "prices.json")

DEFAULT_MODEL = os.environ.get("GEMINI_BRIDGE_MODEL", "gemini-3.5-flash")
DAILY_REQ = int(os.environ.get("GEMINI_BRIDGE_DAILY_REQ", "200"))
MONTHLY_USD = float(os.environ.get("GEMINI_BRIDGE_MONTHLY_USD", "5"))
TIER = os.environ.get("GEMINI_BRIDGE_TIER", "free").lower()
MAX_INPUT_CHARS = 600_000           # keeps text under roughly 200k tokens
MAX_BINARY_BYTES = 15 * 1024 * 1024  # inline request limit is 20 MB; base64 adds a third
RETRY_STATUS = (429, 500, 502, 503, 504)


def _lang():
    v = os.environ.get("GEMINI_BRIDGE_LANG") or os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    return "ko" if v.lower().startswith("ko") else "en"


LANG = _lang()

# Paid-tier prices in USD per 1M tokens (input, output incl. thinking).
# Checked against ai.google.dev/gemini-api/docs/pricing on 2026-12-14. Prices change:
# put {"model-name": [input, output]} in prices.json in the data folder to override.
PRICES = {
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-3.1-pro-preview": (2.00, 12.00),
}
UNKNOWN_PRICE = (2.00, 12.00)  # unknown models are counted as expensive

ROLES = {
    "en": {
        "reviewer": (
            "You are a reviewer working with another AI agent. You inspect the work; you did not make it. "
            "For every issue, quote the original text exactly in quotation marks, then say in one line why "
            "it is a problem and in one line how to fix it. Do not report an issue you cannot quote. "
            "If there is nothing to report, answer only 'No issues'. No praise, no summary, no greeting. "
            "Answer in the language of the request."
        ),
        "advisor": (
            "You are a sounding board for another AI agent. State your conclusion first in one sentence, "
            "then give two or three reasons and one counter-argument the asker may have missed. Keep it "
            "short. Answer in the language of the request."
        ),
    },
    "ko": {
        "reviewer": (
            "너는 다른 AI 에이전트와 함께 일하는 검수자다. 만든 쪽이 아니라 검사하는 쪽이다. "
            "지적마다 원문을 그대로 따옴표로 인용하고, 왜 문제인지와 고칠 방향을 한 줄씩 쓴다. "
            "근거 인용이 없는 지적은 쓰지 않는다. 문제가 없으면 '지적 없음'이라고만 쓴다. "
            "칭찬·요약·인사는 쓰지 않는다. 한국어로 답한다."
        ),
        "advisor": (
            "너는 다른 AI 에이전트의 상의 상대다. 질문에 대해 결론을 먼저 한 문장으로 말하고, "
            "근거 2~3개와 상대가 놓쳤을 반대 의견 1개를 짧게 덧붙인다. 한국어로 답한다."
        ),
    },
}

MSG = {
    "no_key": ("No API key. Set GEMINI_API_KEY or put an AI Studio key in a .key file.",
               "API 키가 없습니다. GEMINI_API_KEY 환경변수나 .key 파일에 AI Studio 키를 넣어 주세요."),
    "free_zero": ("This model is not available on a free key (free quota is 0). Use the default model ({model}).",
                  "이 모델은 무료 키로 쓸 수 없습니다(무료 한도 0). 기본 모델({model})로 하세요."),
    "g429": ("Google rate limit (429). Try again later; daily quotas reset at midnight Pacific time.\n{text}",
             "구글 쪽 한도 초과(429). 잠시 뒤 다시 하거나 내일(태평양 자정 초기화) 하세요.\n{text}"),
    "api_err": ("API error {code}: {text}", "API 오류 {code}: {text}"),
    "conn": ("Connection failed: {reason}", "연결 실패: {reason}"),
    "retry": ("{what}, retrying in {sec}s ({n}/{total})", "{what}, {sec}초 뒤 다시 시도 ({n}/{total})"),
    "cap_day": ("Daily request cap reached ({n}).", "오늘 요청 한도 {n}회를 다 썼습니다."),
    "cap_month": ("Monthly estimated spend cap ${cap} reached (estimated ${used:.2f}).",
                  "이번 달 예상 비용 한도 ${cap}에 닿았습니다(예상 ${used:.2f})."),
    "pro": ("{model} is a Pro model and costs more. Add --allow-pro if you really need it.",
            "{model}은 Pro 모델이라 비쌉니다. 정말 필요하면 --allow-pro를 붙이세요."),
    "conf": ("Refusing to send --confidential input with a free key: free-tier input may be used to "
             "improve Google products. Use a paid key (GEMINI_BRIDGE_TIER=paid).",
             "무료 키는 입력이 구글 제품 개선에 쓰일 수 있어 --confidential 글을 보내지 않습니다. "
             "유료 키(GEMINI_BRIDGE_TIER=paid)로 하세요."),
    "empty": ("Nothing to send.", "보낼 글이 없습니다."),
    "too_long": ("Input is too long ({n:,} characters). Split it below {cap:,}.",
                 "글이 너무 깁니다({n:,}자). {cap:,}자 아래로 나눠 보내세요."),
    "sess_long": ("The conversation has grown too long. Start over with --new or use another name.",
                  "대화가 너무 길어졌습니다. --new로 새로 시작하거나 다른 대화 이름을 쓰세요."),
    "bin_big": ("Attached images and documents are too large ({n:,} bytes). Keep them under {cap:,} in total.",
                "붙인 이미지·문서가 너무 큽니다({n:,}바이트). 합쳐서 {cap:,}바이트 아래로 하세요."),
    "no_file": ("Cannot read file: {path}", "파일을 읽을 수 없습니다: {path}"),
    "no_role": ("Unknown role '{role}'. Available: {names}", "모르는 역할 '{role}'. 쓸 수 있는 역할: {names}"),
    "no_sess": ("No saved conversation named '{name}'.", "'{name}' 대화 기록이 없습니다."),
    "blocked": ("Empty answer (possibly blocked): {text}", "답이 비었습니다(차단 가능): {text}"),
    "note": ("{model} · in {tin:,} / out {tout:,} tokens · ${usd:.4f} at paid prices · {sec:.1f}s",
             "{model} · 입력 {tin:,} / 출력 {tout:,} 토큰 · 유료였다면 ${usd:.4f} · {sec:.1f}초"),
    "finish": (" · finish reason {reason}", " · 끝난 이유 {reason}"),
    "attached": ("[attached file: {name}]", "[붙인 파일: {name}]"),
    "omitted": ("\n…(truncated)", "\n…(이하 생략)"),
    "you": ("Asker", "질문"),
    "gemini": ("Gemini", "제미나이"),
    "usage_note": ("On a free key nothing is billed; usd is what it would cost at paid prices.",
                   "무료 키면 실제 청구는 0원이고 usd는 유료였다면의 예상값"),
}


def t(key, **kw):
    en, ko = MSG[key]
    return (ko if LANG == "ko" else en).format(**kw)


def log(msg):
    print(f"[gemini-bridge] {msg}", file=sys.stderr)


def die(msg, code=2):
    log(msg)
    sys.exit(code)


def api_key():
    k = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    kf = os.environ.get("GEMINI_KEY_FILE", os.path.join(HOME, ".key"))
    if not k and os.path.exists(kf):
        with open(kf, encoding="utf-8-sig") as f:
            k = f.read().strip()
    if not k:
        die(t("no_key"))
    return k.strip()


def http(method, path, body=None, timeout=300, retries=2):
    """Call the API. Retries temporary failures; exits with code 3 or 4 on a final failure."""
    data = json.dumps(body).encode() if body is not None else None
    key = api_key()
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            API + path, data=data, method=method,
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        )
        last = attempt == retries
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")[:800]
            if e.code == 429 and "limit: 0" in text:
                die(t("free_zero", model=DEFAULT_MODEL), 3)
            if e.code in RETRY_STATUS and not last:
                wait = _retry_wait(e.headers.get("Retry-After"), attempt)
                log(t("retry", what=f"HTTP {e.code}", sec=wait, n=attempt + 1, total=retries))
                time.sleep(wait)
                continue
            if e.code == 429:
                die(t("g429", text=text), 3)
            die(t("api_err", code=e.code, text=text), 4)
        except (urllib.error.URLError, TimeoutError) as e:
            reason = getattr(e, "reason", e)
            if not last:
                wait = _retry_wait(None, attempt)
                log(t("retry", what=str(reason), sec=wait, n=attempt + 1, total=retries))
                time.sleep(wait)
                continue
            die(t("conn", reason=reason), 4)


def _retry_wait(retry_after, attempt):
    try:
        return min(float(retry_after), 60.0)
    except (TypeError, ValueError):
        return float(os.environ.get("GEMINI_BRIDGE_RETRY_BASE", "2")) * (3 ** attempt)


# ---------- usage ----------
def load_usage():
    try:
        with open(USAGE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"days": {}, "months": {}}


def save_usage(u):
    os.makedirs(HOME, exist_ok=True)
    tmp = USAGE_FILE + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(u, f, ensure_ascii=False, indent=1)
    os.replace(tmp, USAGE_FILE)


def keys_now():
    # Google's daily quota resets at midnight Pacific time, so our day does too (about UTC-8).
    now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=8)
    return now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")


def check_caps(u):
    d, m = keys_now()
    day = u["days"].get(d, {"req": 0})
    mon = u["months"].get(m, {"usd": 0.0})
    if day["req"] >= DAILY_REQ:
        die(t("cap_day", n=DAILY_REQ), 3)
    if mon["usd"] >= MONTHLY_USD:
        die(t("cap_month", cap=MONTHLY_USD, used=mon["usd"]), 3)


def price_of(model):
    prices = dict(PRICES)
    try:
        with open(PRICE_FILE, encoding="utf-8") as f:
            prices.update({k: tuple(v) for k, v in json.load(f).items()})
    except (FileNotFoundError, json.JSONDecodeError, TypeError, ValueError):
        pass
    return prices.get(model, UNKNOWN_PRICE)


def record(u, model, meta):
    d, m = keys_now()
    pin, pout = price_of(model)
    tin = meta.get("promptTokenCount", 0)
    tout = meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0)
    usd = (tin * pin + tout * pout) / 1e6
    day = u["days"].setdefault(d, {"req": 0, "in": 0, "out": 0, "usd": 0.0})
    mon = u["months"].setdefault(m, {"req": 0, "in": 0, "out": 0, "usd": 0.0})
    for b in (day, mon):
        b["req"] += 1
        b["in"] += tin
        b["out"] += tout
        b["usd"] = round(b["usd"] + usd, 6)
    for k in sorted(u["days"])[:-60]:  # keep the last 60 days
        u["days"].pop(k)
    save_usage(u)
    return tin, tout, usd


# ---------- roles ----------
def role_names():
    names = set(ROLES["en"])
    if os.path.isdir(ROLE_DIR):
        names.update(os.path.splitext(n)[0] for n in os.listdir(ROLE_DIR) if n.endswith((".md", ".txt")))
    return sorted(names)


def role_text(name):
    """A file roles/<name>.md (or .txt) in the data folder wins over a built-in role."""
    for ext in (".md", ".txt"):
        p = os.path.join(ROLE_DIR, safe(name) + ext)
        if os.path.exists(p):
            with open(p, encoding="utf-8-sig") as f:
                return f.read().strip()
    if name in ROLES[LANG]:
        return ROLES[LANG][name]
    die(t("no_role", role=name, names=", ".join(role_names())))


# ---------- sessions ----------
def safe(name):
    return re.sub(r"[^\w가-힣.-]+", "_", name).strip("_")[:60] or "default"


def load_session(name):
    p = os.path.join(SESS_DIR, safe(name) + ".json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"contents": []}


def save_session(name, s, model, user_text, answer):
    os.makedirs(SESS_DIR, exist_ok=True)
    base = os.path.join(SESS_DIR, safe(name))
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    stamp = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %z")
    with open(base + ".md", "a", encoding="utf-8") as f:
        f.write(f"\n## {stamp} · {model}\n\n**{t('you')}:**\n\n{user_text}\n\n**{t('gemini')}:**\n\n{answer}\n")


def list_sessions():
    if not os.path.isdir(SESS_DIR):
        return
    for n in sorted(os.listdir(SESS_DIR)):
        if n.endswith(".json"):
            p = os.path.join(SESS_DIR, n)
            try:
                with open(p, encoding="utf-8") as f:
                    turns = len(json.load(f).get("contents", [])) // 2
            except (json.JSONDecodeError, OSError):
                turns = 0
            when = dt.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M")
            print(f"{n[:-5]}\t{turns}\t{when}")


def show_session(name):
    p = os.path.join(SESS_DIR, safe(name) + ".md")
    if not os.path.exists(p):
        die(t("no_sess", name=name))
    with open(p, encoding="utf-8") as f:
        sys.stdout.write(f.read())


# ---------- attachments ----------
TEXT_TYPES = ("application/json", "application/xml", "application/x-sh", "application/javascript",
              "application/x-yaml", "application/toml", "application/sql")
BINARY_PREFIXES = ("image/", "audio/", "video/")


def is_binary(path):
    mime = mimetypes.guess_type(path)[0] or ""
    if mime == "application/pdf" or mime.startswith(BINARY_PREFIXES):
        return mime
    return None


def read_attachments(paths):
    """Text files become text; images, PDFs, audio and video are sent as inline data.
    Returns (text_blocks, binary_parts, names_of_binary_files)."""
    texts, binaries, names, size = [], [], [], 0
    for fp in paths:
        name = os.path.basename(fp)
        mime = is_binary(fp)
        try:
            if mime:
                with open(fp, "rb") as f:
                    raw = f.read()
                size += len(raw)
                if size > MAX_BINARY_BYTES:
                    die(t("bin_big", n=size, cap=MAX_BINARY_BYTES))
                binaries.append({"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode()}})
                names.append(name)
            else:
                with open(fp, encoding="utf-8", errors="replace") as f:
                    texts.append(f"<file name=\"{name}\">\n{f.read()}\n</file>")
        except OSError:
            die(t("no_file", path=fp))
    return texts, binaries, names


# ---------- main ----------
def build_parser():
    ap = argparse.ArgumentParser(
        prog="gemini-bridge",
        description="Ask the Gemini API from the shell: a second opinion for AI agents and people.")
    ap.add_argument("message", nargs="?", help="text to send. '-' reads standard input")
    ap.add_argument("-s", "--session", help="conversation name. The same name continues the conversation")
    ap.add_argument("--new", action="store_true", help="clear the named conversation and start again")
    ap.add_argument("-f", "--file", action="append", default=[],
                    help="attach a file (repeatable). Text, images, PDF, audio and video")
    ap.add_argument("-m", "--model", default=DEFAULT_MODEL)
    ap.add_argument("--role", help="built-in role (reviewer, advisor) or your own roles/<name>.md")
    ap.add_argument("--system", help="system instruction text")
    ap.add_argument("--system-file", help="read the system instruction from a file")
    ap.add_argument("--json", action="store_true", help="ask for a JSON answer")
    ap.add_argument("-o", "--out", help="also write the answer to this file")
    ap.add_argument("--confidential", action="store_true",
                    help="unpublished or personal material. Refused on a free key (TIER=free)")
    ap.add_argument("--allow-pro", action="store_true", help="allow Pro models (more expensive)")
    ap.add_argument("--max-out", type=int, default=8192, help="maximum output tokens")
    ap.add_argument("--retries", type=int, default=2, help="retries on 429/5xx and network errors (default 2)")
    ap.add_argument("-q", "--quiet", action="store_true", help="do not print the token and cost line")
    ap.add_argument("--usage", action="store_true", help="show usage and exit")
    ap.add_argument("--sessions", action="store_true", help="list saved conversations (name, turns, last used)")
    ap.add_argument("--show", metavar="NAME", help="print the readable log of a conversation")
    ap.add_argument("--list-roles", action="store_true", help="list available roles")
    ap.add_argument("--list-models", action="store_true", help="list models your key can use")
    ap.add_argument("--version", action="version", version=f"gemini-bridge {__version__}")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)

    if a.usage:
        u = load_usage()
        d, m = keys_now()
        print(json.dumps({"today": u["days"].get(d, {}), "month": u["months"].get(m, {}),
                          "caps": {"daily_requests": DAILY_REQ, "monthly_usd": MONTHLY_USD},
                          "tier": TIER, "note": t("usage_note")},
                         ensure_ascii=False, indent=1))
        return
    if a.sessions:
        return list_sessions()
    if a.show:
        return show_session(a.show)
    if a.list_roles:
        print("\n".join(role_names()))
        return
    if a.list_models:
        r = http("GET", "/models?pageSize=200", retries=a.retries)
        for mdl in r.get("models", []):
            if "generateContent" in mdl.get("supportedGenerationMethods", []):
                print(mdl["name"].split("/", 1)[1], "-", mdl.get("displayName", ""))
        return

    if "pro" in a.model and not a.allow_pro:
        die(t("pro", model=a.model))
    if a.confidential and TIER != "paid":
        die(t("conf"))

    text = a.message
    if text == "-" or (text is None and not sys.stdin.isatty()):
        text = sys.stdin.read()
    texts, binaries, bin_names = read_attachments(a.file)
    if text:
        texts.append(text)
    if not texts and not binaries:
        die(t("empty"))
    user_text = "\n\n".join(texts)
    if len(user_text) > MAX_INPUT_CHARS:
        die(t("too_long", n=len(user_text), cap=MAX_INPUT_CHARS))

    sysmsg = a.system
    if a.system_file:
        try:
            with open(a.system_file, encoding="utf-8-sig") as f:
                sysmsg = f.read().strip()
        except OSError:
            die(t("no_file", path=a.system_file))
    if not sysmsg and a.role:
        sysmsg = role_text(a.role)

    u = load_usage()
    check_caps(u)

    sess = {"contents": []}
    if a.session and not a.new:
        sess = load_session(a.session)
    sysmsg = sysmsg or sess.get("system")
    user_parts = binaries + ([{"text": user_text}] if user_text else [])
    contents = sess["contents"] + [{"role": "user", "parts": user_parts}]
    hist_chars = sum(len(p.get("text", "")) for c in contents for p in c["parts"])
    if hist_chars > MAX_INPUT_CHARS:
        die(t("sess_long"))

    body = {"contents": contents, "generationConfig": {"maxOutputTokens": a.max_out}}
    if sysmsg:
        body["systemInstruction"] = {"parts": [{"text": sysmsg}]}
    if a.json:
        body["generationConfig"]["responseMimeType"] = "application/json"

    t0 = time.time()
    r = http("POST", f"/models/{a.model}:generateContent", body, retries=a.retries)
    cands = r.get("candidates") or []
    if not cands:
        die(t("blocked", text=json.dumps(r.get("promptFeedback", r), ensure_ascii=False)[:500]), 4)
    answer = "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", [])
                     if not p.get("thought"))
    finish = cands[0].get("finishReason", "")

    tin, tout, usd = record(u, a.model, r.get("usageMetadata", {}))
    if a.session:
        # Attached images and documents are not kept in the saved history, only their names.
        marks = "\n".join(t("attached", name=n) for n in bin_names)
        kept = "\n\n".join(x for x in (marks, user_text) if x)
        if sysmsg:
            sess["system"] = sysmsg  # the same name keeps using the same instruction
        sess["contents"] = sess["contents"] + [{"role": "user", "parts": [{"text": kept}]},
                                               {"role": "model", "parts": [{"text": answer}]}]
        save_session(a.session, sess, a.model,
                     kept if len(kept) < 4000 else kept[:4000] + t("omitted"), answer)

    print(answer)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(answer)
    if not a.quiet:
        note = t("note", model=a.model, tin=tin, tout=tout, usd=usd, sec=time.time() - t0)
        if finish and finish != "STOP":
            note += t("finish", reason=finish)
        log(note)


if __name__ == "__main__":
    # Pipes use the legacy Windows code page by default. Preserve interactive
    # console settings and a caller's explicit PYTHONIOENCODING override.
    if os.name == "nt" and not os.environ.get("PYTHONIOENCODING"):
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if stream is not None and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors=stream.errors)
    main()
