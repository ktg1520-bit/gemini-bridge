# gemini-bridge

AI 코딩 에이전트(Claude 등)가 셸에서 Gemini API에 바로 묻고 답을 받는 작은 도구입니다.
파이썬 표준 라이브러리만 쓰는 파일 하나라 설치가 필요 없습니다.

A single-file, zero-dependency CLI that lets an AI agent (or you) ask the Gemini API a question from the shell,
keep named multi-turn conversations, and stay inside daily/monthly usage caps.

## 기능 / Features

- 한 번 묻기, 이름 붙인 대화 이어가기(`-s 이름`), 파일 붙이기(`-f`), 표준입력(`-`)
- 미리 정한 역할: `--role reviewer`(지적마다 원문 인용), `--role advisor`(결론→근거→반대 의견)
- 사용량 기록과 한도: 하루 요청 수, 월 예상 비용(유료 단가 기준으로 계산)
- 무료 키 보호: `--confidential` 글은 무료 키(`GEMINI_BRIDGE_TIER=free`)일 때 보내지 않음
- Pro 모델은 `--allow-pro` 없이는 막음
- 대화 기록을 사람이 읽을 수 있는 `sessions/<이름>.md`로도 남김

## 사용법 / Usage

```bash
export GEMINI_API_KEY=...            # 또는 같은 폴더의 .key 파일 (저장소에 올리지 마세요)
python3 ask_gemini.py "질문"
python3 ask_gemini.py -s review1 --role reviewer -f draft.md "이 글 검수해줘"
python3 ask_gemini.py -s review1 "아까 지적한 3번 다시 설명해줘"
echo "긴 질문" | python3 ask_gemini.py -
python3 ask_gemini.py --usage
python3 ask_gemini.py --list-models
```

## 설정 (환경변수)

| 이름 | 기본값 | 설명 |
|---|---|---|
| `GEMINI_API_KEY` | – | AI Studio 키. 없으면 `GEMINI_KEY_FILE`(기본 `.key`)에서 읽음 |
| `GEMINI_BRIDGE_TIER` | `free` | `free`면 `--confidential` 요청 차단 |
| `GEMINI_BRIDGE_MODEL` | `gemini-3.5-flash` | 기본 모델 |
| `GEMINI_BRIDGE_HOME` | 스크립트 폴더 | 사용량·대화 기록 위치 |
| `GEMINI_BRIDGE_DAILY_REQ` | `200` | 하루 요청 한도 |
| `GEMINI_BRIDGE_MONTHLY_USD` | `5` | 월 예상 비용 한도(달러) |

종료 코드: 0 성공, 2 사용법·설정 오류, 3 한도 초과(자체 한도 또는 429), 4 API 오류.

단가표(`PRICES`)는 2026-12-14 기준이라 바뀔 수 있습니다.

## License

MIT
