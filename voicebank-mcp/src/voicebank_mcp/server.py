import logging
import time
import unicodedata
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable, Coroutine

import uvicorn
from sqlalchemy import and_, desc, select
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

try:
    from mcp.server.mcpserver import MCPServer as _BaseMCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as _BaseMCPServer

from voicebank_mcp.config import get_settings
from voicebank_mcp.database import (
    BankAccount,
    Complaint,
    Customer,
    FixedDeposit,
    Loan,
    RecurringDeposit,
    SupportEscalation,
    ToolExecutionLog,
    Transaction,
    get_session_factory,
    init_and_seed_db,
)
from voicebank_mcp.schemas import (
    BalanceRequest,
    ComplaintCreateRequest,
    ComplaintStatusRequest,
    EmiCalculationRequest,
    EscalationCreateRequest,
    RecentTransactionsRequest,
    SearchTransactionsRequest,
    SimulateTransactionRequest,
)

logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)s}',
)
logger = logging.getLogger("voicebank.mcp")

ACCOUNT_TYPES = {"savings", "current"}


def _account_type(value: str | None, default: str | None = None) -> str | None:
    """Normalise an optional account type; 'all' / empty means every account."""
    v = (value or "").strip().lower()
    if not v or v in {"all", "any", "both"}:
        return default
    if v not in ACCOUNT_TYPES:
        raise ValueError("account_type must be 'savings' or 'current'.")
    return v


def _txn_query(filters: list, account_type: str | None, limit: int):
    """Transactions joined to their bank account, optionally for one account type."""
    query = select(Transaction, BankAccount.account_type).outerjoin(
        BankAccount, BankAccount.id == Transaction.account_id
    )
    if account_type:
        filters = [*filters, BankAccount.account_type == account_type]
    return query.where(and_(*filters)).order_by(desc(Transaction.txn_date)).limit(limit)

mcp = _BaseMCPServer("VoiceBank-MCP-Server")


async def _record_tool_log(
    user_id: str,
    tool_name: str,
    status: str,
    start_ts: float,
    error_message: str | None = None,
) -> int:
    duration_ms = max(1, int((time.perf_counter() - start_ts) * 1000))
    try:
        factory = get_session_factory()
        async with factory() as session:
            session.add(
                ToolExecutionLog(
                    user_id=user_id,
                    tool_name=tool_name,
                    status=status,
                    duration_ms=duration_ms,
                    error_message=error_message[:250] if error_message else None,
                )
            )
            await session.commit()
    except Exception as exc:
        logger.warning('"Failed to persist tool execution log: %s"', str(exc))
    return duration_ms


async def _execute_with_audit(
    user_id: str,
    tool_name: str,
    fn: Callable[[], Coroutine[Any, Any, dict[str, Any]]],
) -> dict[str, Any]:
    start_ts = time.perf_counter()
    try:
        result = await fn()
        duration_ms = await _record_tool_log(user_id, tool_name, "ok", start_ts)
        return {"status": "ok", "tool": tool_name, "latency_ms": duration_ms, "data": result}
    except ValueError as ve:
        duration_ms = await _record_tool_log(user_id, tool_name, "error", start_ts, str(ve))
        return {"status": "error", "tool": tool_name, "latency_ms": duration_ms, "error": str(ve)}
    except Exception as exc:
        logger.exception('"Unhandled error in tool %s"', tool_name)
        duration_ms = await _record_tool_log(user_id, tool_name, "error", start_ts, str(exc))
        return {
            "status": "error",
            "tool": tool_name,
            "latency_ms": duration_ms,
            "error": "Unable to complete banking operation at the moment.",
        }


@mcp.tool()
async def verify_account(user_id: str, last4: str) -> dict[str, Any]:
    """Check whether 4 digits spoken by the customer match the last 4 digits of one of their own bank accounts."""

    async def _run() -> dict[str, Any]:
        digits = "".join(str(unicodedata.digit(c)) for c in last4 if unicodedata.digit(c, None) is not None)
        if len(digits) != 4:
            raise ValueError("Exactly 4 digits are required.")
        factory = get_session_factory()
        async with factory() as session:
            accounts = (
                await session.scalars(
                    select(BankAccount).where(
                        and_(BankAccount.user_id == user_id, BankAccount.status == "active")
                    )
                )
            ).all()
        match = next((a for a in accounts if a.account_number_masked.endswith(digits)), None)
        if match is None:
            return {"matched": False}
        return {"matched": True, "account_type": match.account_type}

    return await _execute_with_audit(user_id, "verify_account", _run)


