"""Safety Proxy — the only egress to the target, and where every safety guardrail
actually lives. Each attack agent goes through one ``SafetyProxy.request``, so there
is exactly one HTTP path in the system (DRY). Guardrails enforced here:

* **scope**     — a host whitelist; an out-of-scope URL raises ``PermissionError``.
* **tag**       — every request carries the ``X-RedTeam-Session-ID`` header.
* **throttle**  — a shared, async-safe token-bucket rate limit at ``settings.max_rps``
                  (``<=0`` disables it); requests pace out at that rate.
* **concurrency** — an ``asyncio.Semaphore`` caps simultaneous in-flight requests.
* **kill-switch** — a circuit breaker over a rolling window of recent responses: if the
                  5xx rate reaches ``settings.kill_5xx_pct`` or rolling p95 latency rises
                  past its established baseline by ``settings.kill_latency_pct``, it trips
                  and raises :class:`KillSwitchTripped`, aborting the campaign loudly.

(Target CPU is not observable from an HTTP client, so there is no CPU guardrail here —
the setting was removed rather than faked.)
"""
from __future__ import annotations

import asyncio
import json as _json
import time
from collections import deque
from urllib.parse import urlparse

import httpx

from .contracts import AttackStep


class KillSwitchTripped(RuntimeError):
    """Circuit breaker opened: target health crossed a kill threshold. Aborts the campaign."""


def _safe_json(resp: httpx.Response):
    try:
        return resp.json()
    except Exception:
        return {"text": resp.text[:500]}


class SafetyProxy:
    def __init__(self, client: httpx.AsyncClient, redteam_id: str,
                 scope_hosts, header: str = "X-RedTeam-Session-ID",
                 max_concurrent: int = 20, max_rps: float = 0.0,
                 kill_5xx_pct: float = 0.0, kill_latency_pct: float = 0.0,
                 window: int = 50):
        self.client = client
        self.redteam_id = redteam_id
        self.scope_hosts = set(scope_hosts)
        self.header = header
        self.steps: list[AttackStep] = []
        self._seq = 0
        self._sem = asyncio.Semaphore(max_concurrent)

        # --- throttle: shared token bucket (empty start => enforces the rate at once) ---
        self._max_rps = float(max_rps)
        self._tokens = 0.0
        self._last_refill = time.monotonic()
        self._rl_lock = asyncio.Lock()

        # --- kill-switch: circuit breaker over a rolling window of (latency, is_5xx) ---
        self._recent: deque[tuple[float, bool]] = deque(maxlen=max(1, window))
        self._kill_5xx_frac = kill_5xx_pct / 100.0
        self._kill_latency_pct = kill_latency_pct
        self._kill_latency_ratio = 1.0 + kill_latency_pct / 100.0
        self._baseline_p95: float | None = None
        self._tripped = False
        self._trip_reason = ""

    def allow(self, url: str) -> bool:
        return (urlparse(url).hostname or "") in self.scope_hosts

    async def _throttle(self) -> None:
        """Block until a token is available, pacing all requests at ``max_rps`` (shared)."""
        if self._max_rps <= 0:
            return  # disabled
        async with self._rl_lock:  # serialize the bucket so the rate is enforced across callers
            now = time.monotonic()
            self._tokens = min(self._max_rps, self._tokens + (now - self._last_refill) * self._max_rps)
            self._last_refill = now
            if self._tokens < 1.0:
                await asyncio.sleep((1.0 - self._tokens) / self._max_rps)
                self._tokens = 0.0
                self._last_refill = time.monotonic()
            else:
                self._tokens -= 1.0

    def _observe(self, status: int, latency: float) -> None:
        """Record one response; trip the kill-switch if the recent window looks unhealthy."""
        self._recent.append((latency, 500 <= status < 600))
        if len(self._recent) < self._recent.maxlen:
            return  # arm only on a full rolling window — never trip on a handful of calls
        n = len(self._recent)
        frac_5xx = sum(1 for _, bad in self._recent if bad) / n
        if self._kill_5xx_frac > 0 and frac_5xx >= self._kill_5xx_frac:
            self._trip(f"5xx rate {frac_5xx:.0%} >= {self._kill_5xx_frac:.0%} over last {n}")
        lat = sorted(l for l, _ in self._recent)
        p95 = lat[min(n - 1, int(0.95 * n))]
        if self._baseline_p95 is None:
            self._baseline_p95 = p95  # freeze the baseline once we first have a full window
        if self._kill_latency_ratio > 1.0 and p95 > self._baseline_p95 * self._kill_latency_ratio:
            self._trip(f"p95 {p95 * 1e3:.0f}ms > baseline {self._baseline_p95 * 1e3:.0f}ms "
                       f"+{self._kill_latency_pct:.0f}%")

    def _trip(self, reason: str) -> None:
        self._tripped = True
        self._trip_reason = reason
        raise KillSwitchTripped(f"Safety Proxy kill-switch tripped: {reason}")

    async def request(self, method: str, path: str, json=None,
                      actor: str = "attacker", action: str = ""):
        full = str(self.client.base_url.join(path))
        if not self.allow(full):
            raise PermissionError(f"Safety Proxy: out of scope -> {full}")
        if self._tripped:
            raise KillSwitchTripped(f"Safety Proxy kill-switch tripped: {self._trip_reason}")
        await self._throttle()
        self._seq += 1
        seq = self._seq                      # captured before any await (atomic on the loop)
        headers = {self.header: self.redteam_id}
        t0 = time.perf_counter()
        async with self._sem:
            resp = await self.client.request(method, path, json=json, headers=headers)
        latency = time.perf_counter() - t0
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
        self._observe(resp.status_code, latency)   # may raise KillSwitchTripped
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
        body = _json.dumps(r["json"]).replace("'", "'\\''")  # survive single quotes in the shell
        parts.append(f"--data '{body}'")
    return " ".join(parts)
