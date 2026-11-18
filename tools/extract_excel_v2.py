"""엑셀 v2·v3 저장 계산값을 엔진 대조용 정답 파일(json)로 뽑는다 (엔진작성계획 2단계, v3는 D-037).

- 엑셀은 읽기만 한다 (AGENTS.md 7장: excel/ 수정 금지). 수식이 아니라 엑셀이 마지막으로 저장한 계산값(data_only)을 읽는다.
- 출력은 결정적이다: 시각을 넣지 않고 원본 sha256만 기록 → 같은 엑셀이면 다시 돌려도 같은 파일.
- 열 이름은 SPEC v1.0 §14.1의 `annual` 키를 쓴다. 대응이 없는 열은 엑셀 열 문자로 둔다.

사용: python tools/extract_excel_v2.py [엑셀 경로] [출력 폴더]
  파일 이름의 `_v<숫자>_`로 판(v2·v3)을 정하고 `excel_<판>_*.json`으로 저장한다. 경로를 안 주면 v2.
  v3에서 늘어난 것(연도별CF BR·BS 열, 출력 39행, 시나리오비교 위쪽 표만, 「확인_1103」 시트)은 v3일 때만 읽어
  v2 추출 결과는 바이트까지 그대로다.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_XLSX = ROOT / "excel" / "afpk_excel_v2_20261026.xlsx"
DEFAULT_OUT = ROOT / "tests" / "fixtures"
EXTRACTOR_VERSION = 1

# SPEC §14.1: 연도별CF 열 → annual 키
ANNUAL_COLUMNS = {
    "A": "year", "B": "age", "C": "months", "D": "events",
    "E": "work_months_before_gap", "F": "gap_months", "G": "work_months_after_return",
    "H": "client_income", "I": "spouse_income", "J": "parental_leave_cut",
    "K": "deposit_principal", "L": "deposit_interest", "M": "insurance_refund",
    "N": "spouse_cash", "O": "child_benefits", "P": "deposit_return", "Q": "loan_drawdown",
    "R": "stock_sale", "S": "tax_credit_cash", "T": "cash_interest", "U": "public_pension",
    "V": "pension_withdrawal_net", "W": "severance_cash_out", "X": "inflow_total",
    "Y": "living", "Z": "rent", "AA": "maintenance", "AB": "insurance", "AC": "child_cost",
    "AD": "birth_cost", "AE": "marriage_cost", "AF": "parent_support", "AG": "car_replacement",
    "AH": "gap_extra_cost", "AI": "housing_payment", "AJ": "stock_exercise",
    "AK": "client_pension_paid", "AL": "spouse_pension_paid", "AM": "loan_interest",
    "AN": "loan_principal", "AO": "prepayment_fee", "AP": "retirement_living",
    "AQ": "outflow_total", "AR": "net_cashflow", "AS": "cash_start", "AT": "cash_end",
    "AU": "pension_start", "AV": "dc_employer", "AW": "pension_contrib", "AX": "pension_return",
    "AY": "pension_withdrawal_gross", "AZ": "pension_end",
    "BA": "credit_loan_balance", "BB": "jeonse_loan_balance", "BC": "mortgage_balance",
    "BD": "debt_total", "BE": "locked_deposits", "BF": "stocks_domestic",
    "BG": "stock_option_value", "BH": "car_value", "BI": "housing_asset", "BJ": "net_worth",
    "BK": "cash_identity_gap", "BL": "tax_credit_ref", "BM": "pension_stop_months",
    "BN": "cash_negative_age", "BO": "pension_depleted_age", "BP": "retirement_unfunded",
    "BQ": "retirement_need_pv",
}
# v3 (2026-11-03): BQ가 세후 할인값으로 바뀌고 BR·BS가 늘었다. v2의 BQ(세전 환산)는 엔진 retirement_need_pv_pretax
ANNUAL_COLUMNS_V3 = {**ANNUAL_COLUMNS, "BR": "retirement_gap_after_tax", "BS": "financial_assets_depleted_age"}

DEBT_COLUMNS = {
    "A": "year", "B": "credit_interest", "C": "credit_principal", "D": "credit_prepayment_fee",
    "E": "credit_balance", "F": "jeonse_drawdown", "G": "jeonse_interest", "H": "jeonse_repayment",
    "I": "jeonse_balance", "J": "mortgage_drawdown", "K": "mortgage_year_no",
    "L": "mortgage_interest", "M": "mortgage_principal", "N": "mortgage_balance",
    "O": "interest_total", "P": "principal_total", "Q": "drawdown_total", "R": "debt_total",
    "S": "mortgage_monthly_payment",
}

LOAN_COLUMNS = {
    "A": "month", "B": "n", "C": "balance_start", "D": "interest", "E": "payment",
    "F": "principal", "G": "prepayment", "H": "prepayment_fee", "I": "total_paid",
    "J": "balance_end", "K": "note",
}


def norm(v):
    """json에 넣을 수 있는 값으로. 날짜는 문자열, 숫자는 그대로(반올림 안 함)."""
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d") if v.day != 1 else v.strftime("%Y-%m")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    return v


def table(ws, first_row: int, last_row: int, columns: dict[str, str]) -> list[dict]:
    rows = []
    for r in range(first_row, last_row + 1):
        rows.append({key: norm(ws[f"{col}{r}"].value) for col, key in columns.items()})
    return rows


def label_values(ws, first_row: int, last_row: int, label_col: str = "A", value_cols=("B",)) -> list[dict]:
    """라벨 열 + 값 열 표. 라벨이 빈 행은 건너뛴다."""
    out = []
    for r in range(first_row, last_row + 1):
        label = ws[f"{label_col}{r}"].value
        if label is None:
            continue
        row = {"row": r, "label": norm(label)}
        for c in value_cols:
            row[c] = norm(ws[f"{c}{r}"].value)
        out.append(row)
    return out


def extract_inputs(wb_values, wb_formulas) -> dict:
    """정의된 이름(단일 셀) → 값. 입력값과 계산용 이름을 구분해 둔다."""
    out = {}
    for name, d in sorted(wb_formulas.defined_names.items()):
        dests = list(d.destinations)
        if len(dests) != 1 or ":" in dests[0][1]:
            continue
        sheet, ref = dests[0]
        ref = ref.replace("$", "")
        formula = wb_formulas[sheet][ref].value
        out[name] = {
            "cell": f"{sheet}!{ref}",
            "value": norm(wb_values[sheet][ref].value),
            "computed": isinstance(formula, str) and formula.startswith("="),
        }
    return out


def extract_monthly_2026(ws) -> dict:
    months = [norm(ws[f"{c}4"].value) for c in ("C", "D", "E")]
    items = []
    for r in range(5, 32):
        label = ws[f"B{r}"].value
        if label is None:
            continue
        items.append({"row": r, "group": ws[f"A{r}"].value, "label": label,
                      "values": [norm(ws[f"{c}{r}"].value) for c in ("C", "D", "E")],
                      "total": norm(ws[f"F{r}"].value)})
    steps = label_values(ws, 36, 46, label_col="B", value_cols=("A", "C"))
    return {"months": months, "items": items, "december_steps": steps}


def extract_scenarios(ws, note: str = "엑셀 담당자가 10/26 재계산해 붙여 넣은 값 스냅샷(수식 아님)") -> dict:
    last_col = ws.max_column
    cols = [get_column_letter(c) for c in range(2, last_col + 1) if ws.cell(4, c).value is not None]
    metrics = []
    for r in range(6, ws.max_row + 1):
        label = ws[f"A{r}"].value
        if label is None:
            continue
        if str(label).startswith("참고:"):          # v3: 아래쪽은 10/26 저장값 참고표
            break
        metrics.append({"row": r, "label": label, "values": {c: norm(ws[f"{c}{r}"].value) for c in cols}})
    return {
        "note": note,
        "scenarios": [{"col": c, "name": ws[f"{c}4"].value, "changes": ws[f"{c}5"].value} for c in cols],
        "metrics": metrics,
    }


def extract_checks(ws) -> list[dict]:
    keys = {"A": "no", "B": "item", "C": "location", "D": "method", "E": "hand_value",
            "F": "model_value", "G": "diff", "H": "result"}
    out = []
    for r in range(5, ws.max_row + 1):
        if isinstance(ws[f"A{r}"].value, int):
            out.append({k: norm(ws[f"{c}{r}"].value) for c, k in keys.items()})
    return out


def year_rows(ws, first_row: int = 6) -> int:
    """연도 행의 마지막 행 번호 (A열이 정수인 동안)."""
    r = first_row
    while isinstance(ws[f"A{r + 1}"].value, int):
        r += 1
    return r


def version_tag(xlsx: Path) -> str:
    m = re.search(r"_v(\d+)_", xlsx.name)
    return f"v{m.group(1)}" if m else "v2"


def extract_check_1103(ws) -> list[dict]:
    """v3 「확인_1103」: 라벨(A) + 값(B~G) + 근거(H). 수식 결과값만."""
    return label_values(ws, 4, ws.max_row, value_cols=("B", "C", "D", "E", "F", "G", "H"))


def extract(xlsx: Path) -> dict[str, dict]:
    tag = version_tag(xlsx)
    v3 = tag != "v2"
    wv = openpyxl.load_workbook(xlsx, data_only=True)
    wf = openpyxl.load_workbook(xlsx)
    sha = hashlib.sha256(xlsx.read_bytes()).hexdigest()
    meta = {"source": xlsx.relative_to(ROOT).as_posix() if xlsx.is_relative_to(ROOT) else xlsx.name,
            "sha256": sha, "extractor_version": EXTRACTOR_VERSION,
            "values": "엑셀이 저장한 계산값(data_only). 반올림하지 않음"}

    ann = wv["연도별CF"]
    last = year_rows(ann)
    debt = wv["부채_연도별"]
    out = wv["출력"]
    cols = ANNUAL_COLUMNS_V3 if v3 else ANNUAL_COLUMNS
    files = {
        "excel_v2_inputs.json": {"meta": meta, "names": extract_inputs(wv, wf)},
        "excel_v2_monthly_2026.json": {"meta": meta, **extract_monthly_2026(wv["월별CF_2026말"])},
        "excel_v2_annual.json": {"meta": meta, "columns": cols,
                                 "rows": table(ann, 6, last, cols)},
        "excel_v2_debt.json": {"meta": meta, "columns": DEBT_COLUMNS,
                               "rows": table(debt, 6, year_rows(debt), DEBT_COLUMNS)},
        "excel_v2_loan_monthly.json": {"meta": meta, "columns": LOAN_COLUMNS,
                                       "rows": table(wv["신용대출_월별"], 7, 43, LOAN_COLUMNS)},
        "excel_v2_output.json": {
            "meta": meta,
            "A_core": label_values(out, 6, 23, value_cols=("B", "C")),
            "B_retirement": label_values(out, 27, 39 if v3 else 38, value_cols=("B", "C")),
            "C_goal_shortfall": [
                {"row": r, **{k: norm(out[f"{c}{r}"].value) for c, k in
                              {"A": "goal", "B": "year", "C": "need", "D": "linked_funds",
                               "E": "own_funds_needed", "F": "available_basis",
                               "G": "available", "H": "shortfall", "I": "judgement"}.items()}}
                for r in range(42, 50)],
        },
        "excel_v2_scenarios.json": {"meta": meta, **(extract_scenarios(
            wv["시나리오비교"], "엑셀 담당자가 11/03 재계산해 붙여 넣은 값 스냅샷(수식 아님). 아래쪽 10/26 참고표는 제외")
            if v3 else extract_scenarios(wv["시나리오비교"]))},
        "excel_v2_checks.json": {"meta": meta, "checks": extract_checks(wv["검산기록"])},
    }
    if v3:
        files["excel_v2_check_1103.json"] = {"meta": meta, "rows": extract_check_1103(wv["확인_1103"])}
    return {name.replace("excel_v2_", f"excel_{tag}_"): data for name, data in files.items()}


def main(argv: list[str]) -> int:
    xlsx = Path(argv[1]) if len(argv) > 1 else DEFAULT_XLSX
    out_dir = Path(argv[2]) if len(argv) > 2 else DEFAULT_OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, data in extract(xlsx.resolve()).items():
        text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
        (out_dir / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"{out_dir / name}  ({len(text):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