@mcp.tool()
async def get_account_balance(user_id: str, account_type: str = "savings") -> dict[str, Any]:
    """Retrieve the customer's current or savings bank account balance in INR."""

    async def _run() -> dict[str, Any]:
        req = BalanceRequest(user_id=user_id, account_type=account_type.lower())
        factory = get_session_factory()
        async with factory() as session:
            acct = await session.scalar(
                select(BankAccount).where(
                    and_(BankAccount.user_id == req.user_id, BankAccount.account_type == req.account_type)
                )
            )
            if acct is None:
                raise ValueError(f"No {req.account_type} account found for this customer.")
            return {
                "account_type": acct.account_type,
                "account_number_masked": acct.account_number_masked,
                "last4": acct.account_number_masked[-4:],
                "balance_inr": float(acct.balance),
                "currency": acct.currency,
                "ifsc_code": acct.ifsc_code,
            }

    return await _execute_with_audit(user_id, "get_account_balance", _run)


@mcp.tool()
async def get_recent_transactions(
    user_id: str, limit: int = 5, account_type: str | None = None
) -> dict[str, Any]:
    """Fetch the customer's most recent banking transactions (UPI, NEFT, IMPS, Card).

    account_type: 'savings' or 'current' for one account; leave empty for all accounts.
    """

    async def _run() -> dict[str, Any]:
        req = RecentTransactionsRequest(user_id=user_id, limit=limit)
        acc = _account_type(account_type)
        factory = get_session_factory()
        async with factory() as session:
            rows = (
                await session.execute(_txn_query([Transaction.user_id == req.user_id], acc, req.limit))
            ).all()
            return {
                "count": len(rows),
                "account_type": acc or "all",
                "transactions": [
                    {
                        "txn_ref": r.txn_ref,
                        "type": r.txn_type,
                        "amount_inr": float(r.amount),
                        "description": r.description,
                        "category": r.category,
                        "account_type": acct_type,
                        "date": r.txn_date.strftime("%Y-%m-%d %H:%M"),
                    }
                    for r, acct_type in rows
                ],
            }

    return await _execute_with_audit(user_id, "get_recent_transactions", _run)


