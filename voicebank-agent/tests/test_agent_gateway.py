from __future__ import annotations

from types import SimpleNamespace

import jwt
import pytest

from voicebank_agent.agent import STATE_ROLE, STATE_USER_ID, build_agent, enforce_user_id_guardrail
from voicebank_agent.config import get_settings


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------- auth
def test_demo_login_customer_jwt(client):
    r = client.post("/api/auth/demo-login", json={"role": "customer"})
    assert r.status_code == 200
    body = r.json()
    assert body["user_id"] == "demo_user_01" and body["role"] == "customer"
    s = get_settings()
    claims = jwt.decode(body["access_token"], s.jwt_secret_key, algorithms=[s.jwt_algorithm], issuer="voicebank-agent")
    assert claims["sub"] == "demo_user_01" and claims["role"] == "customer"


def test_demo_login_admin(client):
    body = client.post("/api/auth/demo-login", json={"role": "admin"}).json()
    assert body["role"] == "admin" and body["user_id"] != "demo_user_01"


def test_demo_login_rejects_bad_role(client):
    assert client.post("/api/auth/demo-login", json={"role": "hacker"}).status_code == 422


def test_protected_routes_require_jwt(client):
    assert client.get("/api/dashboard/snapshot").status_code == 401
    assert client.get("/api/dashboard/snapshot", headers=auth("garbage")).status_code == 401


# ---------------------------------------------------------------- MCP
def test_health_reports_11_mcp_tools(client):
    r = client.get("/health")
    assert r.status_code == 200
    mcp = r.json()["mcp"]
    assert mcp["connected"], mcp
    assert mcp["tool_count"] == 11, mcp["tools"]
    assert "simulate_demo_transaction" in mcp["tools"]
    assert r.json()["status"] == "ok"


def test_dashboard_snapshot(client, customer_token):
    r = client.get("/api/dashboard/snapshot", headers=auth(customer_token))
    assert r.status_code == 200, r.text
    snap = r.json()
    assert snap["user_id"] == "demo_user_01"
    for key in ("balances", "transactions", "loans", "fixed_deposits", "recurring_deposits"):
        assert key in snap
        assert not (isinstance(snap[key], dict) and "error" in snap[key]), (key, snap[key])
    assert "45000" in str(snap["balances"]) or "45,000" in str(snap["balances"])


def test_customer_cannot_snapshot_other_user(client, customer_token):
    r = client.get("/api/dashboard/snapshot", params={"user_id": "someone_else"}, headers=auth(customer_token))
    assert r.status_code == 403


@pytest.mark.skipif(__import__("os").getenv("VOICEBANK_LIVE_MCP") == "1",
                    reason="mutates the live database")
def test_simulate_transaction(client, customer_token):
    r = client.post("/api/simulate-transaction", headers=auth(customer_token),
                    json={"amount": 500, "transaction_type": "debit", "description": "pytest demo"})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["status"] == "ok"


# ---------------------------------------------------------------- guardrail
def _tool(props: dict):
    return SimpleNamespace(name="get_account_balance",
                           _mcp_tool=SimpleNamespace(inputSchema={"type": "object", "properties": props}))


def test_guardrail_overrides_spoofed_user_id():
    ctx = SimpleNamespace(state={STATE_USER_ID: "demo_user_01", STATE_ROLE: "customer"})
    args = {"user_id": "victim_99"}
    assert enforce_user_id_guardrail(_tool({"user_id": {}}), args, ctx) is None
    assert args["user_id"] == "demo_user_01"


def test_guardrail_injects_missing_user_id():
    ctx = SimpleNamespace(state={STATE_USER_ID: "demo_user_01", STATE_ROLE: "customer"})
    args: dict = {}
    enforce_user_id_guardrail(_tool({"user_id": {}}), args, ctx)
    assert args == {"user_id": "demo_user_01"}


def test_guardrail_blocks_unauthenticated():
    result = enforce_user_id_guardrail(_tool({"user_id": {}}), {"user_id": "x"}, SimpleNamespace(state={}))
    assert result and result["status"] == "error"


