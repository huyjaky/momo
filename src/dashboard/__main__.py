"""``python -m dashboard`` — serve the MiniRed campaign dashboard.

Binds 127.0.0.1 only (local tool); port from ``MINIRED_DASHBOARD_PORT`` (default 8050).
"""
from __future__ import annotations

import os

import uvicorn

from .app import app


def main() -> None:
    port = int(os.getenv("MINIRED_DASHBOARD_PORT", "8050"))
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
