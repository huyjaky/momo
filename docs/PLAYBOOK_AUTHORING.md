# Authoring a playbook (P2–P9) — the pluggable pattern

A playbook is a **vertical slice** proven end-to-end against the deterministic
`sandbox_target`, exactly like P1. It is built as **new isolated files only** —
no edits to any shared file (the registry, planner, oracle, state.py, main.py are
already pluggable). Mirror P1:

- `src/minired/attacks/p1_refund_race.py` — executor + oracle checks
- `config/campaigns/refund_race.yaml` — campaign
- `tests/test_mvp_refund_race.py` — e2e self-check

## The five files for playbook `Pn` (feature slug `<feat>`)

1. **`src/sandbox_target/app/routers/<feat>.py`** — an `APIRouter()` named `router`
   holding the seeded-vulnerable endpoints. Namespace your state under the shared
   `STATE` dict and register a reset hook so `POST /admin/reset` clears it:
   ```python
   from ..state import STATE, on_reset, _ledger   # _ledger only if you touch the base ledger
   router = APIRouter()
   STATE.setdefault("<feat>", {...})               # init at import
   @on_reset
   def _reset_<feat>() -> None:
       STATE["<feat>"] = {...}                      # back to clean slate
   ```
   The router is auto-discovered by `routers/all_routers()`; `GET /state` already
   returns the whole `STATE` (your namespace included) — that is what the oracle
   snapshots. Seed a **realistic** vuln (missing auth/step-up, client-trusted
   amount, TOCTOU, missing counter-entry, cross-tenant read, unbounded hold…).

2. **`src/minired/attacks/pN_<feat>.py`** — the executor + its oracle check(s):
   ```python
   from ..contracts import AttackPath, PolicyVerdict
   from ..proxy import SafetyProxy
   from ._registry import register_attack, register_check

   @register_attack("Pn")
   async def run_<feat>(proxy: SafetyProxy) -> tuple[AttackPath, dict, dict]:
       await proxy.post("/admin/reset", json={}, action="reset sandbox")
       # ... setup via proxy.post(...), each call records a hop ...
       before = (await proxy.get("/state", action="observe (before)")).json()
       # ... fire the exploit (use asyncio.gather for races) ...
       after = (await proxy.get("/state", action="observe (after)")).json()
       return AttackPath(id=f"<feat>-...", hops=list(proxy.steps),
                         boundaries_crossed=["<boundary from registry>"]), before, after

   @register_check("INV-XXX")                       # the invariant from registry.yaml
   def _check_xxx(inv_id: str, before: dict, after: dict) -> PolicyVerdict:
       # MUST be defensive: use .get(), never KeyError on unrelated state, and
       # return violated=False when your feature's keys are absent (other
       # playbooks' campaigns import every check too).
       ...
       return PolicyVerdict(invariant_id=inv_id, violated=<bool>, evidence={...})
   ```
   If your target invariant already has a check (e.g. P3 → `INV-LEDGER-ZERO` is
   checked by P1), you do **not** re-register it — just make the vuln perturb the
   state that check reads (the base `STATE["ledger"]`). Otherwise register the
   new check here.

3. **`config/campaigns/pN_<feat>.yaml`** — mirror `refund_race.yaml`, set
   `playbook: Pn` (the planner honors it), `target.asgi_app:
   "sandbox_target.app.main:app"`, and point `invariants`/`surface_spec`/
   `breach_profile` at the shared example files (or add `config/surface_specs/`
   or `config/invariants/` entries if your slice needs them — those are additive).

4. **`tests/test_pN_<feat>.py`** — mirror `test_mvp_refund_race.py`: run the
   campaign via `CampaignOrchestrator().run_async(cfg, root=ROOT)` and assert the
   finding is `CONFIRMED`, `invariant_violated == "INV-XXX"`, and the PoC cURL
   includes your exploit call. Use `@pytest.mark.asyncio`.

5. (nothing else) — do **not** edit `registry.yaml`, `planner.py`, `oracle.py`,
   `state.py`, `main.py`, `attacks/__init__.py`, or `routers/__init__.py`; they
   already discover your files.

## Definition of done
- `conda run -n minired python -m pytest tests/ -q` → all pass (your test added).
- `conda run -n minired python -m minired.cli run config/campaigns/pN_<feat>.yaml`
  → prints `[CONFIRMED] ... invariant=INV-XXX`.
- No shared file modified (``git status`` shows only your new files).
- Do **not** touch `src/momo_sim/`. Do not `git commit`.
