"""Dashboard loop-console self-check — the closed purple-team loop over HTTP, offline.

Drives the dashboard ASGI app in-process: POST /api/sentinel/run runs the real
Sentinel (detect -> exploit -> raise) against the in-process sandbox target, and
POST /api/sentinel/retest re-runs the deterministic playbook + oracle. The LLM is a
garbage mock (forces the deterministic fallback) so no network is ever touched, and
artifacts go to tmp_path so the repo tree stays clean.
"""
import httpx
import pytest

import dashboard.app as dash
from minired.sentinel import NEEDS_FIX, RETEST_FAIL, Sentinel


class _GarbageLLM:
    def complete(self, system, messages, **kw):
        return "not json"


@pytest.fixture
def client(tmp_path, monkeypatch):
    def factory():
        s = Sentinel(root=dash.REPO_ROOT, llm=_GarbageLLM())
        s.artifact_dir = tmp_path / "sentinel"
        return s

    monkeypatch.setattr(dash, "_sentinel", factory)
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=dash.app), base_url="http://test", timeout=60
    )


@pytest.mark.asyncio
async def test_loop_run_then_retest_unfixed(client):
    async with client as c:
        r = await c.post("/api/sentinel/run", json={"playbook": "P6"})
        assert r.status_code == 200, r.text
        f = r.json()
        assert f["status"] == NEEDS_FIX
        assert f["invariant"] == "INV-AMOUNT-SERVERSIDE"
        assert f["exploit_trace"]["method_used"] == "playbook"
        assert f["evidence"] and f["remediation"]

        listed = (await c.get("/api/sentinel/findings")).json()
        assert [x["id"] for x in listed] == [f["id"]]

        r = await c.post("/api/sentinel/retest", json={"finding_id": f["id"]})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == RETEST_FAIL  # target still unfixed -> "chua"


@pytest.mark.asyncio
async def test_loop_rejects_bad_input(client):
    async with client as c:
        assert (await c.post("/api/sentinel/run", json={"playbook": "P99"})).status_code == 400
        r = await c.post("/api/sentinel/retest", json={"finding_id": "../../pyproject"})
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_benchmark_and_pages(client):
    async with client as c:
        r = await c.get("/api/benchmark")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)  # markdown reports, or {} before eval has run
        for page in ("/loop", "/benchmark"):
            p = await c.get(page)
            assert p.status_code == 200 and "<!DOCTYPE html>" in p.text
        pbs = (await c.get("/api/sentinel/playbooks")).json()
        assert "P6" in {p["id"] for p in pbs}
