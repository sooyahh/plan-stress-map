"""본문 초안용 표를 엔진 결과에서 만든다 (report/tables/*.md).

본문 숫자를 손으로 옮기지 않기 위한 도구. 엔진·가정이 바뀌면 다시 실행한다.
금액은 만 원 단위 반올림으로 표시한다(AGENTS.md 4장: 표시만 반올림). 모두 시험 입력 기반 모의 결과다.

사용: python report/build_tables.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from model.cashflow import simulate                       # noqa: E402
from model.config import deep_merge, load_scenario        # noqa: E402

OUT = ROOT / "report" / "tables"

# 본문 비교표에 쓰는 시나리오 (엑셀 시나리오비교 번호와 같음, D-024)
COMPARE = [
    ("01_status_quo", "현상 유지"),
    ("02_base_proposal", "① 기본 제안"),
    ("03a_keep_insurance", "대안 A 보험 유지"),
    ("03b_full_prepayment", "② 대출 전액 상환"),
    ("03c_pension_300k", "⑪ 연금 부부 30만"),
    ("04b_stock_sale_2032", "⑥ 스톡 2,000주(판매 2032)"),
    ("05a_leave_unpaid", "③ 휴직 6개월"),
    ("05b_quit_reemploy", "④ 퇴사→재취업"),
    ("05d_quit_with_stock", "⑦ 퇴사+스톡 계획"),
    ("05e_leave_with_stock", "⑧ 휴직+스톡+판매 지연"),
    ("05c_early_retire_reemploy", "⑤ 55세 퇴사→재취업"),
    ("05f_early_retire_no_income", "⑭ 55세 이후 소득 없음"),
    ("06a_second_child", "⑨ 둘째 출산"),
    ("06b_education_plus30", "⑩ 교육비 +30%"),
    ("07_no_public_pension", "⑫ 공적연금 제외"),
]
YEARS = [2026, 2027, 2028, 2029, 2030, 2033, 2034, 2040, 2049, 2052, 2058, 2059, 2070, 2080, 2089]


def man(x) -> str:
    """원 → 만 원(반올림, 천 단위 쉼표). None은 '—'."""
    if x is None:
        return "—"
    return f"{round(x / 10_000):,}"


def signed_shortfall(x) -> str:
    """부족액(양수 = 부족) → '부족 n' / '여유 n' (만 원)."""
    return f"부족 {man(x)}" if x > 0 else f"여유 {man(-x)}"


def table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines) + "\n"


def run(name: str, override: dict | None = None) -> dict:
    cfg = load_scenario(name)[0]
    return simulate(deep_merge(cfg, override) if override else cfg)


def t_balance_sheet() -> str:
    cfg = load_scenario("02_base_proposal")[0]
    A = cfg["assets"]
    rows = [
        ["입출금예금", man(A["deposit_demand"]), "즉시 사용, 세후 0%"],
        ["정기예금 A", man(A["deposit_a"]["amount"]), f"{A['deposit_a']['maturity']} 만기, 세후 {A['deposit_a']['rate_after_tax']:.0%}"],
        ["정기예금 B", man(A["deposit_b"]["amount"]), f"{A['deposit_b']['maturity']} 만기, 세후 {A['deposit_b']['rate_after_tax']:.0%}"],
        ["국내 주식", man(A["stocks_domestic"]), ""],
        ["월세 보증금", man(A["rent_deposit"]), ""],
        ["차량", man(A["car_value"]), "현재가치"],
        ["저축성보험 해약환급금", man(A["insurance_surrender_value"]), "납입 500만 대비"],
        ["DC 퇴직연금", man(A["dc_pension_balance"]), ""],
    ]
    total = sum(v for v in (A["deposit_demand"], A["deposit_a"]["amount"], A["deposit_b"]["amount"],
                            A["stocks_domestic"], A["rent_deposit"], A["car_value"],
                            A["insurance_surrender_value"], A["dc_pension_balance"]))
    debt = cfg["liabilities"]["credit_loan"]["balance"]
    rows += [["**총자산**", f"**{man(total)}**", "스톡옵션 권리 제외"],
             ["신용대출", man(debt), "연 6%, 남은 36개월 원리금균등"],
             ["**순자산**", f"**{man(total - debt)}**", ""]]
    return table(["항목", "금액(만 원)", "비고"], rows)


def t_monthly_allocation() -> str:
    """현상 유지 vs 기본 제안의 월 배분 (기획안 §6 표와 같은 구조)."""
    def row(res, month):
        r = next(x for x in res["monthly"] if x["month"] == month)
        loan = next((x for x in res["loan_schedule"] if x["n"] == (int(month[:4]) * 12 + int(month[5:])) - (2026 * 12 + 10)), None)
        pay = (loan["interest"] + loan["principal"]) if loan else 0
        spend = r["living"] + r["rent"] + r["maintenance"] + r["insurance"]
        income = r["client_income"] + r["spouse_income"]
        return [man(income), man(spend), man(pay), man(r["pension_paid"]), man(income - spend - pay - r["pension_paid"])]
    sq, bp = run("01_status_quo"), run("02_base_proposal")
    rows = [["현상 유지 (2026-11)", *row(sq, "2026-11")],
            ["기본 제안 (2026-11, 보험 해지 후)", *row(bp, "2026-11")],
            ["기본 제안 (2027-01, 대출 완제 후)", *row(bp, "2027-01")]]
    return table(["시점", "실수령", "생활비·주거·보험", "대출 상환", "개인연금", "월 잉여"], rows)


def t_base_path() -> str:
    res = run("02_base_proposal")
    ann = {a["year"]: a for a in res["annual"]}
    events = {2026: "보험 해지·대출 완제", 2027: "예금 B 만기", 2028: "결혼", 2029: "전세 이전", 2030: "출산",
              2034: "자가 매입", 2049: "자녀 대학", 2058: "은퇴 직전", 2059: "은퇴", 2089: "95세"}
    rows = [[y, ann[y]["age"], events.get(y, ""), man(ann[y]["cash_end"]), man(ann[y]["pension_end"]),
             man(ann[y]["debt_total"]), man(ann[y]["net_worth"])] for y in YEARS]
    return table(["연도", "나이", "사건", "연말 현금", "연금자산", "총부채", "순자산"], rows)


def t_goals() -> str:
    m = run("02_base_proposal")["metrics"]["C"]
    names = {"credit_loan": "신용대출 전액 상환", "emergency": "비상자금(2026 말)", "marriage": "결혼",
             "jeonse": "전세 이전", "home": "자가 매입", "retirement": "은퇴 노후자금", "tuition_child1": "자녀 등록금(4년)"}
    rows = [[names[k], v["year"], man(v["need"]), man(v["linked_funds"]), man(v["own_funds_needed"]),
             man(v["available"]), signed_shortfall(v["shortfall"])] for k, v in m.items() if v]
    return table(["목표", "연도", "필요 금액", "연계 자금(대출·보증금 등)", "필요 자기자금", "사용 가능 자금", "판정"], rows)


def t_compare() -> str:
    rows = []
    for name, label in COMPARE:
        res = run(name)
        A, B, D = res["metrics"]["A"], res["metrics"]["B"], res["metrics"]["D"]
        dj = D["jeonse"]
        rows.append([label, man(A["min_cash_end"]), signed_shortfall(A["jeonse_shortfall"]),
                     signed_shortfall(A["home_shortfall"]),
                     f"부족 {man(dj['emergency_gap_after_move'])} → {dj['emergency_restored_month']}" if dj and dj["emergency_gap_after_move"] > 0 else "충족",
                     "유지" if A["pension_contributions_maintained"] else f"중단 {A['pension_stop_months']}개월",
                     man(A["retirement_ready_funds"]), signed_shortfall(A["retirement_shortfall"]),
                     B["pension_depleted_age"] or "95세 유지",
                     A["cash_negative_first_age"] or "없음"])
    return table(["시나리오", "최저 연말현금", "전세 자기자금", "자가 자기자금", "전세 직후 비상자금",
                  "개인연금", "65세 준비자금", "노후자금", "연금 고갈 나이", "현금 마이너스 나이"], rows)


# ---------- AI 「계획 붕괴 지도」 결과 (가장 최근 runs/ 폴더를 읽음, 엔진을 다시 돌리지 않음) ----------
def _latest_run(suffix: str) -> Path:
    dirs = sorted(p for p in (ROOT / "runs").glob(f"*_{suffix}") if (p / "summary.json").exists())
    if not dirs:
        raise FileNotFoundError(f"runs/*_{suffix} 없음 — python -m ai.run_stress / ai.run_rules 먼저")
    return dirs[-1]


def _read_csv(path: Path) -> list[dict]:
    import csv
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _pct(x: float, nd: int = 1) -> str:
    return f"{x * 100:.{nd}f}%"


def ai_results() -> tuple[dict[str, str], dict[str, str]]:
    """본문용 AI 결과 값({{ai:키}})과 표(tables/06·07)를 만든다."""
    import json
    from ai.describe import CAUSES
    sdir, rdir = _latest_run("ai_stress_map"), _latest_run("ai_rules")
    S = json.loads((sdir / "summary.json").read_text(encoding="utf-8"))
    R = json.loads((rdir / "summary.json").read_text(encoding="utf-8"))
    labels = dict(COMPARE)
    P = S["plans"]
    v = {"stress_run": sdir.name, "rules_run": rdir.name, "n": f"{P['02_base_proposal']['n']:,}",
         "base_margin": man(R["base_margin"])}
    for key, name in (("sq", "01_status_quo"), ("bp", "02_base_proposal"), ("p30", "03c_pension_300k")):
        v[f"fail_{key}"] = _pct(P[name]["fail_share"])
    v["bp_only_vs_sq"] = f"{S['pairs']['01_status_quo vs 02_base_proposal']['only_second_fails']:,}"
    v["bp_only_vs_p30"] = f"{S['pairs']['02_base_proposal vs 03c_pension_300k']['only_first_fails']:,}"
    v["sq_only"] = f"{S['pairs']['01_status_quo vs 02_base_proposal']['only_first_fails']:,}"
    oat = {(r["variable"], r["direction"]): r for r in _read_csv(rdir / "oat_thresholds.csv")}
    v["thr_housing"] = _pct(float(oat[("housing_growth", "high")]["threshold"]))
    v["thr_housing_cause"] = CAUSES[oat[("housing_growth", "high")]["fail_cause"]]
    v["thr_housing_month"] = oat[("housing_growth", "high")]["first_fail_month"]
    v["thr_real"] = f"{float(oat[('real_income_gap', 'low')]['threshold']) * 100:+.1f}%p"
    v["thr_real_cause"] = CAUSES[oat[("real_income_gap", "low")]["fail_cause"]]
    v["thr_real_month"] = oat[("real_income_gap", "low")]["first_fail_month"]
    gp = _read_csv(rdir / "gap_profile.csv")
    gmin = min(int(r["min_fail_months"]) for r in gp)
    starts = [r["gap_start"] for r in gp if int(r["min_fail_months"]) == gmin]
    v.update(gap_min=str(gmin), gap_min_n=str(len(starts)), gap_min_from=starts[0], gap_min_to=starts[-1],
             gap_starts=str(len(gp)))
    near = _read_csv(rdir / "nearest.csv")
    gm = [int(round(float(r["gap_months"]))) for r in near]
    cut = [(1 - float(r["reemployment_ratio"])) * 100 for r in near]
    v["near_gap"] = f"{min(gm)}~{max(gm)}" if min(gm) != max(gm) else str(gm[0])
    v["near_cut"] = f"{int(min(cut))}~{round(max(cut))}"
    fid = {f["method"]: f for f in R["fidelity"]}
    v["acc_tree3"] = _pct(fid["결정나무 깊이 3"]["accuracy"])
    v["acc_oat"] = _pct(fid["한 변수씩 민감도"]["accuracy"])

    rows = []
    for name in ("01_status_quo", "02_base_proposal", "03c_pension_300k"):
        p = P[name]
        top = sorted(p["by_cause"].items(), key=lambda kv: -kv[1])[:3]
        rows.append([labels[name], f"{p['fail']:,} / {p['n']:,}", _pct(p["fail_share"]),
                     ", ".join(f"{CAUSES[c]} {n:,}" for c, n in top)])
    t06 = table(["안", "깨진 조합", "비율", "처음 깨진 곳 (상위 3)"], rows)
    rows = [[i, r["changes"], f"{CAUSES[r['fail_cause']]} ({r['first_fail_month']})"]
            for i, r in enumerate(R["nearest"], 1)]
    t07 = table(["#", "바뀐 가정 (기본 → 붕괴)", "처음 깨지는 곳"], rows)
    note = (f"> AI 도구 「계획 붕괴 지도」 결과(`runs/{sdir.name}`·`runs/{rdir.name}`). 판정은 모두 현금흐름 엔진. "
            "흔들 범위는 미확인 임시값(D-025)이고 비율은 확률이 아니다. 생성: `python report/build_tables.py`\n\n")
    return v, {"06_붕괴지도_안비교.md": note + t06, "07_가까운붕괴조건.md": note + t07}


# ---------- 본문 템플릿 채우기 ----------
# {{table:파일이름}} → tables/파일이름.md 표,  {{m:시나리오:경로|형식}} → 지표 값
# 경로: metrics의 A.x / B.x / C.jeonse.shortfall / D.jeonse.emergency_gap_after_move, 또는 annual.연도.열
# 형식: man(만 원) / short(부족·여유 n만 원) / won(원) / raw(그대로)
_cache: dict[str, dict] = {}


def _value(scen: str, path: str):
    res = _cache.setdefault(scen, run(scen))
    parts = path.split(".")
    if parts[0] == "annual":
        return next(a for a in res["annual"] if a["year"] == int(parts[1]))[parts[2]]
    v = res["metrics"]
    for p in parts:
        v = v[p]
    return v


def _fmt(v, kind: str) -> str:
    if kind == "man":
        return man(v)
    if kind == "short":
        return signed_shortfall(v)
    if kind == "won":
        return f"{round(v):,}"
    if kind == "eok":                                      # 1억 이상은 "n억 m만", 아래는 "m만"
        eok, rest = divmod(round(v / 10_000), 10_000)
        return f"{eok}억 {rest:,}만" if eok else f"{rest:,}만"
    if kind == "short_eok":                                # 부족액 → "부족/여유 n억 m만"
        return f"{'부족' if v > 0 else '여유'} {_fmt(abs(v), 'eok')}"
    if kind == "ym":                                      # "2029-03" → "2029년 3월"
        y, m = str(v).split("-")
        return f"{y}년 {int(m)}월"
    return "—" if v is None else str(v)


def fill(template: str, tables: dict[str, str], ai: dict[str, str] | None = None) -> str:
    def rep(mo):
        body = mo.group(1)
        if body.startswith("table:"):
            return tables[body[len("table:"):] + ".md"].rstrip("\n")
        if body.startswith("ai:"):
            return ai[body[len("ai:"):]]
        _, scen, rest = body.split(":", 2)
        path, _, kind = rest.partition("|")
        return _fmt(_value(scen, path), kind or "raw")
    return re.sub(r"\{\{([^}]+)\}\}", rep, template)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    note = "> 엔진(`model/cashflow.py`) 계산 결과, 만 원 반올림. 시험 입력 기반 모의 결과이며 예측이 아니다. 생성: `python report/build_tables.py`\n\n"
    files = {
        "01_재무상태표.md": t_balance_sheet(),
        "02_월배분.md": t_monthly_allocation(),
        "03_기본제안_연도별.md": t_base_path(),
        "04_목표부족액.md": t_goals(),
        "05_시나리오비교.md": t_compare(),
    }
    for name, body in files.items():
        (OUT / name).write_text(note + body, encoding="utf-8", newline="\n")
        print(OUT / name)
    ai_vals, ai_tables = ai_results()
    for name, body in ai_tables.items():
        (OUT / name).write_text(body, encoding="utf-8", newline="\n")
        print(OUT / name)
    files.update({k: b.split("\n\n", 1)[1] for k, b in ai_tables.items()})
    tpl = ROOT / "report" / "본문_초안.template.md"
    if tpl.exists():
        out = ROOT / "report" / "본문_초안.md"
        head = ("<!-- 자동 생성: report/본문_초안.template.md 를 고친 뒤 python report/build_tables.py."
                " 이 파일을 직접 고치지 말 것 -->\n\n")
        out.write_text(head + fill(tpl.read_text(encoding="utf-8"), files, ai_vals), encoding="utf-8", newline="\n")
        print(out)


if __name__ == "__main__":
    main()
