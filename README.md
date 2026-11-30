# ScholarFit (2026 가천 AX 챌린지, 팀 2232)

장학 공지에서 자격·서류·마감·중복 수혜 정보를 LLM으로 뽑고, 규칙 엔진으로 "나에게 맞는 장학금"을 판정하는 프로젝트입니다.

**바로 보기: https://scholarfit-8jn8.onrender.com** (시연 기준일 2026-10-01. 한동안 접속이 없었으면 첫 화면이 뜨는 데 1분쯤 걸립니다.)

## 0. 받기

zip 다운로드 대신 **`git clone`으로 받으세요.** zip으로 받으면 한글 파일 이름이 깨지고 줄바꿈이 바뀝니다.

```bash
git clone https://github.com/seoyeon-1018/AX_Challenge.git
cd AX_Challenge
git config core.hooksPath .githooks   # 커밋 전 개인정보 검사 켜기 (clone 후 한 번, 모두 꼭)
```

커밋할 때마다 `code/tools/pii_check.py`가 이번 커밋 파일을 검사한다. 안 가린 휴대전화, 가린 학번, 명단 모양(가린 이름 옆에 번호), 지운 공지·원본 첨부가 있으면 커밋을 멈추고 파일과 줄 번호를 알려 준다(값은 출력하지 않음). 오탐이 확실할 때만 `git commit --no-verify`로 넘기고 팀에 알린다. 저장소 전체 점검은 `python code/tools/pii_check.py --all`.

## 1. 웹 데모만 보기 (설치 필요 없음)

Python 3.12만 있으면 됩니다. Windows에서는 `python3` 대신 `python`이라고 입력합니다.

```bash
python3 web/server.py --today 2026-10-01    # 시연용: http://127.0.0.1:8000
python3 web/server.py                       # 오늘 날짜 기준
```

**시연과 영상은 꼭 `--today 2026-10-01`로 띄우세요.** 데모 데이터가 2026년 9~11월 공고라서, 오늘 날짜로 띄우면 진행 중인 공고가 거의 없습니다. 기준일을 바꾸면 화면 오른쪽 위에 "기준일 2026-10-01 (시연용)"이 표시됩니다.

자세한 내용은 [web/README.md](web/README.md)에 있습니다. 입력 항목 기준은 [evaluation/INPUT_ITEMS.md](evaluation/INPUT_ITEMS.md)를 보세요.

### 인터넷 주소로 열기 (Render 무료 배포)

내 컴퓨터를 켜 두지 않아도 인터넷 주소로 누구나 들어올 수 있게 합니다. 지금 배포된 주소는 **https://scholarfit-8jn8.onrender.com** 입니다. 설정은 저장소의 [render.yaml](render.yaml)에 있습니다.

