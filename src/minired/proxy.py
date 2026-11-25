"""Safety Proxy — the only egress to the target. Enforces host scope, tags every
request (X-RedTeam-ID) and records each hop. All attack agents go through this,
so there is exactly one HTTP path in the system (DRY).
"""
from __future__ import annotations

import asyncio
import json as _json
from urllib.parse import urlparse

import httpx

from .contracts import AttackStep


def _safe_json(resp: httpx.Response):
    try:
        return resp.json()
    except Exception:
        return {"text": resp.text[:500]}


class SafetyProxy:
    def __init__(self, client: httpx.AsyncClient, redteam_id: str,
                 scope_hosts, header: str = "X-RedTeam-Session-ID",
                 max_concurrent: int = 20):
        self.client = client
        self.redteam_id = redteam_id
        self.scope_hosts = set(scope_hosts)
        self.header = header
        self.steps: list[AttackStep] = []
        self._seq = 0
        self._sem = asyncio.Semaphore(max_concurrent)

    def allow(self, url: str) -> bool:
        return (urlparse(url).hostname or "") in self.scope_hosts

    async def request(self, method: str, path: str, json=None,
                      actor: str = "attacker", action: str = ""):
        full = str(self.client.base_url.join(path))
        if not self.allow(full):
            raise PermissionError(f"Safety Proxy: out of scope -> {full}")
        self._seq += 1
        seq = self._seq                      # captured before any await (atomic on the loop)
        headers = {self.header: self.redteam_id}
        async with self._sem:
            resp = await self.client.request(method, path, json=json, headers=headers)
        self.steps.append(
            AttackStep(
                seq=seq,
                actor=actor,
                action=action or f"{method} {path}",
                target=full,
                request={"method": method, "url": full, "headers": headers, "json": json},
                response={"status": resp.status_code, "json": _safe_json(resp)},
                redteam_id=self.redteam_id,
            )
        )
        return resp

    async def get(self, path: str, **kw):
        return await self.request("GET", path, **kw)

    async def post(self, path: str, json=None, **kw):
        return await self.request("POST", path, json=json, **kw)


def to_curl(step: AttackStep) -> str:
    """Render a recorded hop as a reproducible cURL command."""
    r = step.request
    parts = [f"curl -X {r['method']}", f"'{r['url']}'"]
    for k, v in r.get("headers", {}).items():
        parts.append(f"-H '{k}: {v}'")
    if r.get("json") is not None:
        parts.append("-H 'Content-Type: application/json'")
        parts.append(f"--data '{_json.dumps(r['json'])}'")
    return " ".join(parts)
