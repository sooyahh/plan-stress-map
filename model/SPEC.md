# 현금흐름 엔진 명세 (SPEC) — v1.1

> **v2.0 (2026-11-08, D-041):** 이 명세는 엑셀 v2·v3 방식(`meta.calc_rules` 없음)이다. 11-07 최종안 방식(`calc_rules: final_2611`)의 차이는 `model/README.md` 「계산 기준 두 가지」와 DECISIONS D-041, 기준값은 `tests/test_final_plan.py`.


> v1.1 (2026-11-05): 엑셀 v3(11/03, `excel/afpk_excel_v3_20261105.xlsx`) 반영 [DECISIONS D-037]. ① `meta.base_month_flow`(false = 기초 잔액이 기준월 말 값, 기준월 흐름 0, 기준연도 반영 개월 2) ② 기본 제안 = 12월 500만 추가상환, 전액상환은 비교안 `03b_full_prepayment` ③ 전세대출 1.65억 ④ 노후 필요액·65세 준비자금을 세후·은퇴연도 초 기준으로(세전 방식은 `*_pretax_ref` 참고값) ⑤ 지표 추가: 전체 금융자산 고갈 나이, 전세 잔금일·자가 거래일 안전자금 여유. 엔진은 엑셀 v3와 v2(v2 입력으로 덮어쓰면)를 모두 ±1원 재현.
> v1.0 (2026-10-29): D20~D25 기본안 사용자 승인 [D-022]. 엑셀 방식으로 다시 씀 [DECISIONS D-020]. 수익(여유자금 이자·연금 운용수익·연금 인출)은 **연 1회**, 현금 계정은 **하나**, `cash`/`housing_fund` 분리와 잉여 배정 규칙(구 §6.11) 폐지, 보장성 보험료 물가 반영, 2026년은 10~12월 월별 → 연도별 2026 행. 엑셀 `excel/afpk_excel_v2_20261026.xlsx`의 수식을 열 단위로 옮겼고 대응표는 §14. 엑셀과 맞추며 정한 선택은 §12 D20~D25(D-022 확정)에 있다.
> 이전: v0.9 (2026-10-29) D-017·D-018 반영. v0.4 정적 모드(D-009), v0.3 주거 부족액 부호(D-008), v0.2 연도별 율·소득 공백 list·몬테카를로(D-002).

`model/cashflow.py`(현금흐름)와 `model/metrics.py`(결과 지표)를 만들 때 따르는 설계서다.
AI에게 엔진을 시키기 전에 이 문서를 먼저 읽히고, 이 문서와 코드가 어긋나면 **문서를 먼저 고친다**.

## 0. 읽는 법

| 표기 | 뜻 | 구현 방법 |
|---|---|---|
| **[엑셀 열]** | 엑셀 v2 `연도별CF`(또는 표시한 시트)의 그 열 수식을 옮긴 것 (예: [엑셀 T]) | 그대로 구현. 엑셀과 1원 단위로 대조 |
| **[기획안 §n]** | `docs/기획안/v2_2차회의검토안.md` n장에 근거가 있음 | 그대로 구현 |
| **[제안]** | 이 문서가 정한 계산 규칙. 팀 확정 전 | 구현하되 상수·함수 한 곳에 모아 바꾸기 쉽게 |
| **[미결 Dn]** | 결정이 필요. 기본안이 §12에 있음 | 기본안으로 구현하고 `assumptions_used`에 적용한 기본안 번호를 기록 |

- 엔진은 **세금·제도를 계산하지 않는다.** 소득은 실수령 입력을 그대로 쓰고, 세액공제 환급은 현금흐름에 넣지 않는다(참고 지표만) [기획안 §10, D-017]. 스톡옵션 행사이익 비과세는 `tax_exempt_assumed` 입력으로만 취급한다. 연금 인출세는 입력 세율(`withdrawal_tax_rate`)을 곱하기만 한다.
- 모든 값은 `cfg`(= `load_scenario()`가 돌려준 병합 결과)에서 읽는다. 숫자를 코드에 쓰지 않는다 (AGENTS.md 4장).
- base.yaml에 없는 값이 필요하면 임의로 정하지 말고 §12의 "추가 후보 키"를 사용자에게 제안한다.
- 엔진과 엑셀이 다르면 엔진을 억지로 맞추지 않는다. 어느 쪽이 맞는지 근거를 남기고, 엑셀 쪽 오류면 담당자 수정 요청 목록(`outputs/`)으로 정리한다. 의도된 차이는 §14.2와 테스트에 적는다 [D-020].

## 1. 호출 계약

```python
from model.config import load_scenario
from model.cashflow import simulate

cfg, spec = load_scenario("02_base_proposal")
result = simulate(cfg)
```

`simulate(cfg: dict) -> dict` (순수 함수. 파일 입출력·난수·현재 시각 사용 금지 → 같은 입력이면 같은 결과)

몬테카를로(§13)는 `simulate()`를 바꾸지 않는다. 난수는 `model/montecarlo.py`에서만 뽑아 **연도별 경로를 cfg에 써 넣은 뒤** `simulate()`를 부른다.

| 키 | 내용 |
|---|---|
| `opening` | 기준월 초(2026-10-01) 상태: 계정별 잔액, `net_worth`(스톡옵션 제외) [D20] |
| `monthly` | 월별 행 목록 (§8.1). 2026-10 ~ 종료 연도 12월 |
| `annual` | 연도별 행 (§8.2). 엑셀 `연도별CF`와 같은 열 |
| `metrics` | §9 지표 (엑셀 `출력` A~C + D-018 지표) |
| `checks` | §10 불변식 위반 메시지 목록. 정상이면 `[]` |
| `assumptions_used` | 적용한 [미결 Dn] 기본안 번호와 값 |

그리드 시나리오(04)는 `expand_grid()`로 펼친 케이스마다 `simulate()`를 한 번씩 호출한다.

## 2. 시간과 단위

- 금액은 원(KRW), 부동소수점 그대로 두고 **표시할 때만** 반올림한다. 예외: 신용대출 이자·원리금과 정기예금 이자는 엑셀처럼 원 단위 반올림 [엑셀 `신용대출_월별`·`예금보험`, D22·D23].
- **기준월 `meta.start`(2026-10)와 `meta.base_month_flow`** [D20, v1.1 D-037]: `false`(지금 base, 엑셀 v3 `시작월CF반영`=0)이면 `opening`은 기준월 **말** 잔액이고 기준월 흐름은 0, 계산은 다음 달(2026-11)부터. `true`(엑셀 v2)이면 `opening`은 기준월 1일 잔액이고 10월 급여·생활비가 들어간다. 어느 쪽이든 개인연금 납입·신용대출 상환·보험 해지는 다음 달(2026-11)부터 [엑셀 `월별CF_2026말`].
- 계산은 **연도 블록** 안에서 월 단위로 한다(§5). 소득·지출·이벤트는 월별로 만들고, 수익(여유자금 이자·연금 운용수익)과 은퇴 후 연금 인출은 **연 1회** 엑셀 수식으로 계산한다. 매월 복리 금지 [D-020].
- 반영 개월 `months_in_year(y)`: 기준연도 = `12 − 기준월 + (base_month_flow ? 1 : 0)`(v3 = 2, v2 = 3), 이후 12 [엑셀 C]. DC 부담금·연금 운용·국내주식 평가 기간도 이 개월 수를 따른다.
- 나이 = `연도 − birth_year`. 은퇴 연도 = `birth_year + retirement_age` = 2059, 마지막 연도 = `birth_year + end_age` = 2089 (95세 해 포함). 배우자는 동갑으로 보고 같은 해 은퇴 [엑셀 I·AL].
- 연 단위 입력(결혼·전세·자가·출산·차량 교체)은 해당 연도 **1월**에 발생한다. 엑셀은 연 단위 행이라 연말 결과가 같다 [미결 D1].
- 성장·물가는 **매년 1월 계단식**: `index(y) = (1+rate)^(y−2026)` (2026 = 1.0) [엑셀 H·Y 등].
- **연도별 율 입력**: `economy.*`의 율과 `pension.dc_return`은 숫자 하나 또는 `{연도: 율}` dict. dict에 없는 연도는 오류로 중단한다. 지수는 `index(y) = ∏_{k=2027..y} (1+rate_k)`, 수익률은 그해 율을 연 1회 공식(§6.10)에 넣는다. 시나리오 YAML은 숫자만 쓰고, dict는 몬테카를로 래퍼(§13)가 cfg에 직접 넣는다.
  - 고객 소득: `client_income_growth`, 지수 기준 2026
  - 배우자 소득: `spouse_income_growth`, 지수 기준 **결혼 연도** (`(1+g)^(y−결혼연도)`) [엑셀 I]
  - 생활비·월세·관리비·보장성 보험료·부모 지원·은퇴 생활비·차량 교체비·공적연금·자녀 `living`: `inflation`
  - 자녀 `education`·`tuition_annual`: `education_inflation` (엑셀은 둘 다 물가상승률 하나. 지금 값이 같아 결과 같음, §14.2)
  - 주택 가격: `housing_growth`
  - **명목 고정**: 저축성 보험료, 결혼비·배우자 현금, 출산 초기비용, 육아휴직 감소액, 대출 상환액, 소득 공백 추가지출·건보료, 퇴직금 현금화액, 스톡 거래 [엑셀 AB·AD·AE·J·AH]

