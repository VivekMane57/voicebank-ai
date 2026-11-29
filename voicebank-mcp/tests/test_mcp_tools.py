import os
import pytest

# Use isolated SQLite database for automated test execution
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./test_voicebank_mcp.db"

from voicebank_mcp.database import get_engine, init_and_seed_db
from voicebank_mcp.server import (
    calculate_emi,
    check_complaint_status,
    create_support_escalation,
    get_account_balance,
    get_fd_details,
    get_loan_details,
    get_rd_details,
    get_recent_transactions,
    register_complaint,
    search_transactions,
    simulate_demo_transaction,
)


@pytest.fixture(scope="module", autouse=True)
async def setup_test_db():
    if os.path.exists("test_voicebank_mcp.db"):
        os.remove("test_voicebank_mcp.db")
    await init_and_seed_db()
    yield
    await get_engine().dispose()
    if os.path.exists("test_voicebank_mcp.db"):
        os.remove("test_voicebank_mcp.db")


async def test_get_account_balance():
    res = await get_account_balance(user_id="demo_user_01", account_type="savings")
    assert res["status"] == "ok"
    assert res["data"]["balance_inr"] == 45000.0


async def test_get_recent_and_search_transactions():
    recent = await get_recent_transactions(user_id="demo_user_01", limit=3)
    assert recent["status"] == "ok"
    assert recent["data"]["count"] == 3

    searched = await search_transactions(user_id="demo_user_01", min_amount=10000)
    assert searched["status"] == "ok"
    assert searched["data"]["matched_count"] >= 2


async def test_calculate_emi():
    res = await calculate_emi(principal=1000000, annual_interest_rate=8.5, tenure_months=120)
    assert res["status"] == "ok"
    assert res["data"]["monthly_emi_inr"] == 12398.57


async def test_loans_fd_rd():
    loans = await get_loan_details(user_id="demo_user_01")
    fds = await get_fd_details(user_id="demo_user_01")
    rds = await get_rd_details(user_id="demo_user_01")
    assert len(loans["data"]["active_loans"]) == 1
    assert len(fds["data"]["fixed_deposits"]) == 1
    assert len(rds["data"]["recurring_deposits"]) == 1


async def test_complaint_lifecycle_and_escalation():
    created = await register_complaint(
        user_id="demo_user_01",
        category="Card Block",
        description="Lost my debit card near Kolhapur station.",
    )
    assert created["status"] == "ok"
    ref_no = created["data"]["reference_no"]

    status = await check_complaint_status(user_id="demo_user_01", reference_no=ref_no)
    assert status["status"] == "ok"
    assert status["data"]["complaint_status"] == "open"

    esc = await create_support_escalation(
        user_id="demo_user_01", reason="Suspected unauthorized UPI request", priority="urgent"
    )
    assert esc["status"] == "ok"
    assert esc["data"]["escalation_ticket"].startswith("ESC-2026-")


async def test_simulate_transaction_and_unauthorized_user():
    sim = await simulate_demo_transaction(user_id="demo_user_01", txn_type="credit", amount=5000.0)
    assert sim["status"] == "ok"
    assert sim["data"]["updated_savings_balance_inr"] == 50000.0

    bad = await get_account_balance(user_id="hacker_999", account_type="savings")
    assert bad["status"] == "error"