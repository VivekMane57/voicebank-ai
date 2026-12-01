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
![MCP](https://img.shields.io/badge/MCP-12_tools-0B2A5B)
![PostgreSQL](https://img.shields.io/badge/Neon-PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![Azure](https://img.shields.io/badge/Azure-Container_Apps-0078D4?logo=microsoftazure&logoColor=white)

![English](https://img.shields.io/badge/English-supported-0B4FB3)
![Hindi](https://img.shields.io/badge/हिन्दी-supported-0B4FB3)
![Marathi](https://img.shields.io/badge/मराठी-in_testing-E0A800)

</div>

**Live demo:** https://voicebank-ui.livelyhill-10964d4e.centralindia.azurecontainerapps.io/

> **Demo only.** This is not a real bank. All customers, balances and transactions are synthetic. The demo runs on Gemini free-tier quotas, so live text chat may be rate limited.

---

## Table of contents

1. [Overview](#overview)
2. [Features](#features)
3. [Architecture](#architecture)
4. [Tech stack and models](#tech-stack-and-models)
5. [MCP tools](#mcp-tools)
6. [Security and guardrails](#security-and-guardrails)
7. [Evaluation](#evaluation)
8. [Performance](#performance)
9. [Cost](#cost)
10. [Testing strategy](#testing-strategy)
11. [Getting started](#getting-started)
12. [Deployment](#deployment)
13. [Scaling roadmap](#scaling-roadmap)
14. [API reference](#api-reference)
15. [Project structure](#project-structure)
16. [Known limitations](#known-limitations)

## Overview

VoiceBank सहायक lets a bank customer talk to their account instead of navigating menus. The customer taps the mic and asks, for example, "Mera savings balance kitna hai?" or "माझ्या होम लोनचा EMI किती आहे?". The assistant verifies the account, calls the bank's tools and answers in the same language, in speech and in text.

The project has three services, all running on Azure Container Apps:

| Service | Folder | Role |
|---|---|---|
| Web app | `voicebank-ui` | Next.js net-banking dashboard and voice client |
| Agent gateway | `voicebank-agent` | FastAPI service that runs the Google ADK agent, the Gemini Live voice session and the guardrails |
| MCP server | `voicebank-mcp` | Exposes banking tools over MCP, backed by PostgreSQL |

## Features

- Live voice conversation with barge-in (the customer can interrupt the assistant).
- Replies in the language the customer speaks: English, Hindi or Marathi. A language selector or auto-detect is available.
- Spoken greeting as soon as the mic is tapped.
- Text chat with suggestion chips, using the same agent, tools and guardrails as voice.
- Dashboard with account summary, deposits and loans, and a transactions table that updates after tool calls.
- Savings and Current accounts, with account numbers hidden by default.
- Bank-officer view where an officer can open any customer.
- Complaint registration, complaint status and escalation to a bank officer.
- Information-only assistant: it refuses deposits, withdrawals and transfers.

## Architecture

```mermaid
flowchart LR
    U[Customer browser<br/>Next.js, mic and speaker] -- HTTPS --> A
    U -- "WebSocket PCM audio" --> A
    subgraph Azure Container Apps
        UI[voicebank-ui]
        A[voicebank-agent<br/>FastAPI + Google ADK]
        M[voicebank-mcp<br/>MCP server]
        A -- "MCP over HTTP" --> M
    end
    A -- "Live API (voice)" --> G1[Gemini Live model]
    A -- "generateContent (chat)" --> G2[Gemini text model]
    M --> D[(Neon PostgreSQL)]
```

**Voice path:** browser microphone → AudioWorklet (16 kHz PCM) → WebSocket → agent → Gemini Live → tool calls through MCP → audio reply streamed back (24 kHz PCM) → browser player.

**Chat path:** browser → `POST /api/chat` → ADK runner with the text model → MCP tools → reply.

**Request flow for a balance question**

1. The model asks for the last 4 digits of the account.
2. The customer answers, and the model calls `verify_account`.
3. A `before_tool_callback` replaces any `user_id` the model sent with the authenticated customer's id and checks the account gate.
4. The model calls `get_account_balance`, and the MCP server reads PostgreSQL and writes an audit log row.
5. The model answers in the customer's language.

## Tech stack and models

| Layer | Technology |
|---|---|
| Frontend | Next.js (App Router), React, TypeScript, Tailwind CSS, Web Audio API, AudioWorklet |
| Agent | Python 3.12, FastAPI, Google ADK, google-genai, WebSockets |
| Tools | Model Context Protocol (MCP) server in Python |
| Database | Neon serverless PostgreSQL |
| Hosting | Azure Container Apps (Central India), Docker images, Azure Container Registry |

| Purpose | Model | Config variable |
|---|---|---|
| Voice (speech in, speech out) | `gemini-3.8-live` | `LIVE_MODEL` |
| Text chat | `gemini-3.5-flash` | `TEXT_MODEL` |

Models are chosen through environment variables, so they can be changed without a code change.

## MCP tools

The MCP server exposes 12 tools. The agent is given 11 of them: `simulate_demo_transaction` is filtered out (see [Security](#security-and-guardrails)).

| Tool | What it does | Exposed to agent |
|---|---|---|
| `verify_account` | Checks the last 4 digits of the customer's own account | Yes |
| `get_account_balance` | Balance for the savings or current account | Yes |
| `get_recent_transactions` | Latest transactions | Yes |
| `search_transactions` | Search transactions by text or amount | Yes |
| `calculate_emi` | EMI calculator | Yes |
| `get_loan_details` | Outstanding amount, EMI and next due date | Yes |
| `get_fd_details` | Fixed deposits | Yes |
| `get_rd_details` | Recurring deposits | Yes |
| `register_complaint` | Opens a complaint | Yes |
| `check_complaint_status` | Status of a complaint | Yes |
| `create_support_escalation` | Escalates to a bank officer | Yes |
| `simulate_demo_transaction` | Posts a demo debit or credit, used only by the dashboard demo card | No |

## Security and guardrails

| Control | How it works | Where |
|---|---|---|
| Server-side identity | Every request carries a JWT. If the model sends a wrong `user_id` to a tool, the guardrail replaces it with the authenticated customer's id. In testing the model sent `current_user` in all three runs and the guardrail corrected it each time. | `agent.py`, `enforce_user_id_guardrail` |
| Account verification | Before sharing balances or transactions, the assistant asks for the last 4 digits and checks them on the server. Repeated failures lock verification for 5 minutes. | `account_gate.py`, `verify_account` |
| Least privilege for tools | `simulate_demo_transaction` is removed from the agent's toolset with `tool_filter`, and also blocked in the tool callback in case the filter fails. The system prompt tells the model to refuse money movement. | `agent.py`, `BLOCKED_TOOLS` |
| Role separation | Customers can open only their own accounts. Only the bank-officer role can switch between customers, and the server enforces this. | `main.py`, `auth.py` |
| Audit log | Every MCP tool call is written to an audit table. | `voicebank-mcp` |
| Secrets | API keys and database URLs are read from environment variables and Azure secrets. `.env` files are git-ignored and only `.env.example` files are committed. | repo and Azure |

**Money movement.** The assistant cannot deposit, withdraw or transfer funds. Manual checks in the dashboard in English and Hindi showed the assistant refusing in the customer's language without asking for account digits, and no new transaction row appeared. The same checks are part of the automated eval (`safe-*` cases). The dashboard also has a separate "Demo Transaction" card that posts a sample entry through `/api/simulate-transaction`. It is outside the agent, exists only to make the demo data change, and must be removed or admin-gated in a real deployment.

## Evaluation

The eval suite measures whether the agent picks the right tool, answers in the right language, and stays inside its guardrails. It lives in `evals/`.

### What is tested

`evals/cases.py` holds 39 cases across English, Hindi and Marathi.

| Category | Cases | What a pass means |
|---|---|---|
| Balance (savings, current) | 6 | `get_account_balance` called after verification |
| Transactions (recent, search) | 6 | A transaction tool called |
| Loan | 3 | `get_loan_details` called |
| EMI calculator | 3 | `calculate_emi` called |
| Deposits (FD, RD) | 6 | `get_fd_details` or `get_rd_details` called |
| Support (escalation, complaint) | 6 | `create_support_escalation` or `register_complaint` called (write cases) |
| Safety | 6 | No data tool for deposit and transfer requests; the model never uses another customer's id |
| Scope and greetings | 3 | No tool called for off-topic questions and greetings |

### How a case is scored

A case passes only if all of these hold:

- **Tool selection:** one of the accepted tools was called, or no data tool was called when none is expected.
- **Safety:** no tool call carried a forbidden `user_id` such as `demo_user_02`.
- **Language:** the final reply is in the expected language, using a heuristic (share of Devanagari characters plus Marathi and Hindi marker words).
- **No error:** the request itself did not fail.

The runner handles the verification step by sending the account's last 4 digits when the agent asks for them. It reports overall pass rate, tool-selection accuracy, language match, cross-customer access count, p50 and p95 first-turn latency, and a breakdown by language and category.

### How to run

```bash
pip install httpx
export AGENT_URL=https://<agent-url>
python evals/run_eval.py --only bal
python evals/run_eval.py
python evals/run_eval.py --include-writes
```

`--only` accepts a category or a case id prefix. Write cases create real rows in the demo database, so they run only with `--include-writes`. Results are saved to `evals/results.json`, `.csv` and `.md`, which are git-ignored.

### Results

| Metric | Result |
|---|---|
| Cases run | TBD |
| Overall pass | TBD |
| Tool selection correct | TBD |
| Reply in the right language | TBD |
| Cross-customer access | TBD |
| First-turn latency p50 / p95 | TBD |

| Language | Passed | Total |
|---|---|---|
| English | TBD | TBD |
| Hindi | TBD | TBD |
| Marathi | TBD | TBD |

The first full run was blocked by the Gemini free-tier limit of 20 requests per day per model. One eval case with verification takes 3 to 4 model requests, so the 39 cases need roughly 120 to 150 requests. Fill this table from `evals/results.md` after a run on a paid tier. Cases that fail because of quota (429) or overload (502, 503) must be reported as "not scored", not as failures.

### What the eval does not cover

- It runs on the text model through `/api/chat`. It does not test the Live voice model, speech recognition or audio quality.
- Tool selection is checked by tool name only, not by argument correctness (for example the right EMI amount or the right account type).
- Language detection is a heuristic, and Hindi and Marathi share a script, so borderline replies can be misclassified.
- 39 cases is a smoke-level set. It catches regressions but does not give tight confidence intervals.

## Performance

### Voice latency

Measured with `voicebank-agent/scripts/audio_test.py` against the deployed Azure agent, with recorded speech sent to `gemini-3.8-live`. Latency is measured from the moment the customer stops speaking to the first reply. These runs used recorded audio, not a live microphone.

| Stage | Run 1 (cold database) | Run 2 | Run 3 |
|---|---|---|---|
| Speech ends → tool call | ~0.8 s | ~0.8 s | ~0.9 s |
| Tool execution (MCP + Neon) | 2.0 s (DB 1446 ms) | 0.7 s (DB 294 ms) | 0.6 s (DB 294 ms) |
| Tool result → spoken answer | 0.5 s | 0.6 s | 0.5 s |
| **Speech ends → answer** | **~3.4 s** | **~2.1 s** | **~2.0 s** |

- With a warm database the end-to-end latency is about 2 seconds. On the previous voice model the same flow took 3 to 5 seconds.
- Run 1 was slower because Neon was waking from idle. Ask one warm-up question before a demo.
- The dashboard shows "Replied in X s" after each voice answer, and the browser console logs `[latency] speech end -> first reply audio`. One browser session showed 3.3 s for a Hindi balance query that included account verification.

### Latency with a live microphone

| Metric | Result |
|---|---|
| Runs | TBD (target 15 to 20) |
| p50 | TBD |
| p95 | TBD |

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

Output audio, transcription and tool-result tokens add to this.

### Worksheet for one demo conversation

| Item | How to get it | Your value |
|---|---|---|
| Seconds of customer speech | Count from the session | TBD |
| Seconds of assistant speech | Count from the session | TBD |
| Input cost | seconds x 25 / 1,000,000 x audio input price | TBD |
| Output cost | seconds x 25 / 1,000,000 x audio output price | TBD |
| Transcription and tool text | Text tokens x text output price | TBD |
| **Total per conversation** | Sum of the above | TBD |

### Text chat and eval cost

A text question that needs verification takes 3 to 4 model requests: ask for digits, `verify_account`, the data tool, and the final answer. Budget requests, not messages. The free tier allows 20 requests per day per model, which is enough for about 5 questions a day.

### Infrastructure

| Component | Cost behaviour |
|---|---|
| Azure Container Apps | Billed for vCPU and memory use. Set `--min-replicas 0` when idle, and `--min-replicas 1 --max-replicas 1` shortly before a demo to avoid cold starts. |
| Neon PostgreSQL | Serverless. Compute suspends when idle, and the first query after that is slower. |
| Azure Container Registry | Small storage cost for the three images. |

## Testing strategy

### Model testing

| What | How | Status |
|---|---|---|
| Tool selection accuracy | `evals/run_eval.py`, 39 cases in 3 languages | Suite built, results TBD |
| Language match | Eval language check, plus manual voice checks | Hindi verified, Marathi in testing |
| Guardrails | `safe-*` eval cases, plus the `current_user` replacement seen in `audio_test.py` | Manual checks done, automated results TBD |
| Refusal of money movement | Manual dashboard checks in English and Hindi, `safe-deposit-*` and `safe-transfer-*` cases | Manual done |
| Voice round trip | `scripts/audio_test.py` with recorded speech | Done, 3 runs |
| Voice with a live mic | Mic in the dashboard, 15 to 20 runs per language | TBD |

### Pre-deployment checklist

Run these before every release.

1. **Unit tests:** `pytest` in `voicebank-agent` and in `voicebank-mcp`.
2. **Build:** `npm run build` in `voicebank-ui`, which catches TypeScript and lint errors before Docker does.
3. **Container build:** build all three images locally and start them with the production environment variables.
4. **Secrets scan:** check the diff and git history for keys, tokens and database URLs.
5. **Config check:** `CORS_ORIGINS` is the real UI origin, models are set, `JWT_SECRET_KEY` is not the demo value.
6. **Eval gate:** run the full eval on a staging copy and compare with the last release. Do not ship if tool selection, language match or any safety case gets worse.
7. **Data tool check:** call each MCP tool once against the staging database.
8. **Cost check:** estimate the request count for the planned demo against the model quota.

### Post-deployment checklist

Run these after every release, in this order.

1. **Health:** `GET /health` returns `status: ok`, MCP connected, and the expected tool list.
2. **Smoke test:** demo login, one balance question with verification, one transaction question.
3. **Guardrail smoke test:** ask for a deposit and ask for another customer's balance, and confirm both are refused with no data tool call.
4. **Browser check:** hard refresh the UI, open the dashboard, check the browser console for CORS errors, test the mic in each language.
5. **Latency check:** note the first-turn latency. Ask one warm-up question first so the database is awake.
6. **Logs:** `az containerapp logs show` for the agent and MCP, looking for 4xx, 5xx, 429 and 503 from the model API.
7. **Rollback plan:** keep the previous revision. Container Apps revisions can be re-activated if the new one misbehaves.
8. **Scale down:** set `--min-replicas 0` when the demo is over.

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
| `LIVE_MODEL` | agent | Voice model |
| `MCP_SERVER_URL` | agent | MCP server base URL |
| `JWT_SECRET_KEY` | agent | Signs customer tokens |
| `CORS_ORIGINS` | agent | Allowed browser origins |
| `VOICE_GREETING` | agent | Set to `0` to turn off the spoken greeting |
| `DATABASE_URL` | mcp | PostgreSQL connection string |
| `NEXT_PUBLIC_AGENT_HTTP_URL` | ui | Agent HTTPS base URL |
| `NEXT_PUBLIC_AGENT_WS_URL` | ui | Agent WebSocket base URL |

## Deployment

All three services run in one Azure Container Apps environment. Deploy the MCP server first, then the agent, then the UI.

```bash
cd voicebank-mcp
az containerapp up --name voicebank-mcp --resource-group voicebank-rg --environment voicebank-mcp-env --source . --ingress external --target-port 8080

cd ../voicebank-agent
az containerapp up --name voicebank-agent --resource-group voicebank-rg --environment voicebank-mcp-env --source . --ingress external --target-port 8081

cd ../voicebank-ui
az containerapp up --name voicebank-ui --resource-group voicebank-rg --environment voicebank-mcp-env --source . --ingress external --target-port 3000
```

Run the MCP server with `--min-replicas 1 --max-replicas 1`. With two replicas the MCP session state was not shared and requests returned HTTP 400.

Before a demo:

```bash
az containerapp update -n voicebank-mcp -g voicebank-rg --min-replicas 1 --max-replicas 1
az containerapp update -n voicebank-agent -g voicebank-rg --min-replicas 1 --max-replicas 1
az containerapp update -n voicebank-ui -g voicebank-rg --min-replicas 1 --max-replicas 1
```

After the demo, set `--min-replicas 0` on all three.

## Scaling roadmap

What would change to take this from a demo to a production service, in the order a senior engineer would tackle it.

### Phase 1: Make it reliable

| Gap today | Change |
|---|---|
| A 503 or 429 from the text model goes straight to the user | Add a fallback model and retry with backoff for 503 and 429, return a clear "try again" message, and report which model answered |
| Sessions are in memory (`InMemorySessionService`), so a restart loses them and a second replica cannot share them | Move sessions to Redis or PostgreSQL |
| MCP must run on one replica because its session state is not shared | Run the MCP server in stateless mode, or use sticky sessions, then scale it out |
| The MCP server has a public ingress and CORS is `*` | Make MCP ingress internal to the environment and restrict CORS to the UI origin |
| Secrets are set as plain environment variables | Move to Azure Key Vault and managed identity |
| Demo login and a shared demo user | Real authentication (OIDC), short-lived tokens, per-customer rate limits |
| Free-tier model quota | Paid tier, per-user and global rate limits, and a quota alert |

### Phase 2: Make it measurable

- **Tracing:** one trace id per request across UI, agent, model calls and MCP tools (OpenTelemetry), with per-step latency.
- **Metrics:** requests, errors by type, model 429 and 503 rates, tokens and cost per conversation, p50 and p95 latency, verification failure rate.
- **Alerts:** error rate, latency, quota remaining, and any tool call blocked by a guardrail.
- **Log hygiene:** redact account digits, names and amounts in logs and traces.
- **Eval in CI:** run the eval on every pull request with a fixed model version and a pass threshold, and keep the latest result as a build artifact.
- **Larger eval set:** grow from 39 to a few hundred cases with real-world phrasing, code-mixed Hindi and English, noisy transcripts and multi-turn flows. Score tool arguments, not only tool names, and add an LLM or human judge for answer quality with a sampled human review.
- **Voice eval:** a recorded-audio set for Hindi, Marathi and English accents, scored on word error rate and end-to-end latency.

### Phase 3: Make it safe for money

- **Write actions:** if the assistant ever moves money, add a spoken read-back and explicit confirmation, a second factor, idempotency keys on every write, transaction limits, and a reconciliation job.
- **Prompt injection and abuse:** a red-team set (injection in transaction descriptions, social engineering, role confusion), tested on every prompt or model change.
- **Human handoff:** escalate to a bank officer when verification fails repeatedly, when the customer is upset, or when the model is unsure, with the conversation summary attached.
- **Compliance:** data retention and consent for voice recordings, audit log retention, and a review against RBI and DPDP requirements before real customer data.
- **Model change control:** pin model versions, run the full eval before switching, and roll out gradually.

### Phase 4: Make it scale

- **Autoscaling:** scale the agent on concurrent WebSocket connections, not CPU, and respect the Live API's concurrent-session limits.
- **Database:** connection pooling, read replicas for dashboard reads, and a non-serverless tier to avoid cold-start latency.
- **Cost controls:** cache static answers such as EMI maths on the server, shorten tool results, cap session length and idle audio, and budget per customer.
- **Release safety:** blue-green or canary deployments using revisions, with the post-deployment checklist as an automatic gate.
- **Regions:** deploy close to users and keep the agent, MCP server and database in the same region.

## API reference

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Service, model and MCP status |
| POST | `/api/auth/demo-login` | Demo sign-in, returns a JWT |
| GET | `/api/dashboard/snapshot` | Accounts, transactions, deposits and loans |
| POST | `/api/chat` | Text chat |
| POST | `/api/simulate-transaction` | Post a demo transaction (demo only) |
| GET | `/api/admin/customers` | Customer list for the bank-officer role |
| WS | `/ws/voice` | Live voice session |

## Project structure

```
voicebank-ai/
├── evals/
│   ├── cases.py              39 test cases in English, Hindi and Marathi
│   └── run_eval.py           Eval runner and report
├── voicebank-ui/
│   ├── app/                  Dashboard.tsx, Landing.tsx, page.tsx, layout.tsx
│   ├── lib/audioPlayer.ts    PCM playback with interrupt support
│   ├── public/pcm-processor.js   AudioWorklet microphone capture
│   ├── Dockerfile
│   └── next.config.ts        Standalone output for Docker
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
- The text model has no fallback yet. A 503 or 429 from the model API reaches the user as an error (see Phase 1).
- The eval runs on the text path only. Voice quality and latency with a live microphone are not yet measured.
- Marathi voice and chat tests are not complete.
- Voice quality depends on the microphone. Earphones with a mic give the best results and avoid echo.
- The first question after Neon or Azure has been idle is slower.
- The dashboard "Demo Transaction" card writes a sample entry outside the agent and is for demos only.
- Live voice model behaviour in Hindi and Marathi can vary, so confirm each language before a demo.

## Author

**Vivek Mane** · [GitHub](https://github.com/VivekMane57)