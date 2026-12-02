"""FastAPI app for the MiniRed campaign dashboard.

Self-contained (inline template, no build step). Campaigns are discovered from
``config/campaigns/*.yaml`` and executed through the real engine
(:class:`minired.orchestrator.CampaignOrchestrator`) — findings are never faked.

Every endpoint that drives the in-process sandbox (campaign run, Sentinel run/retest,
what-if) holds ``_RUN_LOCK``: the sandbox state and its security controls are
process-global, so two concurrent runs (e.g. several judges clicking at once) would
otherwise overwrite each other's state mid-attack. Runs are serialized instead.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

from minired.attacks import ATTACKS
from minired.config_loader import read_structured
from minired.contracts import CampaignConfig
from minired.orchestrator import CampaignOrchestrator
from minired.sentinel import Sentinel
from minired.chain import chain_what_if, run_chain_from_profile
from minired.whatif import what_if
from sandbox_target.app.events import BUS

REPO_ROOT = Path(__file__).resolve().parents[2]
CAMPAIGN_DIR = REPO_ROOT / "config" / "campaigns"

app = FastAPI(title="MiniRed Dashboard", version="1.0.0")

# One run at a time against the shared in-process sandbox (see module docstring).
_RUN_LOCK = asyncio.Lock()

# CORS so the Next.js frontend (web/) can call this API cross-origin in dev.
# Defaults to the Next dev server; override with MINIRED_CORS_ORIGINS (comma-separated, or "*").
# No credentials are used (the API is unauthenticated), so "*" stays valid.
_cors_env = os.getenv("MINIRED_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
_cors_origins = [o.strip() for o in _cors_env.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _campaign_files() -> list[Path]:
    return sorted(CAMPAIGN_DIR.glob("*.yaml"))


def _discover() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in _campaign_files():
        data = read_structured(p) or {}
        out.append(
            {
                "name": data.get("name", p.stem),
                "file": p.relative_to(REPO_ROOT).as_posix(),
                "playbook": data.get("playbook"),
            }
        )
    return out


class RunIn(BaseModel):
    campaign: str  # repo-relative path to a config/campaigns/*.yaml file


@app.get("/api/campaigns")
def api_campaigns() -> list[dict[str, Any]]:
    """Every campaign discovered under config/campaigns/."""
    return _discover()


@app.post("/api/run")
async def api_run(body: RunIn) -> dict[str, Any]:
    """Run one campaign through the engine and return its CampaignState."""
    # Trust boundary: only run a file we actually discovered (blocks traversal).
    requested = (REPO_ROOT / body.campaign).resolve()
    if requested not in {p.resolve() for p in _campaign_files()}:
        raise HTTPException(400, f"unknown campaign: {body.campaign}")
    cfg = CampaignConfig.model_validate(read_structured(requested))
    try:
        async with _RUN_LOCK:
            state = await CampaignOrchestrator().run_async(cfg, root=REPO_ROOT)
    except Exception as exc:  # a playbook can fail — surface it, never fake a finding
        raise HTTPException(500, f"campaign failed: {exc}") from exc
    return state.model_dump(mode="json")


@app.get("/api/findings")
def api_findings() -> list[dict[str, Any]]:
    """The finding.json artifacts already written under artifacts/*/."""
    out: list[dict[str, Any]] = []
    for fp in sorted((REPO_ROOT / "artifacts").glob("*/finding.json")):
        out.append({"campaign": fp.parent.name, "finding": read_structured(fp)})
    return out


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return _INDEX_HTML


# --------------------------------------------------------------------------- #
# Sentinel loop console + benchmark view (additive).                           #
# Sentinel is async and drives the sandbox target in-process (ASGITransport),  #
# so these endpoints simply await it on the server loop — no threadpool needed.#
# --------------------------------------------------------------------------- #
EVAL_DIR = REPO_ROOT / "artifacts" / "eval"
_BENCH_FILES = ("ad_report.md", "rca_report.md", "leaderboard.md")


def _sentinel() -> Sentinel:
    """Factory seam: tests swap this to inject a mock LLM + a tmp artifact dir."""
    return Sentinel(root=REPO_ROOT)