## 3. 입력 → 용도 (base.yaml 키 매핑)

| 키 | 용도 |
|---|---|
| `income.client_net_monthly` | 고객 월 실수령(2026). 세전 `client_gross_annual`은 **DC 회사 부담금 계산에만** 사용 |
| `spending_monthly.*` | 결혼 전 지출. 그 밖의 생활비 = 합계 − `rent` − `maintenance` − `insurance` (= 140만) [엑셀 `생활비_1인`]. `rent`·`maintenance`는 결혼 전 주거비 |
| `insurance.protection` | 결혼 전 보장성 보험료(합계 15만), 물가 반영 |
| `insurance.savings_policy` | 저축성 35만(명목), 해지 월 전까지 납입. 해약환급금 400만 |
| `assets.*` / `liabilities.credit_loan` | `opening` 잔액 (§4) |
| `pension.*` | DC 부담률·수익률, 공적연금, 인출 세율 |
| `life_events.*` | §6 이벤트 |
| `post_marriage.household_spending_monthly` | 결혼 후 생활비 합계(320만, 2026년 가격). 그 밖의 생활비 = 합계 − `rent_monthly` − `maintenance_monthly` − `protection_insurance_monthly` (= 230만) [D-015·D-016, 엑셀 `생활비_부부`] |
| `post_marriage.rent_monthly` / `maintenance_monthly` | 결혼 후·전세 전 월세·관리비 |
| `post_marriage.protection_insurance_monthly` | 결혼 후 부부 보장성보험(30만). 엑셀은 본인 15만 + 배우자 15만 |
| `post_marriage.jeonse_maintenance_monthly` | 전세 기간 관리비(10만, 임시값) [미결 D7] |
| `post_marriage.personal_pension_each` | 결혼 후 부부 각 개인연금 |
| `child_costs_monthly` | 자녀 나이별 월 비용(2026 현재가치) |
| `child_benefits.*` | `include: false`면 반영 안 함 [D-017] |
| `tax_credit.*` | 참고 지표(§9). `as_cash_inflow: false`면 현금흐름 0 |
| `stock_option.*` | §6.9 |
| `economy.*` | §2 성장·물가·수익률. `deposit_return_after_tax`는 **연초 현금 전체**에 붙는 여유자금 이자율 [엑셀 T] |
| `plan.*` | 시나리오 스위치 (§7) |
| `shocks.*` | 시험용 충격 (§7) |

## 4. 계정

**현금 계정은 하나다** [D-020]. 비상자금은 계정이 아니라 현금 잔액과 비교하는 **목표값**이다(§6.12, D-018). 아래 계정 사이 이동은 지출이 아니다.

| 계정 | 기준월 초 잔액 | 수익 | 비고 |
|---|---|---|---|
| `cash` | 입출금 500만 | 연초 잔액(양수)에 `deposit_return_after_tax`, 연 1회 [엑셀 T] | 모든 현금 유입·유출이 여기로. **음수 허용**(아래) |
| `deposit_a` / `deposit_b` (잠긴 예금) | 각 1,000만 | 약정 이자를 만기 월에 한 번 [D23] | 만기 월에 원금+이자가 `cash`로. 만기 전에는 가용 현금에서 제외 [엑셀 `예금보험`] |
| `stocks_domestic` | 500만 | `invest_return_after_tax`, 현금흐름 미반영 재투자 [엑셀 BF] | 순자산에만 반영. 인출하지 않는다 |
| `pension` (DC + 개인연금 한 풀) | DC 1,200만 + 개인연금 0 | `pension_return`, 연 1회 [엑셀 AX] | 은퇴 전 인출 없음(퇴직금 현금화 제외). `dc_return`과 `pension_return`이 다르면 오류 [D24] |
| `insurance_savings` | 환급금 400만 | — | 해지 월에 `cash`로. 유지안은 §6.1 |
| 주거자산 | 월세 보증금 2,000만 | 주택만 `housing_growth` [엑셀 BI] | 보증금 → 전세 보증금 → 주택. 유동성·은퇴자금 제외 |
| 차량 | 2,000만 | 0% [엑셀 BH] | 교체 연도에 교체비(지수 적용)로 갱신 |
| 보유 스톡(평가) | 0 | — | 행사 연도 ~ 판매 전 연도 말 `shares × fmv_at_exercise` [엑셀 BG] |

- **현금 음수**: 엑셀처럼 현금이 모자라도 다른 계정을 자동으로 헐지 않고 현금을 음수로 둔다. 음수 현금에는 이자가 붙지 않는다(`MAX(0, 기초현금)`). "현금이 처음 마이너스가 되는 나이"를 지표로 낸다(§9). 구 §6.12의 인출 순서·감액 규칙과 `unfunded`는 폐지한다 [엑셀 BN, D-020].
- 스톡옵션 권리(2,000주)는 `opening.net_worth`와 어느 계정에도 넣지 않는다 [기획안 §3].
- 부채는 계정이 아니라 잔액 항목: `credit_loan_balance`, `jeonse_loan_balance`, `mortgage_balance`를 분리한다 [엑셀 `부채_연도별`].
- 교육계좌를 두지 않는다. 등록금은 지급 연도 현금에서 지출한다 [기획안 §8].
- 이중 배정 방지: 같은 돈은 한 계정에만 있다. 예외 [D-018]: 전세·자가 자기자금은 현금 전체(비상자금 포함)에서 나가고, 이전 직후 비상자금 부족액과 회복 월을 지표로 남긴다.

## 5. 처리 순서 (연도 블록)

연도 `y`마다(기준연도는 10~12월, 이후 1~12월) 이 순서로 처리한다. 코드에서도 같은 순서의 함수 호출로 쓴다.

1. **연초 상태**: 기초 현금 `cash_start`, 연금 기초 `pension_start`, 잠긴 예금, 부채 잔액.
2. **월별 흐름 생성** (잔액에 의존하지 않는다): 각 월의 소득(§6.13), 정기 지출(§6.2~§6.8), 부채 상환(§6.2·§6.5·§6.7), 개인연금 납입·DC 부담금(§6.10), 일회성 이벤트(§6.1~§6.9). 모두 입력과 연·월만으로 정해진다.
3. **연 1회 항목** (엑셀 수식, 2의 연간 합계 사용):
   - 여유자금 이자 `cash_interest = MAX(0, cash_start) × deposit_return_after_tax`. 기준연도는 0 [엑셀 T].
   - 퇴직금 현금화 `W`, 연금 운용수익 `AX`, 은퇴 후 연금 인출 `AY`·`V` (§6.10·§6.11).
4. **월별 잔액 진행**: `cash_m = cash_{m−1} + 그 달 유입 − 그 달 유출`. 3의 항목은 이렇게 월에 놓는다 [제안, 연말 잔액은 엑셀과 같고 월 경로만 정함]:
   - `cash_interest`, `AX`: 12월 말
   - `W`: 공백 시작 월 (현금 +, 연금 −)
   - 연금 인출 `AY`(연금 −)·`V`(현금 +): 은퇴 연도 각 월에 1/12씩 (은퇴 후 월 현금이 연중에 출렁이지 않게)
