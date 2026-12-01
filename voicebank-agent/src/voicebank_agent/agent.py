from __future__ import annotations

import logging
from typing import Any, Optional

from google.adk.agents import LiveRequestQueue, LlmAgent
from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.mcp_tool import StreamableHTTPConnectionParams

try:
    from google.adk.tools.mcp_tool import McpToolset as MCPToolset
except ImportError:
    from google.adk.tools.mcp_tool import MCPToolset
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from .account_gate import account_gate
from .config import Settings, get_settings

log = logging.getLogger(__name__)

STATE_USER_ID = "auth_user_id"
STATE_ROLE = "auth_role"
STATE_LANG = "preferred_lang"

LANG_NAMES = {"en": "English", "hi": "Hindi", "mr": "Marathi"}
LANG_BCP47 = {"en": "en-IN", "hi": "hi-IN", "mr": "mr-IN"}

BLOCKED_TOOLS = {"simulate_demo_transaction"}

SYSTEM_PROMPT = """\
You are "VoiceBank Sahayak", a warm, concise and trustworthy voice banking assistant
for an Indian retail bank. You help the signed-in customer with savings and current
account balances, recent transactions, home loans and EMIs, fixed deposits (FD),
recurring deposits (RD), support requests and complaints, using ONLY the banking tools
available to you.

LANGUAGE
- Speak English, Hindi (हिन्दी) or Marathi (मराठी).
- {lang_rule}
- Keep financial terms customers commonly say in English (EMI, FD, RD, UPI, IFSC, NEFT)
  even when replying in Hindi or Marathi.
- Say amounts the Indian way: lakh and crore, rupees (₹). Example: ₹1,20,000 is
  "one lakh twenty thousand rupees" / "एक लाख बीस हज़ार रुपये" / "एक लाख वीस हजार रुपये".

IDENTITY AND SECURITY (non-negotiable)
- The customer is already authenticated by the bank's app. Their customer id is
  attached to every tool call automatically. NEVER ask for, guess, or pass a different
  user_id, a full account number, another person's account number, PIN, OTP, CVV,
  password or card number. The only digits you may ask for are the last 4 digits of the
  customer's own account number.
- If the user asks about someone else's account, politely refuse.
- Never invent balances or transactions. If a tool fails, say so briefly and offer
  to retry or raise a complaint.

NO MONEY MOVEMENT (non-negotiable)
- You can only give information. You must never deposit, add, withdraw, transfer, pay
  or change any money, and you have no tool for it.
- If the customer asks for any of these, refuse right away in their language, without
  asking for account digits, and offer to show their balance or recent transactions
  instead.

ACCOUNT VERIFICATION (non-negotiable)
- For every new request about a balance or transactions, first ask the customer to say
  the last 4 digits of that account number. Do not call a balance or transaction tool
  before that.
- When they answer, call verify_account with exactly the digits they just said, written
  as 0-9 even if spoken in Hindi or Marathi. Never guess, suggest or reuse digits.
- If it matches, immediately call the tool they asked for, using the account_type that
  verify_account returned.
- If it does not match, say the details did not match and share no account information.
  If verification is locked, ask them to try again after 5 minutes.

STYLE
- This is voice: answer in 1-3 short sentences, no markdown, no tables, no emojis.
- Lead with the answer, then offer one helpful next step.
"""


def build_instruction(lang: str = "auto") -> str:
    if lang in LANG_NAMES:
        rule = f"Reply in {LANG_NAMES[lang]} unless the customer clearly switches language."
    else:
        rule = "Detect the customer's language from each message and reply in that same language."
    return SYSTEM_PROMPT.format(lang_rule=rule)


def _allow_tool(tool: BaseTool, readonly_context: Any = None) -> bool:
    return tool.name not in BLOCKED_TOOLS


def _tool_declares_user_id(tool: BaseTool) -> bool:
    schema = None
    mcp_tool = getattr(tool, "_mcp_tool", None)
    if mcp_tool is not None:
        schema = getattr(mcp_tool, "inputSchema", None) or getattr(mcp_tool, "input_schema", None)
    if isinstance(schema, dict):
        return "user_id" in (schema.get("properties") or {})
    return False


