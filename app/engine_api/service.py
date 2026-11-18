"""「조건 시험」 계산 서비스 — 입력 카탈로그·계산 요청 검증·계산 응답 (DECISIONS D-030, 계약 app/contracts/).

HTTP 서버와 무관한 순수 함수만 둔다. 서버(로컬 Python)와 나중의 브라우저 실행(Pyodide)이 같은 함수를 부른다.
입력 적용은 붕괴 지도와 같은 `ai.space.apply()`를 쓴다(물가 연동·실질 소득 차이, D-029). 판정·원인은 `ai.labels.label()`.
금액은 원 단위 반올림 정수, 율은 소수(0.02 = 2%)로 주고받는다.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

from ai.describe import CAUSES, FAIL_TYPES, NAMES, SHORT
from ai.labels import label
from ai.space import SPACE, apply, base_point, load_space as _read_space, month_label
from model.cashflow import ENGINE_VERSION, index, simulate, ym
from model.config import ASSUMPTIONS, SCENARIOS, ConfigError, get_path, load_scenario as _read_scenario, load_yaml
from model.config import ROOT
from run import git_commit, git_dirty

CONTRACT_VERSION = "1.0"
DEFAULT_SCENARIO = "02_base_proposal"
EXPERIMENT = load_yaml(ROOT / "ai" / "experiment.yaml")
SPACE_VERSION = str(load_yaml(ROOT / "ai" / "stress_space.yaml")["version"])
NOTICE = ("화면의 결과는 정해진 시험 가정을 현금흐름 엔진으로 계산한 모의 결과이며, "
          "미래 예측·개별 금융상품 권유·실행 권고가 아니다. 시험 범위는 모두 미확인 팀 가정(AI 제안)이다.")
KST = timezone(timedelta(hours=9))
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

# 화면 표시 단위 (엔진 값 × scale + suffix). 율은 엔진에서 소수
DISPLAY = {"month": {"scale": 1, "suffix": ""}, "int": {"scale": 1, "suffix": "개월"},
           "won": {"scale": 1, "suffix": "원"}, "ratio": {"scale": 100, "suffix": "%"},
           "pct_point": {"scale": 100, "suffix": "%p"}}
UNITS = {"gap_start": "month", "gap_months": "int", "reemployment_ratio": "ratio", "gap_extra_spending": "won",
         "inflation": "ratio", "housing_growth": "ratio", "real_income_gap": "pct_point", "home_price": "ratio"}
STEPS = {"gap_months": 1, "reemployment_ratio": 0.01, "gap_extra_spending": 10_000, "inflation": 0.001,
         "housing_growth": 0.001, "real_income_gap": 0.001, "home_price": 0.01}   # UI 간격 (AI 제안)
NO_GAP = "공백 기간이 0개월이면 계산에 쓰이지 않습니다."
NOTES = {   # 화면에 그대로 나가는 안내문 (회신문 5장). 내부 결정 번호·개발 용어를 쓰지 않는다
    "gap_start": f"소득이 끊기기 시작하는 달입니다. {NO_GAP}",
    "gap_months": "0개월이면 소득 공백이 없습니다. 공백은 휴직으로 계산합니다(퇴사 아님, 스톡옵션 권리 소멸 없음).",
    "reemployment_ratio": f"복귀 후 소득이 공백 직전 소득의 몇 %인지입니다. 이 비율은 은퇴까지 그대로 이어집니다"
                          f"(계산 방식의 가정, 아직 확정 전). {NO_GAP}",
    "gap_extra_spending": f"공백 기간에 매달 더 드는 지출입니다. 앞선 시험에서 결과에 주는 영향이 거의 없었으므로 "
                          f"값을 바꿔도 결과가 같을 수 있습니다. {NO_GAP}",
    "inflation": "물가를 바꾸면 교육비 상승률과 배우자 소득 증가율도 지금의 간격을 유지하며 함께 움직입니다.",
    "housing_growth": "물가와 따로 움직입니다. 자가 실제 매입가 계산에 쓰입니다.",
    "real_income_gap": "고객 소득 증가율에서 물가를 뺀 값입니다. 계산에는 이 값에 물가를 더한 소득 증가율이 들어갑니다.",
    "home_price": "실제 집값이 이 안의 매입 예산(2026년 가격)의 몇 %인지입니다. 100%면 예산대로이고, 실제 매입가는 여기에 매입 연도까지의 주택가격 상승률을 반영해 계산합니다.",
}
def _man(won) -> str:
    return f"{won / 10_000:,.0f}만 원"


def _eok(won) -> str:
    """1억 이상 금액을 "1억 6,500만 원"처럼."""
    q, r = divmod(round(won / 10_000), 10_000)
    return f"{q}억 {r:,}만 원" if q and r else f"{q}억 원" if q else _man(won)


def _ym_text(value) -> str:
    y, m = str(value).split("-")
    return f"{y}년 {int(m)}월"


def _home_text(c) -> str:
    hp = c["life_events"]["home_purchase"]
    return f"{hp['year']}년 1월에 2026년 가격 {_eok(hp['price_present_value'])} 집을 사고"


def _common_text(c) -> str:
    pl = c["plan"]
    loan = (f"신용대출은 {_ym_text(pl['loan_prepayment']['month'])}에 {_man(pl['loan_prepayment']['amount'])} 더 갚습니다"
            if pl["loan_prepayment"].get("amount") else "신용대출은 정해진 대로 나눠 갚습니다")
    return (f"저축성보험은 {_ym_text(pl['cancel_month'])}에 해지해 결혼·전세 자금에 쓰고, {loan}. "
            f"개인연금 월 {_man(pl['personal_pension_monthly'])}(결혼 후 부부 각 월 {_man(c['post_marriage']['personal_pension_each'])}), "
            f"정기보험 월 {_man(c['insurance']['term_life']['monthly'])}, 노후 기본생활비는 2026년 가격 월 "
            f"{_man(c['life_events']['retirement']['couple_monthly_spending_present_value'])}입니다.")


SCENARIO_TEXT = {   # 화면용 시나리오 설명. 금액은 시나리오 cfg에서 읽는다 (yaml description은 내부 기록용). 최종안 대안 A·B·C [D-041]
    "02a_home_2034": lambda c: f"최종안의 대안 A입니다. {_home_text(c)}, 나머지는 권고안과 같습니다. " + _common_text(c),
    "02_base_proposal": lambda c: f"팀 최종안의 권고안(B)입니다. {_home_text(c)}, 그해까지는 전세에 살며 돈을 모읍니다. " + _common_text(c),
    "02c_home_2034_360m": lambda c: f"최종안의 대안 C입니다. {_home_text(c)}, 나머지는 권고안과 같습니다. " + _common_text(c),
}
APPLIED = [   # 응답 applied: (키, 표시명, cfg 경로, 단위)
    ("client_income_growth", "고객 소득 증가율", "economy.client_income_growth", "ratio"),
    ("inflation", "물가상승률", "economy.inflation", "ratio"),
    ("education_inflation", "교육비 상승률", "economy.education_inflation", "ratio"),
    ("spouse_income_growth", "배우자 소득 증가율", "economy.spouse_income_growth", "ratio"),
    ("housing_growth", "주택가격 상승률", "economy.housing_growth", "ratio"),
    ("gap_start", "소득 공백 시작월", "shocks.income_gap.start", "month"),
    ("gap_months", "소득 공백 기간", "shocks.income_gap.months", "int"),
    ("separation", "퇴사 여부", "shocks.income_gap.separation", "bool"),
    ("reemployment_income_ratio", "재취업 소득 비율", "shocks.income_gap.reemployment_income_ratio", "ratio"),
    ("gap_extra_spending", "공백 중 추가지출(월)", "shocks.income_gap.extra_spending_monthly", "won"),
    ("home_price_present_value", "자가 매입 예산(2026년 가격 기준)", "life_events.home_purchase.price_present_value", "won"),
    ("home_price_ratio", "실제 집값(예산 대비)", "life_events.home_purchase.price_ratio", "ratio"),
]
EVENT_PARTS = {"marriage_cost": ("marriage", "결혼"), "birth_cost": ("birth", "출산"),
               "car_replacement": ("car", "차량 교체"), "stock_exercise": ("stock", "스톡옵션 행사")}
MONTHLY_COLS = ("cash", "net_cashflow", "client_income", "spouse_income", "event_outflow", "emergency_target")
ANNUAL_COLS = ("year", "age", "inflow_total", "outflow_total", "net_cashflow", "cash_end", "pension_end",
               "debt_total", "net_worth")


class RequestError(Exception):
    """입력 오류. code는 계약의 오류 코드, field는 문제 된 입력 이름(없으면 None)."""

    def __init__(self, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.code, self.message, self.field = code, message, field


# ---------- 설정 파일 읽기 재사용 (DECISIONS D-061) ----------
# 계산 1번마다 base.yaml·시나리오·변수 범위 YAML을 새로 읽으면 계산 시간의 절반 가까이를 쓴다.
# 한 번 읽은 결과를 보관하고, 파일이 바뀌면(수정 시각·크기) 다시 읽는다. 보관한 값은 읽기만 한다
# (입력 적용은 ai.space.apply()가 깊은 사본에 한다).
_CACHE: dict = {}


def _files_signature() -> tuple:
    paths = [ASSUMPTIONS, SPACE, *sorted(SCENARIOS.glob("*.yaml"))]
    out = []
    for p in paths:
        st = p.stat()
        out.append((str(p), st.st_mtime_ns, st.st_size))
    return tuple(out)


def _cached(key, read):
    sig = _files_signature()
    if _CACHE.get("_sig") != sig:
        _CACHE.clear()
        _CACHE["_sig"] = sig
    if key not in _CACHE:
        _CACHE[key] = read()
    return _CACHE[key]


def load_space() -> dict:
    return _cached(("space",), _read_space)


def load_scenario(code: str) -> tuple[dict, dict]:
    return _cached(("scenario", code), lambda: _read_scenario(code))


def _won(v) -> int | None:
    return None if v is None else int(round(v))


def _plans() -> list[str]:
    return list(EXPERIMENT["plans"])


def _defaults(space: dict, cfg: dict) -> dict:
    x = base_point(space, cfg)
    if x["gap_months"] == 0 and get_path(cfg, space["gap_start"]["path"]) is None:
        x["gap_start"] = None       # 공백 없음 → 시작월 쓰지 않음
    return x


def catalog() -> dict:
    """입력 카탈로그 (app/contracts/input-catalog.schema.json)."""
    space = load_space()
    scenarios = []
    for code in _plans():
        cfg, spec = load_scenario(code)
        scenarios.append({"code": code, "name": spec["name"], "description": SCENARIO_TEXT[code](cfg),
                          "defaults": _defaults(space, cfg)})
    base_cfg, _ = load_scenario(DEFAULT_SCENARIO)
    variables = []
    for name, v in space.items():
        follows = [{"path": f, "offset": get_path(base_cfg, f) - get_path(base_cfg, v["path"])}
                   for f in v.get("follow", [])]
        variables.append({
            "code": name, "label": NAMES[name], "short_label": SHORT[name], "kind": v["kind"],
            "unit": UNITS[name], "low": v["low"], "high": v["high"], "step": STEPS.get(name),
            "nullable": name == "gap_start", "engine_path": v["path"], "plus": v.get("plus"),
            "follows": follows, "source_text": v["source"], "source_status": "unverified", "note": NOTES[name],
        })
    return {"contract_version": CONTRACT_VERSION, "stress_space_version": SPACE_VERSION,
            "default_scenario": DEFAULT_SCENARIO, "scenarios": scenarios, "variables": variables,
            "display_units": DISPLAY,
            "failure": {"cash_floor": EXPERIMENT["failure"]["cash_floor"], "definition": catalog_failure_text()},
            "gap_type": "leave", "notice": NOTICE}


def validate(request) -> tuple[str, dict]:
    """요청을 검사해 (시나리오 코드, 엔진에 넣을 8개 값)을 돌려준다. 틀리면 RequestError."""
    if not isinstance(request, dict):
        raise RequestError("invalid_request", "요청은 JSON 객체여야 함")
    extra = set(request) - {"contract_version", "scenario", "inputs"}
    if extra:
        raise RequestError("unknown_key", f"허용되지 않은 키: {sorted(extra)}", sorted(extra)[0])
    if request.get("contract_version") != CONTRACT_VERSION:
        raise RequestError("contract_version_mismatch",
                           f"contract_version은 {CONTRACT_VERSION!r}이어야 함 (입력={request.get('contract_version')!r})",
                           "contract_version")
    scenario = request.get("scenario")
    if scenario not in _plans():
        raise RequestError("unknown_scenario", f"시나리오는 {_plans()} 중 하나 (입력={scenario!r})", "scenario")
    inputs = request.get("inputs")
    if not isinstance(inputs, dict):
        raise RequestError("invalid_request", "inputs는 객체여야 함", "inputs")
    space = load_space()
    extra = set(inputs) - set(space)
    if extra:
        raise RequestError("unknown_key", f"허용되지 않은 입력: {sorted(extra)}", sorted(extra)[0])
    missing = [n for n in space if n not in inputs]
    if missing:
        raise RequestError("missing_input", f"빠진 입력: {missing}", missing[0])
    x = {}
    null_months = []
    for name, v in space.items():
        val = inputs[name]
        if v["kind"] == "month":
            if val is None:
                null_months.append(name)       # 공백 기간을 검사한 뒤 판정 (아래)
                continue
            if not isinstance(val, str) or not MONTH_RE.match(val):
                raise RequestError("invalid_month", f"{name}: 'YYYY-MM' 형식이어야 함 (입력={val!r})", name)
            lo, hi, num = ym(v["low"]), ym(v["high"]), ym(val)
        else:
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise RequestError("invalid_type", f"{name}: 숫자여야 함 (입력={val!r})", name)
            if v["kind"] in ("int", "won") and val != int(val):
                raise RequestError("invalid_type", f"{name}: 정수여야 함 (입력={val!r})", name)
            if v["kind"] in ("int", "won"):
                val = int(val)
            lo, hi, num = v["low"], v["high"], val
        if not lo <= num <= hi:
            raise RequestError("out_of_range", f"{name}: {v['low']} ~ {v['high']} 범위 밖 (입력={val!r})", name)
        x[name] = val
    for name in null_months:
        if name != "gap_start" or x["gap_months"] != 0:
            raise RequestError("missing_input", f"{name}: 공백 기간이 0이 아니면 시작월이 필요함", name)
        x[name] = str(space[name]["low"])      # 공백 없음 → 시작월은 계산에 영향 없음 (base_point와 같은 규칙)
    return scenario, x


def _events(result: dict, cfg: dict, x: dict, work_end: int) -> list[dict]:
    """월별 차트에 표시할 생애 사건 (엔진 결과에서 뽑음)."""
    L = cfg["life_events"]
    out_months = {}
    for m in result["monthly"]:
        if m["event_outflow"] > 0:
            out_months.setdefault(int(m["month"][:4]), m["month"])
    ev = []
    for a in result["annual"]:
        y = a["year"]
        month = out_months.get(y, f"{y}-01")
        if a.get("housing_payment"):
            kind = "jeonse" if y == L["jeonse"]["year"] else "home" if y == L["home_purchase"]["year"] else "other"
            ev.append({"month": month, "kind": kind, "label": CAUSES[kind] if kind != "other" else "주거 이동",
                       "won": _won(a["housing_payment"])})
        for col, (kind, name) in EVENT_PARTS.items():
            if a.get(col):
                ev.append({"month": month, "kind": kind, "label": name, "won": _won(a[col])})
    mon = result["monthly"]
    for k in range(1, len(mon)):
        jump = mon[k]["child_cost"] - mon[k - 1]["child_cost"]
        if jump >= 1_000_000:                       # ai/causes.py SHOCK_MIN과 같은 기준
            ev.append({"month": mon[k]["month"], "kind": "tuition", "label": CAUSES["tuition"], "won": _won(jump)})
    if x["gap_months"] > 0:
        end = month_label(ym(x["gap_start"]) + x["gap_months"] - 1)
        ev.append({"month": x["gap_start"], "kind": "gap", "label": f"소득 공백 시작({x['gap_months']}개월, ~{end})",
                   "won": None})
    ev.append({"month": month_label(work_end + 1), "kind": "retirement", "label": "은퇴", "won": None})
    return sorted(ev, key=lambda e: (ym(e["month"]), e["kind"]))


def verdicts(requests: list) -> list[dict]:
    """지도 다시 그리기용 가벼운 계산 (DECISIONS D-061). 요청 여러 개를 받아 판정·잔고만 돌려준다.

    요청 하나의 검사·입력 적용·판정은 calculate()와 같다. 월별 표·연도 표·사건 목록은 만들지 않는다.
    입력 오류는 그 칸만 error_body(...)로 돌려준다.
    """
    floor = EXPERIMENT["failure"]["cash_floor"]
    margin_from = EXPERIMENT["active"]["margin_from"]
    out = []
    for request in requests:
        try:
            scenario, x = validate(request)
            cfg = apply(load_scenario(scenario)[0], load_space(), x)
            lab = label(cfg, cash_floor=floor, margin_from=margin_from)
        except RequestError as e:
            out.append(error_body(e.code, e.message, e.field))
            continue
        except ConfigError as e:
            out.append(error_body("engine_error", f"엔진 입력 검사 실패: {e}"))
            continue
        out.append({"status": "ok", "verdict": {"failed": lab["fail"], "margin": _won(lab["margin"]),
                                                "min_cash": _won(lab["min_cash"])}})
    return out


def calculate(request) -> dict:
    """계산 응답 (app/contracts/calculation-response.schema.json). 입력 오류는 RequestError, 엔진 입력 오류는 ConfigError."""
    t0 = time.perf_counter()
    scenario, x = validate(request)
    space = load_space()
    base_cfg, spec = load_scenario(scenario)
    cfg = apply(base_cfg, space, x)
    floor = EXPERIMENT["failure"]["cash_floor"]
    margin_from = EXPERIMENT["active"]["margin_from"]
    result = simulate(cfg)
    lab = label(cfg, cash_floor=floor, margin_from=margin_from, result=result)   # 같은 결과를 판정에도 씀 (D-061)
    work_end = (cfg["client"]["birth_year"] + cfg["client"]["retirement_age"]) * 12

    base_year = (ym(cfg["meta"]["start"]) - 1) // 12
    hp = cfg["life_events"]["home_purchase"]
    applied = [{"key": k, "label": n, "engine_path": p, "unit": u, "value": get_path(cfg, p),
                "scenario_default": get_path(base_cfg, p)} for k, n, p, u in APPLIED]
    applied.append({"key": "home_price_actual", "label": f"자가 실제 매입가({hp['year']}년)", "engine_path": None,
                    "unit": "won",
                    "value": _won(hp["price_present_value"] * hp.get("price_ratio", 1.0)
                                  * index(cfg["economy"]["housing_growth"], base_year, hp["year"])),
                    "scenario_default": _won(base_cfg["life_events"]["home_purchase"]["price_present_value"]
                                             * base_cfg["life_events"]["home_purchase"].get("price_ratio", 1.0)
                                             * index(base_cfg["economy"]["housing_growth"], base_year, hp["year"]))})

    first = None
    if lab["fail"]:
        first = {"month": lab["first_fail_month"], "fail_type": lab["fail_type"],
                 "fail_type_label": FAIL_TYPES[lab["fail_type"]], "cause": lab["fail_cause"],
                 "cause_label": CAUSES[lab["fail_cause"]], "trigger_won": _won(lab["trigger_won"]),
                 "recent_event": lab["recent_event"],
                 "recent_event_label": CAUSES[lab["recent_event"]] if lab["recent_event"] else None,
                 "recent_event_month": lab["recent_event_month"], "net_12m_before": _won(lab["net_12m_before"])}

    D = result["metrics"]["D"]
    emergency = {}
    for key in ("jeonse", "home"):
        r = D.get(key)
        emergency[key] = None if r is None else {
            "month": r["month"], "emergency_target": _won(r["emergency_target"]), "cash": _won(r["cash"]),
            "gap_after_move": _won(r["emergency_gap_after_move"]), "restored_month": r["emergency_restored_month"]}

    B = result["metrics"]["B"]
    mon = result["monthly"]
    return {
        "contract_version": CONTRACT_VERSION, "status": "ok",
        "scenario": {"code": scenario, "name": spec["name"]},
        "inputs": dict(request["inputs"]),
        "applied": applied,
        "verdict": {"failed": lab["fail"], "label": "현금 부족 발생" if lab["fail"] else "계획 유지",
                    "cash_floor": floor, "criterion": catalog_failure_text(),
                    "min_cash": _won(lab["min_cash"]), "min_cash_month": lab["min_cash_month"],
                    "margin_from": margin_from, "margin": _won(lab["margin"]), "margin_month": lab["margin_month"]},
        "first_shortfall": first,
        "emergency_after_move": emergency,
        "retirement": {"retire_year": B["retire_year"], "retire_age": B["retire_age"],
                       "retire_month": month_label(work_end + 1),
                       "pension_depleted_age": B["pension_depleted_age"], "final_cash": _won(B["final_cash"]),
                       "final_net_worth": _won(B["final_net_worth"])},
        "events": _events(result, cfg, x, work_end),
        "monthly": {"month": [m["month"] for m in mon],
                    **{c: [_won(m[c]) for m in mon] for c in MONTHLY_COLS}},
        "annual": [{c: (a[c] if c in ("year", "age") else _won(a[c])) for c in ANNUAL_COLS} for a in result["annual"]],
        "engine_checks": [str(c) for c in result["checks"]],
        "surrogate": None,
        "meta": {"engine_version": ENGINE_VERSION, "stress_space_version": SPACE_VERSION,
                 "assumptions_version": str(cfg["meta"].get("version")) if cfg["meta"].get("version") else None,
                 "computed_at": datetime.now(KST).isoformat(timespec="seconds"),
                 "git_commit": git_commit(), "git_dirty": git_dirty(),
                 "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)},
        "notice": NOTICE,
    }


def catalog_failure_text() -> str:
    return f"은퇴 전 월말 현금 < {EXPERIMENT['failure']['cash_floor']:,}원인 달이 있으면 현금 부족 발생"


def error_body(code: str, message: str, field: str | None = None) -> dict:
    return {"contract_version": CONTRACT_VERSION, "status": "error",
            "error": {"code": code, "message": message, "field": field}}


HTTP_STATUS = {"invalid_request": 400, "unknown_key": 400, "contract_version_mismatch": 400,
               "unknown_scenario": 400, "missing_input": 400, "invalid_month": 400, "invalid_type": 400,
               "out_of_range": 400, "engine_error": 500}


def handle(request) -> tuple[int, dict]:
    """(HTTP 상태, 응답 본문). 서버·브라우저 실행 공통 진입점."""
    try:
        return 200, calculate(request)
    except RequestError as e:
        return HTTP_STATUS[e.code], error_body(e.code, e.message, e.field)
    except ConfigError as e:
        return 500, error_body("engine_error", f"엔진 입력 검사 실패: {e}")