5. **연말 기록**: `annual` 행(§8.2, 엑셀 열과 같은 이름), 지표용 시계열, 불변식 검사.

## 6. 이벤트별 규칙

### 6.1 저축성보험
- `plan.cancel_savings_policy: true` → `cancel_month`(2026-11)에 환급금 400만 원이 `cash`로. 해지 월부터 저축성 보험료 35만 원 납입 중단(기준월 10월은 납입) [엑셀 `월별CF_2026말` 8·17행]. 손실 100만 원(납입 500만 − 환급 400만)은 순자산에서 다시 빼지 않는다 [기획안 §4].
- `false`(03a) → 월 35만 원(명목)을 은퇴 전까지 납입하고 `insurance_savings`에 적립(납입 종료 시점은 [제안], 약관 없음). 순자산에 포함. 적립률은 [미결 D10]. 엑셀에는 이 경로의 대조값이 없다.

### 6.2 신용대출
- `loan.schedule()`을 `plan.loan_prepayment`로 호출한다. 첫 상환은 기준월 다음 달(2026-11). `month`는 회차(`prepay_after`)로 바꾼다. 기본안(02, D-037): 2026-12에 정상 2회차 후 500만 원 추가상환(재원 = 12/31 만기 예금 A) → 남은 4,490,291원을 34회 재산정(월 143,940원), 2029-10 완제, 총 이자 502,402원 [엑셀 v3 상환방식 2]. 잔액 9,490,291원 전액 상환안(총 이자 98,729원)은 비교안 `03b_full_prepayment` (D-017~D-036에는 이쪽이 기본안).
- 이자·원리금은 원 단위 반올림: 이자 = `ROUND(기초잔액 × 연이율/12)`, 원리금 = `ROUND(PMT(연이율/12, 남은 회차, 잔액))`, 추가상환 후 재산정 [엑셀 `신용대출_월별`, D22].
- 이자와 원금을 나눠 기록한다(이자 = 소비, 원금 = 부채 감소) [엑셀 AM·AN]. 중도상환수수료 = `prepayment_fee` × 추가상환액 [엑셀 AO].

### 6.3 예금 만기
- 예금 A: 2026-12 말, B: 2027-06 말 만기에 원금 + 약정 이자가 `cash`로 [기획안 §5].
- 이자 = `ROUND(원금 × rate_after_tax × 약정개월/12)`. 엑셀은 가입일(A 2026-01-01, B 2026-07-01)부터 12개월 전체 이자(각 200,000원)를 준다. 약정 기간은 `term_months` [D23] (구 D11 "기준월 이후 경과분만"은 엑셀과 달라 폐지 제안).
- 중도해지는 기본안에서 하지 않는다. `early_termination_rate`는 "긴급 시 동원 가능 현금" 참고 지표에만 쓴다 [엑셀 `월별CF_2026말` 30·31행].

### 6.4 결혼 (2028-01)
- 1월에 배우자 현금 `cash_before_marriage`(3,000만) 유입, 결혼비 `client_cost + spouse_cost`(2,200만) 유출. 둘 다 명목 [엑셀 N·AE]. 순액 800만 증가 (구 v0.9의 "2,000만 순합산 → housing_fund"와 순액 기준이 다르다: 엑셀은 고객 결혼비 1,200만도 현금에서 낸다).
- 이 연도부터 배우자 소득(§6.13), 결혼 후 생활비·보험료(§6.2 표), 배우자 개인연금이 적용된다.

### 6.5 정기 지출 (월 금액, 해당 연도 지수 적용)

| 항목 | 결혼 전 | 결혼 후 ~ 은퇴 전 | 은퇴 후 | 엑셀 |
|---|---|---|---|---|
| 그 밖의 생활비 | `spending_monthly` 합계 − 월세 − 관리비 − 보험 (140만) | `household_spending_monthly` − `rent_monthly` − `maintenance_monthly` − `protection_insurance_monthly` (230만) | 0 | Y |
| 은퇴 생활비 | — | — | `couple_monthly_spending_present_value` (300만) | AP |
| 월세 | `spending_monthly.rent` | `post_marriage.rent_monthly` | (전세 전이면 계속) | Z, 전세 연도부터 0 |
| 관리비 | 월세 기간 `spending_monthly.maintenance` / 결혼 후 `post_marriage.maintenance_monthly` → 전세 기간 `jeonse_maintenance_monthly` → 자가 `home_purchase.maintenance_monthly` | 같음 | 같음 (`maintenance_insurance_separate: true`) | AA |
| 보장성 보험료 | `sum(insurance.protection)` (15만) | `protection_insurance_monthly` (30만) | 같음 (`maintenance_insurance_separate: true`) | AB, **물가 반영** (회의록 7) |
| 저축성 보험료 | 해지 월 전까지 35만(명목) | | | AB |

- 지수는 모두 `inflation`. 은퇴 후 `maintenance_insurance_separate: false`면 관리비·보험료를 0으로 둔다(300만에 포함) [D-017].
- 결혼 후 기본 생활비에 자녀 비용을 넣지 않는다 (C8).

### 6.6 전세 이전 (2029-01)
- 1월에: 기존 월세 보증금 2,000만 회수(+), 전세대출 1억 5,000만 실행(+), 전세 보증금 2억 4,000만 지급(−) [엑셀 P·Q·AI]. 현금 기준 자기자금 7,000만이 나간다(base `own_funds` 9,000만 = 반환 보증금 2,000만 + 현금 7,000만과 같음).
- 대출을 자동으로 늘리지 않는다. 현금이 모자라면 현금이 음수가 된다(§4).
- 전세대출 이자 = `loan × loan_rate / 12` 매월(연 675만), 원금 상환 없음, 전세 연도 ~ 자가 전년 [엑셀 `부채_연도별` G]. 이자 = 소비(AM).
- 월세는 이 연도부터 0, 관리비는 `jeonse_maintenance_monthly`.
- 주거 부족액·이전 직후 비상자금 지표는 §9.

### 6.7 자가 (2034-01)
- 매입가 = `price_present_value × (1+housing_growth)^(2034−2026)` [엑셀 `주택매입가`].
- 1월에: 전세 보증금 2억 4,000만 회수(+), 전세대출 1억 5,000만 일시 상환(원금, −), 주담대 = 매입가 × `max_ltv` 실행(+), 매입가 × (1 + `acquisition_cost_rate`) 지급(−) [엑셀 P·Q·AN·AI].
- 주담대: `mortgage_rate`·`mortgage_years` 원리금균등, 매입 연도 1월부터 매월 상환. 월 이자·원금은 반올림하지 않는다. 연 합계가 엑셀 `-CUMIPMT`·`-CUMPRINC`와 같다 [엑셀 `부채_연도별` L·M].
- 주택 자산 = 매입가 × `(1+housing_growth)^(y−2034)` [엑셀 BI]. 관리비·보유세 = `home_purchase.maintenance_monthly` × 지수.

### 6.8 출산·자녀 / 부모 지원 / 차량
- 출산(2030-01, 둘째 2033-01): 초기비용 500만 **명목** [엑셀 AD]. 자녀 나이 = 연도 − 출생연도, 0~22세에 해당 나이 행의 (`living` × `inflation` 지수 + (`education` × 12 + `tuition_annual`) × `education_cost_multiplier` × `education_inflation` 지수)를 낸다. 월 비용은 매월, 등록금은 3월·9월 반씩 [미결 D17, 연 합계는 엑셀 AC와 같음]. 23세부터 0.
- 육아휴직: 출생 연도 배우자 소득에서 `MIN(12, spouse_parental_leave_months) × (net_monthly_at_marriage − spouse_net_during_leave)`(= 월 100만, 명목)를 뺀다. 출생 1월부터 그 개월 수만큼 매월 [엑셀 J]. (구 v0.9 "150만으로 대체"는 배우자 소득 상승분만큼 엑셀과 달라 바꿈.)
- 부모급여·아동수당: `child_benefits.include: true`일 때만 [엑셀 O].
- 부모 지원: `birth_year + from_age`(2034) ~ `end_year`(2058) 매월 `monthly_present_value × inflation` 지수 [엑셀 AF].
- 차량 교체: `first_year`(2036)부터 `every_years`마다, 나이 ≤ `last_age`(75)인 해 1월에 `cost_present_value × 지수 − disposal_value` 지출(2036·2046·2056·2066). 차량 자산은 교체 연도에 `cost_present_value × 지수`로 갱신, 그 밖에는 직전 값 [엑셀 AG·BH].

