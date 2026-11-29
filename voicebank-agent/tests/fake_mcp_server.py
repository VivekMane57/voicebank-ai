"""Local stand-in for the Azure VoiceBank MCP server (11 tools, streamable-http).

Used by the test-suite when the live Azure endpoint isn't reachable
(set VOICEBANK_LIVE_MCP=1 to test against the real server instead).
"""
from __future__ import annotations

try:
    from mcp.server.mcpserver import MCPServer as _Server  # mcp >= 2
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore

mcp = _Server("voicebank-mcp-fake")

ACCOUNTS = {"demo_user_01": {"savings": 45000.0, "current": 120000.0}}
TXNS: list[dict] = [
    {"id": "T1", "date": "2026-11-20", "description": "UPI - Swiggy", "amount": -450.0, "account": "savings"},
    {"id": "T2", "date": "2026-11-18", "description": "Salary credit", "amount": 85000.0, "account": "savings"},
]


def _check(user_id: str) -> None:
    if user_id not in ACCOUNTS:
        raise ValueError(f"unknown user {user_id}")


@mcp.tool()
def get_account_balance(user_id: str, account_type: str = "savings") -> dict:
    """Savings and current balances."""
    _check(user_id)
    bal = ACCOUNTS[user_id].get(account_type, 0.0)
    return {"status": "ok", "data": {"account_type": account_type, "balance_inr": bal, "currency": "INR"}}


@mcp.tool()
def get_recent_transactions(user_id: str, limit: int = 5) -> dict:
    """Recent transactions."""
    _check(user_id)
    return {"status": "ok", "data": {"count": len(TXNS[:limit]), "transactions": TXNS[:limit]}}


@mcp.tool()
def search_transactions(user_id: str, query: str = "", category: str = "") -> dict:
    """Search transactions."""
    _check(user_id)
    return {"status": "ok", "data": {"transactions": TXNS}}


@mcp.tool()
def calculate_emi(principal: float, annual_rate: float, tenure_months: int) -> dict:
    """Calculate loan EMI."""
    r = (annual_rate / 12) / 100
    emi = principal * r * ((1 + r) ** tenure_months) / (((1 + r) ** tenure_months) - 1)
    return {"status": "ok", "data": {"emi_inr": round(emi, 2)}}


@mcp.tool()
def get_loan_details(user_id: str) -> dict:
    """Loans."""
    _check(user_id)
    return {"status": "ok", "data": [{"type": "home_loan", "outstanding": 2450000.0, "emi": 24500.0}]}


@mcp.tool()
def get_fd_details(user_id: str) -> dict:
    """FDs."""
    _check(user_id)
    return {"status": "ok", "data": [{"principal": 200000.0, "rate": 7.1, "maturity": "2027-08-01"}]}


@mcp.tool()
def get_rd_details(user_id: str) -> dict:
    """RDs."""
    _check(user_id)
    return {"status": "ok", "data": [{"monthly": 5000.0, "rate": 6.8, "maturity": "2027-03-01"}]}


@mcp.tool()
def register_complaint(user_id: str, category: str, description: str) -> dict:
    """Raise a complaint."""
    _check(user_id)
    return {"status": "ok", "data": {"reference_no": "CMP-1001", "status": "open"}}


@mcp.tool()
def check_complaint_status(user_id: str, reference_no: str) -> dict:
    """Complaint status."""
    _check(user_id)
    return {"status": "ok", "data": {"reference_no": reference_no or "CMP-1001", "status": "open"}}


@mcp.tool()
def create_support_escalation(user_id: str, reason: str, priority: str = "high") -> dict:
    """Escalate to human support."""
    _check(user_id)
    return {"status": "ok", "data": {"escalation_id": "ESC-1001", "priority": priority, "status": "queued"}}


@mcp.tool()
def simulate_demo_transaction(
    user_id: str, txn_type: str, amount: float, description: str = "Demo Voice Simulator Transfer"
) -> dict:
    """Simulate a demo transaction."""
    _check(user_id)
    delta = amount if txn_type == "credit" else -amount
    ACCOUNTS[user_id]["savings"] += delta
    txn = {"id": f"T{len(TXNS) + 1}", "date": "2026-11-25", "description": description, "amount": delta}
    TXNS.insert(0, txn)
    return {"status": "ok", "data": {"transaction": txn, "new_balance": ACCOUNTS[user_id]["savings"]}}


def asgi_app():
    return mcp.streamable_http_app()