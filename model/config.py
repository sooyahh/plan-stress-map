"""가정값 로딩과 시나리오 병합.

base.yaml 위에 시나리오의 overrides를 깊은 병합(deep merge)한다.
시나리오가 base_scenario를 지정하면 그 시나리오를 먼저 적용한다.

입력 검증: 시나리오의 overrides·grid 키는 base.yaml에 이미 있는 키여야 하고,
값의 종류(숫자/문자/목록/구조)가 base와 같아야 한다. 오타 키가 조용히 새 항목으로
들어가 "시나리오가 먹히지 않는" 사고를 막기 위함이다. 새 가정을 쓰려면
base.yaml에 기본값을 먼저 추가한다.
"""
from __future__ import annotations

import copy
import itertools
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
ASSUMPTIONS = ROOT / "assumptions" / "base.yaml"
SCENARIOS = ROOT / "scenarios"

SCENARIO_KEYS = {"name", "description", "base_scenario", "overrides", "grid"}
# base 값은 숫자지만 문자열 값도 허용하는 경로 ("all" = 잔액 전액)
STR_ALLOWED_FOR_NUMBER = {"plan.loan_prepayment.amount"}


class ConfigError(ValueError):
    """시나리오·가정값 입력 오류."""


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _kind(x) -> str:
    if x is None:
        return "null"
    if isinstance(x, bool):
        return "bool"
    if isinstance(x, (int, float)):
        return "number"
    if isinstance(x, str):
        return "str"
    if isinstance(x, dict):
        return "dict"
    if isinstance(x, list):
        return "list"
    return type(x).__name__


def _check_value(path: str, base_value, value) -> None:
    """base 값과 새 값의 종류가 같은지 확인. 둘 중 하나가 null이면 통과."""
    bk, vk = _kind(base_value), _kind(value)
    if "null" in (bk, vk) or bk == vk:
        return
    if {bk, vk} == {"number", "str"} and path in STR_ALLOWED_FOR_NUMBER:
        return   # 숫자 ↔ "all" 양방향 허용 (예: 02의 500만을 03b가 "all"로 덮어씀)
    raise ConfigError(f"값의 종류가 base와 다름: {path} (base={bk}, 입력={vk})")


def validate_overrides(base: dict, override: dict, prefix: str = "") -> None:
    """override의 모든 키가 base에 있고 값 종류가 맞는지 재귀 검사."""
    if override is None:
        return
    if not isinstance(override, dict):
        raise ConfigError(f"overrides는 키-값 구조여야 함: {prefix or '(최상위)'}")
    for k, v in override.items():
        path = f"{prefix}.{k}" if prefix else str(k)
        if k not in base:
            near = ", ".join(map(str, base)) if isinstance(base, dict) else ""
            raise ConfigError(f"base.yaml에 없는 키: {path} (같은 층의 키: {near}). "
                              "새 가정이면 base.yaml에 기본값을 먼저 추가할 것")
        if isinstance(base[k], dict) and isinstance(v, dict):
            validate_overrides(base[k], v, path)
        else:
            _check_value(path, base[k], v)


def get_path(d: dict, dotted: str):
    for k in dotted.split("."):
        if not isinstance(d, dict) or k not in d:
            raise ConfigError(f"base.yaml에 없는 키: {dotted}")
        d = d[k]
    return d


def set_path(d: dict, dotted: str, value) -> None:
    """이미 있는 경로의 값만 바꾼다. 없는 경로는 오류 (오타 방지)."""
    get_path(d, dotted)
    keys = dotted.split(".")
    for k in keys[:-1]:
        d = d[k]
    d[keys[-1]] = value


def validate_grid(cfg: dict, grid: dict | None) -> None:
    if grid is None:
        return
    if not isinstance(grid, dict) or not all(isinstance(v, list) and v for v in grid.values()):
        raise ConfigError("grid는 {경로: [값, ...]} 형태이고 값 목록이 비어 있으면 안 됨")
    for path, values in grid.items():
        current = get_path(cfg, path)
        for v in values:
            _check_value(path, current, v)


def _year_month(label: str, value) -> tuple[int, int]:
    """'YYYY-MM' 문자열을 (연, 월)로. 형식이 틀리면 ConfigError."""
    try:
        y, m = str(value).split("-")
        y, m = int(y), int(m)
    except (ValueError, TypeError):
        raise ConfigError(f"{label}: 'YYYY-MM' 형식이어야 함 (입력={value!r})") from None
    if not 1 <= m <= 12:
        raise ConfigError(f"{label}: 월은 1~12여야 함 (입력={value!r})")
    return y, m


