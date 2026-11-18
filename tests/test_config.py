"""입력 검증: 오타 키·잘못된 값 종류 차단, 시나리오 규칙(base와 다른 값만) 점검."""
import pytest

from model import config
from model.config import (ASSUMPTIONS, ConfigError, expand_grid, list_scenarios,
                          load_scenario, load_yaml, validate_overrides)


def flatten(d, prefix=""):
    for k, v in d.items():
        p = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            yield from flatten(v, p)
        else:
            yield p, v


def get(d, dotted):
    for k in dotted.split("."):
        d = d[k]
    return d


# ---- 실제 시나리오 파일 ----

@pytest.mark.parametrize("name", list_scenarios())
def test_every_scenario_loads(name):
    cfg, spec = load_scenario(name)
    expand_grid(cfg, spec)


@pytest.mark.parametrize("name", list_scenarios())
def test_overrides_differ_from_parent(name):
    """AGENTS.md 4장: 시나리오는 부모(base 또는 base_scenario)와 다른 값만 적는다."""
    spec = load_yaml(config.SCENARIOS / f"{name}.yaml")
    parent = load_scenario(spec["base_scenario"])[0] if spec.get("base_scenario") else load_yaml(ASSUMPTIONS)
    for path, value in flatten(spec.get("overrides") or {}):
        assert get(parent, path) != value, f"{name}: {path} 가 부모와 같은 값 (불필요한 override)"


def test_shocks_have_defaults_in_base():
    base = load_yaml(ASSUMPTIONS)
    assert base["shocks"]["income_gap"]["months"] == 0
    assert base["shocks"]["education_cost_multiplier"] == 1.0
    cfg, _ = load_scenario("05a_leave_unpaid")
    assert cfg["shocks"]["income_gap"] == {**base["shocks"]["income_gap"], "start": "2028-01", "months": 6}
    assert cfg["shocks"]["income_gap"]["separation"] is False                # 05a = 휴직·무급
    cfg, _ = load_scenario("06b_education_plus30")
    assert cfg["shocks"]["education_cost_multiplier"] == 1.3
    # 충격이 없는 시나리오는 기본값 그대로
    cfg, _ = load_scenario("02_base_proposal")
    assert cfg["shocks"] == base["shocks"]


def test_loan_prepay_all_allowed():
    """D-042: 기본 제안(02)은 2027-06 500만 일부상환, 최종안 문서의 정상 상환은 02n. 전액 상환("all") 키는 계속 허용."""
    cfg, _ = load_scenario("02_base_proposal")
    assert cfg["plan"]["loan_prepayment"] == {"amount": 5_000_000, "month": "2027-06"}
    cfg, _ = load_scenario("02n_normal_repayment")
    assert cfg["plan"]["loan_prepayment"] == {"amount": 0, "month": None}
    cfg, _ = load_scenario("03b_full_prepayment")
    assert cfg["plan"]["loan_prepayment"]["amount"] == "all"


# ---- 오류 차단 ----

BASE = load_yaml(ASSUMPTIONS)


def test_typo_key_rejected():
    with pytest.raises(ConfigError, match="amout"):
        validate_overrides(BASE, {"plan": {"loan_prepayment": {"amout": 1}}})


def test_unknown_top_level_key_rejected():
    with pytest.raises(ConfigError, match="stock_opton"):
        validate_overrides(BASE, {"stock_opton": {"shares": 1}})


def test_wrong_value_kind_rejected():
    with pytest.raises(ConfigError, match="종류"):
        validate_overrides(BASE, {"economy": {"inflation": "높음"}})
    with pytest.raises(ConfigError, match="종류"):
        validate_overrides(BASE, {"plan": {"cancel_savings_policy": 1}})   # bool 자리에 숫자
    with pytest.raises(ConfigError, match="종류"):
        validate_overrides(BASE, {"economy": {"inflation": {"a": 1}}})     # 숫자 자리에 구조


def test_str_for_number_only_where_allowed():
    validate_overrides(BASE, {"plan": {"loan_prepayment": {"amount": "all"}}})
    with pytest.raises(ConfigError):
        validate_overrides(BASE, {"stock_option": {"shares": "all"}})


def test_null_and_number_interchange_ok():
    validate_overrides(BASE, {"plan": {"cancel_month": "2026-11"}})   # base null
    validate_overrides(BASE, {"plan": {"cancel_month": None}})


def test_grid_validation():
    cfg = load_yaml(ASSUMPTIONS)
    with pytest.raises(ConfigError):
        expand_grid(cfg, {"grid": {"stock_option.exercise_shars": [0, 1000]}})
    with pytest.raises(ConfigError):
        expand_grid(cfg, {"grid": {"stock_option.exercise_shares": []}})
    with pytest.raises(ConfigError):
        expand_grid(cfg, {"grid": {"stock_option.exercise_shares": ["많이"]}})
    assert len(expand_grid(cfg, {"grid": {"stock_option.exercise_shares": [0, 1000],
                                           "stock_option.sale_price": [1, 2, 3]}})) == 6