class SentinelRunIn(BaseModel):
    playbook: str


class SentinelRetestIn(BaseModel):
    finding_id: str


@app.get("/api/sentinel/playbooks")
def api_sentinel_playbooks() -> list[dict[str, Any]]:
    """Registry playbooks that have a registered executor (the Trigger buttons)."""
    reg = read_structured(REPO_ROOT / "config" / "playbooks" / "registry.yaml") or {}
    return [
        {"id": pb["id"], "name": pb.get("name", pb["id"]), "targets": pb.get("targets") or []}
        for pb in reg.get("playbooks", [])
        if pb.get("id") in ATTACKS
    ]


@app.post("/api/sentinel/run")
async def api_sentinel_run(body: SentinelRunIn) -> dict[str, Any]:
    """trigger -> detect -> exploit -> raise; returns the persisted SentinelFinding."""
    if body.playbook not in ATTACKS:
        raise HTTPException(400, f"unknown playbook: {body.playbook}")
    try:
        async with _RUN_LOCK:
            finding = await _sentinel().run_case(body.playbook)
    except Exception as exc:
        raise HTTPException(500, f"sentinel run failed: {exc}") from exc
    return finding.model_dump(mode="json")


@app.post("/api/sentinel/retest")
async def api_sentinel_retest(body: SentinelRetestIn) -> dict[str, Any]:
    """Deterministic retest on the CURRENT target code -> RETEST_PASS | RETEST_FAIL."""
    sent = _sentinel()
    # Trust boundary: only ids that exist as artifacts (blocks path traversal).
    if body.finding_id not in {p.stem for p in sent.artifact_dir.glob("*.json")}:
        raise HTTPException(404, f"unknown finding: {body.finding_id}")
    finding = sent.load(body.finding_id)
    try:
        async with _RUN_LOCK:
            status = await sent.retest(finding)
    except Exception as exc:
        raise HTTPException(500, f"retest failed: {exc}") from exc
    return {"id": finding.id, "status": status, "finding": finding.model_dump(mode="json")}


@app.get("/api/sentinel/findings")
def api_sentinel_findings() -> list[dict[str, Any]]:
    """Every SentinelFinding persisted under artifacts/sentinel/."""
    return [read_structured(p) for p in sorted(_sentinel().artifact_dir.glob("*.json"))]


@app.get("/api/sentinel/events")
async def api_sentinel_events() -> StreamingResponse:
    """SSE live feed of the in-process sandbox target's event bus (same BUS that
    sandbox_target /events/stream serves) — the targets Sentinel fires hit it."""
    async def gen():
        async for event in BUS.subscribe():
            yield f"data: {event.model_dump_json()}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


class WhatIfIn(BaseModel):
    playbooks: list[str] | None = None   # default: every primitive with an executor
    controls: list[str] | None = None    # default: every control fixing the scenario


@app.post("/api/whatif")
async def api_whatif(body: WhatIfIn) -> dict[str, Any]:
    """Verified what-if: baseline exposure, one re-run per control, residual with all on."""
    try:
        async with _RUN_LOCK:
            report = await what_if(body.playbooks, body.controls)
    except (KeyError, ValueError) as exc:  # unknown playbook / control id
        raise HTTPException(400, str(exc)) from exc
    return report.model_dump(mode="json")


ECOSYSTEM = REPO_ROOT / "config" / "ecosystem" / "superapp.yaml"


class ChainIn(BaseModel):
    profile: str                         # repo-relative path to a breach_profile YAML
    planner: str | None = None           # "llm" lets an LLM propose hop order; default deterministic


def _resolve_profile(rel: str) -> Path:
    # Trust boundary: only a YAML actually under config/breach_profiles/ (blocks traversal).
    requested = (REPO_ROOT / rel).resolve()
    allowed = {p.resolve() for p in (REPO_ROOT / "config" / "breach_profiles").glob("*.yaml")}
    if requested not in allowed:
        raise HTTPException(400, f"unknown breach profile: {rel}")
    return requested