def validate_stock_option(cfg: dict) -> None:
    """스톡옵션 행사·판매 시점 검사 (DECISIONS D-010).

    행사 월(exercise_month)은 행사 가능 기간(exercise_window) 안이어야 하고,
    판매일(sale_year의 12월)은 행사 월 이후여야 한다. 어기면 ConfigError.
    """
    s = cfg.get("stock_option")
    if not isinstance(s, dict) or "exercise_month" not in s:
        return
    first = _year_month("stock_option.exercise_window[0]", s["exercise_window"][0])
    last = _year_month("stock_option.exercise_window[1]", s["exercise_window"][1])
    exercise = _year_month("stock_option.exercise_month", s["exercise_month"])
    if not first <= exercise <= last:
        raise ConfigError(f"stock_option.exercise_month={s['exercise_month']} 가 행사 가능 기간 밖임 "
                          f"(기간 {s['exercise_window'][0]}~{s['exercise_window'][1]})")
    sale_year = s["sale_year"]
    if not isinstance(sale_year, int) or isinstance(sale_year, bool):
        raise ConfigError(f"stock_option.sale_year: 정수 연도여야 함 (입력={sale_year!r})")
    if (sale_year, 12) < exercise:
        raise ConfigError(f"stock_option.sale_year={sale_year} 의 판매일({sale_year}-12)이 "
                          f"행사 월 {s['exercise_month']} 보다 이름")


