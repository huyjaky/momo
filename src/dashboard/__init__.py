"""MiniRed dashboard — a self-hosted web UI that runs real campaigns.

Thin FastAPI layer over the existing :class:`minired.orchestrator.CampaignOrchestrator`.
No engine logic lives here: the dashboard only discovers campaigns, runs them, and
renders the deterministic findings the engine produces.
"""
