# ai/ — 계획 붕괴 지도 (DECISIONS D-025)

팀이 정한 가정 범위 안에서 시험 조건을 많이 만들어 현금흐름 엔진(`model/`)으로 계산하고, 계획이 깨지는 조건을 찾는다.
범위·결정 근거: `outputs/20261029_ai_redesign/A안_재설계_범위_결정표.md`

## 원칙
- 엔진·`assumptions/base.yaml`·`scenarios/`는 바꾸지 않는다. 표본 값은 cfg 사본에만 덮어쓴다.
- 표시하는 숫자는 모두 엔진 결과다. 학습모형(2단계부터)은 다음에 계산할 조건을 고르거나 결과를 요약할 뿐이다.
- 실패 비율은 `stress_space.yaml` 범위 안의 비율이지 확률이 아니다. 범위는 아직 미확인 임시값이다.

## 파일
| 파일 | 역할 |
|---|---|
| `stress_space.yaml` | 흔들 변수 8개: 경로·종류·범위·근거 |
| `experiment.yaml` | seed, 비교안, 실패 기준(은퇴 전 월말 현금 < 0), 표본 수 |
| `space.py` | 범위 검사, 무작위 표본, cfg 사본에 적용 |
| `labels.py` | 엔진 결과 → 은퇴 전 최저 현금·실패 여부·실패 유형(전세/자가/기타) |
| `run_stress.py` | 무작위 기준선 실행 → `runs/<시각>_ai_stress_map/` |
| `surrogate.py` | 대리모형 위원회(부스팅·랜덤 포레스트·엑스트라 트리), straddle 능동 선택, 평가 지표 |
| `run_active.py` | 능동 탐색 vs 무작위(같은 호출 예산), 순열 중요도, 붕괴 지도 → `runs/<시각>_ai_active/` |
| `figures.py` | 학습 곡선·중요도·붕괴 지도 PNG |
| `describe.py` | 변수 이름·값 한국어 표기 |
| `rules.py` | 엔진 결과로 결정나무 점검 규칙·충실도 |
| `nearest.py` | 거리, 한 변수씩 임계값, 가장 가까운 붕괴 조건(이분법·단순화) |
| `run_rules.py` | 3단계 실행 → `runs/<시각>_ai_rules/report.md` |
| `sampling.py` | 라틴 하이퍼큐브(LHS) 표본 (정수·월 변수는 칸에 맞춰 정수로) |
| `run_compare.py` | 4단계 같은 예산 비교(무작위·LHS·능동 + 한 변수씩) → `runs/<시각>_ai_compare/report.md` |

## 실행
```bash
python -m ai.run_stress --n 2000
```
2,000표본 × 3안 = 엔진 6,000회, 약 70초.

```bash
python -m ai.run_active          # 2단계 전체 (수 분)
python -m ai.run_active --quick  # 작은 설정으로 동작 확인
```
학습 대상은 2027-01 이후 은퇴 전 최저 현금(margin, D-026). 2026년 10~12월 최저 현금은 모든 표본에서 같아 뺀다.

## 진행
- [x] 1단계: 변수 공간·라벨·무작위 기준선
- [x] 2단계: 대리모형·능동 탐색·붕괴 지도 그림
- [x] 3단계: 점검 규칙·가장 가까운 붕괴 조건 (엔진 재검증) — `python -m ai.run_rules`
- [x] 4단계: 같은 예산 비교(무작위·LHS·능동, 한 변수씩 기준선), 평가 표본 분리 — `python -m ai.run_compare` (D-032)
- [ ] 5단계: 정적 웹 페이지·ZIP
