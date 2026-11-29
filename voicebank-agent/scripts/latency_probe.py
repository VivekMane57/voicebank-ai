"""Voice latency probe for the VoiceBank gateway.

Speaks a question to /ws/voice the same way the browser does (PCM16, 16 kHz, 100 ms
frames, sent at real-time pace) and times every stage of the reply, measured from the
moment you STOP talking. This separates "Gemini is slow to react" from "the tool is
slow" from "the audio is slow to start", which logs alone cannot do.

    python scripts\\latency_probe.py https://voicebank-agent.livelyhill-10964d4e.centralindia.azurecontainerapps.io
    python scripts\\latency_probe.py <url> --runs 3 --lang en
    python scripts\\latency_probe.py <url> --noise 400        # adds a noisy-pauses run to test end-of-speech detection
    python scripts\\latency_probe.py <url> --wav question.wav      # 16 kHz, mono, 16-bit WAV

Needs the `websockets` package (already in requirements.txt). Without --wav it makes
the question audio with the built-in Windows voice (System.Speech), so it is Windows-only
unless you pass --wav.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from array import array
from pathlib import Path

CHUNK_BYTES = 3200            # 100 ms of 16 kHz PCM16 mono, same as the browser worklet
CHUNK_SECONDS = 0.1
BYTES_PER_SECOND = 32000

SCENARIOS = [
    ("no_tool", "Hello. What can you help me with?"),
    ("tool", "What is my savings account balance?"),
]
TOOL_QUESTION = SCENARIOS[1][1]


# ----------------------------------------------------------------------------- timing model
class State:
    def __init__(self) -> None:
        self.t0 = time.monotonic()
        self.events: list[tuple[float, str, object]] = []
        self.speech_end: float | None = None
        self.ready = asyncio.Event()
        self.done = asyncio.Event()
        self.error: str | None = None

    def rec(self, kind: str, extra: object = None) -> None:
        self.events.append((time.monotonic() - self.t0, kind, extra))


def analyze(events, speech_end: float) -> dict:
    """Stage times in seconds. Everything is relative to the moment speech ended,
    except tool_roundtrip and after_tool, which are differences between two events."""
    floor = speech_end - 0.3  # ignore anything before the user stopped (e.g. a greeting)

    def first(kind):
        for t, k, _ in events:
            if k == kind and t >= floor:
                return t
        return None

    def last(kind):
        found = None
        for t, k, _ in events:
            if k == kind and t >= floor:
                found = t
        return found

    def rel(t):
        return None if t is None else t - speech_end

    tool_call, tool_result, audio = first("tool_call"), last("tool_result"), first("audio")
    return {
        "user_final": rel(first("user_final")),
        "tool_call": rel(tool_call),
        "tool_result": rel(tool_result),
        "tool_roundtrip": None if tool_call is None or tool_result is None else tool_result - tool_call,
        "first_text": rel(first("assistant_text")),
        "first_audio": rel(audio),
        "after_tool": None if tool_result is None or audio is None else audio - tool_result,
        "turn_complete": rel(first("turn_complete")),
        "tool_calls": sum(1 for t, k, _ in events if k == "tool_call" and t >= floor),
    }


def _med(rows: list[dict], key: str):
    vals = [r[key] for r in rows if r.get(key) is not None]
    return statistics.median(vals) if vals else None


def diagnose(by_scenario: dict[str, list[dict]]) -> list[str]:
    """Plain-language reading of the medians. The thresholds are rough rules of thumb."""
    notes: list[str] = []
    no_tool, tool = by_scenario.get("no_tool", []), by_scenario.get("tool", [])
    base_audio = _med(no_tool, "first_audio")
    final = _med(no_tool + tool, "user_final")
    roundtrip = _med(tool, "tool_roundtrip")
    after_tool = _med(tool, "after_tool")
    tool_audio = _med(tool, "first_audio")

    if final is not None and final > 2.5:
        notes.append(
            f"Gemini needs ~{final:.1f}s after you stop to finalise what you said. That is end-of-speech "
            "detection plus transcription. Try VAD_SILENCE_MS (see the agent patch)."
        )
    if base_audio is not None and base_audio > 5:
        notes.append(
            f"Even with NO tool, the first audio arrives {base_audio:.1f}s after you stop. The delay is "
            "Gemini Live itself (or the network to it), not MCP or the database."
        )
    if roundtrip is not None and roundtrip > 1.5:
        notes.append(
            f"The tool round trip is {roundtrip:.1f}s. That is MCP + database. Check the Neon region "
            "(it should be near Central India), and that nothing else is hitting the MCP server."
        )
    if after_tool is not None and after_tool > 3:
        notes.append(
            f"Gemini takes {after_tool:.1f}s to start speaking after it already has the tool result."
        )
    if tool_audio is not None and base_audio is not None and tool_audio - base_audio > 2:
        notes.append(
            f"A tool question is {tool_audio - base_audio:.1f}s slower than a no-tool question. "
            "Preloading the balance, EMI and FD summary into the session prompt would remove that."
        )
    noisy = _med(by_scenario.get("tool_noisy", []), "first_audio")
    if noisy is not None and tool_audio is not None and noisy - tool_audio > 3:
        notes.append(
            f"With background hiss the reply is {noisy - tool_audio:.1f}s slower ({noisy:.1f}s vs {tool_audio:.1f}s). "
            "Noise keeps Gemini's turn open. Set VAD_END_SENSITIVITY=high (see the agent patch)."
        )
    if not notes:
        notes.append(
            "No stage looks slow on this synthetic path. If the browser still feels much slower "
            "(compare with the 'Voice reply (last)' number on the dashboard), the extra time comes "
            "from the real microphone audio: noise, auto-gain, the Bluetooth headset, or pauses while speaking."
        )
    return notes


# ----------------------------------------------------------------------------- audio
def synth_wav(text: str, out: Path) -> None:
    if os.name != "nt":
        raise SystemExit("Automatic speech needs Windows. Pass --wav yourfile.wav (16 kHz, mono, 16-bit).")
    txt, ps = out.with_suffix(".txt"), out.with_suffix(".ps1")
    txt.write_text(text, encoding="utf-8")
    ps.write_text(
        "Add-Type -AssemblyName System.Speech\n"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        "$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
        "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)\n"
        "$s.SetOutputToWaveFile($args[1], $fmt)\n"
        "$s.Speak((Get-Content -Raw -Encoding UTF8 $args[0]))\n"
        "$s.Dispose()\n",
        encoding="ascii",
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps), str(txt), str(out)],
        check=True,
        capture_output=True,
    )


def read_pcm(path: Path) -> bytes:
    with wave.open(str(path), "rb") as w:
        fmt = (w.getframerate(), w.getnchannels(), w.getsampwidth())
        if fmt != (16000, 1, 2):
            raise SystemExit(f"{path}: need 16000 Hz, mono, 16-bit WAV, got rate/channels/bytes = {fmt}")
        return w.readframes(w.getnframes())


def frames_of(pcm: bytes) -> list[bytes]:
    out = [pcm[i : i + CHUNK_BYTES] for i in range(0, len(pcm), CHUNK_BYTES)]
    if out and len(out[-1]) < CHUNK_BYTES:
        out[-1] = out[-1] + b"\x00" * (CHUNK_BYTES - len(out[-1]))
    return out


# ----------------------------------------------------------------------------- websocket turn
def quiet_chunk(noise: int) -> bytes:
    """100 ms of 'silence'. With noise > 0 it is random hiss of that peak amplitude (0..32767),
    a rough stand-in for a noisy room or headset. Real noise is not white, so treat it as a test, not a measurement."""
    if noise <= 0:
        return b"\x00" * CHUNK_BYTES
    samples = array("h", (random.randint(-noise, noise) for _ in range(CHUNK_BYTES // 2)))
    return samples.tobytes()


async def send_audio(ws, st: State, pcm: bytes, lead_s: float, tail_s: float, noise: int = 0) -> None:
    lead = [quiet_chunk(noise) for _ in range(round(lead_s / CHUNK_SECONDS))]
    speech = frames_of(pcm)
    tail = [quiet_chunk(noise) for _ in range(round(tail_s / CHUNK_SECONDS))]
    last_speech_index = len(lead) + len(speech) - 1
    start = time.monotonic()
    for i, chunk in enumerate(lead + speech + tail):
        # Like a real mic: a frame only exists once its 100 ms have been captured.
        await asyncio.sleep(max(0.0, start + (i + 1) * CHUNK_SECONDS - time.monotonic()))
        await ws.send(chunk)
        if i == last_speech_index:
            st.speech_end = time.monotonic() - st.t0
            st.rec("speech_end")


async def receive(ws, st: State) -> None:
    try:
        async for msg in ws:
            if isinstance(msg, (bytes, bytearray)):
                st.rec("audio", len(msg))
                continue
            try:
                data = json.loads(msg)
            except ValueError:
                continue
            kind = data.get("type")
            if kind == "ready":
                st.rec("ready")
                st.ready.set()
            elif kind == "transcript":
                if data.get("role") == "user":
                    st.rec("user_final" if data.get("final") else "user_partial", data.get("text"))
                else:
                    st.rec("assistant_text", data.get("text"))
            elif kind == "tool_call":
                st.rec("tool_call", data.get("name"))
            elif kind == "tool_result":
                st.rec("tool_result", data.get("name"))
            elif kind == "turn_complete":
                st.rec("turn_complete")
                if st.speech_end is not None:
                    st.done.set()
            elif kind == "error":
                st.error = str(data.get("message"))
                st.rec("error", st.error)
                st.done.set()
        if not st.done.is_set():
            st.error = st.error or "socket closed by server"
            st.done.set()
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # connection dropped, bad frame, ...
        st.error = f"{type(exc).__name__}: {exc}"
        st.done.set()


async def run_turn(connect, ws_url: str, pcm: bytes, lead_s: float, tail_s: float, timeout_s: float, noise: int = 0) -> State:
    st = State()
    async with connect(ws_url) as ws:
        rx = asyncio.create_task(receive(ws, st))
        tx = None
        try:
            try:
                await asyncio.wait_for(st.ready.wait(), 30)
            except asyncio.TimeoutError:
                st.error = st.error or "no 'ready' message within 30 s"
                return st
            tx = asyncio.create_task(send_audio(ws, st, pcm, lead_s, tail_s, noise))
            budget = lead_s + len(pcm) / BYTES_PER_SECOND + tail_s + timeout_s
            try:
                await asyncio.wait_for(st.done.wait(), budget)
            except asyncio.TimeoutError:
                st.error = st.error or f"no turn_complete within {timeout_s:.0f}s of the end of speech"
        finally:
            for task in (tx, rx):
                if task is not None:
                    task.cancel()
            await asyncio.gather(*(t for t in (tx, rx) if t is not None), return_exceptions=True)
            try:
                await ws.send(json.dumps({"type": "end"}))
            except Exception:
                pass
    return st


def default_connect(url: str):
    import websockets  # imported late so the timing logic can be tested without it

    return websockets.connect(url, max_size=None, ping_interval=None)


# ----------------------------------------------------------------------------- CLI
def post_json(url: str, payload: dict) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.loads(resp.read())


def fmt(v, width=8) -> str:
    return (f"{v:.1f}s" if v is not None else "-").rjust(width)


def print_row(label: str, run: int, ready, a: dict | None, err: str | None) -> None:
    if a is None:
        print(f"{label:<8}{run:>3} {fmt(ready)}  FAILED: {err}")
        return
    print(
        f"{label:<8}{run:>3} {fmt(ready)} {fmt(a['user_final'])} {fmt(a['tool_roundtrip'])} "
        f"{fmt(a['first_audio'], 10)} {fmt(a['turn_complete'], 10)}  tools={a['tool_calls']}"
        + (f"  (note: {err})" if err else "")
    )


async def main_async(args) -> int:
    base = args.url.rstrip("/")
    ws_base = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    print(f"Logging in to {base} ...")
    token = post_json(f"{base}/api/auth/demo-login", {"role": args.role})["access_token"]
    ws_url = f"{ws_base}/ws/voice?token={token}&lang={args.lang}"

    scenarios = [(label, text, 0) for label, text in SCENARIOS]
    if args.noise > 0:
        scenarios.append(("tool_noisy", TOOL_QUESTION, args.noise))
    if args.text:
        scenarios = [("custom", args.text, args.noise)]
    if args.wav:
        scenarios = [(args.label, None, args.noise)]

    by_scenario: dict[str, list[dict]] = {}
    print()
    print("All stage times are seconds AFTER you stop speaking, except 'ready' (connect to ready) and 'tool' (tool round trip).")
    print(f"{'case':<8}{'run':>3} {'ready':>8} {'->final':>8} {'tool':>8} {'->audio':>10} {'->done':>10}")
    with tempfile.TemporaryDirectory() as tmp:
        for label, text, noise in scenarios:
            if args.wav:
                pcm = read_pcm(Path(args.wav))
            else:
                wav = Path(tmp) / f"{label}.wav"
                synth_wav(text, wav)
                pcm = read_pcm(wav)
            for run in range(1, args.runs + 1):
                st = await run_turn(default_connect, ws_url, pcm, args.lead, args.tail, args.timeout, noise)
                ready = next((t for t, k, _ in st.events if k == "ready"), None)
                if st.speech_end is None:
                    print_row(label, run, ready, None, st.error or "audio was never sent")
                    continue
                a = analyze(st.events, st.speech_end)
                by_scenario.setdefault(label, []).append(a)
                print_row(label, run, ready, a, st.error)
                await asyncio.sleep(1.0)

    print()
    for label, rows in by_scenario.items():
        print(
            f"median {label:<8} ->final {fmt(_med(rows, 'user_final'))}  tool {fmt(_med(rows, 'tool_roundtrip'))}  "
            f"->audio {fmt(_med(rows, 'first_audio'))}  ->done {fmt(_med(rows, 'turn_complete'))}"
        )
    print()
    for note in diagnose(by_scenario):
        print("-", note)
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(errors="replace")  # Windows consoles choke on the rupee sign otherwise
    except Exception:
        pass
    p = argparse.ArgumentParser(description="Time each stage of a VoiceBank voice reply.")
    p.add_argument("url", help="Agent base URL, e.g. https://voicebank-agent.<...>.azurecontainerapps.io")
    p.add_argument("--runs", type=int, default=2, help="turns per question (each on a fresh connection)")
    p.add_argument("--lang", default="en", choices=["auto", "en", "hi", "mr"])
    p.add_argument("--role", default="customer", choices=["customer", "admin"])
    p.add_argument("--lead", type=float, default=3.0, help="seconds of silence before speaking")
    p.add_argument("--tail", type=float, default=8.0, help="seconds of silence sent after speaking")
    p.add_argument("--timeout", type=float, default=60.0, help="seconds to wait for the reply after speech ends")
    p.add_argument("--noise", type=int, default=0,
                   help="also run the tool question with random hiss of this peak amplitude in the pauses (try 400)")
    p.add_argument("--text", help="speak this sentence instead of the two default questions (Windows voice)")
    p.add_argument("--wav", help="use this 16 kHz mono 16-bit WAV instead of generated speech")
    p.add_argument("--label", default="custom", help="name for the --wav case")
    return asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())