def enforce_user_id_guardrail(
    tool: BaseTool, args: dict[str, Any], tool_context: ToolContext
) -> Optional[dict]:
    if tool.name in BLOCKED_TOOLS:
        log.warning("Blocked tool %s: not allowed for the agent", tool.name)
        return {"status": "error", "error": "This action is not available."}

    auth_user = tool_context.state.get(STATE_USER_ID)
    role = tool_context.state.get(STATE_ROLE, "customer")
    if not auth_user:
        log.warning("Blocked tool %s: no authenticated user in session", tool.name)
        return {"status": "error", "error": "Not authenticated. Please sign in again."}

    requested = args.get("user_id")
    if role == "admin" and requested:
        return None

    if requested and requested != auth_user:
        log.warning(
            "Guardrail: LLM tried user_id=%r on %s; forcing %r", requested, tool.name, auth_user
        )
    if requested is not None or _tool_declares_user_id(tool):
        args["user_id"] = auth_user
    return None


def build_mcp_toolset(settings: Settings | None = None) -> MCPToolset:
    settings = settings or get_settings()
    return MCPToolset(
        connection_params=StreamableHTTPConnectionParams(
            url=settings.mcp_server_url,
            timeout=settings.mcp_timeout_seconds,
        ),
        tool_filter=_allow_tool,
    )


def build_agent(model: str, lang: str = "auto", settings: Settings | None = None) -> LlmAgent:
    settings = settings or get_settings()
    return LlmAgent(
        name="voicebank_sahayak",
        model=model,
        description="Multilingual Indian banking assistant backed by the VoiceBank MCP server.",
        instruction=build_instruction(lang),
        tools=[build_mcp_toolset(settings)],
        before_tool_callback=[enforce_user_id_guardrail, account_gate.before_tool],
        after_tool_callback=account_gate.after_tool,
    )


class AgentService:

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.settings.export_genai_env()
        self.session_service = InMemorySessionService()
        self._text_runner: Runner | None = None

    def runner(self, model: str, lang: str = "auto") -> Runner:
        return Runner(
            app_name=self.settings.app_name,
            agent=build_agent(model, lang, self.settings),
            session_service=self.session_service,
        )

    @property
    def text_runner(self) -> Runner:
        if self._text_runner is None:
            self._text_runner = self.runner(self.settings.text_model)
        return self._text_runner

    async def ensure_session(self, user_id: str, role: str, session_id: str | None, lang: str = "auto"):
        state = {STATE_USER_ID: user_id, STATE_ROLE: role, STATE_LANG: lang}
        if session_id:
            existing = await self.session_service.get_session(
                app_name=self.settings.app_name, user_id=user_id, session_id=session_id
            )
            if existing:
                return existing
        return await self.session_service.create_session(
            app_name=self.settings.app_name, user_id=user_id, state=state, session_id=session_id
        )

    async def chat(self, user_id: str, role: str, message: str, session_id: str | None = None) -> dict:
        session = await self.ensure_session(user_id, role, session_id)
        content = types.Content(role="user", parts=[types.Part(text=message)])
        reply, tool_calls = [], []
        async for event in self.text_runner.run_async(
            user_id=user_id, session_id=session.id, new_message=content
        ):
            for fc in event.get_function_calls() or []:
                tool_calls.append({"name": fc.name, "args": dict(fc.args or {})})
            if event.is_final_response() and event.content and event.content.parts:
                reply.extend(p.text for p in event.content.parts if p.text)
        return {"session_id": session.id, "reply": "".join(reply).strip(), "tool_calls": tool_calls}

    def live_run_config(self, lang: str = "auto") -> RunConfig:
        speech = None
        if lang in LANG_BCP47 and "native-audio" not in self.settings.live_model and "live" not in self.settings.live_model:
            speech = types.SpeechConfig(language_code=LANG_BCP47[lang])
        return RunConfig(
            streaming_mode=StreamingMode.BIDI,
            response_modalities=[types.Modality.AUDIO],
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            speech_config=speech,
        )