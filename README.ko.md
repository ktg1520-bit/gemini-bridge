# gemini-bridge

[English](README.md)

**코딩 에이전트에게 두 번째 의견을.** Claude Code, Codex, 또는 사람이 셸에서 Gemini API에
바로 묻고 답을 받는 파이썬 파일 하나입니다. 설치할 패키지도, SDK도, 서버도 없습니다.

```bash
git diff | python3 ask_gemini.py --role reviewer -
```

## 왜 만들었나

자기가 만든 것을 자기가 검수하면 같은 실수를 놓칩니다. 다른 회사 모델에게 물으면 다른
실수가 잡힙니다. 그리고 에이전트는 남의 돈과 자료를 함부로 쓰기 쉬워서 안전장치를 넣었습니다.

- **지출 한도**: 하루 요청 수와 월 예상 비용을 호출 전에 확인합니다. 에이전트가 반복에 빠져도 한도에서 멈춥니다.
- **비공개 자료 보호**: `--confidential`로 표시한 글은 무료 키로는 보내지 않습니다(무료 구간 입력은 구글 제품 개선에 쓰일 수 있음).
- **Pro 모델은 허락제**: 비싼 모델은 `--allow-pro`가 있어야 씁니다.
- **증거 먼저 검수**: `reviewer` 역할은 지적마다 원문을 인용해야 해서 지어낸 지적이 줄어듭니다.
- **분명한 종료 코드**: 한도 초과(3)와 API 오류(4)를 에이전트가 구분할 수 있습니다.

## 설치

파일 하나만 복사하면 끝입니다.

```bash
curl -O https://raw.githubusercontent.com/ktg1520-bit/gemini-bridge/main/ask_gemini.py
export GEMINI_API_KEY=...   # https://aistudio.google.com/apikey 에서 무료 키
python3 ask_gemini.py "안녕"
```

명령어로 설치하려면 `pipx install git+https://github.com/ktg1520-bit/gemini-bridge` 뒤 `gemini-bridge "안녕"`.
파이썬 3.9 이상, 리눅스·맥·윈도우.

## 사용법

```bash
python3 ask_gemini.py "제목 두 개 중 뭐가 나아? A: ... B: ..."      # 한 번 묻기
python3 ask_gemini.py -s 가격상의 --role advisor "무료+광고 vs 3천원?" # 이름 붙인 대화
python3 ask_gemini.py -s 가격상의 "학생이 대부분이면?"                 # 이어서 묻기
python3 ask_gemini.py -f 원고.md --role reviewer "이 원고 검수해줘"    # 글 파일 붙이기
python3 ask_gemini.py -f 화면.png "이 화면에서 어색한 곳은?"           # 이미지·PDF·소리·영상 붙이기
git diff | python3 ask_gemini.py --role reviewer -                    # 표준입력
python3 ask_gemini.py --json -q -o 결과.json "위험 3가지를 JSON 배열로" # JSON, 파일 저장, 조용히
python3 ask_gemini.py --usage         # 오늘·이번 달 사용량
python3 ask_gemini.py --sessions      # 저장된 대화 목록
python3 ask_gemini.py --show 가격상의  # 대화 기록 읽기
python3 ask_gemini.py --list-models   # 키로 쓸 수 있는 모델
```

역할: `reviewer`(검수, 지적마다 원문 인용), `advisor`(결론→근거→반대 의견). 내 역할은 기록
폴더의 `roles/<이름>.md`에 써 두고 `--role <이름>`으로 부릅니다. `--system`, `--system-file`로
직접 줄 수도 있습니다.

에이전트에게 알려 주는 글은 [`examples/`](examples)에 있습니다(CLAUDE.md·AGENTS.md에 붙일 글,
Claude Code 스킬, 커밋 전 검수 스크립트).

## 설정 (환경변수)

| 이름 | 기본값 | 설명 |
|---|---|---|
| `GEMINI_API_KEY` | 없음 | AI Studio 키. 없으면 `GEMINI_KEY_FILE`(기본: 기록 폴더의 `.key`)에서 읽음 |
| `GEMINI_BRIDGE_TIER` | `free` | `free`면 `--confidential` 차단. 유료 키면 `paid` |
| `GEMINI_BRIDGE_MODEL` | `gemini-3.5-flash` | 기본 모델 |
| `GEMINI_BRIDGE_HOME` | 스크립트 폴더(설치했으면 `~/.gemini-bridge`) | 기록 폴더: `usage.json`, `sessions/`, `roles/`, `prices.json` |
| `GEMINI_BRIDGE_DAILY_REQ` | `200` | 하루 요청 한도 |
| `GEMINI_BRIDGE_MONTHLY_USD` | `5` | 월 예상 비용 한도(달러) |
| `GEMINI_BRIDGE_LANG` | 시스템 언어 | `en` 또는 `ko`. 안내 글과 기본 역할의 언어 |
| `GEMINI_BRIDGE_API_BASE` | 구글 API | 프록시·시험용 주소 |

종료 코드: 0 성공, 2 사용법·설정 오류, 3 한도 초과(자체 한도 또는 429), 4 API 오류.
잠깐 생기는 오류(429, 5xx, 연결 끊김)는 두 번 다시 시도합니다(`--retries`로 바꿈).

비용은 토큰 수와 스크립트 안 단가표(2026-12-14 확인)로 계산한 예상값입니다. 단가가 바뀌면
기록 폴더에 `prices.json`을 두어 고칩니다: `{"gemini-3.5-flash": [1.5, 9.0]}` (100만 토큰당 달러, 입력·출력).

## 개인정보

키는 환경변수나 내 컴퓨터의 `.key` 파일에만 있고 `.gitignore`가 막습니다. 대화 기록은 내
디스크의 `sessions/`에만 남고, 붙인 이미지·문서는 보내기만 하고 기록에는 파일 이름만 남깁니다.

## 시험

```bash
python3 -m unittest discover -s tests -v
```

가짜 API로 돌아서 키도 인터넷도 필요 없습니다.

## License

MIT
