"""「조건 시험」 계약·계산 서비스 테스트 (DECISIONS D-030, app/contracts/)."""
import json

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from ai.labels import label
from ai.space import apply, load_space, random_sample
from app.engine_api import make_examples
from app.engine_api.service import CONTRACT_VERSION, EXPERIMENT, catalog, handle
from model.cashflow import simulate
from model.config import ROOT, load_scenario

CONTRACTS = ROOT / "app" / "contracts"
SCHEMAS = ["input-catalog.schema.json", "calculation-request.schema.json", "calculation-response.schema.json"]


@pytest.fixture(scope="module")
def validators():
    docs = {n: json.loads((CONTRACTS / n).read_text(encoding="utf-8")) for n in SCHEMAS}
    for d in docs.values():
        Draft202012Validator.check_schema(d)
    reg = Registry().with_resources([(n, Resource.from_contents(d)) for n, d in docs.items()])
    return {n.split(".")[0]: Draft202012Validator(d, registry=reg) for n, d in docs.items()}


@pytest.fixture(scope="module")
def cat():
    return catalog()


def req(scenario, inputs):
    return {"contract_version": CONTRACT_VERSION, "scenario": scenario, "inputs": inputs}


def defaults(cat, code="02_base_proposal"):
    return dict(next(s for s in cat["scenarios"] if s["code"] == code)["defaults"])


def test_catalog_matches_schema_and_stress_space(validators, cat):
    validators["input-catalog"].validate(cat)
    space = load_space()
    assert [v["code"] for v in cat["variables"]] == list(space)
    for v in cat["variables"]:
        assert (v["low"], v["high"], v["source_text"]) == (space[v["code"]]["low"], space[v["code"]]["high"],
                                                           space[v["code"]]["source"])
        assert v["source_status"] == "unverified"
    assert [s["code"] for s in cat["scenarios"]] == EXPERIMENT["plans"]
    for s in cat["scenarios"]:
        validators["calculation-request"].validate(req(s["code"], s["defaults"]))


def test_screen_text_has_no_internal_codes(cat):
    """카탈로그 문장은 화면에 그대로 나간다: 내부 결정 번호·개발 용어 없음."""
    texts = [s["description"] for s in cat["scenarios"]] + [v["note"] for v in cat["variables"]]
    for t in texts:
        assert not any(w in t for w in ("[D-", "D-0", "null", "엑셀", "follows", "SPEC")), t


def test_gap_only_inputs_unused_without_gap(cat):
    """안내문의 '공백 기간이 0개월이면 계산에 쓰이지 않습니다'가 엔진에서 사실인지."""
    d = defaults(cat)
    _, a = handle(req("02_base_proposal", d))
    _, b = handle(req("02_base_proposal", {**d, "gap_start": "2030-05", "reemployment_ratio": 0.8,
                                           "gap_extra_spending": 450_000}))
    assert a["monthly"]["cash"] == b["monthly"]["cash"]
    for v in cat["variables"]:
        assert ("0개월이면 계산에 쓰이지 않습니다" in v["note"]) == (
            v["code"] in ("gap_start", "reemployment_ratio", "gap_extra_spending"))


def test_examples_match_schemas(validators):
    """make_examples가 만드는 예시가 모두 스키마를 통과하고, 성공 예시는 요청 스키마도 통과."""
    cat = catalog()
    for name, _, request in make_examples.cases(cat):
        status, body = handle(request)
        validators["calculation-response"].validate(body)
        assert (status == 200) == name.startswith("ok_")
        if status == 200:
            validators["calculation-request"].validate(request)


@pytest.mark.parametrize("code", EXPERIMENT["plans"])
def test_default_inputs_equal_plain_engine(cat, code):
    """기본값 그대로 = 시나리오를 엔진에 그냥 넣은 결과 (run.py 결과와 같은 계산)."""
    status, body = handle(req(code, defaults(cat, code)))
    assert status == 200 and body["engine_checks"] == []
    r = simulate(load_scenario(code)[0])
    assert body["monthly"]["cash"] == [int(round(m["cash"])) for m in r["monthly"]]
    assert body["monthly"]["month"] == [m["month"] for m in r["monthly"]]
    assert [a["net_worth"] for a in body["annual"]] == [int(round(a["net_worth"])) for a in r["annual"]]
    D = r["metrics"]["D"]
    assert body["emergency_after_move"]["jeonse"]["gap_after_move"] == int(round(D["jeonse"]["emergency_gap_after_move"]))
    assert body["emergency_after_move"]["jeonse"]["restored_month"] == D["jeonse"]["emergency_restored_month"]
    assert all(a["value"] == a["scenario_default"] for a in body["applied"] if a["key"] != "gap_start")


