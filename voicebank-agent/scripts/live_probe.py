"""Find WHERE the Gemini Live voice path hangs. Run from the voicebank-agent folder:

    python scripts\\live_probe.py raw        # Gemini Live alone (no ADK, no tools)
    python scripts\\live_probe.py raw-tools  # + one dummy function tool
    python scripts\\live_probe.py adk        # full ADK agent + your MCP tools (same code as Azure)
    python scripts\\live_probe.py bisect     # raw Gemini Live + ADK pieces added one at a time
    python scripts\\live_probe.py adk-debug  # ADK with DEBUG logs (redirect to a file)

Reads GEMINI_API_KEY / LIVE_MODEL / MCP_SERVER_URL from .env.
Each step prints PASS or HANG/FAIL. Stop at the first one that doesn't pass.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import time

from dotenv import load_dotenv

load_dotenv()
TIMEOUT = 25
QUESTION = "What is my savings account balance? Answer in one short sentence."


def _key() -> str:
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
    if not key or key.startswith("REPLACE") or key.startswith("your_"):
        sys.exit("!! Put your real GEMINI_API_KEY in .env first")
    os.environ.pop("GOOGLE_API_KEY", None)  # avoid the 'both keys set' ambiguity
    os.environ["GEMINI_API_KEY"] = key
    return key


async def raw(with_tool: bool, text_via: str) -> bool:
    from google import genai
    from google.genai import types

    model = os.getenv("LIVE_MODEL", "gemini-2.5-flash-native-audio-latest")
    client = genai.Client(api_key=_key())
    tools = None
    if with_tool:
        tools = [types.Tool(function_declarations=[types.FunctionDeclaration(
            name="get_account_balance",
            description="Get the signed-in customer's account balances.",
            parameters_json_schema={"type": "object", "properties": {"user_id": {"type": "string"}}},
        )])]
    config = types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        output_audio_transcription=types.AudioTranscriptionConfig(),
        system_instruction="You are a helpful banking assistant.",
        tools=tools,
    )
    label = f"raw{' + tool' if with_tool else ''} | text sent via {text_via}"
    print(f"\n=== {label} | model={model}")
    t0 = time.time()
    got_audio = 0
    try:
        async with client.aio.live.connect(model=model, config=config) as session:
            print(f"   connected in {time.time() - t0:.1f}s")
            if text_via == "client_content":
                await session.send_client_content(
                    turns=types.Content(role="user", parts=[types.Part(text=QUESTION)]), turn_complete=True)
            else:
                await session.send_realtime_input(text=QUESTION)

            async def read() -> None:
                nonlocal got_audio
                async for msg in session.receive():
                    if msg.tool_call:
                        names = [fc.name for fc in msg.tool_call.function_calls or []]
                        print(f"   [{time.time() - t0:4.1f}s] tool_call {names}")
                        await session.send_tool_response(function_responses=[
                            types.FunctionResponse(id=fc.id, name=fc.name,
                                                   response={"savings_balance_inr": 40500})
                            for fc in msg.tool_call.function_calls or []])
                    sc = msg.server_content
                    if not sc:
                        continue
                    if sc.output_transcription and sc.output_transcription.text:
                        print(f"   [{time.time() - t0:4.1f}s] AI: {sc.output_transcription.text}")
                    if sc.model_turn:
                        got_audio += sum(len(p.inline_data.data) for p in sc.model_turn.parts or []
                                         if p.inline_data and p.inline_data.data)
                    if sc.turn_complete:
                        return

            await asyncio.wait_for(read(), TIMEOUT)
    except asyncio.TimeoutError:
        print(f"   HANG: no turn_complete within {TIMEOUT}s (audio bytes so far: {got_audio})")
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"   FAIL: {type(exc).__name__}: {exc}")
        return False
    print(f"   PASS: {got_audio} bytes of audio in {time.time() - t0:.1f}s")
    return True


async def adk() -> bool:
    _key()
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
    logging.basicConfig(level=logging.INFO, format="   %(levelname)s %(name)s: %(message)s")
    from google.adk.agents import LiveRequestQueue
    from google.genai import types

    from voicebank_agent.agent import AgentService
    from voicebank_agent.config import get_settings

    s = get_settings()
    svc = AgentService(s)
    print(f"\n=== ADK + MCP | model={s.live_model} | mcp={s.mcp_server_url}")
    runner = svc.runner(s.live_model, "en")
    session = await svc.ensure_session("demo_user_01", "customer", None, "en")
    queue = LiveRequestQueue()
    queue.send_content(types.Content(role="user", parts=[types.Part(text=QUESTION)]))
    t0 = time.time()
    audio = 0

    async def read() -> None:
        nonlocal audio
        async for ev in runner.run_live(user_id="demo_user_01", session_id=session.id,
                                        live_request_queue=queue, run_config=svc.live_run_config("en")):
            if ev.error_code or ev.error_message:
                print(f"   [{time.time() - t0:4.1f}s] ERROR {ev.error_code}: {ev.error_message}")
            for fc in ev.get_function_calls() or []:
                print(f"   [{time.time() - t0:4.1f}s] tool_call {fc.name}({dict(fc.args or {})})")
            for fr in ev.get_function_responses() or []:
                print(f"   [{time.time() - t0:4.1f}s] tool_result {fr.name}: {str(fr.response)[:120]}")
            if ev.output_transcription and ev.output_transcription.text:
                print(f"   [{time.time() - t0:4.1f}s] AI: {ev.output_transcription.text}")
            if ev.content and ev.content.parts:
                audio += sum(len(p.inline_data.data) for p in ev.content.parts
                             if p.inline_data and p.inline_data.data)
            if ev.turn_complete:
                return

    try:
        await asyncio.wait_for(read(), TIMEOUT + 15)
    except asyncio.TimeoutError:
        print(f"   HANG: no turn_complete within {TIMEOUT + 15}s (audio bytes: {audio})")
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"   FAIL: {type(exc).__name__}: {exc}")
        return False
    finally:
        queue.close()
    print(f"   PASS: {audio} bytes of audio in {time.time() - t0:.1f}s")
    return True


async def _live_once(label: str, *, instruction: str, decls: list | None, input_tx: bool,
                     text_via: str = "client_content") -> str:
    from google import genai
    from google.genai import types

    model = os.getenv("LIVE_MODEL", "gemini-2.5-flash-native-audio-latest")
    client = genai.Client(api_key=_key())
    config = types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        output_audio_transcription=types.AudioTranscriptionConfig(),
        input_audio_transcription=types.AudioTranscriptionConfig() if input_tx else None,
        system_instruction=types.Content(role="system", parts=[types.Part(text=instruction)]),
        tools=[types.Tool(function_declarations=decls)] if decls else None,
    )
    t0 = time.time()
    phase = "connecting"
    try:
        async with asyncio.timeout(20):
            async with client.aio.live.connect(model=model, config=config) as session:
                phase = "waiting for reply"
                if text_via == "client_content":
                    await session.send_client_content(
                        turns=types.Content(role="user", parts=[types.Part(text=QUESTION)]), turn_complete=True)
                else:
                    await session.send_realtime_input(text=QUESTION)
                async for msg in session.receive():
                    if msg.tool_call:
                        await session.send_tool_response(function_responses=[
                            types.FunctionResponse(id=fc.id, name=fc.name, response={"savings_balance_inr": 40500})
                            for fc in msg.tool_call.function_calls or []])
                    if msg.server_content and msg.server_content.turn_complete:
                        break
        result = f"PASS ({time.time() - t0:.1f}s)"
    except TimeoutError:
        result = f"HANG while {phase}"
    except Exception as exc:  # noqa: BLE001
        result = f"FAIL {type(exc).__name__}: {str(exc)[:200]}"
    print(f"   {label:<58} {result}")
    return result


async def bisect() -> None:
    """Same Gemini Live call as 'raw-tools', adding ADK's real pieces one at a time."""
    _key()
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
    from voicebank_agent.agent import build_instruction, build_mcp_toolset
    from voicebank_agent.config import get_settings

    toolset = build_mcp_toolset(get_settings())
    tools = await toolset.get_tools()
    decls = [t._get_declaration() for t in tools]
    print(f"\n=== bisect | {len(decls)} MCP tools: {', '.join(d.name for d in decls)}")
    bare = [d.model_copy(update={"response": None, "response_json_schema": None}) for d in decls]
    real_prompt = build_instruction("en")
    short = "You are a helpful banking assistant."

    await _live_once("1. short prompt, no tools", instruction=short, decls=None, input_tx=False)
    await _live_once("2. short prompt + 11 MCP tools", instruction=short, decls=decls, input_tx=False)
    await _live_once("3. short prompt + 11 MCP tools (no output schemas)", instruction=short, decls=bare, input_tx=False)
    await _live_once("4. REAL prompt, no tools", instruction=real_prompt, decls=None, input_tx=False)
    await _live_once("5. short prompt, no tools, + input transcription", instruction=short, decls=None, input_tx=True)
    await _live_once("6. REAL prompt + 11 tools + input transcription", instruction=real_prompt, decls=decls, input_tx=True)
    await _live_once("7. same as 6, text via realtime_input", instruction=real_prompt, decls=decls, input_tx=True,
                     text_via="realtime_input")
    for i, d in enumerate(decls):
        if d.response_json_schema or d.response:
            print(f"   note: tool '{d.name}' has an output schema")
            break
    try:
        await asyncio.wait_for(toolset.close(), 5)
    except Exception:  # noqa: BLE001
        pass


async def adk_debug() -> None:
    logging.basicConfig(level=logging.INFO, format="   %(levelname)s %(name)s: %(message)s")
    logging.getLogger("google_adk").setLevel(logging.DEBUG)
    logging.getLogger("google_genai").setLevel(logging.DEBUG)
    await adk()


async def main(mode: str) -> None:
    if mode == "bisect":
        await bisect()
        return
    if mode == "adk-debug":
        await adk_debug()
        return
    if mode == "raw":
        await raw(False, "client_content")
        await raw(False, "realtime_input")
    elif mode == "raw-tools":
        await raw(True, "client_content")
        await raw(True, "realtime_input")
    elif mode == "adk":
        await adk()
    else:
        sys.exit("usage: live_probe.py raw | raw-tools | adk | bisect | adk-debug")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "raw"))