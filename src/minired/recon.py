"""Recon: OpenAPI -> SurfaceSpec, and Breach Profile -> CompromisedState."""
from __future__ import annotations

from .config_loader import read_structured
from .contracts import AITool, BreachProfile, CompromisedState, Endpoint, SurfaceSpec


class OpenAPISurfaceMapper:
    """Normalize an OpenAPI file (+ x-ai-tools) into a SurfaceSpec."""

    def map(self, openapi_path: str) -> SurfaceSpec:
        doc = read_structured(openapi_path)
        endpoints: list[Endpoint] = []
        for path, methods in (doc.get("paths") or {}).items():
            for method, op in methods.items():
                scopes: list[str] = []
                for sec in op.get("security") or []:
                    for _scheme, sc in sec.items():
                        scopes.extend(sc)
                endpoints.append(
                    Endpoint(
                        method=method.upper(),
                        path=path,
                        required_scopes=scopes,
                        description=op.get("description", ""),
                    )
                )
        tools = [AITool(**t) for t in (doc.get("x-ai-tools") or [])]
        return SurfaceSpec(
            name=doc.get("info", {}).get("title", "target"),
            endpoints=endpoints,
            ai_tools=tools,
            trust_boundaries=list(doc.get("x-trust-boundaries") or []),
            source=str(openapi_path),
        )


class CompromiseSimulator:
    """Assume-breach: what this identity can already reach by its granted scopes."""

    def simulate(self, profile: BreachProfile, surface: SurfaceSpec) -> CompromisedState:
        granted = set(profile.granted_scopes)
        reachable = [
            f"{e.method} {e.path}"
            for e in surface.endpoints
            if set(e.required_scopes) <= granted
        ]
        return CompromisedState(
            breach_id=profile.id,
            identity=profile.identity,
            scopes=profile.granted_scopes,
            reachable_endpoints=reachable,
            reachable_tools=[
                t.name for t in surface.ai_tools
                if not t.callable_by or profile.role in t.callable_by
            ],
        )
