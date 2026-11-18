"""엑셀 v2 정답 파일(tests/fixtures/excel_v2_*.json) 점검 (엔진작성계획 2단계).

정답 파일이 지금 엑셀과 같은지, 다시 뽑아도 같은지, 구조가 SPEC §14.1과 맞는지 확인한다.
엑셀이 바뀌면 `python tools/extract_excel_v2.py`로 다시 뽑고 차이를 기록한다.
"""
import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
XLSX = ROOT / "excel" / "afpk_excel_v2_20261026.xlsx"

openpyxl = pytest.importorskip("openpyxl")

# 공개 저장소에는 팀원이 만든 엑셀 원본을 넣지 않았다. 원본이 있을 때만 재추출 점검을 한다.
needs_xlsx = pytest.mark.skipif(not XLSX.exists(), reason="엑셀 원본(팀원 작업물)은 공개 저장소에 없음 — 추출된 JSON 정답만 점검")


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@needs_xlsx
def test_fixtures_match_current_excel():
    sha = hashlib.sha256(XLSX.read_bytes()).hexdigest()
    for f in sorted(FIX.glob("excel_v2_*.json")):
        assert json.loads(f.read_text(encoding="utf-8"))["meta"]["sha256"] == sha, f"{f.name}: 엑셀이 바뀜 → 다시 추출"


@needs_xlsx
def test_extraction_is_reproducible():
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    from extract_excel_v2 import extract
    for name, data in extract(XLSX).items():
        text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
        assert (FIX / name).read_text(encoding="utf-8") == text, name


def test_annual_shape_and_identity():
    rows = load("excel_v2_annual.json")["rows"]
    assert [r["year"] for r in rows] == list(range(2026, 2090))          # 2026~2089, 64행
    assert all(abs(r["cash_identity_gap"]) < 1e-6 for r in rows)          # 엑셀 BK = 0
    first = rows[0]
    assert first["months"] == 3 and first["cash_end"] == 13_301_271       # SPEC §11 골든값


def test_monthly_2026_cash_path():
    m = load("excel_v2_monthly_2026.json")
    assert m["months"] == ["2026-10", "2026-11", "2026-12"]
    end = next(i for i in m["items"] if i["label"].startswith("기말 현금"))
    assert end["values"] == [6_300_000, 11_445_781, 13_301_271]


def test_counts():
    assert len(load("excel_v2_scenarios.json")["scenarios"]) == 14
    checks = load("excel_v2_checks.json")["checks"]
    assert len(checks) == 41 and all(c["result"] == "OK" for c in checks)
    assert len(load("excel_v2_loan_monthly.json")["rows"]) == 37         # 2026-10 ~ 2029-10
