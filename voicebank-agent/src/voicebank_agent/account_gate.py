from __future__ import annotations

import json
import logging
import os
import time
import unicodedata
from typing import Any, Callable, Optional

log = logging.getLogger(__name__)

VERIFY_TOOL = "verify_account"
PROTECTED_TOOLS = {
    "get_account_balance",
    "get_recent_transactions",
    "search_transactions",
    "simulate_demo_transaction",
}
MAX_ATTEMPTS = 3
LOCK_SECONDS = 300
ONE_TIME_GRANT_SECONDS = 60


def normalize_digits(value: Any) -> str:
    digits = []
    for char in str(value or ""):
        number = unicodedata.digit(char, None)
        if number is not None:
            digits.append(str(number))
        elif char not in " -.,":
            return ""
    return "".join(digits)


def _payload(response: Any) -> dict[str, Any]:
    if not isinstance(response, dict):
        return {}
    structured = response.get("structuredContent") or response.get("structured_content")
    if isinstance(structured, dict):
        inner = structured.get("result", structured)
        if isinstance(inner, dict) and "status" in inner:
            return inner
    content = response.get("content")
    if isinstance(content, list) and content:
        try:
            parsed = json.loads(content[0].get("text", ""))
        except (AttributeError, TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return response


def _reuse_seconds() -> int:
    try:
        return max(0, int(os.getenv("ACCOUNT_VERIFY_REUSE_SECONDS", "0")))
    except ValueError:
        return 0


class AccountGate:
    def __init__(
        self,
        reuse_seconds: int | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.reuse_seconds = _reuse_seconds() if reuse_seconds is None else reuse_seconds
        self.clock = clock
        self._attempts: dict[str, tuple[int, float]] = {}
        self._grants: dict[tuple[str, str], dict[str, float]] = {}

    def _key(self, args: dict[str, Any], tool_context: Any) -> tuple[str, str]:
        return (tool_context.session.id, str(args.get("user_id", "")))

    def _attempt_state(self, owner: str) -> tuple[int, float]:
        count, last = self._attempts.get(owner, (0, 0.0))
        if count and self.clock() - last >= LOCK_SECONDS:
            self._attempts.pop(owner, None)
            return 0, 0.0
        return count, last

    def before_tool(self, tool: Any, args: dict[str, Any], tool_context: Any) -> Optional[dict]:
        owner = str(tool_context.state.get("auth_user_id", ""))
        if tool.name == VERIFY_TOOL:
            self._grants.pop(self._key(args, tool_context), None)
            count, _ = self._attempt_state(owner)
            if count >= MAX_ATTEMPTS:
                log.warning("Account verification locked for %r", owner)
                return {
                    "status": "error",
                    "verified": False,
                    "locked": True,
                    "error": "Too many wrong attempts. Tell the customer to try again after 5 minutes. "
                    "Share no account information.",
                }
            digits = normalize_digits(args.get("last4"))
            if len(digits) != 4:
                return {
                    "status": "error",
                    "verified": False,
                    "error": "Exactly 4 digits are needed. Ask the customer to repeat the last 4 digits.",
                }
            args["last4"] = digits
            self._attempts[owner] = (count + 1, self.clock())
            return None

        if tool.name not in PROTECTED_TOOLS:
            return None

        account = "savings"
        if tool.name == "get_account_balance":
            account = str(args.get("account_type") or "savings").strip().lower()
        grants = self._grants.get(self._key(args, tool_context), {})
        if grants.get(account, 0.0) <= self.clock():
            log.warning("Blocked %s: %s account not verified", tool.name, account)
            return {
                "status": "verification_required",
                "account_type": account,
                "error": f"Ask the customer to say the last 4 digits of their {account} account number, "
                "then call verify_account. Share no account information yet.",
            }
        if self.reuse_seconds == 0:
            grants.pop(account, None)
        return None

    def after_tool(
        self, tool: Any, args: dict[str, Any], tool_context: Any, tool_response: Any
    ) -> Optional[dict]:
        if tool.name != VERIFY_TOOL:
            return None
        owner = str(tool_context.state.get("auth_user_id", ""))
        payload = _payload(tool_response)
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        count, last = self._attempt_state(owner)

        if payload.get("status") != "ok":
            if payload.get("locked") or "verified" in payload:
                return None
            if count:
                self._attempts[owner] = (count - 1, last)
            return None

        if data.get("matched") is True and data.get("account_type"):
            self._attempts.pop(owner, None)
            seconds = self.reuse_seconds or ONE_TIME_GRANT_SECONDS
            self._grants[self._key(args, tool_context)] = {
                str(data["account_type"]): self.clock() + seconds
            }
            return None

        left = max(0, MAX_ATTEMPTS - count)
        return {
            "status": "error",
            "verified": False,
            "attempts_left": left,
            "locked": left == 0,
            "error": "The digits do not match this customer's accounts. Say the details did not match "
            "and share no account information.",
        }


account_gate = AccountGate()