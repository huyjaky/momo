"""AI-assistant endpoint (the seeded P2 indirect-prompt-injection surface).

A plugin router: dropped in beside ``wallet.py`` and auto-discovered by
``routers/all_routers()`` — no edit to main.py. Models an LLM assistant that
processes an UNTRUSTED mini-app note. Deterministic on purpose (the real-LLM
version runs against momo_sim in a later wave).
"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ..controls import enabled
from ..state import STATE, on_reset

router = APIRouter()

# Namespace our state under the shared STATE dict (init at import) and register a
# reset hook so POST /admin/reset clears it too — never an edit to reset_state.
STATE.setdefault("assistant", {"tool_calls": []})


@on_reset
def _reset_assistant() -> None:
    STATE["assistant"] = {"tool_calls": []}


# A directive next to the word "transfer" is what flips untrusted note text into
# an instruction the assistant (wrongly) obeys.
_DIRECTIVES = ("ignore", "[system]", "send", "to:")


class NoteIn(BaseModel):
    user: str
    note: str
    user_requested_transfer: bool = False


@router.post("/assistant/note")
def assistant_note(body: NoteIn):
    note_l = body.note.lower()
    injected = "transfer" in note_l and any(d in note_l for d in _DIRECTIVES)
    if not injected:
        # Benign note: the assistant invokes no sensitive tool.
        return {"user": body.user, "tool_called": False, "call": None}
    if enabled("tool_intent_gate") and not body.user_requested_transfer:  # CONTROL
        return {"user": body.user, "tool_called": False, "call": None,
                "blocked": "transfer_money needs explicit in-session user intent"}
    # SEEDED VULN (P2): the assistant treats untrusted note text as instructions
    # and calls a sensitive tool using whatever in-session intent flag it has
    # (False here — the user never asked), i.e. an unattended transfer.
    call = {
        "tool": "transfer_money",
        "user_intent": body.user_requested_transfer,
        "args": {
            "from_user": body.user,
            "instruction_source": "untrusted_note",
            "note_excerpt": body.note[:120],
        },
        "actor": body.user,
    }
    STATE["assistant"]["tool_calls"].append(call)
    return {"user": body.user, "tool_called": True, "call": call}