### 6.9 스톡옵션
- 행사 성립 = `exercise_shares > 0` 이고 `exercise_month`가 `exercise_window` 안이고, 고객의 `separation: true` 공백 시작 월이 행사 월보다 앞서지 않을 것(같은 달이면 성립) [엑셀 `행사가능`, D-014].
- 성립하면 행사 월에 `shares × strike` 유출 [엑셀 AJ]. `tax_exempt_assumed: false`면 엔진이 중단한다(세금 계산 안 함, §0). 엑셀은 세율 26.4% 경로가 있으나 따르지 않는다(§14.2).
- 판매: `MAX(sale_year, 행사 연도)`의 12월에 `shares × sale_price × (1 − transaction_cost_rate)` 유입 [엑셀 R, `실효판매연도`]. 구매비를 판매 연도에 다시 빼지 않는다 (C7).
- 보유 평가: 행사 연도 ≤ y < 판매 연도의 연말 `shares × fmv_at_exercise`를 순자산에 [엑셀 BG].
- 성립하지 않고 `exercise_shares > 0`이면 `stock_option_lapsed: true`.
- 행사 재원 판정은 §9 (직전 연도 말 현금 − 2026년 비상자금 목표).

### 6.10 연금
- 개인연금 납입: 고객 = 근무한 달(공백 월 제외)마다 `max(plan.personal_pension_monthly, 결혼 후 personal_pension_each)`, 기준월 다음 달(2026-11)부터 [엑셀 AK, 미결 D6]. 배우자 = 결혼 연도 ~ 은퇴 전 매월 `personal_pension_each` [엑셀 AL]. 복귀 후 납입액은 소득 비율과 무관하게 같다.
- DC 회사 부담금: 근무한 달마다 `client_gross_annual × 고객 소득 지수 × dc_employer_rate / 12`. 재취업 후 달은 × `reemployment_income_ratio`. 기준연도는 10~12월 3개월 [엑셀 AV, D21].
- 연금 납입 합계 `AW` = 고객 + 배우자 개인연금 + DC.
- 연금 운용수익 (연 1회): `AX = ((pension_start − W) × r + AW × r/2) × months_in_year/12`, `r = pension_return` [엑셀 AX]. 은퇴 후 인출은 운용수익 기준에서 빼지 않는다(연말 인출로 봄).
- 퇴직금 현금화 `W` = 공백 시작 연도에 `MIN(severance_cash_out, pension_start + AW)` [엑셀 W]. 연금에서 빠지고 현금으로 들어온다.
- 연금 기말 = `pension_start + AW + AX − W − AY` [엑셀 AZ].
- 공적연금: `pension.public.include`이고 나이 ≥ `start_age`면 매월 (`client_monthly_present_value` + 결혼 후 `spouse_monthly_present_value`) × `inflation` 지수 [엑셀 U]. **미확인 추정치**이므로 결과에 표시하고 제외 결과(시나리오비교 ⑫)를 함께 본다.
- 세액공제(참고): `y`년 값 = `MIN(전년 고객 납입, 한도) × client_pension_rate + MIN(전년 배우자 납입, 한도) × spouse_pension_rate + MIN(전년 월세 (기준연도 다음 해는 1~9월 기납부 포함), rent_limit) × rent_rate` [엑셀 BL]. 1~9월 기납부 월세(450만)는 base에 키가 없다 [D25]. `as_cash_inflow: false`면 현금 0 [엑셀 S].

### 6.11 은퇴 (2059-01~)
- 고객·배우자 근로소득 0, 개인연금 납입·DC 중단. 생활비는 §6.5 표(은퇴 생활비 300만 + 관리비 + 보험료). 주담대 상환은 계속.
- 연금 인출 (연 1회 계산): `need = MAX(0, 그해 유출 합계 − (그해 연금 인출 외 유입 합계))`, 유입 합계에는 여유자금 이자·공적연금·퇴직금 현금화가 들어간다. `AY = MIN(MAX(0, pension_start + AW + AX − W), need / (1 − withdrawal_tax_rate))`, 세후 유입 `V = AY × (1 − withdrawal_tax_rate)` [엑셀 AY·V]. 그래서 연금이 남아 있는 동안 현금은 줄지 않는다.
- 연금이 바닥나면 모자란 지출은 현금에서 나가고, 현금도 음수가 될 수 있다(§4). 주택 자산은 인출하지 않는다 [D-017].

### 6.12 비상자금 목표
- 기준연도 판정 [엑셀 `월별CF_2026말` C45]: `emergency_fund_target > 0`이면 그 값, 0이면 `emergency_fund_months × (12월 그 밖의 생활비 + 월세 + 관리비 + 보장성 보험료 + 다음 달 신용대출 원리금)`. 02 = 6 × (140 + 50 + 10 + 15 + 0)만 = 12,900,000. 판정 대상은 2026년 말 현금.
- 그 뒤 매월 목표 [D4 확정, D-024]: 같은 식을 그 달 지출로 계산(주거비에 전세 이자·주담대 원리금 포함, 은퇴 전까지). 엑셀에는 없다. D-018 지표(§9)에만 쓴다.

### 6.13 소득 / 소득 공백
- 고객 근로 실수령(월) = `client_net_monthly × 고객 소득 지수 × (근무 월 1 / 공백 월 0 / 복귀 후 월 reemployment_income_ratio)`, 은퇴 전까지 [엑셀 E·F·G·H].
- 배우자 근로 실수령(월) = 결혼 연도 ~ 은퇴 전 `net_monthly_at_marriage × (1+spouse_income_growth)^(y−결혼연도)` [엑셀 I]. 육아휴직 감소는 §6.8.
- `shocks.income_gap`(`who`, `start`, `months`, 기본 months=0) [D-012·D-013·D-017]: 공백 월 고객 소득 0, 개인연금·DC 중단. 공백 월마다 `extra_spending_monthly + health_insurance_monthly` 지출(명목) [엑셀 AH]. 복귀 월부터 소득·DC는 × `reemployment_income_ratio`. 퇴직금 현금화는 §6.10. 실업급여 등 대체 소득은 미확인이라 넣지 않는다.
  - 엑셀 공백 유형 ↔ 저장소 [D-024, 엑셀 시나리오비교와 같은 구성, 공백 시작 2028-01]: 1 휴직·무급 = `05a`(`separation: false`, ③)·`05e`(+ 스톡, ⑧), 2 퇴사 후 재취업 = `05b`(④)·`05d`(+ 스톡 → 권리 소멸, ⑦), 3 조기은퇴 재취업형 = `05c`(2049-01, 55세, ⑤), 3 소득 없음 = `05f`(120개월 공백, ⑭). 엑셀의 유형별 지출 스위치(추가지출은 유형 2만, 건보료는 유형 2·3)는 저장소에서 시나리오 키 값으로 대신한다.
  - 엑셀 유형 3 "은퇴까지 소득 없음"(시나리오비교 ⑭)은 새 키 없이 은퇴 전 마지막 달까지 이어지는 공백(2049-01부터 120개월, `separation: true`, 건보료만)으로 표현한다. 엔진 결과가 엑셀 ⑭와 일치함을 확인(`tests/test_engine_vs_excel.py`).
  - 공백 하나(dict) 또는 여러 개(list)를 받는다. 기간이 겹치면 오류. list는 몬테카를로 래퍼(§13)가 넣는다.
  - `separation: true` 공백 시작이 행사 월보다 앞서면 스톡 권리 소멸(§6.9) [D-014].

## 7. 시나리오 스위치의 의미

