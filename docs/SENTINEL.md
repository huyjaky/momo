# Sentinel — the closed purple-team loop

Sentinel turns MiniRed from a one-shot red-team run into a **closed loop** that a
human can drive end to end: it finds a broken business rule, proves it with an
exploit, raises it, and then **certifies the fix** after a developer edits the code.

```
trigger ─► detect ─► LLM exploit ─► raise NEEDS_FIX ─► human edits code ─► retest
                                                                            │
                                                     RETEST_PASS ("fixed") ◄┤
                                                     RETEST_FAIL ("chưa")  ◄┘
```

| Stage | What runs | Code |
|---|---|---|
| trigger | the registered playbook executor fires one case through the `SafetyProxy` | `minired.attacks.ATTACKS[Px]` |
| detect | `AnomalyMonitor` watches the target's live event bus and flags the invariant that broke | `minired.monitor`, `Sentinel.detect` |
| exploit | `LLMExploitAgent` tries to reproduce the breach on its own; if the LLM is missing or replies with junk, it falls back to the deterministic playbook | `minired.agent` |
| raise | a `SentinelFinding` (status, invariant, evidence, exploit trace, remediation from the registry) is saved to `artifacts/sentinel/<id>.json` | `Sentinel.run_case` |
| retest | re-run the **deterministic** playbook + `PolicyOracle` on the **current** code | `Sentinel.retest` |

Statuses: `NEEDS_FIX` (exploit confirmed), `NOT_EXPLOITABLE` (nothing broke on the
feed, or the exploit did not confirm), `RETEST_FAIL` ("chưa": still broken),
`RETEST_PASS` ("fixed": the invariant holds now).

**Only the deterministic retest decides whether a fix took.** The LLM can suggest
that something is fixed, but the verdict always comes from the playbook + oracle. The
target is the synthetic `sandbox_target`, booted in-process, so every value in it is
fake.

## Multi-provider LLM agent

The exploit agent (and the LLM detector/RCA baselines) use one provider-agnostic
client, `minired.llm.get_llm()`, configured through `MINIRED_LLM_*` (see
`.env.example` / `src/minired/settings.py`):

| Variable | Meaning |
|---|---|
| `MINIRED_LLM_PROVIDER` | `anthropic` (default) · `openai` · `ollama` · `lmstudio` · `custom` |
| `MINIRED_LLM_MODEL` | model name; blank = the provider's default |
| `MINIRED_LLM_BASE_URL` | endpoint; required for `custom` (any OpenAI-compatible server) |
| `MINIRED_LLM_API_KEY` | key; blank falls back to `MINIRED_ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / a local dummy |
| `MINIRED_LLM_TEMPERATURE` | default `0.2` |

With no provider configured (`LLMUnavailable`) the loop still works, because the
exploit stage falls back to the deterministic playbook (`method_used: "playbook"`
instead of `"llm"`).

## AD + RCA subsystems and their metrics

Both are scored over **real in-process `sandbox_target` runs**: playbook breaches
plus benign control runs, with several seeds each.

**Abnormal Detection** (`minired.ad`): detectors `oracle` (reference), `zscore`,
`cusum`, `ensemble` (any-vote), and an optional `llm`.
- **F1 / precision / recall** over the anomaly window `[onset, n)`
- **detection latency**: steps from onset to the first flag
- **FPR**: false-positive rate on the benign controls
- **consistency**: standard deviation of F1 across seeds (`F1-std`)

**Root Cause Analysis** (`minired.rca`): methods `recency`, `invariant_map`,
`correlation`, and an optional `llm`. Each ranks candidate root-cause endpoints
against the ground truth in the registry, using the RCAEval / BARO ranking metrics:
- **AC@k**: the true cause is in the top-k (k = 1, 3, 5)
- **Avg@5**: the mean of AC@1..AC@5
- **MRR**: mean reciprocal rank
- **MAP@5**: mean average precision at 5
- plus the latency of each method

The numbers are not copied here because they change with each eval run. Read them in
`artifacts/eval/leaderboard.md` or on the dashboard's `/benchmark` page.

## How to run

```bash
# Benchmark: writes artifacts/eval/{ad_report,rca_report,leaderboard}.md (+ .json)
conda run -n minired python -m minired.eval            # full: every case x 10 seeds
conda run -n minired python -m minired.eval --quick    # 2 cases x 2 seeds

# The loop from the CLI
conda run -n minired python -m minired.cli sentinel run P6
#   => [NEEDS_FIX] P6 invariant=INV-AMOUNT-SERVERSIDE id=P6-INV-AMOUNT-SERVERSIDE ...
conda run -n minired python -m minired.cli sentinel retest P6-INV-AMOUNT-SERVERSIDE
#   => [RETEST_FAIL] NOT-FIXED (chua) ...   until the checkout fix lands, then RETEST_PASS

# The loop from the dashboard
conda run -n minired python -m dashboard               # http://127.0.0.1:8050
```

Dashboard pages:
- **`/loop`**: one **Trigger** button per playbook; a findings panel with status
  badges (NEEDS_FIX / chưa / fixed) and a **Retest** button on each finding; a
  **live feed** of the in-process target's event bus (SSE `/api/sentinel/events`)
  with every detected anomaly highlighted.
- **`/benchmark`**: renders the eval reports as they are (nothing is recomputed).

API: `POST /api/sentinel/run {playbook}`, `POST /api/sentinel/retest {finding_id}`,
`GET /api/sentinel/findings`, `GET /api/sentinel/playbooks`, `GET /api/benchmark`
(`{filename: markdown}`, or `{}` before the first eval run). The original campaign
endpoints (`/api/campaigns`, `/api/run`, `/api/findings`) work as before.

Offline self-check: `conda run -n minired python -m pytest tests/test_dashboard_loop.py tests/test_sentinel.py -q`.
In these tests the LLM is mocked, so they never touch the network.
