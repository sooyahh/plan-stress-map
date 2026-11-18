"""결과 웹 데이터 생성기 테스트 (app/engine_api/build_static.py, DECISIONS D-034)."""
import csv
import json
import shutil

import pytest
from jsonschema import Draft202012Validator

from app.engine_api import build_static as bs
from model.config import ROOT, ConfigError, load_yaml


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("static")
    return out, bs.build(out)


def test_schema_and_files(built):
    out, r = built
    schema = json.loads((ROOT / "app" / "contracts" / "results.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(json.loads((out / "results.json").read_text(encoding="utf-8")))
    images = [m["image"] for m in r["maps"]["maps"]] + [r["compare"]["image"]]
    assert all((out / i).exists() for i in images)


def test_numbers_match_run_files(built):
    """화면 숫자 = manifest 실행 폴더의 원본 값."""
    _, r = built
    runs = bs.load_manifest()
    s = json.loads((runs["stress_map"] / "summary.json").read_text(encoding="utf-8"))
    for p in r["stress_map"]["plans"]:
        assert p["fail"] == s["plans"][p["code"]]["fail"]
        assert sum(c["count"] for c in p["by_cause"]) == p["fail"]
    c = json.loads((runs["compare"] / "summary.json").read_text(encoding="utf-8"))
    assert r["compare"]["values"]["active"]["800"]["accuracy"] == c["by_method"]["active"]["800"]["accuracy"]
    rows = list(csv.DictReader((runs["active"] / "slices.csv").open(encoding="utf-8-sig")))
    m = r["maps"]["maps"][0]
    first = next(x for x in rows if x["pair"] == m["pair"])
    assert m["fail"][0][0] == (first["engine_fail"] == "True")
    for item in (r["stress_map"], r["maps"], r["thresholds"], r["compare"]):
        assert (ROOT / item["source"]).exists()


def test_ai_worse_listed_honestly(built):
    """AI 능동 탐색이 못한 칸이 빠지지 않는다: 금액 오차는 모든 예산에서 무작위보다 큼(4단계 결과)."""
    _, r = built
    worse = {(w["budget"], w["metric"], w["versus"]) for w in r["compare"]["ai_worse"]}
    assert all((b, "mae_won", "random") in worse for b in r["compare"]["budgets"])
    v = r["compare"]["values"]
    for w in r["compare"]["ai_worse"]:
        assert w["active_mean"] == v["active"][str(w["budget"])][w["metric"]]["mean"]


def test_base_plans_match_engine(built):
    _, r = built
    from model.cashflow import simulate
    from model.config import load_scenario
    for p in r["plans"]:
        res = simulate(load_scenario(p["code"])[0])
        assert p["base"]["emergency_after_move"]["jeonse"]["month"] == res["metrics"]["D"]["jeonse"]["month"]
        assert p["base"]["final_net_worth"] == int(round(res["metrics"]["B"]["final_net_worth"]))


def test_stale_or_wrong_manifest_rejected(tmp_path):
    m = load_yaml(bs.MANIFEST)
    bad = dict(m, runs={**m["runs"], "compare": "runs/없는_폴더"})
    p = tmp_path / "manifest.yaml"
    p.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ConfigError, match="없음"):
        bs.load_manifest(p)
    # 입력 해시가 다른 실행 폴더(오래된 결과) → 거절
    src = ROOT / m["runs"]["rules"]
    stale = ROOT / "runs" / "_pytest_stale_run"
    shutil.copytree(src, stale)
    try:
        meta = json.loads((stale / "meta.json").read_text(encoding="utf-8"))
        meta["sha256"]["base.yaml"] = "0" * 64
        (stale / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        p.write_text(json.dumps(dict(m, runs={**m["runs"], "rules": "runs/_pytest_stale_run"})), encoding="utf-8")
        with pytest.raises(ConfigError, match="해시"):
            bs.load_manifest(p)
    finally:
        shutil.rmtree(stale)


def test_screen_notes_plain(built):
    """note·안내문은 화면에 그대로 나간다: 파일 이름·코드 이름·결정 번호 없음."""
    _, r = built
    texts = [r["notice"], r["failure_definition"], r["range_note"]] + [
        r[k]["note"] for k in ("stress_map", "maps", "thresholds", "compare")]
    for t in texts:
        assert not any(w in t for w in (".yaml", "surrogate", "D-0", "_", "seed")), t


def test_rebuild_same_except_time(tmp_path, built):
    _, r1 = built
    r2 = bs.build(tmp_path)
    for r in (r1, r2):
        r["meta"].pop("generated_at")
    assert r1 == r2


def test_plan_maps_match_reference(built):
    """세 안 지도(D-059): 축은 기존 지도와 같고, 기존 지도의 안(권고안 B)은 칸 값까지 같다. 다른 안은 색이 다르다."""
    _, r = built
    m = r["maps"]
    assert set(m["by_plan"]) == {p["code"] for p in r["plans"]}
    for ref, g in zip(m["maps"], m["by_plan"][m["plan"]]):
        assert (g["pair"], g["margin"], g["fail"]) == (ref["pair"], ref["margin"], ref["fail"])
    others = [c for c in m["by_plan"] if c != m["plan"]]
    assert all(m["by_plan"][c][0]["margin"] != m["maps"][0]["margin"] for c in others)
