"""RR-FR09 review R2 F6/F7: the chain page's evidence-aware display logic (web/lib/api.ts).

The web package has no test runner, so this transpiles web/lib/api.ts with the TypeScript
compiler already in web/node_modules and runs its pure helpers in Node. Skipped when Node or
the TypeScript package is unavailable."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TS = ROOT / "web" / "node_modules" / "typescript" / "lib" / "typescript.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not (NODE and TS.exists()), reason="node or web/node_modules/typescript missing")

_RUNNER = r"""
const fs = require("fs"), path = require("path"), ts = require(process.argv[2]);
const src = fs.readFileSync(process.argv[3], "utf8");
const out = ts.transpileModule(src, {compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020}});
const file = path.join(process.argv[4], "api.js");
fs.writeFileSync(file, out.outputText);
const api = require(file);
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
const res = {};
for (const [name, c] of Object.entries(cases)) {
  try { res[name] = api[c.fn](...c.args); } catch (e) { res[name] = {error: String(e)}; }
}
process.stdout.write(JSON.stringify(res));
"""


def _run(cases: dict, tmp_path: Path) -> dict:
    runner = tmp_path / "runner.js"
    runner.write_text(_RUNNER)
    p = subprocess.run([NODE, str(runner), str(TS), str(ROOT / "web" / "lib" / "api.ts"), str(tmp_path)],
                       input=json.dumps(cases), capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def _exposure(**kw):
    e = {"evidence": "complete", "unverified_hops": [], "evidence_gap_hops": [], "verified_hops": 1,
         "observed_vnd": {}, "modeled_vnd": {}, "verified_realized_vnd": 0, "conditional_realized_vnd": 0,
         "verified_measured_vnd": 0, "conditional_measured_vnd": 0, "assumptions": {}}
    e.update(kw)
    return e


def _report(exposure, observed, modeled):
    return {"evidence": exposure["evidence"], "exposure": exposure,
            "observed_impact": {"items": [], "totals_vnd": observed, "affected": {}},
            "modeled_impact": {"items": [], "totals_vnd": modeled, "affected": {}}}


def test_r2_f7_failed_pivot_panels_and_cells_are_evidence_aware(tmp_path):
    failed = _report(_exposure(evidence="unverified", unverified_hops=["P1", "P7"],
                               verified_realized_vnd=None, conditional_realized_vnd=None,
                               verified_measured_vnd=999_999, conditional_measured_vnd=0),
                     {"financial_loss": 999_999, "locked_funds": 0}, {"potential_exposure": 0})
    complete = _report(_exposure(verified_realized_vnd=999_999, verified_measured_vnd=999_999),
                       {"financial_loss": 999_999}, {})
    res = _run({"failed": {"fn": "chainEvidenceView", "args": [failed]},
                "complete": {"fn": "chainEvidenceView", "args": [complete]}}, tmp_path)
    f = res["failed"]
    assert "error" not in f, f
    assert f["verifiedCell"].startswith("unverified") and "measured" in f["verifiedCell"]
    assert f["conditionalCell"] == "unverified"
    assert "measured subtotal" in f["observed"]["note"] and f["observed"]["emptyText"] is None
    assert "unverified" in f["modeled"]["emptyText"] and "P7" in f["modeled"]["emptyText"]
    assert "No financial impact observed" not in json.dumps(f)
    c = res["complete"]
    assert c["observed"]["note"] is None and c["modeled"]["emptyText"] is None
    assert c["conditionalCell"].startswith("0") and "unverified" not in c["verifiedCell"]


def test_r2_f6_run_assumptions_render_per_run(tmp_path):
    step = _exposure(assumptions={"A-X": {"edge": "X", "rationale": "r", "grants": [], "affects": ["H2"]}})
    every = _exposure(assumptions={"A-Y": {"edge": "Y", "rationale": "r", "grants": [], "affects": ["H3"]}})
    res = _run({"step": {"fn": "fmtRunAssumptions", "args": [step]},
                "every": {"fn": "fmtRunAssumptions", "args": [every]}}, tmp_path)
    assert res["step"] == ["A-X → H2"] and res["every"] == ["A-Y → H3"]


def test_r3_f3_panels_follow_their_own_class_evidence(tmp_path):
    # Only a modeled-path hop lacks evidence: the observed panel and cell stay complete.
    rep = _report(_exposure(evidence="unverified", verified_evidence="complete",
                            conditional_evidence="unverified", unverified_hops=["M1"],
                            verified_realized_vnd=123, conditional_realized_vnd=None,
                            verified_measured_vnd=123, conditional_measured_vnd=0),
                  {"financial_loss": 123}, {})
    v = _run({"v": {"fn": "chainEvidenceView", "args": [rep]}}, tmp_path)["v"]
    assert v["observed"] == {"note": None, "emptyText": None} and v["verifiedCell"].startswith("123")
    assert "unverified" in v["modeled"]["emptyText"] and v["conditionalCell"] == "unverified"