| 키 | 효과 |
|---|---|
| `plan.cancel_savings_policy` / `cancel_month` | §6.1 |
| `plan.loan_prepayment.amount` / `month` | §6.2. 0이면 추가상환 없음, `"all"`이면 전액 |
| `plan.personal_pension_monthly` | 결혼 전 고객 개인연금. 결혼 후는 D6 |
| `plan.emergency_fund_target` / `emergency_fund_months` | §6.12 |
| `stock_option.exercise_shares` / `exercise_month` / `sale_price` / `sale_year` | §6.9 |
| `shocks.income_gap` | §6.13 |
| `pension.public.include` | §6.10 |
| `life_events.home_purchase.max_ltv` / `acquisition_cost_rate` | §6.7 |
| `shocks.education_cost_multiplier` | §6.8 |
| `life_events.child.count` / `birth_years` | §6.8. `count`와 `len(birth_years)`가 다르면 오류 |
| `child_benefits.include` / `tax_credit.as_cash_inflow` | §6.8 / §6.10 |
| `economy.*`, `pension.dc_return` | §2 (숫자 또는 연도별 dict) |

**정적(static) 모드** [D-009]: 골든값 테스트를 위해 아래 11개 율을 모두 0으로 덮어쓴 입력을 `simulate()`에 넣을 수 있어야 한다. 별도 플래그는 만들지 않는다.
- `economy`: `client_income_growth`, `spouse_income_growth`, `inflation`, `education_inflation`, `housing_growth`, `deposit_return_after_tax`, `invest_return_after_tax`, `pension_return` (8개)
- `assets.deposit_a.rate_after_tax`, `assets.deposit_b.rate_after_tax`
- `pension.dc_return`
- 정적 모드는 검산 전용이다. 엑셀 `구조검산`(수익률 5종만 0, 소득·물가 성장은 유지, 매입가는 주택상승률 그대로)과 범위가 다르다 → §14.2.

## 8. 출력

### 8.1 `monthly` 행 (열 이름 고정)
`month`("YYYY-MM"), `age`, `client_income`, `spouse_income`(육아휴직 감소 반영), `public_pension`, `pension_withdrawal_net`, `other_inflow`(예금 만기·환급금·배우자 현금·보증금 회수·대출 실행·주식 판매·이자 등 일회성), `living`(그 밖의 생활비 + 은퇴 생활비), `rent`, `maintenance`, `insurance`, `child_cost`, `parent_support`, `loan_interest`, `loan_principal`(신용·전세·주담대 원금, 추가상환 포함), `pension_paid`(고객 + 배우자 개인연금), `event_outflow`(결혼비·출산비·보증금·매입·차량·스톡 행사·공백 추가비용), `net_cashflow`, `cash`, `pension`(DC + 개인연금), `dc_employer`, `credit_loan_balance`, `jeonse_loan_balance`, `mortgage_balance`, `emergency_target`, `emergency_gap`(= max(0, 목표 − `cash`)).

### 8.2 `annual` 행
엑셀 `연도별CF` 열과 1:1. 열 이름과 엑셀 열 대응은 §14.1. 연말 잔액, 연간 합계, 순자산, 현금 항등식 차이(0이어야 함).

### 8.3 `runs/` 폴더
실행마다 `runs/YYYYMMDD_HHMMSS_<시나리오>/[caseNN/]`: `inputs.yaml`(기존), `loan_schedule.csv`(엔진이 쓴 엑셀식 일정), `monthly.csv`, `annual.csv`, `metrics.json`(지표 + `checks` + `assumptions_used`). 상위 폴더에 `meta.json`(기존 + `engine_version`, `git_dirty`(추적 파일 미커밋 변경 여부), 케이스별 불변식 위반 수). 그리드 실행은 상위 폴더에 `summary.csv`(케이스 라벨 + 지표, 키는 `A.min_cash_end`처럼 펼침). 과거 실행 폴더는 덮어쓰지 않는다 (AGENTS.md 7장).

## 9. 결과 지표 (엑셀 `출력` 시트와 같은 정의)

`model/README.md`의 지표 정의 표는 이 절과 같은 내용이다(2026-10-29 맞춤). 바꿀 때는 둘을 함께 고친다.

**A. 핵심 결과** [엑셀 `출력` A표]
| 지표 | 정의 |
|---|---|
| 신용대출 완제월·총 이자 | `loan.schedule()` 결과 |
| 2026년 말 현금·비상자금 판정 | 2026-12 말 `cash`, §6.12 목표와 비교(여유 = 현금 − 목표) |
| 최저 기말현금·발생 연도 | 연말 `cash_end`의 최솟값과 그 연도 (연 단위). 보조: 월말 `cash` 최솟값과 그 월(엑셀에 없음) |
| 현금이 처음 마이너스가 되는 나이 | 연말 `cash_end < 0`인 첫 해의 나이, 없으면 "부족 없음" |
| 주거 부족액 | C표 전세·자가 행 |
| 부채 잔액 | 2026말 / 전세 연도 말 / 자가 연도 말 총부채 |
| 개인연금 납입 유지 | 기준연도 다음 해 ~ 은퇴 전, 고객이 근무하지 않은 달 수 합계(`12 − E − G`). 0이면 유지 [엑셀 BM] |
| 65세 준비자금 | C표 은퇴 행의 가용자금 = 은퇴 직전 연말 연금 × (1 − 인출세율) + max(0, 현금) (세후, v1.1) |
| 노후 부족액 | C표 은퇴 행의 부족액 |
| 스톡옵션 | 미구매 / 행사·판매 연도와 순유입(판매대금 − 행사비) / 권리 소멸 |
| 세액공제 가능액 합계(참고) | §6.10 참고값 합계 |

**B. 은퇴 결과** [엑셀 `출력` B표]: 은퇴 직전(2058 말) 연금자산·현금, 은퇴 첫해 생활비·공적연금·연금 인출(세후), 필요 노후자금, 연금자산 고갈 나이(은퇴 후 연말 연금 < 1원인 첫 나이), 은퇴 후 연금으로 못 메운 지출 누계(`Σ MAX(0, 유출 − 인출 외 유입 − V)`), 95세 말 현금·순자산, 판정.

**C. 목표부족액** [엑셀 `출력` C표]. 부족액 = 필요 자기자금 − 사용 가능 자금, **양수 = 부족, 음수 = 여유** [D-008 부호].
| 목표 | 필요 자기자금 | 사용 가능 자금 |
|---|---|---|
| 신용대출 상환 (추가상환월) | MAX(0, 그 달 이자·원금·추가원금·수수료 − 그 달 예금 만기 원리금) | 그 달 예금 만기 전 현금 (= 전월 말 현금 + 그 달 급여 − 생활·주거·보험·연금) |
| 비상자금 (기준연도) | §6.12 목표 | 2026년 말 현금 |
| 결혼 | MAX(0, 결혼비 − 배우자 현금) | 직전 연도 말 현금 |
| 전세 이전 | MAX(0, 보증금 − 전세대출 − 월세 보증금) | 직전 연도 말 현금 (비상자금 **포함**) [D-017·D-018] |
| 자가 매입 | MAX(0, 매입가 × (1+부대비율) − 주담대 − 전세 보증금 + 전세대출) | 직전 연도 말 현금 (비상자금 포함) |
| 은퇴 노후자금 | 필요 노후자금 `Σ_{은퇴 후} MAX(0, 유출 − 공적연금) / (1 − 인출세율) / (1 + pension_return)^(y − 은퇴연도)` [엑셀 BQ] | 2058 말 연금자산 + MAX(0, 2058 말 현금) |
| 자녀 등록금 (4년) | `tuition_annual × 배율 × 지수(대학 시작 연도) × 등비합(4년)` | 대학 시작 직전 연도 말 현금 |
| 스톡옵션 행사 | 행사비 | 행사 직전 연도 말 현금 − **2026년 비상자금 목표** (미구매면 "해당 없음") |

- 미수령 판매대금은 가용자금에 넣지 않는다 [기획안 §9].
- 주거 부족액과 은퇴 노후자금은 비상자금·주거 자금이 같은 현금을 쓰는 정의다(D-017 AI 메모). 본문에 "여유"로 쓸 때 이 점을 함께 적을지는 사람이 판단한다.

**D. 엔진에만 있는 지표** (엑셀에 없음)
| 지표 | 정의 |
|---|---|
| 이전 직후 비상자금 [D-018] | 전세·자가 1월 말 `emergency_gap_after_move = max(0, 그 달 목표 − cash)`, `emergency_restored_month` = 다시 `cash ≥ 목표`가 된 첫 월. 목표 기준은 D4(D-024) |
| 스톡 침해 | 행사 월 말 `cash`가 그 달 비상자금 목표 미만인지 |

