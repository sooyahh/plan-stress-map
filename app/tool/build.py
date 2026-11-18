"""계획 붕괴 지도 도구(서버 없이 열리는 판) 묶음 만들기 (DECISIONS D-035).

엔진 코드를 브라우저용으로 고쳐 쓰지 않는다. 원본 파일을 그대로 zip에 넣고,
브라우저 안의 Python(Pyodide)이 `app.engine_api.service.handle()`을 서버와 똑같이 부른다.

    python -m app.tool.build

만드는 것 (모두 생성물 — 손으로 고치지 않는다):
- app/tool/engine/engine.zip   엔진·AI 판정·가정값·시나리오 원본 + git 정보 대체 모듈(run.py)
- app/tool/engine/build_info.json   커밋·생성 시각·파일별 sha256
- app/tool/data/results.json   결과 웹 데이터 사본 (붕괴 지도 격자·임계값·가장 가까운 붕괴 조건)
- app/tool/data/examples/*.json   서버가 계산한 계약 예시 (브라우저 계산과 대조용)
- app/tool/data/check_cases.json   세 안 기본값 + 시험 범위 안 무작위 조건을 이 PC의 Python 엔진으로 계산한 대조표
- app/tool/lib/{chart,domain}.mjs, condition.css   조건 시험 화면 모듈·스타일 사본
"""
from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from model.config import ROOT
from run import git_commit, git_dirty

TOOL = ROOT / "app" / "tool"
ENGINE_FILES = [
    *sorted(p for p in (ROOT / "model").glob("*.py")),
    *(ROOT / "ai" / n for n in ("__init__.py", "space.py", "labels.py", "causes.py", "describe.py",
                               "stress_space.yaml", "experiment.yaml")),
    *sorted((ROOT / "assumptions").glob("*.yaml")),
    *sorted((ROOT / "scenarios").glob("*.yaml")),
    ROOT / "app" / "engine_api" / "__init__.py",
    ROOT / "app" / "engine_api" / "service.py",
]
LIB_FILES = [*(ROOT / "app" / "frontend" / "src" / n for n in ("chart.mjs", "domain.mjs")),
             ROOT / "app" / "frontend" / "condition.css"]
EXAMPLES = ROOT / "app" / "contracts" / "examples"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # zip 안 날짜를 고정해 같은 원본이면 같은 zip


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_shim(commit: str | None, dirty: bool | None) -> str:
    # 브라우저에는 git이 없으므로 묶음을 만든 시점의 값을 돌려준다.
    return ('"""브라우저 판 git 정보: app/tool/build.py가 묶음을 만든 시점의 값."""\n'
            f"def git_commit():\n    return {commit!r}\n\n\n"
            f"def git_dirty():\n    return {dirty!r}\n")


def build() -> dict:
    commit, dirty = git_commit(), git_dirty()
    files = {}
    (TOOL / "engine").mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(TOOL / "engine" / "engine.zip", "w", zipfile.ZIP_DEFLATED) as z:
        entries = [(p.relative_to(ROOT).as_posix(), p.read_bytes()) for p in ENGINE_FILES]
        entries += [("app/__init__.py", b""), ("run.py", run_shim(commit, dirty).encode("utf-8"))]
        for name, data in sorted(entries):
            z.writestr(zipfile.ZipInfo(name, FIXED_TIME), data)
            files[name] = sha256(data)
    info = {"git_commit": commit, "git_dirty": dirty,
            "built_at": datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
            "files": files}
    (TOOL / "engine" / "build_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")

    (TOOL / "data" / "examples").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "app" / "static-data" / "results.json", TOOL / "data" / "results.json")
    for p in sorted(EXAMPLES.glob("*.json")):
        shutil.copyfile(p, TOOL / "data" / "examples" / p.name)
    (TOOL / "lib").mkdir(exist_ok=True)
    for p in LIB_FILES:
        shutil.copyfile(p, TOOL / "lib" / p.name)
    (TOOL / "data" / "check_cases.json").write_text(json.dumps(check_cases(), ensure_ascii=False), encoding="utf-8")
    return info


def check_cases(n_random: int = 12, seed: int = 20261101) -> list[dict]:
    """브라우저 대조용: 세 안 기본값, 그리고 세 안 × 시험 범위 안 무작위 조건(seed 고정)."""
    import random

    from ai.space import load_space
    from app.engine_api import service

    cat = service.catalog()
    space = load_space()
    rng = random.Random(seed)
    requests = [(f"{s['code']} 기본값", {"contract_version": cat["contract_version"], "scenario": s["code"],
                                       "inputs": dict(s["defaults"])}) for s in cat["scenarios"]]
    for i in range(n_random):
        inputs = {}
        for v in cat["variables"]:
            if v["kind"] == "month":
                lo, hi = (int(x[:4]) * 12 + int(x[5:]) - 1 for x in (v["low"], v["high"]))
                m = rng.randint(lo, hi)
                inputs[v["code"]] = f"{m // 12}-{m % 12 + 1:02d}"
            elif v["kind"] in ("int", "won"):
                step = v["step"] or 1
                inputs[v["code"]] = v["low"] + step * rng.randint(0, int((v["high"] - v["low"]) / step))
            else:
                inputs[v["code"]] = round(rng.uniform(v["low"], v["high"]), 4)
        if inputs["gap_months"] == 0:
            inputs["gap_start"] = None
        scenario = cat["scenarios"][i % len(cat["scenarios"])]["code"]
        requests.append((f"{scenario} 무작위 {i + 1}", {"contract_version": cat["contract_version"],
                                                     "scenario": scenario, "inputs": inputs}))
    assert space  # 시험 범위 파일을 읽을 수 있는지 (카탈로그와 같은 원본)
    cases = []
    for name, request in requests:
        status, body = service.handle(request)
        cases.append({"name": name, "request": request, "http_status": status, "response": body})
    return cases


if __name__ == "__main__":
    info = build()
    print(f"engine.zip {len(info['files'])}개 파일, 커밋 {info['git_commit']} (dirty={info['git_dirty']})")
