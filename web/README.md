# ScholarFit 웹페이지 (초안)

## 실행

```bash
cd /root/workspace/AX_Challenge
.venv/bin/python web/server.py                       # http://127.0.0.1:8000
.venv/bin/python web/server.py --today 2026-10-01    # 기준일을 바꿔서 보기 (시연용)
```

설치할 것은 없다 (Python 표준 라이브러리 + `code/engine/rule_engine.py`).

## 구성

| 파일 | 역할 |
| --- | --- |
| `server.py` | 정적 파일 제공 + API. 공지 데이터와 규칙은 `evaluation/demo50_sources.csv`, `evaluation/rules/demo50-haiku`(`--sources`, `--rules`로 변경) |
| `static/index.html`, `app.js` | 메인: ① 입력 칸 ② 나에게 맞는 장학금 ③ 진행 중인 공고 |
| `static/notice.html`, `notice.js` | 공고 상세 (`notice.html?id=공지번호`) |
| `static/common.js`, `style.css` | 공통 도구, 스타일 |

## API

| 요청 | 결과 |
| --- | --- |
| `GET /api/notices` | 진행 중 공고 (마감일 ≥ 기준일). 마감일을 못 찾은 공고는 넣지 않는다 |
| `GET /api/notices/<id>` | 공고 상세 (추출 사실을 항목별로 묶음) |
| `POST /api/notices/<id>` `{"input": {...}}` | 상세 + 항목별 자동 체크 값(`auto`: T 충족 / F 불충족 / U 모름 / 빈칸 판단 정보 없음) + 이 공고 판정 |
| `POST /api/match` `{"input": {...}, "ids": [...]}` | 진행 중 공고 각각의 판정: 추천 / 확인 필요 / 제외 |

## 입력 항목 바꾸는 법

1. `static/index.html`에 칸(`fieldset.box`)을 추가한다. `name`이 API로 가는 키다.
2. `server.py`의 `to_profile()`에서 그 키를 규칙 엔진 프로필 키로 옮긴다 (`evaluation/profiles/sample.json` 참고).
3. 비운 칸은 프로필에 넣지 않는다 → 엔진에서 "모름"으로 처리되어 공고를 빼지 않는다.

입력 항목은 `evaluation/INPUT_ITEMS.md` 확정본(필수 7 + 권장 3 + 특수 사정)을 따른다.

## 상세 페이지 체크리스트

- 섹션 순서: 선발 기준 → 신청 일정(신청 기간 + 학교 마감) → 지원 내용 → 지원 자격(+사전 조건) → 제외 대상 → 중복 수혜 → 우대 사항 → 제출 서류·추천(+발급 기준, 추천) → 신청 방법 → 문의 → 기타. 주관 기관·대상 학기·캠퍼스는 제목 아래 한 줄 정보. 합치는 규칙은 `server.py`의 `SECTIONS`(`fields`, `tags`).
- 체크박스를 다는 섹션: 지원 자격, 제외 대상, 중복 수혜, 제출 서류·추천, 신청 방법 (`check=True`). 체크 기록 키는 원래 필드 기준이라 섹션을 합치거나 옮겨도 유지된다.
- 입력한 정보로 충족(T)이 확인되는 항목은 자동 체크("자동 체크" 표시). 불충족(F)은 "내 정보와 맞지 않음" 표시. 모름(U)은 엔진의 질문을 "확인할 것"으로 보여 준다.
- 특정 대상에만 걸리는 항목(`scope`)은 불충족이어도 확정하지 않고 모름으로 둔다 (엔진과 같은 원칙).
- 사용자가 직접 바꾼 체크는 자동 체크보다 우선하고, 공고별로 저장된다.

## 저장

입력값과 체크 기록은 브라우저 `localStorage`에만 저장된다 (`scholarfit.input`, `scholarfit.check.<공지번호>`). 서버는 아무것도 저장하지 않는다. 메인의 "초기화"는 입력값만, 상세의 "내 체크 지우기"는 그 공고의 체크만 지운다.

## 종료

서버를 띄운 터미널에서 `Ctrl+C`. 터미널을 잃었으면 `pkill -f web/server.py`.
