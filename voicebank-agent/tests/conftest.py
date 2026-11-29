from __future__ import annotations

import os
import socket
import threading
import time

import pytest

LIVE = os.getenv("VOICEBANK_LIVE_MCP") == "1"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session", autouse=True)
def mcp_server_url():
    """Live Azure MCP when VOICEBANK_LIVE_MCP=1, otherwise a local 11-tool MCP server."""
    if LIVE:
        from voicebank_agent.config import get_settings

        get_settings.cache_clear()
        yield get_settings().mcp_server_url
        return

    import uvicorn

    from tests.fake_mcp_server import asgi_app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(asgi_app(), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started, "fake MCP server failed to start"

    url = f"http://127.0.0.1:{port}/mcp"
    os.environ["MCP_SERVER_URL"] = url
    from voicebank_agent.config import get_settings

    get_settings.cache_clear()
    yield url
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="session")
def client(mcp_server_url):
    from fastapi.testclient import TestClient

    from voicebank_agent.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def customer_token(client) -> str:
    return client.post("/api/auth/demo-login", json={"role": "customer"}).json()["access_token"]