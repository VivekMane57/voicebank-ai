<div align="center">

# VoiceBank सहायक

**Real-time multilingual voice banking assistant for English, Hindi and Marathi**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-App_Router-000000?logo=nextdotjs&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-06B6D4?logo=tailwindcss&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini_Live-8E75B2?logo=googlegemini&logoColor=white)
![Google ADK](https://img.shields.io/badge/Google_ADK-4285F4?logo=google&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-11_tools-0B2A5B)
![PostgreSQL](https://img.shields.io/badge/Neon-PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![Azure](https://img.shields.io/badge/Azure-Container_Apps-0078D4?logo=microsoftazure&logoColor=white)
![Vercel](https://img.shields.io/badge/Vercel-000000?logo=vercel&logoColor=white)

![English](https://img.shields.io/badge/English-supported-0B4FB3)
![Hindi](https://img.shields.io/badge/हिन्दी-supported-0B4FB3)
![Marathi](https://img.shields.io/badge/मराठी-supported-0B4FB3)

</div>

---

## Overview

VoiceBank सहायक lets a bank customer talk to their account instead of navigating menus. The customer taps the mic and asks, for example, "Mera savings balance kitna hai?" or "माझ्या होम लोनचा EMI किती आहे?". The assistant verifies the account, calls the bank's tools, and answers in the same language, in speech and in text.

The project has three services:

| Service | Folder | Role |
|---|---|---|
| Web app | `voicebank-ui` | Next.js net-banking dashboard and voice client |
| Agent gateway | `voicebank-agent` | FastAPI service that runs the Google ADK agent, the Gemini Live voice session and the guardrails |
| MCP server | `voicebank-mcp` | Exposes 11 banking tools over MCP, backed by PostgreSQL |

## Features

- Live voice conversation with barge-in (the customer can interrupt the assistant).
- Replies in the language the customer speaks: English, Hindi or Marathi. A language selector or auto-detect is available.
- Spoken greeting as soon as the mic is tapped.
- Text chat with suggestion chips, using the same tools and guardrails as voice.
- Dashboard with account summary, deposits and loans, and a live transactions table that updates after every tool call.
- Savings and Current accounts, with account numbers hidden by default.
- Bank-officer view where an officer can open any customer.
- Demo transaction poster, so a new debit or credit shows up in the table and the assistant can talk about it.
- Complaint registration, complaint status and escalation to a bank officer.
- Automatic fallback to a second text model when the primary one is overloaded (HTTP 503 or 429).

## Architecture

```mermaid
flowchart LR
    U[Customer browser<br/>Next.js, mic and speaker] -- HTTPS --> A
    U -- "WebSocket PCM audio" --> A
    subgraph Azure Container Apps
        A[voicebank-agent<br/>FastAPI + Google ADK]
        M[voicebank-mcp<br/>MCP server, 11 tools]
        A -- "MCP over HTTP" --> M
    end
    A -- "Live API (voice)" --> G1[Gemini Live model]
    A -- "generateContent (chat)" --> G2[Gemini text model]
    M --> D[(Neon PostgreSQL)]
```

**Voice path:** browser microphone → AudioWorklet (16 kHz PCM) → WebSocket → agent → Gemini Live → tool calls through MCP → audio reply streamed back (24 kHz PCM) → browser player.

**Chat path:** browser → `POST /api/chat` → ADK runner with the text model → MCP tools → reply.

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | Next.js (App Router), React, TypeScript, Tailwind CSS, Web Audio API, AudioWorklet |
| Agent | Python 3.12, FastAPI, Google ADK, google-genai, WebSockets |
| Models | Gemini Live model for voice, Gemini Flash model for text, with a fallback model |
| Tools | Model Context Protocol (MCP) server in Python |
| Database | Neon serverless PostgreSQL |
| Hosting | Azure Container Apps (Central India), Docker images, Vercel for the UI |

## Models

| Purpose | Model | Config variable |
|---|---|---|
| Voice (speech in, speech out) | `gemini-3.8-live` | `LIVE_MODEL` |
| Text chat | `gemini-3.5-flash` | `TEXT_MODEL` |
| Text fallback on 503 / 429 | `gemini-2.5-flash` | `TEXT_FALLBACK_MODEL` |

Models are chosen through environment variables, so they can be changed without a code change.

## MCP tools

| Tool | What it does |
|---|---|
| `get_account_balance` | Balance for the savings or current account |
| `get_recent_transactions` | Latest transactions |
| `search_transactions` | Search transactions by text or amount |
| `calculate_emi` | EMI calculator |
| `get_loan_details` | Outstanding amount, EMI and next due date |
| `get_fd_details` | Fixed deposits |
| `get_rd_details` | Recurring deposits |
| `register_complaint` | Opens a complaint |
| `check_complaint_status` | Status of a complaint |
| `create_support_escalation` | Escalates to a bank officer |
| `simulate_demo_transaction` | Posts a demo debit or credit |

## Security and guardrails

- **Server-side identity.** Every request carries a JWT. If the model sends a wrong `user_id` to a tool, the guardrail replaces it with the authenticated customer's id. In testing the model sent `current_user` in all three runs and the guardrail corrected it each time.
- **Account verification.** Before sharing balances, the assistant asks for the last digits of the account and checks them on the server (`verify_account`).
- **Role separation.** Customers can open only their own accounts. Only the bank-officer role can switch between customers, and the server enforces this.
- **Secrets.** API keys and database URLs are read from environment variables. `.env` files are git-ignored and only `.env.example` files are committed.
- **No money movement.** The assistant cannot deposit, withdraw or transfer funds. It tells the customer to use a branch or the mobile app.

## Performance

### Voice latency

Measured with `voicebank-agent/scripts/audio_test.py` against the deployed Azure agent, with recorded speech sent to `gemini-3.8-live`. Latency is measured from the moment the customer stops speaking to the first reply.

| Stage | Run 1 (cold database) | Run 2 | Run 3 |
|---|---|---|---|
| Speech ends → tool call | ~0.8 s | ~0.8 s | ~0.9 s |
| Tool execution (MCP + Neon) | 2.0 s (DB 1446 ms) | 0.7 s (DB 294 ms) | 0.6 s (DB 294 ms) |
| Tool result → spoken answer | 0.5 s | 0.6 s | 0.5 s |
| **Speech ends → answer** | **~3.4 s** | **~2.1 s** | **~2.0 s** |

- With a warm database the end-to-end latency is about 2 seconds. On the previous voice model the same flow took 3 to 5 seconds.
- Run 1 was slower because Neon was waking from idle. Ask one warm-up question before a demo.
- The browser also measures this live. The dashboard shows "Replied in X s" after each voice answer, and the console logs `[latency] speech end -> first reply audio`. One browser session showed 3.3 s for a Hindi balance query that included account verification.

### Text chat

Chat goes through the same agent and tools. When the primary text model returns 503 or 429, the same question is retried on the fallback model.

## Cost

### Pricing used

Prices change, so check the official pages before relying on these numbers: [Vertex AI pricing](https://cloud.google.com/vertex-ai/generative-ai/pricing) and [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing).

Listed on the Vertex AI pricing page for the Gemini 3.8 Live API (per 1M tokens):

| Item | Price |
|---|---|
| Audio input | $3.00 |
| Text input | $0.75 |
| Text output (response and reasoning) | $4.50 |

Live API billing converts audio at **25 tokens per second**, and audio-to-text transcription is billed at the text output rate.

### Cost per minute of caller audio (input side)

```
25 tokens/s x 60 s = 1,500 audio tokens per minute
1,500 / 1,000,000 x $3.00 = $0.0045 per minute of speech sent to the model
```

Output audio, transcription and tool-result tokens add to this. Take the output audio rate from the pricing page and use the worksheet below.

### Worksheet for one demo conversation

| Item | How to get it | Your value |
|---|---|---|
| Seconds of customer speech | Count from the session | |
| Seconds of assistant speech | Count from the session | |
| Input cost | seconds x 25 / 1,000,000 x audio input price | |
| Output cost | seconds x 25 / 1,000,000 x audio output price | |
| Transcription and tool text | Text tokens x text output price | |
| **Total per conversation** | Sum of the above | |

### Infrastructure

| Component | Cost behaviour |
|---|---|
| Azure Container Apps | Billed for vCPU and memory use. Set `--min-replicas 0` when idle, and `--min-replicas 1` shortly before a demo to avoid cold starts. |
| Neon PostgreSQL | Serverless. Compute suspends when idle, and the first query after that is slower. |
| Vercel | Hobby plan is enough for the UI. |

## Verification

| Check | How to run it | Expected |
|---|---|---|
| Service health and tool count | `Invoke-RestMethod <agent-url>/health` | `status: ok`, `tool_count: 11`, `all_tools_present: true` |
| Voice round trip with recorded speech | `python scripts/audio_test.py` in `voicebank-agent` | Tool call, guardrail correction and a spoken answer, with timings |
| Agent gateway tests | `pytest` in `voicebank-agent` | Gateway and greeting tests pass |
| MCP tool tests | `pytest` in `voicebank-mcp` | Tool tests pass |
| Live latency | Use the mic in the dashboard | "Replied in X s" under the mic |

Example `/health` response from the deployed agent:

```json
{
  "status": "ok",
  "service": "voicebank-agent",
  "gemini_configured": true,
  "text_model": "gemini-3.5-flash",
  "live_model": "gemini-3.8-live",
  "mcp": { "connected": true, "tool_count": 11, "expected_tool_count": 11, "all_tools_present": true }
}
```

### Language test status

| Language | Voice | Chat |
|---|---|---|
| English | Verified | Verified |
| Hindi | Verified in browser (balance query with account verification) | Verified |
| Marathi | Selectable, browser test pending | Suggestion chip available, test pending |

Update this table as each language is tested.

## Getting started

### Prerequisites

- Python 3.12 and Node.js 20 or newer
- A Gemini API key
- A PostgreSQL database (Neon works)
- Azure CLI, only for deployment

### 1. MCP server

```bash
cd voicebank-mcp
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Fill in `.env`, then start the server as described in `voicebank-mcp/README.md`.

### 2. Agent gateway

```bash
cd voicebank-agent
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Set `GEMINI_API_KEY`, the MCP server URL, `TEXT_MODEL` and `LIVE_MODEL` in `.env`, then follow `voicebank-agent/README.md` to run it.

### 3. Web app

```bash
cd voicebank-ui
npm install
npm run dev
```

Open `http://localhost:3000`. Microphone access needs `localhost` or HTTPS.

### Environment variables

| Variable | Used by | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | agent | Gemini access |
| `TEXT_MODEL` | agent | Text chat model |
| `TEXT_FALLBACK_MODEL` | agent | Model used when the text model returns 503 or 429 |
| `LIVE_MODEL` | agent | Voice model |
| `VOICE_GREETING` | agent | Set to `0` to turn off the spoken greeting |
| `NEXT_PUBLIC_AGENT_HTTP_URL` | ui | Agent HTTPS base URL |
| `NEXT_PUBLIC_AGENT_WS_URL` | ui | Agent WebSocket base URL |

Database and MCP variables are listed in each service's `.env.example`.

## Deployment

```bash
cd voicebank-mcp
az containerapp up --name voicebank-mcp --resource-group voicebank-rg --source .

cd ../voicebank-agent
az containerapp up --name voicebank-agent --resource-group voicebank-rg --source .
```

Deploy the MCP server first, then the agent. For the UI, import the repository in Vercel and set the **Root Directory** to `voicebank-ui`.

## API reference

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Service, model and MCP status |
| POST | `/api/auth/demo-login` | Demo sign-in, returns a JWT |
| GET | `/api/dashboard/snapshot` | Accounts, transactions, deposits and loans |
| POST | `/api/chat` | Text chat |
| POST | `/api/simulate-transaction` | Post a demo transaction |
| GET | `/api/admin/customers` | Customer list for the bank-officer role |
| WS | `/ws/voice` | Live voice session |

## Project structure

```
voicebank-ai/
├── voicebank-ui/
│   ├── app/                  Dashboard.tsx, Landing.tsx, page.tsx, layout.tsx
│   ├── lib/audioPlayer.ts    PCM playback with interrupt support
│   └── public/pcm-processor.js   AudioWorklet microphone capture
├── voicebank-agent/
│   ├── src/voicebank_agent/  agent.py, main.py, auth.py, account_gate.py, mcp_client.py, live_fix.py, config.py
│   ├── scripts/              audio_test.py, latency_probe.py, live_probe.py, voice_smoke.py
│   └── tests/
└── voicebank-mcp/
    ├── src/voicebank_mcp/    server.py, database.py, schemas.py, config.py
    └── tests/
```

## Known limitations

- Demo data and demo login only. There is no real core-banking integration.
- Voice quality depends on the microphone. Earphones with a mic give the best results and avoid echo.
- The first voice question after Neon or Azure has been idle is slower.
- Live voice model behaviour in Hindi and Marathi can vary, so confirm each language before a demo.

## Author

**Vivek Mane** · [GitHub](https://github.com/VivekMane57)