def validate_post_marriage(cfg: dict) -> None:
    """결혼 후 생활비 구성 검사 (DECISIONS D-016, SPEC C10).

    주거 몫(월세 + 관리비) + 보험 몫(부부 보장성)은 합계(household_spending_monthly) 이하여야 하고,
    구성 값은 모두 0 이상이어야 한다. 나머지는 기타 생활비다.
    """
    p = cfg.get("post_marriage")
    keys = ("rent_monthly", "maintenance_monthly", "protection_insurance_monthly", "jeonse_maintenance_monthly")
    if not isinstance(p, dict) or not all(k in p for k in keys):
        return
    for k in (*keys, "household_spending_monthly"):
        v = p[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            raise ConfigError(f"post_marriage.{k}: 0 이상의 숫자여야 함 (입력={v!r})")
    parts = p["rent_monthly"] + p["maintenance_monthly"] + p["protection_insurance_monthly"]
    if parts > p["household_spending_monthly"]:
        raise ConfigError(f"post_marriage: 월세 {p['rent_monthly']:,} + 관리비 {p['maintenance_monthly']:,} + 보장성 "
                          f"{p['protection_insurance_monthly']:,} = {parts:,} 이 결혼 후 생활비 합계 "
                          f"{p['household_spending_monthly']:,} 를 넘음")


def _number(label: str, v, lo: float | None = None, hi: float | None = None, lo_open: bool = False) -> None:
    """v가 숫자(bool 제외)이고 범위 안인지 검사. 위반은 ConfigError."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ConfigError(f"{label}: 숫자여야 함 (입력={v!r})")
    if lo is not None and (v <= lo if lo_open else v < lo):
        raise ConfigError(f"{label}: {'>' if lo_open else '>='} {lo} 이어야 함 (입력={v!r})")
    if hi is not None and v > hi:
        raise ConfigError(f"{label}: <= {hi} 이어야 함 (입력={v!r})")


def validate_income_gap(cfg: dict) -> None:
    """소득 공백 입력 검사 (DECISIONS D-012·D-017). dict 하나 또는 list(몬테카를로) 모두 검사."""
    shocks = cfg.get("shocks")
    if not isinstance(shocks, dict) or "income_gap" not in shocks:
        return
    gaps = shocks["income_gap"]
    for i, g in enumerate(gaps if isinstance(gaps, list) else [gaps]):
        label = f"shocks.income_gap[{i}]" if isinstance(gaps, list) else "shocks.income_gap"
        if not isinstance(g, dict):
            raise ConfigError(f"{label}: 키-값 구조여야 함")
        months = g.get("months", 0)
        if isinstance(months, bool) or not isinstance(months, int) or months < 0:
            raise ConfigError(f"{label}.months: 0 이상의 정수여야 함 (입력={months!r})")
        if months > 0:
            if g.get("start") is None:
                raise ConfigError(f"{label}: months > 0 이면 start(YYYY-MM)가 필요함")
            _year_month(f"{label}.start", g["start"])
        if "separation" in g and not isinstance(g["separation"], bool):
            raise ConfigError(f"{label}.separation: true/false 여야 함 (입력={g['separation']!r})")
        if "reemployment_income_ratio" in g:
            _number(f"{label}.reemployment_income_ratio", g["reemployment_income_ratio"], 0, lo_open=True)
        for k in ("extra_spending_monthly", "health_insurance_monthly", "severance_cash_out"):
            if k in g:
                _number(f"{label}.{k}", g[k], 0)


def validate_d017(cfg: dict) -> None:
    """엑셀 v2 팀 결정으로 추가한 키의 값 범위 검사 (DECISIONS D-017). 키가 없으면 건너뜀."""
    plan = cfg.get("plan", {})
    if "emergency_fund_target" in plan:
        _number("plan.emergency_fund_target(0=자동)", plan["emergency_fund_target"], 0)
    if "emergency_fund_months" in plan:
        _number("plan.emergency_fund_months", plan["emergency_fund_months"], 0, lo_open=True)
    hp = cfg.get("life_events", {}).get("home_purchase", {})
    if "max_ltv" in hp:
        _number("life_events.home_purchase.max_ltv", hp["max_ltv"], 0, 1)
    if "acquisition_cost_rate" in hp:
        _number("life_events.home_purchase.acquisition_cost_rate", hp["acquisition_cost_rate"], 0, 1)
    pen = cfg.get("pension", {})
    if "withdrawal_tax_rate" in pen:
        _number("pension.withdrawal_tax_rate", pen["withdrawal_tax_rate"], 0, 1)
    ps = cfg.get("life_events", {}).get("parent_support", {})
    by = cfg.get("client", {}).get("birth_year")
    if "end_year" in ps and isinstance(by, int) and "from_age" in ps:
        if ps["end_year"] < by + ps["from_age"]:
            raise ConfigError(f"life_events.parent_support.end_year={ps['end_year']} 이 시작 연도 "
                              f"{by + ps['from_age']} 보다 이름")
    for name in ("deposit_a", "deposit_b"):
        d = cfg.get("assets", {}).get(name, {})
        if "early_termination_rate" in d:
            _number(f"assets.{name}.early_termination_rate", d["early_termination_rate"], 0, 1)
        if "term_months" in d:
            if not isinstance(d["term_months"], int) or isinstance(d["term_months"], bool) or d["term_months"] < 1:
                raise ConfigError(f"assets.{name}.term_months={d['term_months']!r} 는 1 이상 정수여야 함")


def validate_semantics(cfg: dict) -> None:
    """필드 사이 관계 검사 모음. 위반은 ConfigError."""
    validate_stock_option(cfg)
    validate_post_marriage(cfg)
    validate_income_gap(cfg)
    validate_d017(cfg)


def list_scenarios() -> list[str]:
    return sorted(p.stem for p in SCENARIOS.glob("*.yaml"))


def load_scenario(name: str, _chain: tuple[str, ...] = ()) -> tuple[dict, dict]:
    """(병합된 가정값, 시나리오 메타)를 반환. 입력 오류는 ConfigError."""
    if name in _chain:
        raise ConfigError(f"base_scenario 순환 참조: {' -> '.join((*_chain, name))}")
    path = SCENARIOS / f"{name}.yaml"
    if not path.exists():
        raise ConfigError(f"시나리오 파일 없음: {name} (목록: python run.py --list)")
    spec = load_yaml(path)
    unknown = set(spec) - SCENARIO_KEYS
    if unknown:
        raise ConfigError(f"{name}: 알 수 없는 최상위 키 {sorted(unknown)} "
                          f"(허용: {sorted(SCENARIO_KEYS)})")
    if spec.get("base_scenario"):
        cfg, _ = load_scenario(spec["base_scenario"], (*_chain, name))
    else:
        cfg = load_yaml(ASSUMPTIONS)
    try:
        validate_overrides(cfg, spec.get("overrides"))
        validate_grid(cfg, spec.get("grid"))
    except ConfigError as e:
        raise ConfigError(f"{name}: {e}") from None
    cfg = deep_merge(cfg, spec.get("overrides", {}))
    try:
        validate_semantics(cfg)
    except ConfigError as e:
        raise ConfigError(f"{name}: {e}") from None
    return cfg, spec


def expand_grid(cfg: dict, spec: dict) -> list[tuple[dict, dict]]:
    """grid가 있으면 모든 조합을 펼친다. [(라벨, 가정값)]"""
    grid = spec.get("grid")
    if not grid:
        return [({}, cfg)]
    validate_grid(cfg, grid)
    keys = list(grid)
    out = []
    for combo in itertools.product(*(grid[k] for k in keys)):
        c = copy.deepcopy(cfg)
        label = dict(zip(keys, combo))
        for k, v in label.items():
            set_path(c, k, v)
        try:
            validate_semantics(c)
        except ConfigError as e:
            raise ConfigError(f"grid {label}: {e}") from None
        out.append((label, c))
    return out
