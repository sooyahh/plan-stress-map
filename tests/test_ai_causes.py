"""실패 원인 분류 (DECISIONS D-028): 처음 실패한 달의 생애 사건. 02 기본 제안, 나머지 가정은 기본값."""
import pytest

from ai.run_active import Engine
from ai.space import base_point, load_space
from model.config import load_scenario


@pytest.fixture(scope="module")
def run():
    space = load_space()
    cfg = load_scenario("02_base_proposal")[0]
    engine, x0 = Engine(cfg, space, 0, "2027-01"), base_point(space, cfg)
    return lambda **d: engine({**x0, **d})


def test_no_failure_has_no_cause(run):
    r = run()
    assert not r["fail"] and r["fail_cause"] is None and r["recent_event"] is None


@pytest.mark.parametrize("change, month, cause, recent", [
    # D-041(11-07 최종안: 2035-01 매입·자녀 2명·정상 상환·노후 290만) 기준에서 다시 찾은 예.
    # 이전(D-037) 예(2033-01 12개월 공백 → 2034 자가, 집값 4.45%, 2036 차량 등)는 매입·차량 시점이 바뀌어 더는 같지 않음
    ({"housing_growth": 0.05}, "2035-01", "home", None),                         # 자가 매입 달
    ({"real_income_gap": -0.015}, "2052-01", "tuition", None),                     # 두 자녀 등록금이 겹치는 해 1월
    ({"real_income_gap": -0.012}, "2056-11", "drift", None),                      # 큰 사건 없이 장기 누적
    ({"gap_start": "2027-06", "gap_months": 9}, "2029-01", "jeonse", None),       # 공백 끝난 뒤 전세 이전 달
    ({"gap_start": "2028-06", "gap_months": 12}, "2029-03", "gap", "jeonse"),     # 전세 이전 직후 공백 중 바닥
])
def test_known_causes(run, change, month, cause, recent):
    r = run(**change)
    assert r["fail"] and r["first_fail_month"] == month
    assert r["fail_cause"] == cause and r["recent_event"] == recent
