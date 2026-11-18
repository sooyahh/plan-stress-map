# SPEC v0.3·README 주거 부족액 부호 수정 (D-008 적용)

- 일시: 2026-10-16 15:18 (KST)
- 도구/모델: Claude Code (데스크톱 앱) / claude-sonnet-5-5
- 활용 단계: 모델개발 (명세 정합화)

## 사용자가 입력한 프롬프트 (원문 그대로)
계획대로 SPEC과 README를 고쳐줘. 변수명은 housing_shortfall로 바꿔서 적용하고, 수정 후 잔존 문구 검색과 테스트를 확인해줘

## 응답 핵심
- `model/SPEC.md`: §6.4(130행), §6.5(136행), §6.10(159행), §9 표(213행), §13.4(342행)의 `housing_gap`을 `housing_shortfall`로 바꾸고 정의를 `필요 자기자금 − 가용자금`(양수 = 부족, 0 이하 = 충족)으로 수정. §13.4 확보 비율 조건은 `housing_gap ≥ 0`에서 `housing_shortfall ≤ 0`으로 바꿈(경계값 0은 충족으로 동일 처리). 머리말 v0.2 → v0.3.
- `model/README.md` 18행: "음수면 부족"을 "양수면 부족, 0 이하면 충족 (부호는 D-008로 확정)"으로 수정. 확정 열(☐)은 가용자금 정의가 남아 있어 그대로 둠.
- `DECISIONS.md` D-008의 "정한 사람"·"영향"을 갱신(변수명 변경은 사용자 확정, 수정 완료). `STATUS.md` 갱신.
- 검증: 코드·테스트·base·시나리오 영역(`model`, `tests`, `assumptions`, `scenarios`, `run.py`)에서 `housing_gap`, "가용자금 − 필요", "음수면 부족" 검색 결과 0건. `python -m pytest -q`: 59 passed, 1 skipped (수정 전과 동일).
- 과거 로그·`outputs/`의 옛 문서는 기록이라 수정하지 않음. 새 계산 없음.

## 검증이 필요한 항목
- 엑셀의 가용자금(순자산, 보증금 포함)과 SPEC 가용자금(비상자금 목표·미수령 판매대금 제외)의 정의 차이는 아직 남음
- README의 가용자금 설명이 SPEC보다 짧음 (이번 작업에서 수정하지 않고 보고만 함)
- 검색은 위 영역 한정. `docs/`, `outputs/`, `ai_log/`에는 옛 정의가 기록으로 남아 있음

## 산출물 · 변경 파일
- `model/SPEC.md`, `model/README.md`, `DECISIONS.md`, `STATUS.md`
- 코드·테스트·`base.yaml`·시나리오·`excel/` 변경 없음.

## 본인의 판단 · 수정
TODO(사람 작성): 선택·수정한 내용과 이유

## 검증 결과
TODO(사람 작성): 검증 방법(Excel 재계산, 공식 출처 대조 등), 발견한 문제, 최종 수정 결과
