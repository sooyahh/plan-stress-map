# 조건 시험 계약 v1.0 (DECISIONS D-030·D-031)

프론트엔드(Manus)와 엔진 API(Claude Code) 사이의 약속. 필드를 바꾸면 `contract_version`을 올린다.

## 파일

| 파일 | 내용 |
|---|---|
| `input-catalog.schema.json` | `GET /api/catalog` 응답: 시나리오 3개(기본값 포함), 8개 변수(범위·단위·출처·안내문), 실패 기준, 고정 안내문 |
| `calculation-request.schema.json` | `POST /api/calculate` 본문: `contract_version`, `scenario`, `inputs`(8개 전부) |
| `calculation-response.schema.json` | 성공(`status: ok`) 또는 오류(`status: error`) |
| `examples/` | **실제 엔진으로 만든** 예시. `python -m app.engine_api.make_examples`로 다시 만든다 |

예시: `catalog.json`, `ok_02_default.json`(계획 유지), `ok_02_gap_shortfall.json`(2028-06부터 6개월 휴직 → 2029-01 전세 이전 달 현금 부족), `error_*.json` 5개. 예시 파일 = `{description, request, http_status, response}`.

## 꼭 지킬 것

- **단위는 엔진 단위.** 율은 소수(0.02 = 2%), 금액은 원(정수), 월은 `"YYYY-MM"`. 화면 표시는 카탈로그 `display_units[unit]`(scale·suffix)로 바꾼다. `real_income_gap`은 %p.
- **8개 값을 모두 보낸다.** 카탈로그에 없는 키를 보내면 `unknown_key`. 공백 기간이 0이면 `gap_start`는 `null`로 보내도 된다(0이 아니면 `missing_input`).
- **연동 계산은 서버가 한다.** 물가 → 교육비·배우자 소득 증가율, 실질 소득 차이 + 물가 → 고객 소득 증가율(D-029). 결과는 응답 `applied`에 있다. `gap_months`가 0이면 `applied`의 `gap_start`는 계산에 쓰이지 않으므로 숨긴다.
- **집값 입력(`home_price`)은 그 안의 매입 예산 대비 비율**(1 = 예산대로, D-041). 실제 매입 연도 가격(원)은 `applied`의 `home_price_actual`.
- **카탈로그의 `scenarios[].description`·`variables[].note`는 화면에 그대로 쓰는 문장**이다(존댓말, 내부 결정 번호 없음, 금액은 시나리오 값에서 생성). 공백 기간이 0이면 `gap_start`·`reemployment_ratio`·`gap_extra_spending`은 계산에 쓰이지 않는다(엔진 확인, 테스트 있음) — 세 입력을 함께 비활성화하고 `applied`에서도 숨긴다.
- **출처 상태는 모두 `unverified`.** 화면이 바꾸지 않는다. `notice` 문장을 결과 화면에 고정 표시한다.
- **`surrogate`는 항상 `null`**(예약). AI 예측처럼 보이는 문장을 쓰지 않는다.
- `engine_checks`가 비어 있지 않으면 경고를 표시한다(정상이면 빈 배열).
- 오류: `engine_error`만 HTTP 500, 나머지 코드는 400. `error.field`로 입력 칸을 강조한다.

## 결과 웹 데이터 (`results.schema.json`, D-034)

```
python -m app.engine_api.build_static     # app/manifest.yaml → app/static-data/results.json + figures/
```

- 결과 웹(`index.html`)은 `/static-data/results.json` 하나만 읽는다(같은 서버의 상대 경로). 숫자를 화면에 손으로 쓰지 않는다.
- 원본은 `app/manifest.yaml`에 적힌 실행 폴더 4개. AI를 다시 돌리면 manifest만 바꾸고 생성기를 다시 실행한다. 실행 폴더의 base.yaml·stress_space.yaml 해시가 지금 파일과 다르면 생성기가 멈춘다.
- 묶음: `plans`(세 안 기본 가정 결과·화면용 설명) · `stress_map`(2,000조합 비교, 깨진 이유, 안끼리 짝 비교) · `maps`(붕괴 지도 3장: 그림 + 엔진 격자 `margin[y][x]`·`fail[y][x]`, 변수 중요도) · `thresholds`(한 가지씩 임계값, 공백 시작월별 최소 공백 기간, 가장 가까운 붕괴 조건, 점검 규칙과 일치율) · `compare`(세 방법 × 예산 × 지표의 평균·최저·최고, 한 가지씩 기준선) · `meta`(생성 시각·커밋·실행 폴더별 해시).
- **`compare.ai_worse`는 AI 능동 탐색이 다른 방법보다 못한 칸 목록이다. 화면에서 숨기지 않는다**(부록 「AI 비판적 검증」 근거). `ranges_overlap: true`면 반복 범위가 겹쳐 차이가 우연일 수 있다고 함께 표시한다.
- `range_note`(범위는 미확인 임시값, 비율은 확률 아님)를 비율 가까이에 표시한다. `notice`는 고정 표시.
- 율은 소수, 금액은 원 정수. 그림은 `static-data/figures/`의 PNG(그림 안 글자는 이미 한국어).

## 서버

```
python -m app.engine_api.server          # http://127.0.0.1:8765/  (--port로 변경)
```

- 표준 라이브러리만 사용(추가 설치 없음). 이 컴퓨터(127.0.0.1)에서만 열림.
- `GET /api/catalog`, `POST /api/calculate`(본문 64KB 이하). 화면은 상대 경로(`/api/...`)로 부른다.
- 정적 파일은 `app/` 아래 `frontend/`·`static-data/`·`contracts/`만 내준다. 그 밖(엔진 소스 등)·폴더 목록은 404. `/`는 `/frontend/condition.html`로 이동.
- `.js`는 `text/javascript`로 보낸다(ES 모듈). HTML을 `file://`로 직접 열면 fetch가 막히므로 반드시 이 서버로 연다.
- 서버 오류 코드: 없는 경로 `not_found`(404), 허용 안 된 메서드 `invalid_request`(405), 본문 크기 초과 `invalid_request`(413).
- 계산 1회 응답 약 0.2초(이 PC, 실제 서버 호출).

## 검증 (2026-10-30)

- `tests/test_app_contract.py` 18개: 스키마·예시 일치, 기본값 = 엔진 직접 실행 결과(01·02·03c), 같은 입력점 = 붕괴 지도 판정(`ai.labels.label`), D-029 연동, 오류 코드
- AI 1단계 실행 `runs/20261029_175525_ai_stress_map/cases.csv` 앞 300행(100표본 × 3안)과 판정·최저 현금·처음 부족 월·원인 불일치 0