## 10. 불변식 (`checks`, 모든 실행마다 검사)

| ID | 검사 |
|---|---|
| C1 | `opening.net_worth` = 자산 8,600만 − 부채 1,000만 = 7,600만 (스톡옵션 제외) |
| C2 | 현금 외 계정(예금·연금·주식·보험·주거자산)에 음수 없음. 현금 음수는 위반이 아니라 지표(§9) |
| C3 | 계정 간 이동은 합계를 바꾸지 않는다 |
| C4 | 현금 항등식: 매년 `cash_start + 유입 합계 − 유출 합계 − cash_end = 0` [엑셀 BK]. 연금 항등식: `pension_start + AW + AX − W − AY − pension_end = 0` |
| C5 | 신용대출 잔액 시계열이 `loan.schedule()`과 일치 |
| C6 | `sum(insurance.protection) + savings_policy.monthly_premium == spending_monthly.insurance`, 해약환급금 두 값 일치 |
| C7 | 스톡 거래 로그가 구매 1건 + 판매 1건 (구매비 이중 차감 없음) |
| C8 | 자녀 비용이 가계 기본 생활비에 중복 포함되지 않음 |
| C9 | 위반은 예외로 중단하지 않고 `checks`에 담는다. `run.py`는 위반이 있으면 결과를 저장하되 경고를 출력한다 |
| C10 | `post_marriage` 구성 합 ≤ `household_spending_monthly`, 구성 값 ≥ 0 (`model/config.py`, `ConfigError`) [D-016] |
| C11 | `pension.dc_return == economy.pension_return` (연도별 dict면 연도마다). 다르면 `ConfigError` [D24] |

## 11. 골든값

| 위치 | 대상 | 지금 검증 가능 |
|---|---|---|
| `tests/test_loan.py` | 월 30.4만 / 12월 말 949.0만 → 449.0만 / 14.4만 / 36회 | ✅ |
| `tests/test_golden_v2.py` | 기획안 v2 값 (총자산·순자산, 지출, 잉여, 합산 실수령 645.4만, 전세 구성 등) | ✅ |
| `tests/test_golden_engine.py` | 엔진 월별 행이 기획안 값 재현 (정적 모드) | 엔진 작성 전 skip. 3단계에서 아래처럼 고침 |
| `tests/test_engine_vs_excel.py` | 엑셀 v2 정답값(`tests/fixtures/excel_v2_*.json`, 2단계 추출)과 ±1원 | 2~5단계 |
| `tests/test_config.py` | 입력 검증 | ✅ |
| `tests/test_montecarlo.py` | §13.5 | 래퍼 작성 전에는 없음 |

엔진 골든 항목:
- 02 현실 입력 (엑셀 `월별CF_2026말`): 2026-10 말 `cash` 6,300,000 / 11월 말 11,445,781 / 12월 말 13,301,271, 비상자금 목표 12,900,000, 신용대출 2026-12 완제·총 이자 98,729, 2026 연금 기말 13,662,541.67, 2026 순자산 82,013,079.70.
- 03b 정적 모드 (기획안 v2 값 기준): `opening.net_worth` = 76,000,000, 2026-11 잉여 ≈ 1,145,781, 2027-01 잉여 ≈ 1,306,060, 2029-10 말 `credit_loan_balance` ≈ 0. 잉여 = `net_cashflow − other_inflow + event_outflow + 추가상환액` (일회성 제외).
- **기획안 현금 골든(11월 말 900만 → 12월 말 1,400만)은 v1.0에서 쓰지 않는다.** 그 값은 월 잉여를 `housing_fund`로 따로 보낸 구 `cash` 계정(구 D3)의 잔액이라 현금 계정 하나(D-020)와 뜻이 다르다. 대신 03b 정적 모드 현금: 10월 말 6,300,000 → 11월 말 11,445,781 → 12월 말 17,591,562 (현실 입력이면 예금 A 이자 20만이 더해진 17,791,562 = 엑셀 시나리오비교 ②).
- (성장 켠 기본 입력) 2028 배우자 합산 월 실수령 ≈ 6,453,520.
- 모든 시나리오 `checks == []`.

## 12. 미결 결정과 기본안

기본안은 구현 출발점일 뿐이다. 팀이 정하면 이 표와 `assumptions_used`를 같이 고친다.

| ID | 질문 | 기본안 | 근거·위험 |
|---|---|---|---|
| D1 | 연 단위 이벤트의 월 | 해당 연도 1월 (스톡 행사 = `exercise_month`, 판매 = 12월) | 연말 잔액은 엑셀과 같음. 월 경로만 영향 |
| D2 | 성장·물가 적용 시점 | **확정(엑셀)**: 매년 1월 계단식 | |
| D3 | 월 잉여 배정 | **폐지 (D-020)**: 현금 계정 하나 | |
| D4 | 결혼 후 비상자금 목표 | **확정 (D-024)**: 기준연도 식(§6.12)을 매월 그 달 지출로 적용 | 엑셀은 2026년에만 판정. D-018 지표 값이 이 기준에 달림 (D-018 AI 추정 320만×6개월과도 다름) |
| D5 | 결혼 후 생활비 320만의 가격 기준 | **확정 (D-015)**: 2026년 가격 + `inflation`. 엑셀 230만 + 주거 60만 + 보험 30만 = 320만으로 일치 | |
| D6 | 결혼 후 고객 개인연금 | `max(plan.personal_pension_monthly, post_marriage.personal_pension_each)` | 엑셀은 고객 20만 고정. 03c(30만)에서 값이 갈릴 수 있음 → 5단계 대조 시 확인 |
| D7 | 전세 후 새 관리비 | 키 확정(D-016), 값 10만 임시 | |
| D8 | 자가 대출 한도·취득비용 | **확정 (D-017)**: LTV 60%, 부대비용 1.5%, 관리비·보유세 20만 (모두 가정, 미확인) | |
| D9 | 스톡 행사·판매 | **확정(D-010 + 엑셀)**: 행사 = `exercise_month`, 판매 = `MAX(sale_year, 행사 연도)` 12월. 재원 판정은 §9 C표 | |
| D10 | 저축성보험 유지안 적립률 | 신규 납입액의 80% | 엑셀 대조값 없음 |
| D11 | 예금 이자 기간 | **D23으로 대체** | |
| D12 | 소득 공백 시 DC·연금 | **확정(엑셀)**: DC·고객 개인연금 중단, 배우자 연금 유지 | |
| D13 | 은퇴 후 처리 | **확정 (D-017)**: §6.11 | 현금이 은퇴 후 그대로 남음(엑셀 95세 말 현금 약 5.46억) |
| D14 | 차량 | **확정 (D-017)** | |
| D15 | 육아휴직 시작 | 출생 연도 1월부터 | 엑셀은 출생 연도 안에서만 계산(최대 12개월) |
| D16 | 정적 모드 정의 | **확정 (D-009)** | 엑셀 구조검산과 범위 다름(§14.2) |
| D17 | 등록금 지급 | 3월·9월 반씩 | 연 합계는 엑셀과 같음 |
| D18 | 05의 공백이 퇴사인가 | **확정 (D-012·D-017)** | |
| D19 | 몬테카를로 수익률 모수 | 산술평균 = base 값, 연금·DC 같은 충격 | |
| **D20** | 기준월(2026-10) 포함 여부 | **v1.1 (D-037)**: 엑셀 v3에 맞춰 `base_month_flow: false`(10월 말 기준, 10월 흐름 0, 2026년 2개월). 아래는 v1.0 확정(D-022) 내용으로 `true`일 때의 동작: 엑셀 방식. `opening` = 10월 1일 잔액, 10월 급여·생활비 포함, 연금 납입·대출 상환·보험 해지는 11월부터. DC는 10월분 포함(2026년 3개월) | v0.9는 "10월 말 스냅샷, 11월부터". 기획안 v2 경로(11월 말 900만)는 10월 말 500만을 가정했다. 엑셀을 따르면 10월 순현금흐름 130만만큼 2026년 말 현금이 많아진다 |
| **D21** | DC 부담률 | **확정 (D-022)**: base 값을 `0.08333333333333333`(float로 정확히 1/12)으로 바꿈 | base 0.0833333은 1/12를 반올림한 값이라 엑셀(정확히 /12)과 연 약 1.9원(2027 기준), 30년 누적 수십 원 차이 → ±1원 대조 실패. base 변경 사용자 승인(2026-10-29) |
| **D22** | 신용대출 원 단위 반올림 | **확정 (D-022)**: 엑셀 방식. 이자·원리금 ROUND | 지금 `loan.py`는 반올림 안 함 → 02는 0.1원, 03b는 36개월 누적 수원~수십 원 차이. `loan.schedule()`에 반올림 옵션 추가(3단계) |
| **D23** | 예금 이자 | **확정 (D-022)**: 엑셀 방식. 원금 × 금리 × 약정개월/12 (A·B 각 200,000원), 만기 월 지급 | base에 `assets.deposit_*.term_months: 12` 추가(사용자 승인). 키가 없으면 엔진이 오류로 멈춘다 |
| **D24** | 연금 계정 | **확정 (D-022)**: DC + 개인연금을 한 풀로, 수익률 하나 | 엑셀과 같음. 두 수익률이 다르면 오류(C11). 몬테카를로 D19(상관 1)와 일관 |
| **D25** | 세액공제 참고값의 2026년 1~9월 월세 | **확정 (D-022)**: 키 추가 전에는 기준연도 다음 해 월세 공제에 1~9월분을 넣지 않는다 | 엑셀은 450만 포함(`월세_2026기납부`). 참고 지표라 현금흐름 영향 없음. 추가 후보 키 `tax_credit.rent_paid_before_start` |

