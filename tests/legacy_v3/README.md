# 엑셀 v2·v3 대조용 고정 입력 (D-041)

2026-11-08에 기준을 11-07 팀 최종안으로 옮기기 직전의 `assumptions/base.yaml`과 `scenarios/*.yaml` 사본이다.
엑셀 v2·v3 대조 테스트(`test_engine_vs_excel.py`, `test_metrics_vs_excel.py`, `test_golden_engine.py`, `test_golden_v2.py`)는
이 사본을 읽어, 엔진의 이전 계산 방식(`meta.calc_rules` 없음 = 엑셀 방식)이 계속 ±1원으로 맞는지 지킨다.
손으로 고치지 않는다.
