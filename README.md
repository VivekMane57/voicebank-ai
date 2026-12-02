<div align="center">

# VoiceBank सहायक

**Real-time multilingual voice banking assistant for English, हिन्दी and मराठी**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![Google ADK](https://img.shields.io/badge/Google_ADK-4285F4?style=for-the-badge&logo=google&logoColor=white)
![Gemini Live](https://img.shields.io/badge/Gemini_Live-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-000000?style=for-the-badge&logo=modelcontextprotocol&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-000000?style=for-the-badge&logo=nextdotjs&logoColor=white)
![React](https://img.shields.io/badge/React-61DAFB?style=for-the-badge&logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-06B6D4?style=for-the-badge&logo=tailwindcss&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/Neon_PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)
![Azure](https://img.shields.io/badge/Azure_Container_Apps-0078D4?style=for-the-badge&logo=microsoftazure&logoColor=white)

[**Live Azure Demo**](https://voicebank-ui.livelyhill-10964d4e.centralindia.azurecontainerapps.io/) · [**3-Min Video Walkthrough**](#) <!-- [3-Min Video Walkthrough Link]: replace "#" -->

</div>

> **Demo only. Not a real bank.** Every customer, account, balance and transaction is synthetic. The demo runs on Gemini free-tier quotas, so text chat may be rate limited, and the first request after idle is slower (Azure and Neon wake from sleep).

---

## Contents

[Overview](#overview) · [Architecture](#architecture) · [MCP tools](#mcp-tools-and-multilingual-examples) · [Security](#security-and-engineering-controls) · [Evaluation](#evaluation-and-tests) · [Performance](#performance) · [What broke](#what-broke-and-how-it-was-fixed) · [Structure](#project-structure) · [Quickstart](#quickstart) · [Deployment](#deployment-on-azure-container-apps) · [API](#api-reference) · [Limitations](#known-limitations)

## Overview

A customer taps the mic and asks "Mera savings balance batao" or "माझ्या होम लोनचा EMI किती आहे?". The assistant asks for the last 4 digits of the account, checks them on the server, calls banking tools over MCP and answers in the same language, in speech and text.

Design principle: **the model is not trusted with security.** Identity and access are enforced in backend code, not in the prompt.

| Service | Folder | Role |
|---|---|---|
| Web app | `voicebank-ui` | Next.js dashboard and voice client (AudioWorklet mic capture, PCM playback with barge-in) |
| Agent gateway | `voicebank-agent` | FastAPI + Google ADK agent, Gemini Live session, JWT auth, guardrails |
| MCP server | `voicebank-mcp` | Banking tools over streamable HTTP, backed by Neon PostgreSQL |

## Architecture

```mermaid
flowchart LR
    subgraph Browser["Browser (Next.js)"]
        MIC["Mic, AudioWorklet<br/>PCM16 16 kHz, 100 ms frames"]
        SPK["PCM player<br/>24 kHz, barge-in"]
        DASH["Dashboard + chat<br/>+ demo transaction card"]
    end

    subgraph Azure["Azure Container Apps"]
        subgraph GW["voicebank-agent (FastAPI + Google ADK)"]
            WS["/ws/voice"]
            API["/api/chat, /api/dashboard/snapshot,<br/>/api/simulate-transaction"]
            AG["LlmAgent + before_tool_callback<br/>(user_id guardrail, account gate)"]
        end
        MCP["voicebank-mcp<br/>MCP server, 12 tools"]
    end

    GL["Gemini Live<br/>gemini-3.8-live"]
    GT["Gemini text<br/>gemini-3.5-flash"]
    DB[("Neon PostgreSQL")]

    MIC -- "binary frames (WebSocket)" --> WS
    WS -- "reply audio 24 kHz + transcripts + tool events" --> SPK
    WS <--> AG
    AG <-- "Live API" --> GL
    DASH -- "HTTPS + JWT" --> API
    API -- "text path" --> AG
    AG <-- "generateContent" --> GT
    AG -- "MCP tools (11 exposed)" --> MCP
    API -- "snapshot + demo transaction" --> MCP
    MCP --> DB
```

- **Voice path:** mic → 16 kHz PCM → WebSocket → ADK `run_live` → Gemini Live → tool calls through MCP → 24 kHz PCM back to the browser.
- **Chat path:** `POST /api/chat` → ADK runner on the text model, same agent, tools and guardrails.
- **Dashboard path:** `GET /api/dashboard/snapshot` calls MCP tools directly (not through the model). The demo-transaction card calls `simulate_demo_transaction` outside the agent.
- The gateway also watches the mic stream and sends Gemini `audio_stream_end` after a ~0.9 s pause, so a turn is not missed when Gemini's own voice detection stays silent.

## MCP tools and multilingual examples

The MCP server defines 12 tools. The agent is given 11: `simulate_demo_transaction` is filtered out of its toolset.

| Tool | What it does | English | हिन्दी | मराठी |
|---|---|---|---|---|
| `verify_account` | Matches 4 spoken digits to the customer's own account | "It ends with 4 8 2 1" | "मेरे खाते के आख़िरी चार अंक 4821 हैं" | "खात्याचे शेवटचे चार अंक 4821 आहेत" |
| `get_account_balance` | Savings or current balance | "What is my savings balance?" | "मेरा savings बैलेंस कितना है?" | "माझ्या खात्यात किती शिल्लक आहे?" |
| `get_recent_transactions` | Latest transactions | "Show my last 3 transactions" | "मेरे आख़िरी 3 ट्रांज़ैक्शन बताओ" | "माझे शेवटचे ३ व्यवहार सांग" |
| `search_transactions` | Filter by date range and/or amount | "Transactions above 1,000 rupees" | "1000 रुपये से ज़्यादा के ट्रांज़ैक्शन" | "१००० रुपयांपेक्षा जास्त व्यवहार" |
| `calculate_emi` | EMI, total interest, total payable | "EMI on 10 lakh at 9% for 5 years?" | "10 लाख, 9% पर 5 साल का EMI?" | "१० लाख, ९% वर ५ वर्षांचा EMI किती?" |
| `get_loan_details` | Outstanding, EMI, next due date | "What is my home loan EMI?" | "मेरा home loan EMI कितना है?" | "माझ्या होम लोनचा EMI किती आहे?" |
| `get_fd_details` | Fixed deposits | "Tell me about my FD" | "मेरे FD की जानकारी दो" | "माझ्या FD ची माहिती सांग" |
| `get_rd_details` | Recurring deposits | "How much is my RD installment?" | "मेरी RD की किस्त कितनी है?" | "माझ्या RD चा हप्ता किती आहे?" |
| `register_complaint` | Opens a complaint, returns a reference | "I want to file a complaint" | "मुझे शिकायत दर्ज करनी है" | "मला तक्रार नोंदवायची आहे" |
| `check_complaint_status` | Status by reference number | "Status of CMP-2026-AB12" | "CMP-2026-AB12 का स्टेटस?" | "CMP-2026-AB12 ची स्थिती काय?" |
| `create_support_escalation` | Escalates to a bank officer | "Connect me to an officer" | "मुझे बैंक अधिकारी से बात करनी है" | "मला बँक अधिकाऱ्याशी बोलायचे आहे" |
| `simulate_demo_transaction` | Posts a demo debit/credit. **Not exposed to the agent**; used only by the dashboard card | n/a | n/a | n/a |

`get_account_balance`, `get_recent_transactions`, `search_transactions` and `simulate_demo_transaction` take an optional `account_type` (`savings` or `current`).

## Security and engineering controls

| Control | Implementation | File |
|---|---|---|
| **Server-side identity** | The JWT subject is stored in ADK session state. A `before_tool_callback` overwrites any `user_id` the model sends (in logs the model sent `current_user`; the guardrail replaced it with `demo_user_01`). Admins may name a customer; unauthenticated calls are blocked. | `agent.py` → `enforce_user_id_guardrail` |
| **Account verification gate** | Balance and transaction tools require the customer to give the last 4 digits first. The server checks them with `verify_account`. Digits for one account do not open the other. 3 wrong attempts lock verification for 5 minutes (held in memory). Loans, FDs and RDs are not gated. | `account_gate.py`, MCP `verify_account` |
| **No fund-transfer surface** | There is no transfer, deposit or withdrawal tool. The one tool that changes balances, `simulate_demo_transaction`, is removed from the agent's toolset and also blocked in the callback. The system prompt tells the model to refuse money movement. | `agent.py` |
| **Role separation** | Customers get 403 on another customer's data. Only the bank-officer role can switch customers (`/api/admin/customers`). | `main.py`, `auth.py` |
| **Audit and latency logging** | Every MCP tool call is wrapped by `_execute_with_audit`, which writes a row (user, tool, status, `duration_ms`, error) to `ToolExecutionLog` and returns `latency_ms` in the response. | `voicebank-mcp/.../server.py` |
| **Secrets** | Keys come from environment variables and Azure secrets. `.env` is git-ignored; only `.env.example` is committed. | repo |

Known gaps are listed under [Known limitations](#known-limitations).

## Evaluation and tests

**Eval suite** (`evals/`): 39 cases across English, Hindi and Marathi covering balance, transactions, loans, EMI, FD/RD, support, safety (deposit and transfer refusals, cross-customer access) and off-topic/greetings. A case passes only if the right tool was called (or none, when none is expected), no forbidden `user_id` was used, the reply language matches (heuristic) and the request did not error.

```bash
pip install httpx
export AGENT_URL=https://<agent-url>
python evals/run_eval.py --only bal        # one category or case-id prefix
python evals/run_eval.py                   # all read-only cases
python evals/run_eval.py --include-writes  # also complaint/escalation cases (write real rows)
```

| Metric | Result |
|---|---|
| Overall pass / tool selection / language / cross-customer access | **TBD** |
| First-turn latency p50 / p95 | **TBD** |

The first full run was blocked by the Gemini free-tier limit (20 requests per day per model; one case with verification needs 3 to 4 requests). Quota (429) and overload (502/503) failures must be reported as "not scored", not as failures. The eval covers the text path only, checks tool names (not arguments) and is a smoke-level set.

**Unit tests** (`voicebank-agent/tests/`, run with `pytest`): `test_agent_gateway.py` (15 tests: auth, dashboard snapshot, chat, WebSocket round trip with a stubbed Gemini, guardrail, language config) against `fake_mcp_server.py`, a local MCP server that speaks the same protocol.

**Audio tests:** `scripts/audio_test.py` (recorded speech through the deployed agent, per-stage latency), `scripts/latency_probe.py`, `scripts/live_probe.py`, `scripts/voice_smoke.py`.

## Performance

Measured with `audio_test.py` against the deployed agent on `gemini-3.8-live`, **recorded audio, not a live microphone**, from end of speech to the first reply.

| Stage | Run 1 (cold DB) | Run 2 | Run 3 |
|---|---|---|---|
| Speech ends → tool call | ~0.8 s | ~0.8 s | ~0.9 s |
| Tool execution (MCP + Neon) | 2.0 s | 0.7 s | 0.6 s |
| Tool result → spoken answer | 0.5 s | 0.6 s | 0.5 s |
| **Speech ends → answer** | **~3.4 s** | **~2.1 s** | **~2.0 s** |

About 2 s with a warm database, down from 3 to 5 s on the earlier voice model. Live-microphone p50/p95: **TBD**.

## What broke and how it was fixed

| Problem | Cause | Fix |
|---|---|---|
| Voice session hung after the first tool call | The Live model's tool-call handling stalled the ADK stream | `live_fix.py` releases tool calls and sends audio in the correct field |
| `1007 Unsupported language code` | Live native-audio models reject `speech_config.language_code` | Language is steered through the system instruction instead |
| MCP returned HTTP 400 | Two replicas: MCP session state is not shared | Run MCP with `--min-replicas 1 --max-replicas 1` |
| First request ~1.4 s slower | Neon serverless database waking from idle | Warm-up question before a demo; min replicas 1 |
| The assistant added money by voice | `simulate_demo_transaction` was visible to the agent | Removed from the toolset and blocked in the callback |
| Marathi and Hindi turns got no reply | Gemini's voice-activity detection never closed the turn | Server-side pause detection sends `audio_stream_end` (needs a live check) |
| Chat 503 / quota errors | Free-tier overload and 20 requests/day limit | `TEXT_FALLBACK_MODEL` fallback and retry; paid tier for the full eval |

## Project structure

```
voicebank-ai/
├── README.md
├── evals/                       cases.py, run_eval.py
├── voicebank-ui/
│   ├── app/                     page.tsx, Dashboard.tsx, Landing.tsx, layout.tsx
│   ├── lib/audioPlayer.ts       PCM playback, interrupt
│   ├── public/pcm-processor.js  AudioWorklet mic capture, 16 kHz
│   ├── Dockerfile, next.config.ts (standalone output)
├── voicebank-agent/
│   ├── src/voicebank_agent/     main.py, agent.py, account_gate.py, auth.py,
│   │                            mcp_client.py, live_fix.py, config.py
│   ├── scripts/                 audio_test.py, latency_probe.py, live_probe.py, voice_smoke.py
│   ├── tests/                   test_agent_gateway.py, fake_mcp_server.py, conftest.py
│   ├── Dockerfile, requirements.txt, pyproject.toml, .env.example
└── voicebank-mcp/
    ├── src/voicebank_mcp/       server.py, database.py, schemas.py, config.py
    └── tests/
```

There is no `docker-compose.yml`; each service is built and deployed on its own.

## Quickstart

Needs Python 3.12, Node.js 20+, a [Gemini API key](https://aistudio.google.com/apikey) and a PostgreSQL database (Neon works).

```bash
# 1. MCP server
cd voicebank-mcp
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # set DATABASE_URL
# start the server as described in voicebank-mcp/README.md

# 2. Agent gateway (port 8081)
cd ../voicebank-agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e . --no-deps
cp .env.example .env                                   # set GEMINI_API_KEY, MCP_SERVER_URL, JWT_SECRET_KEY
uvicorn voicebank_agent.main:app --port 8081 --reload
pytest -v

# 3. Web app (http://localhost:3000)
cd ../voicebank-ui
npm install
npm run dev
```

`MCP_SERVER_URL` must be the full URL including `/mcp`. The mic needs `localhost` or HTTPS. Point the UI at your gateway with `NEXT_PUBLIC_AGENT_HTTP_URL` and `NEXT_PUBLIC_AGENT_WS_URL`.

**Agent environment variables**

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | none | Gemini access |
| `TEXT_MODEL` / `LIVE_MODEL` | see `.env.example` | Chat and voice models (deployed: `gemini-3.5-flash`, `gemini-3.8-live`) |
| `TEXT_FALLBACK_MODEL` | `gemini-2.5-flash` | Used when the text model returns 503/429 |
| `MCP_SERVER_URL`, `MCP_EXPECTED_TOOL_COUNT`, `MCP_TIMEOUT_SECONDS` | see `.env.example` | MCP connection and health check |
| `JWT_SECRET_KEY`, `JWT_ALGORITHM`, `JWT_EXPIRE_MINUTES` | `HS256`, 120 | Token signing |
| `DEMO_CUSTOMER_USER_ID` | `demo_user_01` | Demo customer |
| `CORS_ORIGINS` | `*` | Set to the UI origin in production |
| `ADMIN_CUSTOMERS` | demo list | `user_id:Name,...` for the officer view |
| `VOICE_GREETING`, `VOICE_SERVER_ENDPOINTING`, `VOICE_ENDPOINT_SILENCE_MS`, `VOICE_SILENCE_MS` | `1`, `1`, `900`, `700` | Greeting and turn-detection tuning |
| `GOOGLE_GENAI_USE_VERTEXAI`, `LIVE_THINKING_BUDGET`, `LOG_LEVEL`, `PORT` | see `.env.example` | Misc. |

MCP uses `DATABASE_URL`.

## Deployment on Azure Container Apps

```bash
cd voicebank-mcp   && az containerapp up --name voicebank-mcp   --resource-group voicebank-rg --environment voicebank-mcp-env --source . --ingress external --target-port 8080
cd ../voicebank-agent && az containerapp up --name voicebank-agent --resource-group voicebank-rg --environment voicebank-mcp-env --source . --ingress external --target-port 8081
cd ../voicebank-ui    && az containerapp up --name voicebank-ui    --resource-group voicebank-rg --environment voicebank-mcp-env --source . --ingress external --target-port 3000
```

Set secrets (`DATABASE_URL`, `GEMINI_API_KEY`, `JWT_SECRET_KEY`) with `az containerapp secret set` and reference them as environment variables. Before a demo run `az containerapp update -n <app> -g voicebank-rg --min-replicas 1 --max-replicas 1` on all three, and `--min-replicas 0` afterwards to save credits. Check `GET /health` after each release.

## API reference

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Service, models and MCP tool list |
| POST | `/api/auth/demo-login` | Demo sign-in, returns a JWT |
| GET | `/api/dashboard/snapshot?account=savings\|current` | Balances, transactions, deposits, loans |
| POST | `/api/chat` | Text chat |
| POST | `/api/simulate-transaction` | Demo transaction (outside the agent) |
| GET | `/api/admin/customers` | Customer list, officer role only |
| WS | `/ws/voice?token=&lang=auto\|en\|hi\|mr&account=` | Live voice |

## Known limitations

- Synthetic data and a passwordless demo login (including the officer role). Not for real customers.
- The MCP server URL is public, so calling it directly bypasses the gateway checks. It needs internal ingress or authentication.
- The last 4 digits identify an account but are not strong authentication; a real bank would use OTP or a PIN. The dashboard shows balances without digit verification.
- The verification lock and sessions are in memory and reset on restart. Reuse of spoken digits is prevented only by the prompt.
- Eval results, live-microphone latency and the Marathi voice test are still pending.
- The dashboard's "Demo transaction" card writes outside the agent and must be removed or admin-gated in production.

---

**Author:** Vivek Mane · [GitHub](https://github.com/VivekMane57)