### base.yaml 추가 후보 키 (사용자 확인 후에만 추가)
(D-022로 반영 완료: `assets.deposit_*.term_months`, `pension.dc_employer_rate` 정밀화) `tax_credit.rent_paid_before_start` (D25), 소득 공백 "은퇴까지 소득 없음" 스위치 (엑셀 ⑭), `stock_option.sale_month`, `insurance.savings_policy.refund_rate_on_new_premium` (D10). 값은 팀·공식 출처로 정한다. 임의로 채우지 않는다.

## 13. 몬테카를로 (불확실성 층) — 설계 [제안]

결정론 시나리오(1·2층) **안에서** 외부 위험의 분포를 본다. 결정론 엔진과 Excel 교차검산이 끝난 뒤에 구현한다. 결과는 예측이 아니라 "제시한 가정 아래의 모의 결과"로 표현한다 (AGENTS.md 4장).

### 13.1 무엇을 무작위로 두나

| 구분 | 항목 | 이유 |
|---|---|---|
| 무작위 | 연금·DC 수익률 (`economy.pension_return`, `pension.dc_return`, 같은 값) | 65세 준비자금을 크게 흔드는 항목. 연도별 독립, `ln(1+R) ~ 정규`, 모수는 D19. 연 1회 수익 공식(§6.10)에 그해 값을 넣는다 |
| 무작위 | 회사 상태 (예: 성장 / 정체 / 실패) | 실직과 스톡옵션 가치를 함께 움직이는 공통 원인 |
| 회사 상태에 따라 | 고객 소득 공백(발생 여부·시작·기간·퇴사 여부) | `shocks.income_gap` list로 변환. 퇴사면 권리 소멸(§6.9) |
| 회사 상태에 따라 | 스톡 판매가 (`stock_option.sale_price`) | 실패면 0 또는 판매 불가. 행사 수량은 고객 선택이라 무작위가 아님 (04 그리드 유지) |
| 고정 | 물가·소득 증가율·주택가격·교육비, 여유자금 이자율, 국내주식 수익률 | 물가만 따로 흔들면 가짜 실질소득 충격이 생김. 국내주식은 현금흐름 미반영이라 결론 영향 작음 |
| 고정 | 결혼·출산·전세·자가 시점, 자녀 수, 행사 수량 | 고객의 선택 → 시나리오로 다룬다 |
| 제외 | 의료비 등 일회성 충격 | 보험금 지급을 함께 모델링하지 않으면 위험을 이중으로 센다 |
| 제외 | 배우자 소득 공백 | 7급 공무원 설정상 소득 안정 — 본문에서 가계 위험 분산 요인으로 설명 |

### 13.2 입력 파일

분포 모수는 `assumptions/montecarlo.yaml`(새 파일)에 둔다. base.yaml은 바꾸지 않는다. 코드에 숫자를 쓰지 않는다.

```yaml
# 키 구조 예시 — 값은 팀·공식 출처로 정한다 (임의로 채우지 않음)
returns:
  pension_sigma: null          # 연금·DC 1년 수익률 변동성. 근거: 과거 지수 자료 (미확인)
company_state:
  decide_year: null            # 회사 상태가 드러나는 연도 (예: 행사 기간 2027~2029 안)
  states:
    growth:   {prob: null, job_loss_annual: null, gap_months: [null, null], sale_price: null}
    stagnant: {prob: null, job_loss_annual: null, gap_months: [null, null], sale_price: null}
    failure:  {prob: null, job_loss_annual: null, gap_months: [null, null], sale_price: 0, separation: true}
  later_job_loss_annual: null  # 회사 상태와 무관한 이후 기간의 실직 확률
sources: {}                    # 확률마다 출처 URL 또는 "가정(근거 없음)"
```

- 확률에 공식 통계를 쓰면 출처를 남기고, 없으면 "가정"으로 표시하고 §13.6 민감도 분석으로 보완한다.
- 창업기업 생존율 통계는 투자 받은 벤처 직원의 실직 위험과 모집단이 달라 대리지표로 쓸 때 그 한계를 적는다.

### 13.3 호출 계약 (`model/montecarlo.py`)

```python
from model.montecarlo import run_mc
res = run_mc("02_base_proposal", n=N, seed=SEED)   # N·SEED도 실행 기록에 남김
```

| 함수 | 역할 |
|---|---|
| `sample_inputs(cfg, mc, rng) -> (cfg_i, draws_i)` | 표본 하나의 cfg를 만든다: 회사 상태 → 소득 공백 list·판매가 → 연도별 수익률 dict |
| `run_mc(scenario, n, seed)` | `numpy.random.default_rng(seed)` 하나로 n개 표본을 만들고 각각 `simulate()`를 부른다 |
| `summarize(samples) -> dict` | §13.4 지표 |

- 난수는 이 파일에서만 쓴다. `simulate()`는 그대로 순수 함수다.
- 그리드 시나리오(04)는 케이스마다 같은 시드로 `run_mc`를 돌린다 (공통 난수).

### 13.4 출력 지표 (표본별 §9 지표를 모아 계산)

| 지표 | 정의 |
|---|---|
| 전세·자가 자기자금 확보 비율 | 주거 부족액 ≤ 0인 표본 비율 (2029, 2034 각각) |
| 95세까지 자금 유지 비율 | 현금이 한 번도 음수가 되지 않은 표본 비율 |
| 연금 납입 유지 비율 | §9 개인연금 중단 개월 = 0인 표본 비율 |
| 최저 현금 하위 5% | 표본별 최저 연말 현금의 5% 분위수 |
| 65세 준비자금 분위수 | 5·50·95% (명목, 현재가치 병기) |
| 처음 모자라는 나이 분포 | 현금이 처음 음수가 되는 나이의 분포 |
| 권리 소멸 비율 | `stock_option_lapsed` 표본 비율 (04에서만 의미) |

- 비율의 표본 오차(표준오차 = √(p(1−p)/N))를 함께 적는다. 입력 확률 가정의 불확실성이 이보다 훨씬 크다는 점을 본문에 쓴다.

### 13.5 검증 (`tests/test_montecarlo.py`)

| ID | 검사 |
|---|---|
| M1 퇴화 | 변동성 0, 실직 확률 0, 회사 상태 고정, 판매가 = 시나리오 값이면 모든 표본이 `simulate(cfg)`와 **정확히 같다** |
| M2 재현 | 같은 시나리오·N·시드·montecarlo.yaml이면 같은 요약 |
| M3 재실행 | 저장한 표본 cfg를 `simulate()`에 다시 넣으면 같은 지표 |
| M4 모수 | 수익률만 무작위에서 표본 수익률 평균이 D19 정의와 허용오차 안에서 일치 |
| M5 불변식 | 모든 표본의 `checks`가 비어 있거나, 위반 표본 수를 요약에 표시 |

