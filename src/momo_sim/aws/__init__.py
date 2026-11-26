"""Simulated-AWS persistence layer for momo_sim.

In-process boto3 mocks via ``moto`` — NO real cloud, credentials, or network.
A standalone, demonstrable module (decoupled from the live state/app/traffic);
a later wave can wire it into the sandbox target.
"""
