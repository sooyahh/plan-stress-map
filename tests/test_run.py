"""run.py 실행 기록 (SPEC §8.3, 엔진작성계획 6단계). 임시 폴더에 써서 runs/를 건드리지 않는다."""
import csv
import json

import pytest
import yaml

import run as runner
from model.cashflow import simulate
from model.config import load_scenario


def read_csv(path):
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def test_single_run_files(tmp_path):
    out = runner.run("02_base_proposal", runs_dir=tmp_path, stamp="20260101_000000")
    for name in ("inputs.yaml", "meta.json", "loan_schedule.csv", "monthly.csv", "annual.csv", "metrics.json"):
        assert (out / name).exists(), name
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["engine_version"] and "git_dirty" in meta and meta["cases"][0]["checks"] == 0
    annual = read_csv(out / "annual.csv")
    expected = simulate(load_scenario("02_base_proposal")[0])["annual"]
    assert len(annual) == 64 and float(annual[-1]["net_worth"]) == pytest.approx(expected[-1]["net_worth"])
    m = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert m["checks"] == [] and m["metrics"]["A"]["credit_loan_payoff_month"] == "2029-10"   # D-037: 500만 일부상환


def test_inputs_reproduce_result(tmp_path):
    """inputs.yaml만으로 같은 결과를 다시 낼 수 있다 (재현용)."""
    out = runner.run("02_base_proposal", runs_dir=tmp_path, stamp="20260101_000001")
    cfg = yaml.safe_load((out / "inputs.yaml").read_text(encoding="utf-8"))
    cfg.pop("grid_label")
    again = simulate(cfg)["annual"][-1]["net_worth"]
    assert again == pytest.approx(simulate(load_scenario("02_base_proposal")[0])["annual"][-1]["net_worth"])


def test_grid_run_writes_cases_and_summary(tmp_path):
    out = runner.run("04_stock_option_grid", runs_dir=tmp_path, stamp="20260101_000002")
    cases = sorted(p.name for p in out.iterdir() if p.is_dir())
    assert cases == [f"case{i:02d}" for i in range(9)]
    summary = read_csv(out / "summary.csv")
    assert len(summary) == 9 and "A.jeonse_shortfall" in summary[0]


def test_never_overwrites(tmp_path):
    runner.run("02_base_proposal", runs_dir=tmp_path, stamp="20260101_000003")
    with pytest.raises(FileExistsError):
        runner.run("02_base_proposal", runs_dir=tmp_path, stamp="20260101_000003")