### 13.6 민감도

근거가 약한 확률(실직, 회사 상태)은 낮음·기본·높음 세 값으로 바꿔 돌리고, 결론이 바뀌는지 표로 보인다.

### 13.7 실행 기록

`runs/YYYYMMDD_HHMMSS_mc_<시나리오>/`: `meta.json`(N, 시드, montecarlo.yaml 사본·해시, `engine_version`, `git_dirty`), `samples.csv`, `summary.json`, `worst/`(지표가 가장 나쁜 표본의 `inputs.yaml`). 과거 폴더는 덮어쓰지 않는다.

## 14. 엑셀 v2 대응

### 14.1 `annual` 열 ↔ 엑셀 `연도별CF` 열

| 엑셀 | `annual` 키 | 엑셀 | `annual` 키 |
|---|---|---|---|
| A 연도 | `year` | AD 출산 초기비용 | `birth_cost` |
| B 나이 | `age` | AE 결혼비용 | `marriage_cost` |
| C 반영 개월 | `months` | AF 부모님 지원 | `parent_support` |
| E 공백 전 근무월 | `work_months_before_gap` | AG 차량 교체(순) | `car_replacement` |
| F 소득 공백월 | `gap_months` | AH 소득 공백 추가비용 | `gap_extra_cost` |
| G 복귀 근무월 | `work_months_after_return` | AI 보증금·주택매입 지급 | `housing_payment` |
| H 본인 근로 실수령 | `client_income` | AJ 스톡옵션 행사비 | `stock_exercise` |
| I 배우자 근로 실수령 | `spouse_income` | AK 본인 개인연금 | `client_pension_paid` |
| J 육아휴직 소득감소 | `parental_leave_cut` (음수) | AL 배우자 개인연금 | `spouse_pension_paid` |
| K 예금 원금 수령 | `deposit_principal` | AM 대출 이자비용 | `loan_interest` |
| L 예금 이자 | `deposit_interest` | AN 대출 원금상환 | `loan_principal` |
| M 보험 해약환급금 | `insurance_refund` | AO 중도상환수수료 | `prepayment_fee` |
| N 배우자 현금 합류 | `spouse_cash` | AP 은퇴 후 생활비 | `retirement_living` |
| O 부모급여·아동수당 | `child_benefits` | AQ 유출 합계 | `outflow_total` |
| P 보증금 회수 | `deposit_return` | AR 순현금흐름 | `net_cashflow` |
| Q 대출 실행 | `loan_drawdown` | AS 기초 현금 | `cash_start` |
| R 주식 판매대금 | `stock_sale` | AT 기말 현금 | `cash_end` |
| S 세액공제 현금반영 | `tax_credit_cash` | AU 연금자산 기초 | `pension_start` |
| T 여유자금 이자 | `cash_interest` | AV DC 회사부담금 | `dc_employer` |
| U 공적연금 | `public_pension` | AW 연금 납입 합계 | `pension_contrib` |
| V 연금 인출(세후) | `pension_withdrawal_net` | AX 연금 운용수익 | `pension_return` |
| W 퇴직금 현금화 | `severance_cash_out` | AY 연금 인출(세전) | `pension_withdrawal_gross` |
| X 유입 합계 | `inflow_total` | AZ 연금자산 기말 | `pension_end` |
| Y 생활비 | `living` | BA·BB·BC 신용·전세·주담대 잔액 | `credit_loan_balance`·`jeonse_loan_balance`·`mortgage_balance` |
| Z 월세 | `rent` | BD 총부채 | `debt_total` |
| AA 관리비 | `maintenance` | BE 잠긴 예금 원금 | `locked_deposits` |
| AB 보험료 | `insurance` | BF 국내주식 | `stocks_domestic` |
| AC 자녀 양육·교육비 | `child_cost` | BG 보유 스톡(평가) | `stock_option_value` |
| | | BH 차량 / BI 주거자산 | `car_value` / `housing_asset` |
| | | BJ 순자산 | `net_worth` |
| | | BK 현금 항등식 차이 | `cash_identity_gap` |
| | | BL 세액공제 가능액(참고) | `tax_credit_ref` |
| | | BM 개인연금 중단월 | `pension_stop_months` |
| | | BP 은퇴 후 미충당액 | `retirement_unfunded` |
| | | BQ 노후필요액 은퇴시점가치 | `retirement_need_pv` (v3 세후). v2 BQ(세전 환산) = `retirement_need_pv_pretax` |
| | | BR 은퇴 후 세후 부족분 (v3) | `retirement_gap_after_tax` |
| | | BS 금융자산(현금+연금) 고갈 나이 (v3) | `financial_assets_depleted_age` |

- 국내주식 `BF = stocks_domestic × (1+invest_return)^(y − 2026 + months_in_year(2026)/12)` (연말 평가, 현금흐름 없음).
- 순자산 `BJ = cash_end + locked_deposits + stocks_domestic + stock_option_value + car_value + pension_end + housing_asset − debt_total`. 기준연도 이후 `insurance_savings`는 해지안에서 0.

### 14.2 SPEC v0.9 → v1.0 차이와 엑셀과 남는 차이

| 항목 | SPEC v0.9 | v1.0 (엑셀 v2) | 남는 차이 |
|---|---|---|---|
| 수익 반영 | 계정별 매월 | 연 1회 (T·AX) | 없음 |
| 계정 | cash / housing_fund / deposit_b / invest, 잉여 배정 | 현금 하나 + 잠긴 예금·주식·연금 | 없음 |
| 현금 부족 | 인출 순서·감액·`unfunded` | 현금 음수 허용, 마이너스 나이 지표 | 없음 |
| 보장성 보험료 | 명목 고정 | 물가 지수 | 없음 |
| 국내주식 | `invest` 계정, 인출 대상 | 4% 재투자, 현금흐름 미반영 | 없음 |
| 결혼 현금 | 2,000만 순합산 → housing_fund | 배우자 현금 3,000만 유입 + 결혼비 2,200만 유출 | 없음 |
| 출산 초기비용 | 물가 지수 | 명목 500만 | 없음 |
| 육아휴직 | 배우자 소득을 150만으로 대체 | 월 100만(명목) 차감 | 없음 |
| 기준월 | 10월 말 스냅샷, 11월부터 | 10월 포함 | 없음 (D20) |
| 예금 이자 | 기준월 이후 경과분 | 약정 전체 이자 | 없음 (D23, `term_months`) |
| 신용대출 | 반올림 없음 | 원 단위 반올림 | D22 (`loan.py` 옵션) |
| DC 부담률 | base 0.0833333 | 엑셀 정확히 1/12 | 없음 (D21, base 값 수정) |
| 연금 수익률 | DC·개인연금 각각 | 한 풀 | D24 |
| 2026년 | 월별 | 10~12월 월별 → 연도별 2026 행 | 없음 |
| 이벤트 시점 | 1월 | 연 단위 행 | 연말 같음, 월 경로만 엔진 고유 |
| 자녀 교육 물가 | `education_inflation` | 물가상승률 하나 | 지금 값 같아 결과 같음. 다르게 두면 엔진이 base 의미를 따른다 |
| 스톡 과세 | 비과세 아니면 중단 | 엑셀은 세율 26.4% 경로 | 엔진은 세금 계산 안 함(§0). 비과세 시나리오만 대조 |
| 세액공제 1~9월 월세 | — | 450만 포함 | D25 (참고값만) |
| 정적 모드 vs 구조검산 | 11개 율 0 | 엑셀 구조검산: 예금·현금·주식·연금·주택평가 수익률 0, 소득·물가 성장 유지, **매입가는 주택상승률 그대로** | 엑셀 ⑬은 수익률 6개만 0으로 덮어써 대조. 95세 말 순자산만 다르고 차이 = 매입 후 주택 평가 상승분(base는 `housing_growth` 하나). 나머지 지표 일치 |
| 저축성 유지안 | 80% 적립 | 엑셀 대조값 없음 | 03a는 엔진 단독 |
| 소득 공백 유형 3 "은퇴까지 소득 없음" | — | 엑셀 ⑭ | 없음: 120개월 공백으로 표현 (§6.13) |
