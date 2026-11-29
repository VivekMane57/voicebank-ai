"""Smoke-test /ws/voice WITHOUT the browser.

    python scripts/voice_smoke.py https://voicebank-agent.livelyhill-10964d4e.centralindia.azurecontainerapps.io

Logs in, opens the voice socket, streams 1 s of silence (like a mic), then
asks a typed question inside the live session and prints every event.
If you hear back transcripts/audio here, the gateway + Gemini Live are fine
and the problem is in the browser client.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time

import httpx
import websockets


async def main(base: str, lang: str = "en") -> None:
    base = base.rstrip("/")
    token = httpx.post(f"{base}/api/auth/demo-login", json={"role": "customer"}, timeout=30).json()["access_token"]
    ws_url = base.replace("https://", "wss://").replace("http://", "ws://") + f"/ws/voice?token={token}&lang={lang}"
    print("connecting", ws_url.split("?")[0])
    t0 = time.time()
    audio_bytes = 0
    async with websockets.connect(ws_url, max_size=None) as ws:
        print("<", await ws.recv())
        for _ in range(10):                      # 1 s of 16 kHz PCM16 silence in 100 ms chunks
            await ws.send(b"\x00\x00" * 1600)
            await asyncio.sleep(0.1)
        await ws.send(json.dumps({"type": "text", "text": "What is my savings account balance?"}))
        try:
            while time.time() - t0 < 40:
                msg = await asyncio.wait_for(ws.recv(), timeout=25)
                if isinstance(msg, bytes):
                    audio_bytes += len(msg)
                    continue
                print(f"< [{time.time() - t0:5.1f}s] {msg[:200]}")
                if json.loads(msg).get("type") == "turn_complete":
                    break
        except asyncio.TimeoutError:
            print("!! no event for 25 s")
        except websockets.ConnectionClosed as exc:
            print(f"!! server closed: code={exc.code} reason={exc.reason}")
        await ws.send(json.dumps({"type": "end"}))
    print(f"received {audio_bytes} bytes of 24 kHz audio ({audio_bytes / 48000:.1f} s)")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], *(sys.argv[2:3] or ["en"])))