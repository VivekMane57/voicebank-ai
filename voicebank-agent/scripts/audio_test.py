"""Sends computer-generated speech to /ws/voice, so the test does not depend on the mic.

Usage (Windows):  python scripts\\audio_test.py https://<agent-url>
Optional second argument: your own 16 kHz mono 16-bit WAV file.
"""

import asyncio
import json
import subprocess
import sys
import tempfile
import time
import wave
from array import array
from pathlib import Path

import httpx
import websockets

QUESTION = "What is my savings account balance?"
CHUNK = 3200  # 100 ms of 16 kHz PCM16


def make_speech(path: Path) -> None:
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,"
        "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,"
        "[System.Speech.AudioFormat.AudioChannel]::Mono);"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        f"$s.SetOutputToWaveFile('{path}', $f);"
        f"$s.Speak('{QUESTION}');"
        "$s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)


def load_pcm(path: Path) -> bytes:
    with wave.open(str(path), "rb") as w:
        fmt = (w.getframerate(), w.getnchannels(), w.getsampwidth())
        if fmt != (16000, 1, 2):
            sys.exit(f"WAV must be 16 kHz mono 16-bit, got {fmt}")
        return w.readframes(w.getnframes())


async def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    base = sys.argv[1].rstrip("/")
    if len(sys.argv) > 2:
        pcm = load_pcm(Path(sys.argv[2]))
    else:
        path = Path(tempfile.gettempdir()) / "voicebank_question.wav"
        make_speech(path)
        pcm = load_pcm(path)
    samples = array("h", pcm)
    print(f"speech: {len(pcm) / 32000:.1f}s, peak={max(map(abs, samples))}")

    async with httpx.AsyncClient(timeout=30) as client:
        reply = await client.post(f"{base}/api/auth/demo-login", json={"role": "customer"})
        reply.raise_for_status()
        data = reply.json()
    token = data.get("access_token") or data.get("token")
    if not token:
        sys.exit(f"no token in login reply, keys: {list(data)}")

    url = base.replace("https://", "wss://").replace("http://", "ws://")
    async with websockets.connect(f"{url}/ws/voice?token={token}&lang=en", max_size=None) as ws:
        start = time.monotonic()
        audio_bytes = 0

        async def send() -> None:
            await asyncio.sleep(3)  # let the Gemini session open
            stream = bytes(32000) + pcm + bytes(32000 * 30)  # 1s quiet, speech, 30s quiet
            for i in range(0, len(stream), CHUNK):
                await ws.send(stream[i : i + CHUNK])
                await asyncio.sleep(0.1)

        async def receive() -> None:
            nonlocal audio_bytes
            async for message in ws:
                if isinstance(message, bytes):
                    audio_bytes += len(message)
                    continue
                print(f"[{time.monotonic() - start:5.1f}s] {message[:200]}")
                if json.loads(message).get("type") == "turn_complete" and audio_bytes:
                    return

        sender = asyncio.create_task(send())
        try:
            await asyncio.wait_for(receive(), 40)
        except asyncio.TimeoutError:
            pass
        finally:
            sender.cancel()
        await ws.send(json.dumps({"type": "end"}))
    print(f"RESULT: {'PASS' if audio_bytes else 'FAIL'} - received {audio_bytes} bytes of reply audio")


asyncio.run(main())