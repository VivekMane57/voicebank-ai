"""VoiceBank Agent Gateway - FastAPI entrypoint.

WebSocket protocol (/ws/voice?token=<JWT>&lang=<auto|mr|hi|en>)
  client -> server
    binary frame               : raw PCM16 LE mono @ 16 kHz (mic audio)
    {"type":"text","text":..}  : typed message into the live session
    {"type":"end"}             : close the session
    {"type":"ping"}            : keepalive (server answers {"type":"pong"})
  server -> client
    binary frame               : raw PCM16 LE mono @ 24 kHz (assistant voice)
    {"type":"ready", ...}
    {"type":"transcript","role":"user"|"assistant","text":..,"final":bool}
    {"type":"tool_call","name":..,"args":{..}}
    {"type":"tool_result","name":..,"response":{..}}
    {"type":"turn_complete"} | {"type":"interrupted"} | {"type":"error","message":..}
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import sys
from array import array
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from google.adk.agents import LiveRequestQueue
from google.genai import types
from pydantic import BaseModel, Field

from . import mcp_client
from .agent import AgentService
from .auth import Principal, decode_access_token, get_current_principal
from .auth import router as auth_router
from .config import get_settings

log = logging.getLogger("voicebank_agent")

# Tool names on the VoiceBank MCP server used for the dashboard snapshot.
# Missing tools don't fail the snapshot; they come back as {"error": ...} per section.
SNAPSHOT_TOOLS: dict[str, str] = {
    "balances": "get_account_balance",
    "transactions": "get_recent_transactions",
    "loans": "get_loan_details",
    "fixed_deposits": "get_fd_details",
    "recurring_deposits": "get_rd_details",
}
# The customer's accounts, shown in the dashboard's account switcher.
# account_type is only sent to tools that declare it (see mcp_client.OPTIONAL_ARGS).
ACCOUNT_TYPES = ("savings", "current")
# Snapshot sections that follow the selected account.
PER_ACCOUNT = {"balances", "transactions"}
SIMULATE_TOOL = "simulate_demo_transaction"


class Endpointer:
    """Spots 'customer spoke, then paused' in the mic stream (PCM16 @ 16 kHz).

    Gemini's own voice-activity detection sometimes never decides the customer has
    finished, and then it never answers. When this sees speech followed by
    ``silence_ms`` of quiet, the gateway sends Gemini ``audio_stream_end``, which makes
    Gemini process the speech it has buffered and reply. The noise floor adapts, so
    a fan or background hum doesn't count as speech.
    """

    def __init__(self, silence_ms: int = 900, min_speech_ms: int = 200, min_peak: int = 1200) -> None:
        self.silence_ms, self.min_speech_ms, self.min_peak = silence_ms, min_speech_ms, min_peak
        self.noise: float | None = None
        self.speech_ms = 0.0
        self.quiet_ms = 0.0

    def feed(self, pcm: bytes) -> bool:
        """Returns True once, at the moment an utterance ends."""
        if len(pcm) < 2:
            return False
        samples = array("h")
        samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
        if sys.byteorder == "big":
            samples.byteswap()
        peak = max(max(samples), -min(samples))
        ms = len(samples) / 16.0
        if self.noise is None:
            self.noise = float(min(peak, 300))  # customer may start talking at once
        elif peak < self.noise:
            self.noise = float(peak)
        else:
            self.noise = self.noise * 0.995 + peak * 0.005
        if peak > max(self.min_peak, self.noise * 3):
            self.speech_ms += ms
            self.quiet_ms = 0.0
            return False
        if self.speech_ms < self.min_speech_ms:
            self.speech_ms = 0.0  # a click or short noise, not speech
            return False
        self.quiet_ms += ms
        if self.quiet_ms >= self.silence_ms:
            self.speech_ms = self.quiet_ms = 0.0
            return True
        return False


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logging.basicConfig(level=settings.log_level.upper())
    app.state.agent_service = AgentService(settings)
    log.info("VoiceBank gateway up. MCP=%s", settings.mcp_server_url)
    yield


settings = get_settings()
app = FastAPI(title="VoiceBank Agent Gateway", version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials="*" not in settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)


def _target_user(principal: Principal, user_id: str | None) -> str:
    if user_id and user_id != principal.user_id:
        if principal.role != "admin":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Customers can only access their own account")
        return user_id
    return principal.user_id


# ---------------------------------------------------------------- health
@app.get("/health")
async def health() -> dict[str, Any]:
    s = get_settings()
    mcp = await mcp_client.health_check()
    return {
        "status": "ok" if mcp["connected"] and mcp.get("all_tools_present") else "degraded",
        "service": "voicebank-agent",
        "gemini_configured": s.gemini_configured,
        "text_model": s.text_model,
        "live_model": s.live_model,
        "mcp": mcp,
    }


# ---------------------------------------------------------------- admin
@app.get("/api/admin/customers")
async def admin_customers(principal: Principal = Depends(get_current_principal)) -> dict[str, Any]:
    """Customers a bank admin can open. Customers get 403.

    Demo list from ADMIN_CUSTOMERS="user_id:Name,user_id:Name" (defaults to the demo customer).
    A real bank would read this from its customer database.
    """
    if principal.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin only")
    return {"customers": [{"user_id": uid, "name": name} for uid, name in customer_directory().items()]}


def customer_directory() -> dict[str, str]:
    """user_id -> customer name, from ADMIN_CUSTOMERS="user_id:Name,user_id:Name"."""
    s = get_settings()
    default = f"{s.demo_customer_user_id}:Vivek Mane,demo_user_02:Vaishnavi Powar"
    out: dict[str, str] = {}
    for item in os.getenv("ADMIN_CUSTOMERS", default).split(","):
        uid, _, name = item.strip().partition(":")
        if uid.strip():
            out[uid.strip()] = name.strip() or uid.strip()
    return out


GREETINGS = {
    "en": "Namaste {name}! I'm VoiceBank Sahayak. How can I help you today?",
    "hi": "नमस्ते {name}! मैं VoiceBank सहायक हूँ। बताइए, मैं आपकी क्या मदद कर सकती हूँ?",
    "mr": "नमस्कार {name}! मी VoiceBank सहायक. सांगा, मी तुमची काय मदत करू शकते?",
}


def greeting_prompt(name: str, lang: str, account: str) -> str:
    """Hidden first turn: makes Gemini speak the welcome as soon as the mic opens."""
    line = GREETINGS.get(lang, GREETINGS["hi"]).format(name=name).replace("  ", " ").replace(" !", "!")
    return (
        "[Session started. The customer has just opened the voice assistant and has not spoken yet. "
        f"They are looking at their {account} account on screen. "
        f'Greet them now by saying exactly: "{line}" Then stop and wait for their question. '
        "Do not call any tool for this greeting.]"
    )


# ---------------------------------------------------------------- dashboard
@app.get("/api/dashboard/snapshot")
async def dashboard_snapshot(
    user_id: str | None = Query(default=None, description="Admin only: inspect another customer"),
    account: str = Query(default="savings", pattern="^(savings|current)$"),
    principal: Principal = Depends(get_current_principal),
) -> dict[str, Any]:
    uid = _target_user(principal, user_id)
    calls: dict[str, tuple[str, dict[str, Any]]] = {}
    for key, tool in SNAPSHOT_TOOLS.items():
        args: dict[str, Any] = {"user_id": uid}
        if key in PER_ACCOUNT:
            args["account_type"] = account
        calls[key] = (tool, args)
    for acc in ACCOUNT_TYPES:  # every account's balance, for the switcher
        calls[f"account_{acc}"] = (SNAPSHOT_TOOLS["balances"], {"user_id": uid, "account_type": acc})
    try:
        data = await mcp_client.call_tools(calls)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"MCP server unreachable: {exc}") from exc
    accounts = {acc: data.pop(f"account_{acc}") for acc in ACCOUNT_TYPES}
    return {"user_id": uid, "account": account, "accounts": accounts,
            "source": get_settings().mcp_server_url, **data}


class SimulateRequest(BaseModel):
    amount: float = Field(gt=0, description="Amount in INR")
    transaction_type: str = Field(default="debit", pattern="^(debit|credit)$")
    description: str = "Demo Voice Simulator Transfer"
    account_type: str = Field(default="savings", pattern="^(savings|current)$")
    user_id: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict, description="Passed through to the MCP tool")


@app.post("/api/simulate-transaction")
async def simulate_transaction(
    body: SimulateRequest, principal: Principal = Depends(get_current_principal)
) -> dict[str, Any]:
    uid = _target_user(principal, body.user_id)
    args = {
        "user_id": uid,
        "txn_type": body.transaction_type,
        "amount": body.amount,
        "description": body.description,
        "account_type": body.account_type,
        **body.extra,
    }
    try:
        result = await mcp_client.call_tool(SIMULATE_TOOL, args)
    except mcp_client.MCPError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"MCP server unreachable: {exc}") from exc
    return {"user_id": uid, "result": result}


# ---------------------------------------------------------------- text chat
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None


@app.post("/api/chat")
async def chat(body: ChatRequest, principal: Principal = Depends(get_current_principal)) -> dict[str, Any]:
    if not get_settings().gemini_configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "GEMINI_API_KEY is not configured")
    svc: AgentService = app.state.agent_service
    try:
        return await svc.chat(principal.user_id, principal.role, body.message, body.session_id)
    except Exception as exc:  # noqa: BLE001
        log.exception("chat failed")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Agent error: {exc}") from exc


# ---------------------------------------------------------------- live voice
@app.websocket("/ws/voice")
async def ws_voice(
    websocket: WebSocket,
    token: str = Query(...),
    lang: str = Query(default="auto"),
    account: str = Query(default="savings"),
):
    try:
        principal = decode_access_token(token)
    except HTTPException:
        await websocket.close(code=4401, reason="Invalid or expired token")
        return
    if lang not in {"auto", "en", "hi", "mr"}:
        lang = "auto"
    if account not in {"savings", "current"}:
        account = "savings"
    await websocket.accept()

    s = get_settings()
    if not s.gemini_configured:
        await websocket.send_json({"type": "error", "message": "GEMINI_API_KEY is not configured"})
        await websocket.close(code=1011)
        return

    svc: AgentService = app.state.agent_service
    runner = svc.runner(s.live_model, lang)
    session = await svc.ensure_session(principal.user_id, principal.role, None, lang)
    queue = LiveRequestQueue()
    await websocket.send_json(
        {
            "type": "ready",
            "session_id": session.id,
            "user_id": principal.user_id,
            "lang": lang,
            "input_rate": 16000,
            "output_rate": 24000,
        }
    )

    sid = session.id[:8]
    stats = {"audio_frames": 0, "audio_bytes": 0, "events_out": 0, "turns_flushed": 0, "replies": 0}
    log.info("[voice %s] session opened user=%s lang=%s account=%s model=%s",
             sid, principal.user_id, lang, account, s.live_model)
    if os.getenv("VOICE_GREETING", "1") != "0":
        name = customer_directory().get(principal.user_id, "") if principal.role != "admin" else ""
        queue.send_content(types.Content(role="user", parts=[types.Part(text=greeting_prompt(name, lang, account))]))
    endpointer = (
        Endpointer(silence_ms=int(os.getenv("VOICE_ENDPOINT_SILENCE_MS", "900")))
        if os.getenv("VOICE_SERVER_ENDPOINTING", "1") != "0" else None
    )

    async def upstream() -> str:
        """Browser -> Gemini. Returns WHY the browser side ended."""
        while True:
            msg = await websocket.receive()
            if msg["type"] == "websocket.disconnect":
                return f"browser closed the socket (code={msg.get('code')}, reason={msg.get('reason') or '-'})"
            if msg.get("bytes"):
                stats["audio_frames"] += 1
                stats["audio_bytes"] += len(msg["bytes"])
                if stats["audio_frames"] == 1:
                    log.info("[voice %s] first mic frame: %d bytes", sid, len(msg["bytes"]))
                queue.send_realtime(types.Blob(data=msg["bytes"], mime_type="audio/pcm;rate=16000"))
                if endpointer and endpointer.feed(msg["bytes"]):
                    stats["turns_flushed"] += 1
                    log.info("[voice %s] customer paused -> audio_stream_end (turn %d)", sid, stats["turns_flushed"])
                    queue.send_audio_stream_end()
            elif msg.get("text"):
                try:
                    data = json.loads(msg["text"])
                except json.JSONDecodeError:
                    log.warning("[voice %s] ignored non-JSON text frame: %.80s", sid, msg["text"])
                    continue
                kind = data.get("type")
                if kind == "end":
                    return "browser sent {\"type\":\"end\"}"
                if kind == "ping":
                    await websocket.send_json({"type": "pong"})
                elif kind == "text" and data.get("text"):
                    queue.send_content(types.Content(role="user", parts=[types.Part(text=data["text"])]))
                elif kind == "audio" and data.get("data"):  # base64 fallback
                    stats["audio_frames"] += 1
                    queue.send_realtime(
                        types.Blob(data=base64.b64decode(data["data"]), mime_type="audio/pcm;rate=16000")
                    )
                else:
                    log.info("[voice %s] ignored client message type=%r", sid, kind)

    async def downstream() -> str:
        """Gemini -> browser. Returns WHY the model side ended."""
        async for event in runner.run_live(
            user_id=principal.user_id,
            session_id=session.id,
            live_request_queue=queue,
            run_config=svc.live_run_config(lang),
        ):
            stats["events_out"] += 1
            if stats["events_out"] == 1:
                log.info("[voice %s] first event from Gemini Live", sid)
            if event.error_code or event.error_message:
                await websocket.send_json({"type": "error", "message": f"{event.error_code}: {event.error_message}"})
            if event.input_transcription and event.input_transcription.text:
                log.info("[voice %s] heard: %.120s", sid, event.input_transcription.text)
                await websocket.send_json({"type": "transcript", "role": "user",
                                           "text": event.input_transcription.text,
                                           "final": bool(event.input_transcription.finished)})
            if event.output_transcription and event.output_transcription.text:
                if event.output_transcription.finished or stats["replies"] == 0:
                    log.info("[voice %s] said: %.120s", sid, event.output_transcription.text)
                stats["replies"] += 1
                await websocket.send_json({"type": "transcript", "role": "assistant",
                                           "text": event.output_transcription.text,
                                           "final": bool(event.output_transcription.finished)})
            for fc in event.get_function_calls() or []:
                await websocket.send_json({"type": "tool_call", "name": fc.name, "args": dict(fc.args or {})})
            for fr in event.get_function_responses() or []:
                await websocket.send_json({"type": "tool_result", "name": fr.name,
                                           "response": _jsonable(fr.response)})
            if event.content and event.content.parts:
                for part in event.content.parts:
                    blob = part.inline_data
                    if blob and blob.data and (blob.mime_type or "").startswith("audio/pcm"):
                        await websocket.send_bytes(blob.data)
            if event.interrupted:
                await websocket.send_json({"type": "interrupted"})
            if event.turn_complete:
                await websocket.send_json({"type": "turn_complete"})
        return "Gemini Live stream ended"

    up = asyncio.create_task(upstream(), name="voice-upstream")
    down = asyncio.create_task(downstream(), name="voice-downstream")
    reason = "unknown"
    try:
        done, _ = await asyncio.wait({up, down}, return_when=asyncio.FIRST_COMPLETED)
        task = done.pop()
        side = "browser" if task is up else "gemini"
        exc = task.exception()
        if exc is None:
            reason = task.result()
        elif isinstance(exc, WebSocketDisconnect):
            reason = f"browser disconnected (code={exc.code})"
        else:
            reason = f"{side} side raised {type(exc).__name__}: {exc}"
            log.error("[voice %s] %s", sid, reason, exc_info=exc)
            try:
                await websocket.send_json({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
            except Exception:  # noqa: BLE001
                pass
    finally:
        queue.close()
        for t in (up, down):
            t.cancel()
        log.info("[voice %s] session closed: %s | mic_frames=%d mic_bytes=%d gemini_events=%d "
                 "turns_flushed=%d reply_chunks=%d",
                 sid, reason, stats["audio_frames"], stats["audio_bytes"], stats["events_out"],
                 stats["turns_flushed"], stats["replies"])
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass


def _jsonable(obj: Any) -> Any:
    try:
        json.dumps(obj)
        return obj
    except TypeError:
        return json.loads(json.dumps(obj, default=str))


def run() -> None:
    import uvicorn

    uvicorn.run("voicebank_agent.main:app", host="0.0.0.0", port=get_settings().port)