@mcp.tool()
async def search_transactions(
    user_id: str,
    start_date: str | None = None,
    end_date: str | None = None,
    min_amount: float | None = None,
    max_amount: float | None = None,
    account_type: str | None = None,
) -> dict[str, Any]:
    """Search customer transactions filtered by YYYY-MM-DD date range and/or INR amount bounds.

    account_type: 'savings' or 'current' for one account; leave empty for all accounts.
    """

    async def _run() -> dict[str, Any]:
        req = SearchTransactionsRequest(
            user_id=user_id,
            start_date=start_date,
            end_date=end_date,
            min_amount=min_amount,
            max_amount=max_amount,
        )
        filters = [Transaction.user_id == req.user_id]
        if req.start_date:
            dt_start = datetime.strptime(req.start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            filters.append(Transaction.txn_date >= dt_start)
        if req.end_date:
            dt_end = datetime.strptime(req.end_date, "%Y-%m-%d").replace(
                hour=23, minute=59, second=59, tzinfo=timezone.utc
            )
            filters.append(Transaction.txn_date <= dt_end)
        if req.min_amount is not None:
            filters.append(Transaction.amount >= Decimal(str(req.min_amount)))
        if req.max_amount is not None:
            filters.append(Transaction.amount <= Decimal(str(req.max_amount)))

        acc = _account_type(account_type)
        factory = get_session_factory()
        async with factory() as session:
            rows = (await session.execute(_txn_query(filters, acc, 20))).all()
            return {
                "matched_count": len(rows),
                "account_type": acc or "all",
                "transactions": [
                    {
                        "txn_ref": r.txn_ref,
                        "type": r.txn_type,
                        "amount_inr": float(r.amount),
                        "description": r.description,
                        "account_type": acct_type,
                        "date": r.txn_date.strftime("%Y-%m-%d"),
                    }
                    for r, acct_type in rows
                ],
            }

    return await _execute_with_audit(user_id, "search_transactions", _run)


@mcp.tool()
async def calculate_emi(principal: float, annual_interest_rate: float, tenure_months: int) -> dict[str, Any]:
    """Calculate monthly loan EMI, total interest, and total payable amount in INR."""

    async def _run() -> dict[str, Any]:
        req = EmiCalculationRequest(
            principal=principal,
            annual_interest_rate=annual_interest_rate,
            tenure_months=tenure_months,
        )
        monthly_rate = (req.annual_interest_rate / 12.0) / 100.0
        factor = (1 + monthly_rate) ** req.tenure_months
        emi = req.principal * monthly_rate * factor / (factor - 1)
        total_payable = emi * req.tenure_months
        total_interest = total_payable - req.principal
        return {
            "principal_inr": round(req.principal, 2),
            "annual_interest_rate_percent": req.annual_interest_rate,
            "tenure_months": req.tenure_months,
            "monthly_emi_inr": round(emi, 2),
            "total_interest_inr": round(total_interest, 2),
            "total_payable_inr": round(total_payable, 2),
        }

    return await _execute_with_audit("anonymous_calculator", "calculate_emi", _run)


@mcp.tool()
async def get_loan_details(user_id: str) -> dict[str, Any]:
    """Retrieve active loans, outstanding principal, monthly EMI, and next EMI due date."""

    async def _run() -> dict[str, Any]:
        factory = get_session_factory()
        async with factory() as session:
            loans = (await session.scalars(select(Loan).where(Loan.user_id == user_id))).all()
            return {
                "active_loans": [
                    {
                        "loan_account_no": loan.loan_account_no,
                        "loan_type": loan.loan_type,
                        "principal_inr": float(loan.principal),
                        "interest_rate_pa": float(loan.interest_rate_pa),
                        "monthly_emi_inr": float(loan.monthly_emi),
                        "outstanding_balance_inr": float(loan.outstanding_balance),
                        "next_due_date": loan.next_due_date.isoformat(),
                    }
                    for loan in loans
                ]
            }

    return await _execute_with_audit(user_id, "get_loan_details", _run)


@mcp.tool()
async def get_fd_details(user_id: str) -> dict[str, Any]:
    """Retrieve customer's Fixed Deposit (FD) principal, interest rate, and maturity details."""

    async def _run() -> dict[str, Any]:
        factory = get_session_factory()
        async with factory() as session:
            fds = (await session.scalars(select(FixedDeposit).where(FixedDeposit.user_id == user_id))).all()
            return {
                "fixed_deposits": [
                    {
                        "fd_number": fd.fd_number,
                        "principal_inr": float(fd.principal),
                        "interest_rate_pa": float(fd.interest_rate_pa),
                        "maturity_date": fd.maturity_date.isoformat(),
                        "maturity_amount_inr": float(fd.maturity_amount),
                        "status": fd.status,
                    }
                    for fd in fds
                ]
            }

    return await _execute_with_audit(user_id, "get_fd_details", _run)


@mcp.tool()
async def get_rd_details(user_id: str) -> dict[str, Any]:
    """Retrieve customer's Recurring Deposit (RD) monthly installment and maturity details."""

    async def _run() -> dict[str, Any]:
        factory = get_session_factory()
        async with factory() as session:
            rds = (
                await session.scalars(select(RecurringDeposit).where(RecurringDeposit.user_id == user_id))
            ).all()
            return {
                "recurring_deposits": [
                    {
                        "rd_number": rd.rd_number,
                        "monthly_installment_inr": float(rd.monthly_installment),
                        "interest_rate_pa": float(rd.interest_rate_pa),
                        "installments_paid": f"{rd.installments_paid}/{rd.tenure_months}",
                        "maturity_date": rd.maturity_date.isoformat(),
                        "maturity_amount_inr": float(rd.maturity_amount),
                    }
                    for rd in rds
                ]
            }

    return await _execute_with_audit(user_id, "get_rd_details", _run)


@mcp.tool()
async def register_complaint(user_id: str, category: str, description: str) -> dict[str, Any]:
    """Register a new customer banking complaint and generate a unique tracking reference number."""

    async def _run() -> dict[str, Any]:
        req = ComplaintCreateRequest(user_id=user_id, category=category, description=description)
        ref_no = f"CMP-2026-{uuid.uuid4().hex[:4].upper()}"
        factory = get_session_factory()
        async with factory() as session:
            cust = await session.scalar(select(Customer).where(Customer.user_id == req.user_id))
            if cust is None:
                raise ValueError("Customer profile not found.")
            complaint = Complaint(
                user_id=req.user_id,
                reference_no=ref_no,
                category=req.category,
                description=req.description,
                status="open",
            )
            session.add(complaint)
            await session.commit()
        return {
            "reference_no": ref_no,
            "category": req.category,
            "complaint_status": "open",
            "message": f"Complaint registered successfully with reference {ref_no}.",
        }

    return await _execute_with_audit(user_id, "register_complaint", _run)


@mcp.tool()
async def check_complaint_status(user_id: str, reference_no: str) -> dict[str, Any]:
    """Check the current resolution status of a banking complaint using its reference number."""

    async def _run() -> dict[str, Any]:
        req = ComplaintStatusRequest(user_id=user_id, reference_no=reference_no)
        factory = get_session_factory()
        async with factory() as session:
            complaint = await session.scalar(
                select(Complaint).where(
                    and_(Complaint.user_id == req.user_id, Complaint.reference_no == req.reference_no)
                )
            )
            if complaint is None:
                raise ValueError(f"No complaint found with reference number {req.reference_no}.")
            return {
                "reference_no": complaint.reference_no,
                "category": complaint.category,
                "description": complaint.description,
                "complaint_status": complaint.status,
                "created_at": complaint.created_at.strftime("%Y-%m-%d %H:%M"),
            }

    return await _execute_with_audit(user_id, "check_complaint_status", _run)


@mcp.tool()
async def create_support_escalation(user_id: str, reason: str, priority: str = "high") -> dict[str, Any]:
    """Escalate urgent fraud reports, unauthorized transactions, or complex issues to a human bank officer."""

    async def _run() -> dict[str, Any]:
        req = EscalationCreateRequest(user_id=user_id, reason=reason, priority=priority.lower())
        ticket_no = f"ESC-2026-{uuid.uuid4().hex[:4].upper()}"
        factory = get_session_factory()
        async with factory() as session:
            cust = await session.scalar(select(Customer).where(Customer.user_id == req.user_id))
            if cust is None:
                raise ValueError("Customer profile not found.")
            escalation = SupportEscalation(
                user_id=req.user_id,
                ticket_no=ticket_no,
                reason=req.reason,
                priority=req.priority,
            )
            session.add(escalation)
            await session.commit()
        return {
            "escalation_ticket": ticket_no,
            "priority": req.priority,
            "assigned_queue": "Senior Banking & Fraud Officer Desk",
            "estimated_callback_minutes": 5 if req.priority == "urgent" else 15,
        }

    return await _execute_with_audit(user_id, "create_support_escalation", _run)


@mcp.tool()
async def simulate_demo_transaction(
    user_id: str,
    txn_type: str,
    amount: float,
    description: str = "Demo Voice Simulator Transfer",
    account_type: str = "savings",
) -> dict[str, Any]:
    """Simulate a demo credit or debit transaction on the savings or current account for live demonstration."""

    async def _run() -> dict[str, Any]:
        req = SimulateTransactionRequest(
            user_id=user_id,
            txn_type=txn_type.lower(),
            amount=Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            description=description,
        )
        acc = _account_type(account_type, default="savings")
        factory = get_session_factory()
        async with factory() as session:
            account = await session.scalar(
                select(BankAccount).where(
                    and_(BankAccount.user_id == req.user_id, BankAccount.account_type == acc)
                )
            )
            if account is None:
                raise ValueError(f"{acc.capitalize()} account not found.")
            if req.txn_type == "debit" and account.balance < req.amount:
                raise ValueError(f"Insufficient balance in {acc} account for simulated debit.")
            account.balance = (
                account.balance + req.amount if req.txn_type == "credit" else account.balance - req.amount
            )
            txn_ref = f"SIM{uuid.uuid4().hex[:8].upper()}"
            session.add(
                Transaction(
                    account_id=account.id,
                    user_id=req.user_id,
                    txn_ref=txn_ref,
                    txn_type=req.txn_type,
                    amount=req.amount,
                    description=req.description,
                    category="Demo Simulation",
                )
            )
            await session.commit()
            return {
                "txn_ref": txn_ref,
                "txn_type": req.txn_type,
                "amount_inr": float(req.amount),
                "account_type": acc,
                "updated_balance_inr": float(account.balance),
                "updated_savings_balance_inr": float(account.balance) if acc == "savings" else None,
            }

    return await _execute_with_audit(user_id, "simulate_demo_transaction", _run)


async def health_check(_request: Request) -> JSONResponse:
    settings = get_settings()
    return JSONResponse(
        {
            "status": "healthy",
            "service": settings.app_name,
            "transport": "streamable-http",
            "mcp_endpoint": "/mcp",
            "tools_count": 12,
        }
    )


def create_asgi_app() -> Starlette:
    if hasattr(mcp, "streamable_http_app"):
        mcp_sub_app = mcp.streamable_http_app()
    else:
        mcp_sub_app = mcp.sse_app()

    @asynccontextmanager
    async def lifespan(app: Starlette):
        await init_and_seed_db()
        logger.info('"VoiceBank MCP Server initialized and database seeded."')
        if hasattr(mcp, "session_manager"):
            async with mcp.session_manager.run():
                yield
        else:
            yield

    return Starlette(
        lifespan=lifespan,
        routes=[
            Route("/health", health_check, methods=["GET"]),
            Mount("/", app=mcp_sub_app),
        ],
    )


app = create_asgi_app()
if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run("voicebank_mcp.server:app", host="0.0.0.0", port=settings.port, reload=False)