def test_same_point_same_label_as_stress_map(cat):
    """같은 입력점이면 붕괴 지도(ai.labels.label + apply)와 판정·원인이 같다."""
    space = load_space()
    for x in random_sample(space, 12, seed=7):
        for code in EXPERIMENT["plans"]:
            status, body = handle(req(code, x))
            assert status == 200
            lab = label(apply(load_scenario(code)[0], space, x), cash_floor=EXPERIMENT["failure"]["cash_floor"],
                        margin_from=EXPERIMENT["active"]["margin_from"])
            v, f = body["verdict"], body["first_shortfall"]
            assert v["failed"] == lab["fail"]
            assert v["min_cash"] == int(round(lab["min_cash"])) and v["margin"] == int(round(lab["margin"]))
            assert (f["month"], f["cause"], f["recent_event"]) == (lab["first_fail_month"], lab["fail_cause"],
                                                                   lab["recent_event"]) if f else not lab["fail"]


def test_applied_follows_inflation_and_real_income_gap(cat):
    """D-029: 물가 3%, 실질 소득 차이 −1%p → 고객 소득 2%, 교육비 3%, 배우자 2.5%. 자가 실제 매입가도 반환."""
    x = {**defaults(cat), "inflation": 0.03, "real_income_gap": -0.01, "housing_growth": 0.0}
    _, body = handle(req("02_base_proposal", x))
    ap = {a["key"]: a["value"] for a in body["applied"]}
    assert ap["client_income_growth"] == pytest.approx(0.02)
    assert ap["education_inflation"] == pytest.approx(0.03)
    assert ap["spouse_income_growth"] == pytest.approx(0.025)
    assert ap["separation"] is False
    assert ap["home_price_actual"] == 400_000_000 * x["home_price"]   # 상승률 0이면 예산 × 비율 그대로 (D-041)


@pytest.mark.parametrize("patch,code,field", [
    ({"inflation": 0.05}, "out_of_range", "inflation"),
    ({"gap_months": 13}, "out_of_range", "gap_months"),
    ({"gap_start": "2026-12", "gap_months": 3}, "out_of_range", "gap_start"),
    ({"gap_start": "2028-13", "gap_months": 3}, "invalid_month", "gap_start"),
    ({"gap_start": None, "gap_months": 3}, "missing_input", "gap_start"),
    ({"gap_months": True}, "invalid_type", "gap_months"),
    ({"gap_months": 2.5}, "invalid_type", "gap_months"),
    ({"inflation": "0.02"}, "invalid_type", "inflation"),
    ({"economy.inflation": 0.03}, "unknown_key", "economy.inflation"),
])
def test_input_errors(cat, patch, code, field):
    status, body = handle(req("02_base_proposal", {**defaults(cat), **patch}))
    assert status == 400 and body["status"] == "error"
    assert (body["error"]["code"], body["error"]["field"]) == (code, field)


def test_request_level_errors(cat):
    d = defaults(cat)
    cases = [
        (req("05b_quit_reemploy", d), "unknown_scenario"),
        ({**req("02_base_proposal", d), "contract_version": "0.9"}, "contract_version_mismatch"),
        ({**req("02_base_proposal", d), "base_yaml": "x"}, "unknown_key"),
        (req("02_base_proposal", {k: v for k, v in d.items() if k != "home_price"}), "missing_input"),
        ([], "invalid_request"),
    ]
    for request, code in cases:
        status, body = handle(request)
        assert status == 400 and body["error"]["code"] == code


def test_bounds_inclusive_and_gap_start_null_ok(cat):
    space = load_space()
    for end in ("low", "high"):
        x = {n: v[end] for n, v in space.items()}
        x["gap_start"] = str(x["gap_start"])
        status, _ = handle(req("02_base_proposal", x))
        assert status == 200
    status, body = handle(req("02a_home_2034", {**defaults(cat, "02a_home_2034"), "gap_start": None}))
    assert status == 200 and body["inputs"]["gap_start"] is None
