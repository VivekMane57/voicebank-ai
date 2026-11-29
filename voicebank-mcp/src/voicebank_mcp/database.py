from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import AsyncGenerator

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    select,
)
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from voicebank_mcp.config import get_settings


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    phone_masked: Mapped[str] = mapped_column(String(20), nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(10), default="mr")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class BankAccount(Base):
    __tablename__ = "bank_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("customers.user_id", ondelete="CASCADE"), index=True)
    account_number_masked: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    account_type: Mapped[str] = mapped_column(String(20), nullable=False)  # savings | current
    balance: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    ifsc_code: Mapped[str] = mapped_column(String(15), default="VBNK0000412")
    status: Mapped[str] = mapped_column(String(20), default="active")


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_id: Mapped[str] = mapped_column(ForeignKey("bank_accounts.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    txn_ref: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    txn_type: Mapped[str] = mapped_column(String(10), nullable=False)  # credit | debit
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    txn_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)

    __table_args__ = (Index("ix_txn_user_date", "user_id", "txn_date"),)


class Loan(Base):
    __tablename__ = "loans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("customers.user_id", ondelete="CASCADE"), index=True)
    loan_account_no: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    loan_type: Mapped[str] = mapped_column(String(40), nullable=False)
    principal: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    interest_rate_pa: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    tenure_months: Mapped[int] = mapped_column(Integer, nullable=False)
    monthly_emi: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    outstanding_balance: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    next_due_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active")


class FixedDeposit(Base):
    __tablename__ = "fixed_deposits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("customers.user_id", ondelete="CASCADE"), index=True)
    fd_number: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    principal: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    interest_rate_pa: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    maturity_date: Mapped[date] = mapped_column(Date, nullable=False)
    maturity_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active")


class RecurringDeposit(Base):
    __tablename__ = "recurring_deposits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("customers.user_id", ondelete="CASCADE"), index=True)
    rd_number: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    monthly_installment: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    interest_rate_pa: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    tenure_months: Mapped[int] = mapped_column(Integer, nullable=False)
    installments_paid: Mapped[int] = mapped_column(Integer, nullable=False)
    maturity_date: Mapped[date] = mapped_column(Date, nullable=False)
    maturity_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active")


class Complaint(Base):
    __tablename__ = "complaints"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("customers.user_id", ondelete="CASCADE"), index=True)
    reference_no: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SupportEscalation(Base):
    __tablename__ = "support_escalations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("customers.user_id", ondelete="CASCADE"), index=True)
    ticket_no: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(20), default="high")
    status: Mapped[str] = mapped_column(String(20), default="queued_for_officer")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ToolExecutionLog(Base):
    __tablename__ = "tool_execution_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    tool_name: Mapped[str] = mapped_column(String(80), index=True)
    status: Mapped[str] = mapped_column(String(20))  # ok | error
    duration_ms: Mapped[int] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.normalized_database_url,
            echo=False,
            pool_pre_ping=True,
            pool_recycle=280,
            pool_size=5,
            max_overflow=5,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def init_and_seed_db() -> None:
    """Create all tables and populate realistic Indian banking demo data if empty."""
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = get_session_factory()
    async with factory() as session:
        existing = await session.scalar(select(Customer).where(Customer.user_id == "demo_user_01"))
        if existing is not None:
            return

        now = utc_now()
        today = date.today()

        demo_customer = Customer(
            user_id="demo_user_01",
            full_name="Vivek Mane",
            email="vivek.demo@voicebank.in",
            phone_masked="+91-XXXXXX0328",
            preferred_language="mr",
        )
        session.add(demo_customer)
        await session.flush()

        savings = BankAccount(
            id="acc-savings-01",
            user_id="demo_user_01",
            account_number_masked="XXXX-XXXX-4821",
            account_type="savings",
            balance=Decimal("45000.00"),
            currency="INR",
            ifsc_code="VBNK0000412",
        )
        current = BankAccount(
            id="acc-current-01",
            user_id="demo_user_01",
            account_number_masked="XXXX-XXXX-9104",
            account_type="current",
            balance=Decimal("120000.00"),
            currency="INR",
            ifsc_code="VBNK0000412",
        )
        session.add_all([savings, current])
        await session.flush()

        sample_txns = [
            ("TXN2026112401", "debit", Decimal("450.00"), "UPI/Swiggy Food Order", "Food & Dining", 1),
            ("TXN2026112202", "debit", Decimal("1499.00"), "UPI/Amazon Pay India", "Shopping", 3),
            ("TXN2026112003", "credit", Decimal("85000.00"), "NEFT/Monthly Salary Credit", "Income", 5),
            ("TXN2026111804", "debit", Decimal("21696.00"), "ACH/Home Loan EMI Auto-Debit", "Loan EMI", 7),
            ("TXN2026111505", "debit", Decimal("1250.00"), "UPI/MSEB Electricity Bill Pune", "Utilities", 10),
            ("TXN2026111206", "debit", Decimal("799.00"), "UPI/JioFiber Broadband", "Utilities", 13),
            ("TXN2026110807", "credit", Decimal("5000.00"), "IMPS/Client Consultation Fee", "Income", 17),
            ("TXN2026110408", "debit", Decimal("3200.00"), "POS/DMart Kolhapur Groceries", "Groceries", 21),
        ]
        for ref, t_type, amt, desc, cat, days_ago in sample_txns:
            session.add(
                Transaction(
                    account_id="acc-savings-01",
                    user_id="demo_user_01",
                    txn_ref=ref,
                    txn_type=t_type,
                    amount=amt,
                    description=desc,
                    category=cat,
                    txn_date=now - timedelta(days=days_ago),
                )
            )
        session.add(
            Loan(
                user_id="demo_user_01",
                loan_account_no="LN-HOME-88412",
                loan_type="Home Loan",
                principal=Decimal("2500000.00"),
                interest_rate_pa=Decimal("8.50"),
                tenure_months=240,
                monthly_emi=Decimal("21696.00"),
                outstanding_balance=Decimal("2145000.00"),
                next_due_date=today + timedelta(days=12),
            )
        )
        session.add(
            FixedDeposit(
                user_id="demo_user_01",
                fd_number="FD-2026-5501",
                principal=Decimal("100000.00"),
                interest_rate_pa=Decimal("7.10"),
                start_date=today - timedelta(days=180),
                maturity_date=today + timedelta(days=185),
                maturity_amount=Decimal("107290.00"),
            )
        )
        session.add(
            RecurringDeposit(
                user_id="demo_user_01",
                rd_number="RD-2026-3309",
                monthly_installment=Decimal("5000.00"),
                interest_rate_pa=Decimal("6.75"),
                tenure_months=24,
                installments_paid=9,
                maturity_date=today + timedelta(days=450),
                maturity_amount=Decimal("128650.00"),
            )
        )
        session.add(
            Complaint(
                user_id="demo_user_01",
                reference_no="CMP-2026-1001",
                category="UPI Transaction Delay",
                description="UPI payment of Rs 1,250 debited twice during merchant scan.",
                status="in_progress",
            )
        )
        await session.commit()