1. [render.com](https://render.com)에 GitHub 계정으로 가입하고, 이 저장소 접근을 허용합니다.
2. **New → Blueprint**에서 이 저장소를 고르면 `render.yaml`대로 서비스가 만들어집니다. 1~3분 뒤 로그에 `공지 48건 로드…`가 나오면 성공입니다.
3. 이후에는 `main`에 push할 때마다 자동으로 다시 배포됩니다. **`main`에 올린 내용이 곧 공개 사이트에 반영되니** 실험은 다른 브랜치에서 합니다.

알아 둘 점:

- 기준일은 `--today 2026-10-01`로 고정되어 있습니다(시연용). 실제 오늘 기준으로 바꾸려면 `render.yaml`의 `startCommand`에서 `--today …`를 뺍니다.
- 무료 플랜은 15분 동안 접속이 없으면 잠들고, 다음 첫 접속에 약 1분이 걸립니다. **시연 직전에 한 번 열어서** 목록 → 상세 → 추천까지 눌러 두세요.
- 서버는 아무것도 저장하지 않습니다. 공고는 저장소 파일을 읽기만 하고, 학생 입력은 각자 브라우저(localStorage)에만 남습니다. 그래서 재시작이나 재배포를 해도 잃는 데이터가 없습니다.
- 화면에서 직접 설정할 때: Start Command `python web/server.py --host 0.0.0.0 --port $PORT --today 2026-10-01`, Build Command는 비워 두고, 환경변수 `TZ=Asia/Seoul`, `PYTHONUNBUFFERED=1`, `PYTHON_VERSION=3.12.7`을 넣습니다.

## 2. 스크립트까지 돌리기 (추출·규칙 구조화·평가).

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.lock.txt
```

| 하는 일 | 명령 | 비용 |
| --- | --- | --- |
| 엔진·화면 테스트 (설치 필요 없음) | `python3 -m unittest discover tests` → 엔진을 고친 뒤 `python3 tests/mutation_check.py`로 테스트가 오류를 잡는지 확인 | 무료 |
| 규칙 엔진 단독 실행 | `.venv/bin/python code/engine/rule_engine.py --profile evaluation/profiles/sample.json --rules evaluation/rules/demo50-haiku --sources evaluation/demo50_sources.csv --today 2026-09-01` | 무료 |
| 가상 학생 시험 | `.venv/bin/python code/eval/persona_test.py` | 무료 |
| 규칙 기반 기준선 | `.venv/bin/python code/eval/regex_baseline.py` | 무료 |
| Claude 추출 | `.venv/bin/python code/extract/extract_v2.py run ...` / `batch-submit ...` | **유료** |
| 추출 결과 → 규칙 구조화 | `.venv/bin/python code/engine/structure_rules.py run ...` | **유료** |

### Claude API 키 (유료 명령을 돌릴 때만)

키는 파일로 저장하고, 저장소와 채팅에는 절대 넣지 않습니다.

```bash
mkdir -p ~/.config/scholarfit && chmod 700 ~/.config/scholarfit
read -rs -p "API key: " K && printf '%s' "$K" > ~/.config/scholarfit/anthropic_key && unset K && echo
chmod 600 ~/.config/scholarfit/anthropic_key
```

**유료 실행은 한 사람만 합니다.** 비용 장부(`logs/api_spend.jsonl`)는 저장소에 없어서 사람마다 0부터 다시 시작합니다. 그래서 `--budget` 한도가 팀 전체 사용액을 반영하지 못합니다.

## 3. 저장소에 없는 것

| 없는 것 | 필요할 때 |
| --- | --- |
| 공지 원본 첨부 `corpus/*/raw/` (1.3GB) | 다시 추출할 때만 필요합니다. `.venv/bin/python code/extract/collect_population.py fetch`로 받습니다 (학교 서버, 1초 간격, 이어받기 가능) |
| 명단이 든 공지 94건 | 개인정보 때문에 지웠습니다(2026-11-30). 위 명령이 다시 받아도 `.gitignore`가 막으니 커밋하지 않습니다 |
| Qwen 모델 (3.2GB) | Qwen 구성(A)을 돌릴 때만 필요합니다. Ollama를 설치한 뒤 `ollama pull qwen3-vl:4b-instruct-q4_K_M` |
| 실행 로그·보고서·계획서 | 노션에서 공유합니다 |

## 4. 폴더

명령은 모두 저장소 최상위 폴더에서 실행합니다.

| 경로 | 내용 |
| --- | --- |
| `code/extract/` | 공지 수집·원문 전처리(`collect_population.py`, `pipeline.py`), LLM 추출(`extract_v2.py`, 스키마·프롬프트 v2.2) |
| `code/engine/` | 추출 사실 → 판정 규칙(`structure_rules.py`), 판정 엔진(`rule_engine.py`, 충족 / 불충족 / 모름) |
| `code/eval/` | 평가·분석 도구: 가상 학생 시험, 정답·비교 시트, 조건 빈도, 규칙 기반 기준선 |
| `code/tools/` | 커밋 전 개인정보 검사(`pii_check.py`, `.githooks/pre-commit`이 부름) |
| `code/archive/` | 끝난 일회성 스크립트 (보관용, 실행 가능). 실험 시점 코드는 `git tag`(예: `eval-B`)로 확인 |
| `web/` | 웹 데모 |
| `tests/` | 엔진 판별 테스트(사람이 정한 기대값), 화면 일치 테스트, 일부러 틀린 엔진 검사 |
| `config.json` | 수집·Qwen 설정 |
| `corpus/<공지번호>/` | 최근 2년 공지: `manifest.json`, `fulltext.txt`, 추출 결과 `outputs_v2/` |
| `cases/<이름>/` | 개발용 공지 6건 |
| `evaluation/` | 평가 데이터, 정답(`skeleton/gold/`), 구조화 규칙(`rules/`), 가상 학생(`personas.json`) |

## 5. 변경 내역

### 2026-11-30

- **인터넷 배포 설정 추가.** `render.yaml`로 Render 무료 플랜에 올리면 https://scholarfit-8jn8.onrender.com 으로 공개했다 (1장 "인터넷 주소로 열기").
- **개인정보 정리 (커밋 기록 전체를 다시 씀).** 예전에 받은 폴더에서 `git pull` 하지 말고 새로 clone한다.
- 선발·근로 배치 명단(가린 학번·이름, 담당자 연락처 등)이 들어 있던 공지 94건을 기록 전체에서 지웠다. 저장소의 공지는 642건 → 548건. 다시 받지 않도록 `.gitignore`에 막아 두었다.
- 휴대전화 번호는 기록 전체에서 `010-****-1234` 형태로 가렸다.
- 시연 목록에서 126163을 뺐다 (49건 → 48건). 나머지 48건의 판정 결과는 그대로다.
- `evaluation/feature_hits.csv`(조건 문장 모음)는 원문 문장이 그대로 들어 있어 지웠다. 필요하면 `code/eval/feature_stats.py`로 다시 만든다.
- 커밋 전 개인정보 검사 훅 추가 (`.githooks/pre-commit`, `code/tools/pii_check.py`, 테스트 13개). clone 후 `git config core.hooksPath .githooks`로 켠다 (0장).
- 시연 비교 수치를 48건 기준으로 다시 계산 (`EXPERIMENT_REPORT_1.md` 9장: 판정 일치율 88.8% → 88.3%).

### 2026-11-27

- 새 페이지 디자인(무한이 배너, 카드 목록, 지원 내용 한 줄, 마감 임박 칩, 권장 정보 접기) 반영.
  디자인 커밋이 11/25 오전 버전을 바탕으로 해서 사라졌던 11/25·11/26 웹 기능을 다시 합쳤다. 판정 결과 변화 없음.
- 작업 전에는 꼭 `git pull`로 최신을 받은 뒤 고친다 (예전 파일로 덮어쓰면 그사이 기능이 사라진다).

### 2026-11-26

판정 결과(추천 / 확인 필요 / 제외)는 데모 49건 × 가상 학생 17명 모두 그대로다. 화면 표시와 새 기능이 바뀌었다.

| 바뀐 것 | 내용 |
| --- | --- |
| 상세 화면 판정 일치 | 위쪽 판정 칸과 아래 체크리스트가 엔진 판정과 같은 말을 한다. 엔진은 "모름"인데 체크리스트만 "자동 체크"로 보이던 310건 → 0건. "본인 또는 보호자 거주"처럼 일부만 불충족인 문장은 "맞지 않는 조건"에 넣지 않는다. 분기 묶음(학번별·대상별 기준)도 택1처럼 고르지 않은 선택지를 불충족으로 보이지 않는다 |
| 마감 규칙 | 학생에게 보여 주는 마감은 학교·재단 마감 중 **가장 이른 날짜** (이전: 학교 마감이 있으면 학교 마감). 데모 49건은 바뀐 마감 0건 |
| 질문 답하기 | 공고 상세의 "직접 확인할 조건"에 [예][아니오] 버튼. 답하면 바로 다시 판정하고, 같은 질문이 있는 다른 공고와 메인 목록에도 적용. 답은 브라우저에만 저장, 메인 "초기화"로 함께 지움 |
| 목록 D-day | 메인의 두 공고 목록에 마감 D-n |
| 역산 할 일 카드 | 공고 상세에 "할 일 (마감에서 거꾸로 계산)". 공고에 적힌 날짜는 '원문', 공고에 없는 준비 기간은 기본값으로 계산한 '권장'(추천서 14일, 자기소개서·계획서 10일, 학교 직인·날인 7일, 서류 3일, 점검 1일 전). 기본값은 `code/engine/todo.py`의 `LEAD` |
| 테스트 | `tests/`: 사람이 기대값을 정한 엔진 판별 테스트, 화면 일치 테스트, 할 일 테스트 (33개). `tests/mutation_check.py`로 엔진을 일부러 틀리게 바꾼 15개 버전을 모두 잡는지 확인 |

### 2026-11-25

- Windows 실행 지원: 파일 읽기·쓰기 UTF-8 고정, 줄바꿈 자동 변환 끄기 (`.gitattributes`)
- 웹 데모 1단계 피드백: 마감일 못 찾은 공고는 "마감일 확인 필요"로 남김, 다른 캠퍼스 태그 공고는 따로 표시, 택1 조건 표시, 연락처 줄을 "문의"로, 시연 기준일 표시, 시연 목록 49건 (126180 제외)
