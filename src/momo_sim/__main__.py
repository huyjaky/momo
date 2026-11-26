"""``python -m momo_sim`` — run the synthetic target continuously.

Serves the FastAPI app on ``MOMO_SIM_PORT`` (default 8008); the traffic
generator auto-starts via the app's lifespan, so data flows the moment it boots.
"""
from __future__ import annotations

import os

import uvicorn

from .app import app


def main() -> None:
    port = int(os.getenv("MOMO_SIM_PORT", "8008"))
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