# ---- 스톡옵션 행사·판매 분리 (DECISIONS D-010) ----

def test_exercise_month_default_and_scenario_05():
    assert BASE["stock_option"]["exercise_month"] == "2029-01"
    cfg02, _ = load_scenario("02_base_proposal")
    assert cfg02["stock_option"]["exercise_shares"] == 0                 # 기본 제안은 미구매
    cfg05, _ = load_scenario("05e_leave_with_stock")
    s = cfg05["stock_option"]
    assert (s["exercise_shares"], s["exercise_month"], s["sale_year"]) == (2000, "2029-01", 2032)


def test_scenario_05_matches_excel_layout():
    """D-024(D-011 번복): 05 계열은 엑셀 시나리오비교처럼 공백 시작 2028-01 하나, 스톡은 05d·05e만."""
    for name in ("05a_leave_unpaid", "05b_quit_reemploy", "05d_quit_with_stock", "05e_leave_with_stock"):
        cfg, spec = load_scenario(name)
        assert "grid" not in spec
        assert (cfg["shocks"]["income_gap"]["start"], cfg["shocks"]["income_gap"]["months"]) == ("2028-01", 6)
        assert cfg["stock_option"]["exercise_shares"] == (2000 if name[:3] in ("05d", "05e") else 0)


@pytest.mark.parametrize("override, match", [
    ({"exercise_month": "2030-01"}, "행사 가능 기간 밖"),
    ({"exercise_month": "2026-12"}, "행사 가능 기간 밖"),
    ({"sale_year": 2028}, "이름"),                                       # 판매(2028-12)가 행사(2029-01)보다 이름
    ({"exercise_month": "2029/01"}, "YYYY-MM"),
    ({"exercise_month": "2029-13"}, "1~12"),
    ({"exercise_month": None}, "YYYY-MM"),
])
def test_stock_option_timing_rejected(override, match):
    cfg = config.deep_merge(BASE, {"stock_option": override})
    with pytest.raises(ConfigError, match=match):
        config.validate_stock_option(cfg)


def test_stock_option_timing_allows_late_sale_outside_window():
    cfg = config.deep_merge(BASE, {"stock_option": {"sale_year": 2032}})  # 판매는 기간 밖이어도 됨
    config.validate_stock_option(cfg)


def test_grid_rejects_invalid_stock_timing():
    with pytest.raises(ConfigError, match="이름"):
        expand_grid(BASE, {"grid": {"stock_option.sale_year": [2029, 2028]}})


# ---- 결혼 후 생활비 구성 (DECISIONS D-016, SPEC C10) ----

def test_post_marriage_breakdown_defaults_in_base_and_every_scenario():
    p = BASE["post_marriage"]
    assert (p["rent_monthly"], p["maintenance_monthly"], p["protection_insurance_monthly"],
            p["jeonse_maintenance_monthly"]) == (500_000, 100_000, 300_000, 100_000)
    keys = ("household_spending_monthly", "rent_monthly", "maintenance_monthly",
            "protection_insurance_monthly", "jeonse_maintenance_monthly")
    for name in list_scenarios():                                    # 어떤 시나리오도 아직 320만 구성 값을 바꾸지 않음
        pm = load_scenario(name)[0]["post_marriage"]                 # (03c는 personal_pension_each만 바꿈, D-024)
        assert {k: pm[k] for k in keys} == {k: p[k] for k in keys}


@pytest.mark.parametrize("override, match", [
    ({"rent_monthly": 2_900_000}, "넘음"),                           # 290 + 10 + 30 = 330 > 320
    ({"protection_insurance_monthly": 3_200_000}, "넘음"),
    ({"household_spending_monthly": 800_000}, "넘음"),               # 합계를 구성보다 작게
    ({"maintenance_monthly": -1}, "0 이상"),
    ({"jeonse_maintenance_monthly": "많이"}, "0 이상"),
])
def test_post_marriage_breakdown_rejected(override, match):
    cfg = config.deep_merge(BASE, {"post_marriage": override})
    with pytest.raises(ConfigError, match=match):
        config.validate_post_marriage(cfg)


def test_post_marriage_breakdown_boundary_ok():
    cfg = config.deep_merge(BASE, {"post_marriage": {"rent_monthly": 2_800_000}})   # 280 + 10 + 30 = 320 = 합계
    config.validate_post_marriage(cfg)


def test_grid_rejects_invalid_post_marriage():
    with pytest.raises(ConfigError, match="넘음"):
        expand_grid(BASE, {"grid": {"post_marriage.rent_monthly": [500_000, 3_000_000]}})