@app.get("/api/chain/profiles")
def api_chain_profiles() -> list[dict[str, Any]]:
    """Breach profiles available to drive a chained assessment."""
    out = []
    for fp in sorted((REPO_ROOT / "config" / "breach_profiles").glob("*.yaml")):
        data = read_structured(fp) or {}
        out.append({"profile": f"config/breach_profiles/{fp.name}",
                    "id": data.get("id", fp.stem), "role": data.get("role", "")})
    return out


@app.post("/api/chain/run")
async def api_chain_run(body: ChainIn) -> dict[str, Any]:
    """Chained cross-system assessment -> blast-radius report (observed + modeled paths).

    ``planner="llm"`` lets a configured LLM propose the hop order (it falls back to the
    deterministic planner when no provider is available); the oracle still verifies each hop."""
    profile = _resolve_profile(body.profile)
    async with _RUN_LOCK:
        rep = await run_chain_from_profile(profile, ECOSYSTEM, planner=body.planner)
    return rep.model_dump(mode="json")


@app.post("/api/chain/whatif")
async def api_chain_whatif(body: ChainIn) -> dict[str, Any]:
    """Greedy, cascade- and effort-aware remediation ordering on the chained scenario."""
    profile = _resolve_profile(body.profile)
    async with _RUN_LOCK:
        rep = await chain_what_if(profile, ECOSYSTEM)
    return rep.model_dump(mode="json")


@app.get("/api/benchmark")
def api_benchmark() -> dict[str, str]:
    """The eval worker's markdown reports, rendered as-is (never recomputed); {} if absent."""
    return {
        name: (EVAL_DIR / name).read_text(encoding="utf-8")
        for name in _BENCH_FILES
        if (EVAL_DIR / name).is_file()
    }


@app.get("/api/benchmark.json")
def api_benchmark_json() -> dict[str, Any]:
    """Structured eval data for the frontend to chart: the parsed AD + RCA reports and the
    leaderboard text, read from artifacts/eval/ (never recomputed). Missing files are omitted,
    so this returns {} before the first eval run."""
    out: dict[str, Any] = {}
    sources = {
        "ad": (EVAL_DIR / "ad_report.json", read_structured),
        "rca": (EVAL_DIR / "rca_report.json", read_structured),
        "leaderboard": (EVAL_DIR / "leaderboard.md", lambda p: p.read_text(encoding="utf-8")),
    }
    for key, (path, load) in sources.items():
        if path.is_file():
            out[key] = load(path)
    return out


@app.get("/loop", response_class=HTMLResponse)
def loop_page() -> str:
    return _LOOP_HTML


@app.get("/benchmark", response_class=HTMLResponse)
def benchmark_page() -> str:
    return _BENCH_HTML


