"""Mermaid views of a run, drawn ONLY from the gateway's recorded spans.

* :func:`sequence` — Attacker -> API Gateway -> microservice -> datastore, one shaded block
  per hop/playbook (red = oracle-verified breach, green = blocked by a control).
* :func:`topology` — the service map with every service coloured by what reached it.

Nothing here is inferred: a message appears only if the gateway forwarded that request.
The datastore arrow is the one assumption — a 2xx POST is drawn as a ``write`` and a 2xx
GET as a ``read`` of that service's own namespaced state.
"""
from __future__ import annotations

import re
from typing import Iterable, Sequence

from sandbox_target.app import services as svc_mod

VERIFIED, BLOCKED = "verified", "blocked"
# Console signal palette (web/app/globals.css): sig-red = still broken, sig-green = held.
_SHADE = {VERIFIED: "rgba(242,85,99,0.09)", BLOCKED: "rgba(55,208,143,0.09)"}


def _id(name: str) -> str:
    return re.sub(r"\W", "_", name)


def _txt(s: str) -> str:
    # ';' and '#' end/escape a Mermaid statement; keep labels plain.
    return re.sub(r"[;#]", " ", s)


Group = tuple[str, str, Sequence[dict]]   # (label, VERIFIED|BLOCKED, span dicts)


def sequence(groups: Iterable[Group], actor: str = "Attacker", unreachable: Sequence[str] = ()) -> str:
    groups = list(groups)
    lines = ["sequenceDiagram", "  autonumber", f"  actor ATK as {_txt(actor)}",
             "  participant GW as API Gateway"]
    seen: dict[str, str] = {}
    for _, _, sp in groups:
        for s in sp:
            seen.setdefault(s["service"], s["store"])
    for name, store in seen.items():
        lines += [f"  participant {_id(name)} as {name}", f"  participant {_id(name)}_db as {store}"]
    for label, status, sp in groups:
        lines.append(f"  rect {_SHADE.get(status, _SHADE[BLOCKED])}")
        lines.append(f"  Note over ATK,GW: {_txt(label)}")
        if not sp:
            lines.append("  Note over ATK: no request reached a service")
        for s in sp:
            sid, ok = _id(s["service"]), s["status"] < 400
            lines.append(f"  ATK->>GW: {s['method']} {_txt(s['path'])}")
            lines.append(f"  GW->>{sid}: forward")
            if ok and s["method"] in ("POST", "PUT", "PATCH", "DELETE"):
                lines.append(f"  {sid}->>{sid}_db: write")
            elif ok:
                lines.append(f"  {sid}->>{sid}_db: read")
            arrow = "-->>" if ok else "--x"
            lines.append(f"  {sid}{arrow}GW: {s['status']} · {s['ms']:.0f}ms")
            lines.append(f"  GW{arrow}ATK: {s['status']}")
        lines.append("  end")
    if unreachable:
        lines.append(f"  Note over ATK,GW: unreachable (capabilities never obtained): {', '.join(unreachable)}")
    return "\n".join(lines)


def topology(groups: Iterable[Group]) -> str:
    """Service map; an edge label lists the playbooks that reached a service."""
    hit: dict[str, dict] = {}
    for label, status, sp in groups:
        pb = label.split(" ", 1)[0]
        for s in sp:
            h = hit.setdefault(s["service"], {"pbs": [], "status": BLOCKED})
            if pb not in h["pbs"]:
                h["pbs"].append(pb)
            if status == VERIFIED:
                h["status"] = VERIFIED
    lines = ["flowchart LR", "  ATK([Attacker]) --> GW{{API Gateway}}"]
    for t in svc_mod.topology():
        name, sid = t["service"], _id(t["service"])
        h = hit.get(name)
        edge = f"-->|{' '.join(h['pbs'])}|" if h else "-.->"
        lines.append(f"  GW {edge} {sid}[{name}] --- {sid}_db[({t['store']})]")
        lines.append(f"  class {sid} {h['status'] if h else 'idle'}")
        if not h:
            lines.append(f"  class {sid}_db idle")
    lines += [
        "  classDef verified fill:#3a1420,stroke:#f25563,color:#fde2e5,stroke-width:2px",
        "  classDef blocked fill:#0f2e22,stroke:#37d08f,color:#d5f7e7,stroke-width:2px",
        "  classDef idle fill:#191327,stroke:#382e52,color:#7c7496",
    ]
    return "\n".join(lines)


def session_spans(session: str) -> list[dict]:
    return [s.model_dump() for s in svc_mod.spans([session])]