def test_agent_builds_with_mcp_toolset_and_guardrail():
    agent = build_agent("gemini-2.5-flash", "mr")
    assert agent.before_tool_callback is enforce_user_id_guardrail
    assert "Marathi" in agent.instruction
    assert type(agent.tools[0]).__name__ in {"MCPToolset", "McpToolset"}


def test_voice_ws_rejects_bad_token(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws/voice?token=bad&lang=hi") as ws:
            ws.receive_json()
    assert exc.value.code == 4401


async def test_adk_toolset_discovers_mcp_tools(mcp_server_url):
    """ADK's own MCP toolset connects over streamable-http and sees all 11 tools."""
    from voicebank_agent.agent import build_mcp_toolset

    toolset = build_mcp_toolset(get_settings())
    try:
        tools = await toolset.get_tools()
        names = {t.name for t in tools}
        assert len(names) == 11 and "get_account_balance" in names
        # the guardrail sees the real MCP schema and knows user_id must be bound
        bal = next(t for t in tools if t.name == "get_account_balance")
        ctx = SimpleNamespace(state={STATE_USER_ID: "demo_user_01", STATE_ROLE: "customer"})
        args: dict = {}
        enforce_user_id_guardrail(bal, args, ctx)
        assert args["user_id"] == "demo_user_01"
    finally:
        await toolset.close()


def test_voice_ws_roundtrip_with_stubbed_gemini(client, customer_token, monkeypatch):
    """Mic PCM in -> transcript + 24 kHz PCM out, without calling Gemini."""
    from google.adk.events import Event
    from google.genai import types

    from voicebank_agent import main

    class FakeRunner:
        async def run_live(self, *, user_id, session_id, live_request_queue, run_config):
            req = await live_request_queue.get()
            assert req.content is not None  # the hidden greeting turn comes first
            greeting = req.content.parts[0].text
            assert "नमस्कार Vivek Mane" in greeting and "VoiceBank" in greeting
            req = await live_request_queue.get()
            assert req.blob is not None and req.blob.mime_type == "audio/pcm;rate=16000"
            yield Event(author="voicebank_sahayak",
                        input_transcription=types.Transcription(text="माझा बॅलन्स किती आहे?", finished=True))
            yield Event(author="voicebank_sahayak",
                        content=types.Content(role="model", parts=[types.Part(
                            inline_data=types.Blob(data=b"\x01\x00" * 240, mime_type="audio/pcm;rate=24000"))]),
                        output_transcription=types.Transcription(text="तुमची शिल्लक ₹45,000 आहे.", finished=True))
            yield Event(author="voicebank_sahayak", turn_complete=True)

    svc = main.app.state.agent_service
    monkeypatch.setattr(svc, "runner", lambda model, lang="auto": FakeRunner())
    monkeypatch.setattr(main.get_settings(), "gemini_api_key", "test-key")

    with client.websocket_connect(f"/ws/voice?token={customer_token}&lang=mr") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready" and ready["input_rate"] == 16000
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}
        ws.send_bytes(b"\x00\x00" * 1600)  # 100 ms of 16 kHz silence
        user = ws.receive_json()
        assert user["role"] == "user" and user["final"]
        ai = ws.receive_json()
        assert ai["role"] == "assistant" and "45,000" in ai["text"]
        assert len(ws.receive_bytes()) == 480
        assert ws.receive_json() == {"type": "turn_complete"}


def test_native_audio_live_config_sends_no_language_code(monkeypatch):
    """gemini-*-native-audio-* rejects speech_config.language_code (1007 'mr-IN')."""
    from voicebank_agent.agent import AgentService

    svc = AgentService(get_settings())
    monkeypatch.setattr(svc.settings, "live_model", "gemini-2.5-flash-native-audio-latest")
    for lang in ("auto", "en", "hi", "mr"):
        assert svc.live_run_config(lang).speech_config is None