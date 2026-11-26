"""SafetyProxy guardrails are REAL, not advertised-only: scope, session tag,
rate limit, and the 5xx circuit breaker. Driven with httpx.MockTransport (no network).
"""
import time

import httpx
import pytest

from minired.proxy import KillSwitchTripped, SafetyProxy
from minired.settings import get_settings


def _ok(request):
    return httpx.Response(200, json={"ok": True})


async def test_out_of_scope_host_raises_permission_error():
    # client host "evil" is not in the scope whitelist -> allow() denies before any HTTP call.
    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok), base_url="http://evil") as c:
        proxy = SafetyProxy(c, "RT-1", {"test"})
        with pytest.raises(PermissionError):
            await proxy.get("/anything")


async def test_every_request_carries_redteam_header():
    header = get_settings().redteam_id_header
    seen = []

    def capture(request):
        seen.append(request.headers.get(header))
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(capture), base_url="http://test") as c:
        proxy = SafetyProxy(c, "RT-abc", {"test"}, header=header)
        await proxy.get("/a")
        await proxy.post("/b", json={"x": 1})

    assert seen == ["RT-abc", "RT-abc"], f"redteam session header missing/incorrect: {seen}"


async def test_rate_limit_paces_requests():
    rps, n = 10.0, 5
    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok), base_url="http://test") as c:
        proxy = SafetyProxy(c, "RT-rl", {"test"}, max_rps=rps)
        t0 = time.perf_counter()
        for _ in range(n):
            await proxy.get("/x")
        elapsed = time.perf_counter() - t0
    # N requests at R rps pace out to ~N/R s (empty-start bucket); allow generous slack.
    assert elapsed >= (n / rps) * 0.7, f"not rate-limited: {n} reqs in {elapsed:.3f}s"
    assert elapsed < (n / rps) * 3, f"rate limiter far too slow: {elapsed:.3f}s"


async def test_disabled_rate_limit_is_instant():
    # max_rps<=0 disables the throttle so the in-process ASGI sandbox stays fast.
    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok), base_url="http://test") as c:
        proxy = SafetyProxy(c, "RT-0", {"test"}, max_rps=0)
        t0 = time.perf_counter()
        for _ in range(20):
            await proxy.get("/x")
        assert time.perf_counter() - t0 < 0.5


async def test_burst_of_5xx_trips_kill_switch():
    def fail(request):
        return httpx.Response(500, json={"err": True})

    window = 10
    async with httpx.AsyncClient(transport=httpx.MockTransport(fail), base_url="http://test") as c:
        # Breaker arms once the rolling window is full, then trips on the 5xx fraction.
        proxy = SafetyProxy(c, "RT-ks", {"test"}, max_rps=0, kill_5xx_pct=50.0, window=window)
        with pytest.raises(KillSwitchTripped):
            for _ in range(window + 5):
                await proxy.get("/x")


async def test_latency_spike_trips_kill_switch():
    # Latency can't be driven through a sync MockTransport (≈0 ms), so feed the breaker
    # synthetic samples directly: a low baseline, then a window of 50x-slower responses.
    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok), base_url="http://test") as c:
        proxy = SafetyProxy(c, "RT-lat", {"test"}, max_rps=0, kill_latency_pct=30.0, window=10)
        for _ in range(10):          # fill the window -> freezes a ~1ms baseline p95
            proxy._observe(200, 0.001)
        with pytest.raises(KillSwitchTripped):
            for _ in range(10):      # p95 now far above baseline +30%
                proxy._observe(200, 0.05)


async def test_breaker_does_not_trip_on_a_short_healthy_run():
    # A handful of 2xx calls (fewer than the window) must never arm the breaker —
    # this is what keeps the 9 short campaigns from false-tripping.
    async with httpx.AsyncClient(transport=httpx.MockTransport(_ok), base_url="http://test") as c:
        proxy = SafetyProxy(c, "RT-safe", {"test"}, max_rps=0, kill_5xx_pct=5.0, window=50)
        for _ in range(8):
            r = await proxy.get("/x")
            assert r.status_code == 200
