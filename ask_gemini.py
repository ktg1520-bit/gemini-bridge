#!/usr/bin/env python3
"""Claude <-> Gemini 직접 대화 연결 (제미나이 API, 표준 라이브러리만 사용).

예)
  python3 ask_gemini.py "이 제목 두 개 중 뭐가 나아? A: ... B: ..."
  python3 ask_gemini.py -s 사주앱상의 "지난번 말한 거 이어서, 가격은?"   # 대화 이어가기
  python3 ask_gemini.py -f 원고.md --role reviewer "이 원고 검수해줘"
  echo "긴 질문" | python3 ask_gemini.py -
  python3 ask_gemini.py --usage          # 오늘·이번 달 사용량
  python3 ask_gemini.py --list-models    # 키로 쓸 수 있는 모델

환경변수
  GEMINI_API_KEY        AI Studio 키. 없으면 GEMINI_KEY_FILE(기본: 기록 폴더의 .key) 파일에서 읽는다.
                        키는 저장소·채팅에 적지 않는다.
  GEMINI_BRIDGE_TIER    free(기본) | paid. free면 --confidential 요청을 막는다
                        (무료 구간 입력은 구글 제품 개선에 쓰일 수 있음).
  GEMINI_BRIDGE_MODEL   기본 모델 (기본 gemini-3.5-flash)
  GEMINI_BRIDGE_HOME    기록 폴더 (기본: 이 파일이 있는 폴더)
  GEMINI_BRIDGE_DAILY_REQ   하루 요청 한도 (기본 200)
  GEMINI_BRIDGE_MONTHLY_USD 이번 달 예상 비용 한도 달러 (기본 5)

종료 코드: 0 성공, 2 사용법·설정 오류, 3 한도 초과(우리 한도 또는 구글 429), 4 API 오류.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

API = "https://generativelanguage.googleapis.com/v1beta"
HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.environ.get("GEMINI_BRIDGE_HOME", HERE)
USAGE_FILE = os.path.join(HOME, "usage.json")
SESS_DIR = os.path.join(HOME, "sessions")

DEFAULT_MODEL = os.environ.get("GEMINI_BRIDGE_MODEL", "gemini-3.5-flash")
DAILY_REQ = int(os.environ.get("GEMINI_BRIDGE_DAILY_REQ", "200"))
MONTHLY_USD = float(os.environ.get("GEMINI_BRIDGE_MONTHLY_USD", "5"))
TIER = os.environ.get("GEMINI_BRIDGE_TIER", "free").lower()
MAX_INPUT_CHARS = 600_000  # 대략 20만 토큰 아래로 (Pro 고가 구간 방지)

# 유료 구간 단가 (달러/100만 토큰, 입력, 출력·생각 포함). ai.google.dev/gemini-api/docs/pricing 2026-12-14 확인.
PRICES = {
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-3.1-pro-preview": (2.00, 12.00),
}
UNKNOWN_PRICE = (2.00, 12.00)  # 모르는 모델은 비싸게 잡는다

ROLES = {
    "reviewer": (
        "너는 Claude와 함께 일하는 검수자다. 만든 쪽이 아니라 검사하는 쪽이다. "
        "지적마다 원문을 그대로 따옴표로 인용하고, 왜 문제인지와 고칠 방향을 한 줄씩 쓴다. "
        "근거 인용이 없는 지적은 쓰지 않는다. 문제가 없으면 '지적 없음'이라고만 쓴다. "
        "칭찬·요약·인사는 쓰지 않는다. 한국어로 답한다."
    ),
    "advisor": (
        "너는 Claude의 상의 상대다. 질문에 대해 결론을 먼저 한 문장으로 말하고, "
        "근거 2~3개와 Claude가 놓쳤을 반대 의견 1개를 짧게 덧붙인다. 한국어로 답한다."
    ),
}


def die(msg, code=2):
    print(f"[gemini-bridge] {msg}", file=sys.stderr)
    sys.exit(code)


def api_key():
    k = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    kf = os.environ.get("GEMINI_KEY_FILE", os.path.join(HOME, ".key"))
    if not k and os.path.exists(kf):
        with open(kf, encoding="utf-8-sig") as f:
            k = f.read().strip()
    if not k:
        die("GEMINI_API_KEY 환경변수가 없습니다. 환경변수나 .key 파일에 AI Studio 키를 넣어 주세요.")
    return k.strip()


def http(method, path, body=None, timeout=300):
    req = urllib.request.Request(
        API + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"x-goog-api-key": api_key(), "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")[:800]
        if e.code == 429 and "limit: 0" in text:
            die("이 모델은 무료 키로 쓸 수 없습니다(무료 한도 0). 기본 모델(gemini-3.5-flash)로 하세요.", 3)
        if e.code == 429:
            die(f"구글 쪽 한도 초과(429). 잠시 뒤 다시 하거나 내일(태평양 자정 초기화) 하세요.\n{text}", 3)
        die(f"API 오류 {e.code}: {text}", 4)
    except urllib.error.URLError as e:
        die(f"연결 실패: {e.reason}", 4)


# ---------- 사용량 ----------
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
    # 구글 일일 한도가 태평양 자정에 초기화되므로 하루 기준도 맞춘다(대략 UTC-8).
    now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=8)
    return now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")


def check_caps(u):
    d, m = keys_now()
    day = u["days"].get(d, {"req": 0})
    mon = u["months"].get(m, {"usd": 0.0})
    if day["req"] >= DAILY_REQ:
        die(f"오늘 요청 한도 {DAILY_REQ}회를 다 썼습니다.", 3)
    if mon["usd"] >= MONTHLY_USD:
        die(f"이번 달 예상 비용 한도 ${MONTHLY_USD}에 닿았습니다(예상 ${mon['usd']:.2f}).", 3)


def record(u, model, meta):
    d, m = keys_now()
    pin, pout = PRICES.get(model, UNKNOWN_PRICE)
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
    # 오래된 날짜는 60일만 남긴다
    for k in sorted(u["days"])[:-60]:
        u["days"].pop(k)
    save_usage(u)
    return tin, tout, usd


# ---------- 대화 기록 ----------
def safe(name):
    return re.sub(r"[^\w가-힣.-]+", "_", name).strip("_")[:60] or "기본"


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
    stamp = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")
    with open(base + ".md", "a", encoding="utf-8") as f:
        f.write(f"\n## {stamp} (한국 시간) · {model}\n\n**Claude:**\n\n{user_text}\n\n**제미나이:**\n\n{answer}\n")


# ---------- 메인 ----------
def main():
    ap = argparse.ArgumentParser(description="Claude가 제미나이에게 글로 바로 묻고 답 받기")
    ap.add_argument("message", nargs="?", help="보낼 글. '-'이면 표준입력에서 읽음")
    ap.add_argument("-s", "--session", help="대화 이름. 같은 이름이면 앞 대화를 이어서 보냄")
    ap.add_argument("--new", action="store_true", help="같은 이름 대화를 비우고 새로 시작")
    ap.add_argument("-f", "--file", action="append", default=[], help="글 파일 붙이기(여러 번 가능)")
    ap.add_argument("-m", "--model", default=DEFAULT_MODEL)
    ap.add_argument("--role", choices=sorted(ROLES), help="미리 정한 역할 지시(reviewer=검수, advisor=상의)")
    ap.add_argument("--system", help="직접 쓰는 역할 지시")
    ap.add_argument("--json", action="store_true", help="답을 JSON으로 받기")
    ap.add_argument("--confidential", action="store_true",
                    help="미공개 원고·개인정보. 무료 키(TIER=free)면 보내지 않음")
    ap.add_argument("--allow-pro", action="store_true", help="Pro 모델 허용(비쌈)")
    ap.add_argument("--max-out", type=int, default=8192, help="최대 출력 토큰")
    ap.add_argument("--usage", action="store_true", help="사용량만 보기")
    ap.add_argument("--list-models", action="store_true", help="쓸 수 있는 모델 목록")
    a = ap.parse_args()

    if a.usage:
        u = load_usage()
        d, m = keys_now()
        print(json.dumps({"오늘": u["days"].get(d, {}), "이번달": u["months"].get(m, {}),
                          "한도": {"하루요청": DAILY_REQ, "월예상달러": MONTHLY_USD},
                          "키종류": TIER,
                          "참고": "무료 키면 실제 청구는 0원이고 usd는 유료였다면의 예상값"},
                         ensure_ascii=False, indent=1))
        return
    if a.list_models:
        r = http("GET", "/models?pageSize=200")
        for mdl in r.get("models", []):
            if "generateContent" in mdl.get("supportedGenerationMethods", []):
                print(mdl["name"].split("/", 1)[1], "-", mdl.get("displayName", ""))
        return

    if "pro" in a.model and not a.allow_pro:
        die(f"{a.model}은 Pro 모델이라 비쌉니다. 정말 필요하면 --allow-pro를 붙이세요.")
    if a.confidential and TIER != "paid":
        die("무료 키는 입력이 구글 제품 개선에 쓰일 수 있어 --confidential 글을 보내지 않습니다. "
            "유료 키(GEMINI_BRIDGE_TIER=paid)이거나, 구독 제미나이 앱(브라우저)으로 하세요.")

    text = a.message
    if text == "-" or (text is None and not sys.stdin.isatty()):
        text = sys.stdin.read()
    parts = []
    for fp in a.file:
        with open(fp, encoding="utf-8", errors="replace") as f:
            parts.append(f"<파일 이름=\"{os.path.basename(fp)}\">\n{f.read()}\n</파일>")
    if text:
        parts.append(text)
    if not parts:
        die("보낼 글이 없습니다.")
    user_text = "\n\n".join(parts)
    if len(user_text) > MAX_INPUT_CHARS:
        die(f"글이 너무 깁니다({len(user_text):,}자). {MAX_INPUT_CHARS:,}자 아래로 나눠 보내세요.")

    u = load_usage()
    check_caps(u)

    sess = {"contents": []}
    if a.session and not a.new:
        sess = load_session(a.session)
    contents = sess["contents"] + [{"role": "user", "parts": [{"text": user_text}]}]
    hist_chars = sum(len(p.get("text", "")) for c in contents for p in c["parts"])
    if hist_chars > MAX_INPUT_CHARS:
        die("대화가 너무 길어졌습니다. --new로 새로 시작하거나 다른 대화 이름을 쓰세요.")

    body = {"contents": contents,
            "generationConfig": {"maxOutputTokens": a.max_out}}
    sysmsg = a.system or (ROLES[a.role] if a.role else None) or sess.get("system")
    if a.session and sysmsg:
        sess["system"] = sysmsg  # 대화 이름이 같으면 역할 지시를 계속 쓴다
    if sysmsg:
        body["systemInstruction"] = {"parts": [{"text": sysmsg}]}
    if a.json:
        body["generationConfig"]["responseMimeType"] = "application/json"

    t0 = time.time()
    r = http("POST", f"/models/{a.model}:generateContent", body)
    cands = r.get("candidates") or []
    if not cands:
        die(f"답이 비었습니다(차단 가능): {json.dumps(r.get('promptFeedback', r), ensure_ascii=False)[:500]}", 4)
    answer = "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", [])
                     if not p.get("thought"))
    finish = cands[0].get("finishReason", "")

    tin, tout, usd = record(u, a.model, r.get("usageMetadata", {}))
    if a.session:
        sess["contents"] = contents + [{"role": "model", "parts": [{"text": answer}]}]
        save_session(a.session, sess, a.model, user_text if len(user_text) < 4000
                     else user_text[:4000] + "\n…(이하 생략)", answer)

    print(answer)
    note = f"{a.model} · 입력 {tin:,} / 출력 {tout:,} 토큰 · 유료였다면 ${usd:.4f} · {time.time() - t0:.1f}초"
    if finish and finish != "STOP":
        note += f" · 끝난 이유 {finish}"
    print(f"\n[gemini-bridge] {note}", file=sys.stderr)


if __name__ == "__main__":
    main()