# --------------------------------------------------------------------------- #
# Inline UI — raw string so JS escapes (e.g. '\n') reach the browser intact.   #
# --------------------------------------------------------------------------- #
_INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MiniRed Dashboard</title>
<style>
  :root { --bg:#0f1115; --panel:#171a21; --line:#272b35; --fg:#e6e8ec; --muted:#9aa3b2;
          --accent:#5b9dff; --crit:#ff4d4f; --warn:#f0a020; --gray:#6b7280; }
  * { box-sizing:border-box; }
  body { margin:0; font:14px/1.55 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;
         background:var(--bg); color:var(--fg); }
  header { padding:18px 24px; border-bottom:1px solid var(--line); }
  header h1 { margin:0; font-size:18px; }
  header p { margin:4px 0 0; color:var(--muted); }
  main { display:grid; grid-template-columns:minmax(300px,380px) 1fr; gap:20px;
         padding:20px 24px; align-items:start; }
  @media (max-width:820px){ main { grid-template-columns:1fr; } }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:16px; }
  h2 { font-size:12px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted);
       margin:0 0 12px; display:flex; align-items:center; justify-content:space-between; }
  .camp { display:flex; align-items:center; justify-content:space-between; gap:10px;
          padding:11px 0; border-top:1px solid var(--line); }
  .camp:first-of-type { border-top:0; }
  .camp .meta b { display:block; } .camp .meta small { color:var(--muted); }
  button { background:var(--accent); color:#06101f; border:0; border-radius:7px;
           padding:7px 14px; font-weight:600; cursor:pointer; }
  button.ghost { background:#232838; color:var(--accent); padding:4px 10px; font-size:12px; }
  button:disabled { opacity:.5; cursor:wait; }
  .badge { display:inline-block; padding:2px 9px; border-radius:999px; font-size:12px; font-weight:700; }
  .b-pb { background:#232838; color:var(--accent); }
  .v-CONFIRMED { background:var(--crit); color:#1a0505; }
  .v-PLAUSIBLE { background:var(--warn); color:#2a1a02; }
  .v-FAILED { background:var(--gray); color:#0a0a0a; }
  .s-critical { background:var(--crit); color:#1a0505; }
  .s-high { background:#ff7a45; color:#2a0f02; }
  .s-medium { background:var(--warn); color:#2a1a02; }
  .s-low { background:#3b82f6; color:#06101f; }
  .s-info { background:var(--gray); color:#0a0a0a; }
  pre { background:#0b0d12; border:1px solid var(--line); border-radius:8px; padding:12px;
        overflow:auto; white-space:pre-wrap; word-break:break-word; margin:0; }
  .row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-bottom:8px; }
  .muted { color:var(--muted); }
  .mono { font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }
  .find { padding:12px 0; border-top:1px solid var(--line); } .find:first-child { border-top:0; }
  .empty { color:var(--muted); font-style:italic; }
  details summary { cursor:pointer; }
</style>
</head>
<body>
<header>
  <h1>MiniRed &mdash; Campaign Runner</h1>
  <p>Run a red-team campaign through the real engine. Each finding is a deterministic PoC, never an LLM guess.</p>
  <nav style="margin-top:6px"><a href="/loop" style="color:var(--accent)">Loop console</a> &middot;
    <a href="/benchmark" style="color:var(--accent)">Benchmark</a></nav>
</header>
<main>
  <section class="card">
    <h2>Campaigns</h2>
    <div id="campaigns"><p class="empty">Loading&hellip;</p></div>
  </section>
  <section>
    <div class="card" style="margin-bottom:20px">
      <h2>Result</h2>
      <div id="result"><p class="empty">Pick a campaign and press Run.</p></div>
    </div>
    <div class="card">
      <h2>Saved findings <button id="refresh" class="ghost">Refresh</button></h2>
      <div id="findings"><p class="empty">None yet.</p></div>
    </div>
  </section>
</main>
<script>
const $ = s => document.querySelector(s);
const esc = s => String(s == null ? '' : s).replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const badge = (cls, txt) => `<span class="badge ${cls}">${esc(txt)}</span>`;

async function loadCampaigns() {
  try {
    const data = await (await fetch('/api/campaigns')).json();
    $('#campaigns').innerHTML = data.map(c => `
      <div class="camp">
        <div class="meta"><b>${esc(c.name)}</b><small class="mono">${esc(c.file)}</small></div>
        <div class="row">${c.playbook ? badge('b-pb', c.playbook) : ''}
          <button data-file="${esc(c.file)}">Run</button></div>
      </div>`).join('') || '<p class="empty">No campaigns found.</p>';
    document.querySelectorAll('#campaigns button').forEach(b =>
      b.onclick = () => runCampaign(b.dataset.file, b));
  } catch (e) { $('#campaigns').innerHTML = `<pre class="mono">${esc(e)}</pre>`; }
}

function renderFinding(f) {
  const poc = (f.poc_curl || []).map(esc).join('\n') || '(none)';
  const ev = JSON.stringify(f.evidence || {}, null, 2);
  return `<div class="find">
    <div class="row">${badge('v-' + f.verdict, f.verdict)} ${badge('s-' + f.severity, f.severity)}
      <b>${esc(f.title)}</b></div>
    <div class="row muted">invariant: <span class="mono">${esc(f.invariant_violated || '—')}</span>
      ${f.cwe ? '&middot; ' + esc(f.cwe) : ''}</div>
    <div class="muted" style="margin:8px 0 4px">PoC cURL</div><pre class="mono">${poc}</pre>
    <details style="margin-top:8px"><summary class="muted">evidence</summary>
      <pre class="mono" style="margin-top:8px">${esc(ev)}</pre></details>
  </div>`;
}

async function runCampaign(file, btn) {
  btn.disabled = true; const old = btn.textContent; btn.textContent = 'Running…';
  $('#result').innerHTML = '<p class="empty">Running ' + esc(file) + ' &hellip;</p>';
  try {
    const r = await fetch('/api/run', {
      method: 'POST', headers: {'content-type': 'application/json'},
      body: JSON.stringify({campaign: file}),
    });
    const data = await r.json();
    if (!r.ok) { $('#result').innerHTML = `<pre class="mono">Error: ${esc(data.detail || r.status)}</pre>`; return; }
    const fs = data.findings || [];
    $('#result').innerHTML =
      `<div class="row muted">campaign <b class="mono">${esc(data.campaign)}</b>
        &middot; status ${esc(data.status)} &middot; ${fs.length} finding(s) &middot; ${esc(data.steps)} hop(s)</div>`
      + (fs.map(renderFinding).join('') || '<p class="empty">No findings.</p>');
    loadFindings();
  } catch (e) { $('#result').innerHTML = `<pre class="mono">${esc(e)}</pre>`; }
  finally { btn.disabled = false; btn.textContent = old; }
}

async function loadFindings() {
  try {
    const data = await (await fetch('/api/findings')).json();
    $('#findings').innerHTML = data.map(x => {
      const f = x.finding || {};
      return `<div class="find"><div class="row">${badge('v-' + f.verdict, f.verdict || '?')}
        ${f.severity ? badge('s-' + f.severity, f.severity) : ''}
        <b>${esc(x.campaign)}</b></div>
        <div class="muted mono">${esc(f.invariant_violated || '—')}</div></div>`;
    }).join('') || '<p class="empty">None yet.</p>';
  } catch (e) { $('#findings').innerHTML = `<pre class="mono">${esc(e)}</pre>`; }
}

$('#refresh').onclick = loadFindings;
loadCampaigns();
loadFindings();
</script>
</body>
</html>"""

# Reuse the index page's stylesheet so all pages share one look.
_CSS = _INDEX_HTML[_INDEX_HTML.index("<style>"): _INDEX_HTML.index("</style>") + len("</style>")]

_NAV = """<nav style="margin-top:6px"><a href="/" style="color:var(--accent)">Campaigns</a> &middot;
<a href="/loop" style="color:var(--accent)">Loop console</a> &middot;
<a href="/benchmark" style="color:var(--accent)">Benchmark</a></nav>"""

_LOOP_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MiniRed Sentinel — Loop console</title>
""" + _CSS + r"""
<style>
  .st-NEEDS_FIX { background:var(--crit); color:#1a0505; }
  .st-RETEST_FAIL { background:var(--warn); color:#2a1a02; }
  .st-RETEST_PASS { background:#22c55e; color:#03140a; }
  .st-NOT_EXPLOITABLE, .st-DETECTED { background:var(--gray); color:#0a0a0a; }
  #feed div { padding:3px 0; border-top:1px solid var(--line); }
  .anom { color:var(--crit); font-weight:600; }
</style>
</head>
<body>
<header>
  <h1>MiniRed Sentinel &mdash; Closed-loop console</h1>
  <p>trigger &rarr; detect &rarr; LLM exploit &rarr; raise NEEDS_FIX &rarr; human fixes code &rarr; retest &rarr; fixed / ch&#432;a.
     The retest verdict is the deterministic playbook + oracle, never the LLM.</p>
  """ + _NAV + r"""
</header>
<main>
  <section>
    <div class="card" style="margin-bottom:20px">
      <h2>Playbooks</h2>
      <div id="playbooks"><p class="empty">Loading&hellip;</p></div>
    </div>
    <div class="card">
      <h2>Live feed <span class="muted" id="feedstate">connecting&hellip;</span></h2>
      <div id="feed" class="mono" style="max-height:360px;overflow:auto"><p class="empty">Waiting for events&hellip;</p></div>
    </div>
  </section>
  <section>
    <div class="card" style="margin-bottom:20px">
      <h2>Last result</h2>
      <div id="result"><p class="empty">Press Trigger on a playbook.</p></div>
    </div>
    <div class="card">
      <h2>Findings <button id="refresh" class="ghost">Refresh</button></h2>
      <div id="findings"><p class="empty">None yet.</p></div>
    </div>
  </section>
</main>
<script>
const $ = s => document.querySelector(s);
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const LABEL = {NEEDS_FIX:'NEEDS_FIX', RETEST_FAIL:'chưa (RETEST_FAIL)', RETEST_PASS:'fixed (RETEST_PASS)',
               NOT_EXPLOITABLE:'NOT_EXPLOITABLE'};
const status = s => `<span class="badge st-${esc(s)}">${esc(LABEL[s] || s)}</span>`;

function feed(html) {
  const box = $('#feed');
  if (box.querySelector('.empty')) box.innerHTML = '';
  box.insertAdjacentHTML('afterbegin', `<div>${new Date().toLocaleTimeString()} ${html}</div>`);
  while (box.children.length > 80) box.lastChild.remove();
}

function renderFinding(f, withRetest) {
  const ex = f.exploit_trace || {};
  return `<div class="find">
    <div class="row">${status(f.status)} <b class="mono">${esc(f.id)}</b>
      ${withRetest ? `<button class="ghost" data-id="${esc(f.id)}">Retest</button>` : ''}</div>
    <div class="row muted">playbook <b>${esc(f.playbook)}</b> &middot; invariant
      <span class="mono">${esc(f.invariant)}</span> &middot; exploit
      <span class="mono">${esc(ex.method_used || '—')}</span>${ex.steps != null ? ' (' + esc(ex.steps) + ' LLM step(s))' : ''}</div>
    <div class="muted">remediation: ${esc(f.remediation || '—')}</div>
    <details style="margin-top:6px"><summary class="muted">evidence</summary>
      <pre class="mono" style="margin-top:6px">${esc(JSON.stringify(f.evidence || {}, null, 2))}</pre></details>
    <div class="muted" style="font-size:12px">${esc(f.ts || '')}</div>
  </div>`;
}

async function loadPlaybooks() {
  const data = await (await fetch('/api/sentinel/playbooks')).json();
  $('#playbooks').innerHTML = data.map(p => `
    <div class="camp"><div class="meta"><b>${esc(p.id)} &mdash; ${esc(p.name)}</b>
      <small class="mono">${esc((p.targets || []).join(', '))}</small></div>
      <button data-pb="${esc(p.id)}">Trigger</button></div>`).join('') || '<p class="empty">No playbooks.</p>';
  document.querySelectorAll('#playbooks button').forEach(b => b.onclick = () => trigger(b.dataset.pb, b));
}

async function call(url, body, btn, busy) {
  btn.disabled = true; const old = btn.textContent; btn.textContent = busy;
  try {
    const r = await fetch(url, {method:'POST', headers:{'content-type':'application/json'}, body: JSON.stringify(body)});
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || r.status);
    return data;
  } finally { btn.disabled = false; btn.textContent = old; }
}

async function trigger(pb, btn) {
  $('#result').innerHTML = `<p class="empty">Running ${esc(pb)} &hellip;</p>`;
  try {
    const f = await call('/api/sentinel/run', {playbook: pb}, btn, 'Running…');
    if (Object.keys(f.evidence || {}).length)
      feed(`<span class="anom">ANOMALY ${esc(f.invariant)}</span> ${esc(JSON.stringify(f.evidence).slice(0, 160))}`);
    feed(`raised ${status(f.status)} ${esc(f.id)}`);
    $('#result').innerHTML = renderFinding(f, false);
    loadFindings();
  } catch (e) { $('#result').innerHTML = `<pre class="mono">Error: ${esc(e.message)}</pre>`; }
}

async function retest(id, btn) {
  try {
    const r = await call('/api/sentinel/retest', {finding_id: id}, btn, 'Retesting…');
    feed(`retest ${esc(id)} &rarr; ${status(r.status)}`);
    $('#result').innerHTML = renderFinding(r.finding, false);
    loadFindings();
  } catch (e) { $('#result').innerHTML = `<pre class="mono">Error: ${esc(e.message)}</pre>`; }
}

async function loadFindings() {
  try {
    const data = await (await fetch('/api/sentinel/findings')).json();
    $('#findings').innerHTML = data.map(f => renderFinding(f, true)).join('') || '<p class="empty">None yet.</p>';
    document.querySelectorAll('#findings button[data-id]').forEach(b => b.onclick = () => retest(b.dataset.id, b));
  } catch (e) { $('#findings').innerHTML = `<pre class="mono">${esc(e)}</pre>`; }
}

const es = new EventSource('/api/sentinel/events');
es.onopen = () => $('#feedstate').textContent = 'live';
es.onerror = () => $('#feedstate').textContent = 'reconnecting…';
es.onmessage = m => { const e = JSON.parse(m.data); feed(`${esc(e.method)} <b>${esc(e.path)}</b> <span class="muted">[${esc(e.kind)}]</span>`); };

$('#refresh').onclick = loadFindings;
loadPlaybooks();
loadFindings();
</script>
</body>
</html>"""

_BENCH_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MiniRed — Benchmark</title>
""" + _CSS + r"""
<style>
  main { display:block; } .card { margin-bottom:20px; }
  table { border-collapse:collapse; width:100%; margin:8px 0 14px; }
  th, td { border:1px solid var(--line); padding:6px 10px; text-align:left; }
  th { background:#1d212b; } td { font-variant-numeric:tabular-nums; }
  .md h2, .md h3, .md h4 { text-transform:none; letter-spacing:0; color:var(--fg); font-size:15px; margin:14px 0 6px; }
</style>
</head>
<body>
<header>
  <h1>MiniRed &mdash; Benchmark (AD + RCA)</h1>
  <p>Rendered as-is from <span class="mono">artifacts/eval/*.md</span> (written by <span class="mono">python -m minired.eval</span>).</p>
  """ + _NAV + r"""
</header>
<main id="reports"><p class="empty">Loading&hellip;</p></main>
<script>
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const inline = s => esc(s).replace(/`([^`]+)`/g, '<code class="mono">$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
const cells = l => l.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());

// Minimal markdown: headings, pipe tables, code fences, paragraphs. Enough for the eval reports.
function md(text) {
  const lines = text.split('\n'); const out = []; let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (l.startsWith('```')) { const buf = []; i++;
      while (i < lines.length && !lines[i].startsWith('```')) buf.push(lines[i++]);
      out.push(`<pre class="mono">${esc(buf.join('\n'))}</pre>`); i++; continue; }
    const h = l.match(/^(#{1,4})\s+(.*)/);
    if (h) { const n = Math.min(h[1].length + 1, 4); out.push(`<h${n}>${inline(h[2])}</h${n}>`); i++; continue; }
    if (l.trim().startsWith('|')) { const rows = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) rows.push(lines[i++]);
      const body = rows.filter((r, k) => !(k === 1 && /^[\s|:-]+$/.test(r)));
      out.push('<table><thead><tr>' + cells(body[0]).map(c => `<th>${inline(c)}</th>`).join('') + '</tr></thead><tbody>'
        + body.slice(1).map(r => '<tr>' + cells(r).map(c => `<td>${inline(c)}</td>`).join('') + '</tr>').join('')
        + '</tbody></table>'); continue; }
    if (l.trim()) out.push(`<p>${inline(l)}</p>`);
    i++;
  }
  return out.join('');
}

fetch('/api/benchmark').then(r => r.json()).then(data => {
  const names = Object.keys(data);
  document.getElementById('reports').innerHTML = names.map(n =>
    `<section class="card md"><h2>${esc(n)}</h2>${md(data[n])}</section>`).join('')
    || '<section class="card"><p class="empty">No reports yet &mdash; run <span class="mono">python -m minired.eval</span>.</p></section>';
}).catch(e => { document.getElementById('reports').innerHTML = `<pre class="mono">${esc(e)}</pre>`; });
</script>
</body>
</html>"""