def test_scenario_file_level_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SCENARIOS", tmp_path)

    def write(name, text):
        (tmp_path / f"{name}.yaml").write_text(text, encoding="utf-8")

    write("typo", "name: x\noverrides:\n  plan: {personal_pension_monthy: 1}\n")
    with pytest.raises(ConfigError, match="typo.*personal_pension_monthy"):
        load_scenario("typo")

    write("badtop", "name: x\noverride: {}\n")           # overrides의 오타
    with pytest.raises(ConfigError, match="override"):
        load_scenario("badtop")

    write("missingparent", "name: x\nbase_scenario: nope\n")
    with pytest.raises(ConfigError, match="nope"):
        load_scenario("missingparent")

    write("a", "base_scenario: b\n")
    write("b", "base_scenario: a\n")
    with pytest.raises(ConfigError, match="순환"):
        load_scenario("a")

    write("ok", "name: x\noverrides:\n  plan: {personal_pension_monthly: 1}\n")
    cfg, _ = load_scenario("ok")
    assert cfg["plan"]["personal_pension_monthly"] == 1


# ---- 엑셀 v2 팀 결정 반영 (DECISIONS D-017) ----

def test_income_gap_types_05abc():
    """D-012·D-017: 05a 휴직·무급 / 05b 퇴사 후 재취업 / 05c 조기은퇴 후 재취업."""
    cfg_a, spec_a = load_scenario("05a_leave_unpaid")
    cfg_b, spec_b = load_scenario("05b_quit_reemploy")
    cfg_c, _ = load_scenario("05c_early_retire_reemploy")
    ga, gb, gc = (c["shocks"]["income_gap"] for c in (cfg_a, cfg_b, cfg_c))
    assert (ga["separation"], ga["reemployment_income_ratio"]) == (False, 1.0)
    assert (gb["separation"], gb["reemployment_income_ratio"], gb["months"]) == (True, 1.3, 6)
    assert (gb["extra_spending_monthly"], gb["health_insurance_monthly"]) == (300_000, 150_000)
    assert gb["start"] == "2028-01" and "grid" not in spec_b
    assert cfg_b["stock_option"]["exercise_shares"] == 0                # 엑셀 ④: 스톡 미구매 (권리 소멸 시험은 05d)
    assert (gc["start"], gc["months"], gc["separation"], gc["reemployment_income_ratio"]) == ("2049-01", 6, True, 1.3)
    assert (gc["extra_spending_monthly"], gc["health_insurance_monthly"]) == (0, 150_000)
    assert cfg_c["stock_option"]["exercise_shares"] == 0


def test_d017_keys_in_base():
    assert BASE["plan"]["emergency_fund_target"] == 0 and BASE["plan"]["emergency_fund_months"] == 6
    hp = BASE["life_events"]["home_purchase"]
    assert (hp["max_ltv"], hp["acquisition_cost_rate"], hp["maintenance_monthly"]) == (0.6, 0.015, 200_000)
    pub = BASE["pension"]["public"]
    assert (pub["include"], pub["client_monthly_present_value"], pub["spouse_monthly_present_value"], pub["start_age"]) \
        == (True, 1_000_000, 1_800_000, 65)   # 배우자 공무원연금 180만 (D-041 최종안, 이전 150만)
    assert BASE["pension"]["withdrawal_tax_rate"] == 0.044
    assert BASE["life_events"]["parent_support"]["end_year"] == 2058
    car = BASE["economy"]["car_replacement"]
    assert (car["first_year"], car["last_age"], car["disposal_value"]) == (2039, 65, 0)   # 2039·2049·2059년 12월 (D-041, 이전 2036·75세)
    assert BASE["tax_credit"]["as_cash_inflow"] is False and BASE["child_benefits"]["include"] is False


@pytest.mark.parametrize("patch, match", [
    ({"shocks": {"income_gap": {"months": 6}}}, "start"),                       # 기간만 있고 시작 없음
    ({"shocks": {"income_gap": {"start": "2027-01", "months": -1}}}, "months"),
    ({"shocks": {"income_gap": {"reemployment_income_ratio": 0}}}, "reemployment_income_ratio"),
    ({"shocks": {"income_gap": {"health_insurance_monthly": -1}}}, "health_insurance_monthly"),
    ({"plan": {"emergency_fund_months": 0}}, "emergency_fund_months"),
    ({"plan": {"emergency_fund_target": -1}}, "emergency_fund_target"),
    ({"life_events": {"home_purchase": {"max_ltv": 1.2}}}, "max_ltv"),
    ({"pension": {"withdrawal_tax_rate": -0.1}}, "withdrawal_tax_rate"),
    ({"life_events": {"parent_support": {"end_year": 2030}}}, "end_year"),
])
def test_d017_semantic_errors(patch, match):
    with pytest.raises(ConfigError, match=match):
        config.validate_semantics(config.deep_merge(BASE, patch))


@pytest.mark.parametrize("bad", [0, 1.5, True, "12"])
def test_deposit_term_months_rejected(bad):                         # D-022: 예금 약정 기간은 1 이상 정수
    cfg = config.deep_merge(BASE, {"assets": {"deposit_b": {"term_months": bad}}})
    with pytest.raises(ConfigError, match="term_months"):
        config.validate_d017(cfg)


def test_dc_employer_rate_is_exact_twelfth():                       # D-022: 엑셀과 같은 1/12
    assert BASE["pension"]["dc_employer_rate"] == 1 / 12
