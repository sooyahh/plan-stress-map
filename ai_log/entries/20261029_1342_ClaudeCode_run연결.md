# run.py에 엔진 연결 — 실행 결과 저장 (엔진작성계획 6단계)

- 일시: 2026-10-29 13:42 (KST)
- 도구/모델: Claude Code / claude-opus-5-5
- 활용 단계: 모델개발

## 사용자가 입력한 프롬프트 (원문 그대로)
커밋 후 6단계

## 응답 핵심
- 5단계 커밋 fd2a3fd
- `run.py`: 시나리오(그리드면 케이스마다) `simulate()` 실행 → `inputs.yaml`, `loan_schedule.csv`(엔진이 쓴 엑셀식 일정), `monthly.csv`, `annual.csv`, `metrics.json`(지표·checks·assumptions_used). 상위 `meta.json`에 engine_version, git_dirty, 케이스별 불변식 위반 수, "시험 입력 기반 모의 결과" 문구. 그리드는 `summary.csv`(지표 펼친 열, 케이스마다 다른 키는 합집합). 같은 폴더가 있으면 오류(덮어쓰기 금지). 불변식 위반 시 경고 출력(SPEC C9)
- `tests/test_run.py` 4개: 파일 생성, inputs.yaml 재현성, 그리드 9케이스·summary, 덮어쓰기 금지 → 테스트 158 통과
- 실제 실행 1회: `runs/20261029_134101_02_base_proposal/` (커밋하지 않음)
- 작업 중 버그 1건: 그리드 summary에서 케이스별 지표 키가 달라 csv 쓰기 실패 → 열 합집합으로 수정

## 검증이 필요한 항목
- runs/ 결과 폴더를 저장소에 커밋할지(재현 근거) 여부는 사람이 정함

## 산출물 · 변경 파일
- run.py
- tests/test_run.py (신규)
- model/SPEC.md (§8.3)
- STATUS.md
- runs/20261029_134101_02_base_proposal/ (실행 결과, 미커밋)

## 본인의 판단 · 수정
TODO(사람 작성): 선택·수정한 내용과 이유

## 검증 결과
TODO(사람 작성): 검증 방법(Excel 재계산, 공식 출처 대조 등), 발견한 문제, 최종 수정 결과
