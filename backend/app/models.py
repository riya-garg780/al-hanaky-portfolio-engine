"""SQLAlchemy ORM models — the platform's database schema.

Financial amounts use Numeric(24, 6); returns/weights use Numeric(18, 10).
Every extracted or derived figure keeps a link back to its source.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

Money = Numeric(24, 6)
Ratio = Numeric(18, 10)


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class TimestampMixin:
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# --------------------------------------------------------------------------- users & access
class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="analyst")  # admin|analyst|reviewer|readonly
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    all_clients: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # sees every client
    last_login_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    client_access: Mapped[list["UserClientAccess"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserClientAccess(Base):
    __tablename__ = "user_client_access"
    __table_args__ = (UniqueConstraint("user_id", "client_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    user: Mapped[User] = relationship(back_populates="client_access")


# --------------------------------------------------------------------------- reference data
class Client(TimestampMixin, Base):
    __tablename__ = "clients"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    client_type: Mapped[str] = mapped_column(String(50), default="family_office")
    base_currency: Mapped[str] = mapped_column(String(3), default="USD")
    aum: Mapped[Optional[Decimal]] = mapped_column(Numeric(24, 2))  # assets under management, as entered by the user
    investment_objective: Mapped[Optional[str]] = mapped_column(Text)
    risk_profile: Mapped[Optional[str]] = mapped_column(String(50))
    brand_color: Mapped[str] = mapped_column(String(7), default="#0B3D5C")
    brand_logo_key: Mapped[Optional[str]] = mapped_column(String(512))
    aliases: Mapped[list] = mapped_column(JSON, default=list)  # names used in bank reports
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    portfolios: Mapped[list["Portfolio"]] = relationship(back_populates="client")


class InvestmentManager(TimestampMixin, Base):
    __tablename__ = "investment_managers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    detection_keywords: Mapped[list] = mapped_column(JSON, default=list)
    # Methodology profile: return convention, fee treatment, etc. Used to flag comparability issues.
    profile: Mapped[dict] = mapped_column(JSON, default=dict)


class Portfolio(TimestampMixin, Base):
    __tablename__ = "portfolios"
    __table_args__ = (UniqueConstraint("client_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    manager_id: Mapped[Optional[int]] = mapped_column(ForeignKey("investment_managers.id"))
    name: Mapped[str] = mapped_column(String(255))
    account_number: Mapped[Optional[str]] = mapped_column(String(100), index=True)
    base_currency: Mapped[str] = mapped_column(String(3), default="USD")
    strategy: Mapped[Optional[str]] = mapped_column(String(100))  # e.g. balanced, growth, income
    investment_objective: Mapped[Optional[str]] = mapped_column(Text)
    risk_profile: Mapped[Optional[str]] = mapped_column(String(50))
    inception_date: Mapped[Optional[dt.date]] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    client: Mapped[Client] = relationship(back_populates="portfolios")
    manager: Mapped[Optional[InvestmentManager]] = relationship()


class ReportingPeriod(TimestampMixin, Base):
    __tablename__ = "reporting_periods"
    __table_args__ = (UniqueConstraint("client_id", "start_date", "end_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    label: Mapped[str] = mapped_column(String(100))
    start_date: Mapped[dt.date] = mapped_column(Date)
    end_date: Mapped[dt.date] = mapped_column(Date)
    frequency: Mapped[str] = mapped_column(String(20), default="quarterly")


class Security(TimestampMixin, Base):
    __tablename__ = "securities"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    isin: Mapped[Optional[str]] = mapped_column(String(12), unique=True)
    ticker: Mapped[Optional[str]] = mapped_column(String(32), index=True)
    other_identifier: Mapped[Optional[str]] = mapped_column(String(64))
    asset_class: Mapped[Optional[str]] = mapped_column(String(50))
    sector: Mapped[Optional[str]] = mapped_column(String(100))
    geography: Mapped[Optional[str]] = mapped_column(String(100))
    currency: Mapped[Optional[str]] = mapped_column(String(3))


class AssetClassification(TimestampMixin, Base):
    """Maps raw classification labels (e.g. 'Equities - US') to the standard taxonomy."""
    __tablename__ = "asset_classifications"
    __table_args__ = (UniqueConstraint("dimension", "raw_value"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    dimension: Mapped[str] = mapped_column(String(30))  # asset_class | sector | geography
    raw_value: Mapped[str] = mapped_column(String(255))
    standard_value: Mapped[str] = mapped_column(String(100))
    approved: Mapped[bool] = mapped_column(Boolean, default=True)


# --------------------------------------------------------------------------- workflow unit
class ReportingPackage(TimestampMixin, Base):
    """One reporting cycle for a client and period — the unit that moves through approval."""
    __tablename__ = "reporting_packages"
    __table_args__ = (UniqueConstraint("client_id", "period_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("reporting_periods.id"))
    name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(40), default="draft", index=True)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    analyst_approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    published_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    published_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    reconciliation: Mapped[dict] = mapped_column(JSON, default=dict)  # last reconciliation run (all checks, pass/fail)
    client: Mapped[Client] = relationship()
    period: Mapped[ReportingPeriod] = relationship()


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(primary_key=True)
    package_id: Mapped[int] = mapped_column(ForeignKey("reporting_packages.id", ondelete="CASCADE"), index=True)
    from_status: Mapped[str] = mapped_column(String(40))
    to_status: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(30))  # advance | reject | publish | reprocess
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    comment: Mapped[Optional[str]] = mapped_column(Text)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# --------------------------------------------------------------------------- documents & extraction
class UploadedReport(TimestampMixin, Base):
    __tablename__ = "uploaded_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    package_id: Mapped[Optional[int]] = mapped_column(ForeignKey("reporting_packages.id"), index=True)
    portfolio_id: Mapped[Optional[int]] = mapped_column(ForeignKey("portfolios.id"), index=True)
    manager_id: Mapped[Optional[int]] = mapped_column(ForeignKey("investment_managers.id"))
    period_id: Mapped[Optional[int]] = mapped_column(ForeignKey("reporting_periods.id"))
    filename: Mapped[str] = mapped_column(String(512))
    content_type: Mapped[Optional[str]] = mapped_column(String(128))
    file_type: Mapped[str] = mapped_column(String(20))  # pdf | scanned_pdf | xlsx | xls | csv | image
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_key: Mapped[str] = mapped_column(String(512))
    size_bytes: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="uploaded", index=True)
    detected: Mapped[dict] = mapped_column(JSON, default=dict)
    report_date: Mapped[Optional[dt.date]] = mapped_column(Date)
    period_start: Mapped[Optional[dt.date]] = mapped_column(Date)
    period_end: Mapped[Optional[dt.date]] = mapped_column(Date)
    currency: Mapped[Optional[str]] = mapped_column(String(3))
    report_type: Mapped[Optional[str]] = mapped_column(String(50))
    page_count: Mapped[Optional[int]] = mapped_column(Integer)
    duplicate_of_id: Mapped[Optional[int]] = mapped_column(ForeignKey("uploaded_reports.id"))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[Optional[str]] = mapped_column(Text)
    uploaded_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    processed_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    manager: Mapped[Optional[InvestmentManager]] = relationship()
    portfolio: Mapped[Optional[Portfolio]] = relationship()


class ExtractedValue(TimestampMixin, Base):
    """A single value extracted from a document, with full source trace."""
    __tablename__ = "extracted_values"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("uploaded_reports.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # metric | holding | allocation | return_series | transaction
    page: Mapped[Optional[int]] = mapped_column(Integer)
    source_ref: Mapped[Optional[str]] = mapped_column(String(255))  # e.g. "table 2, row 4" / "Sheet1!B7"
    raw_label: Mapped[str] = mapped_column(String(512))
    raw_value: Mapped[Optional[str]] = mapped_column(Text)
    normalized_label: Mapped[Optional[str]] = mapped_column(String(512), index=True)
    metric_code: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    dimension: Mapped[Optional[str]] = mapped_column(String(255))  # e.g. asset class for allocation rows
    std_value: Mapped[Optional[Decimal]] = mapped_column(Money)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)  # holding rows: standardized fields
    as_of_date: Mapped[Optional[dt.date]] = mapped_column(Date)
    currency: Mapped[Optional[str]] = mapped_column(String(3))
    unit: Mapped[Optional[str]] = mapped_column(String(20))  # amount | percent
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    mapping_rule_id: Mapped[Optional[int]] = mapped_column(ForeignKey("mapping_rules.id"))
    mapping_confidence: Mapped[Optional[float]] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending|approved|rejected
    override_value: Mapped[Optional[Decimal]] = mapped_column(Money)
    override_reason: Mapped[Optional[str]] = mapped_column(Text)
    issues: Mapped[list] = mapped_column(JSON, default=list)
    reviewed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    report: Mapped[UploadedReport] = relationship()


# --------------------------------------------------------------------------- standardized financial data
class Holding(TimestampMixin, Base):
    __tablename__ = "holdings"
    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id"), index=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("uploaded_reports.id", ondelete="CASCADE"), index=True)
    extracted_value_id: Mapped[Optional[int]] = mapped_column(ForeignKey("extracted_values.id", ondelete="SET NULL"))
    security_id: Mapped[Optional[int]] = mapped_column(ForeignKey("securities.id"))
    as_of_date: Mapped[dt.date] = mapped_column(Date, index=True)
    name: Mapped[str] = mapped_column(String(255))
    isin: Mapped[Optional[str]] = mapped_column(String(12))
    ticker: Mapped[Optional[str]] = mapped_column(String(32))
    asset_class: Mapped[Optional[str]] = mapped_column(String(50))
    sector: Mapped[Optional[str]] = mapped_column(String(100))
    geography: Mapped[Optional[str]] = mapped_column(String(100))
    currency: Mapped[Optional[str]] = mapped_column(String(3))
    quantity: Mapped[Optional[Decimal]] = mapped_column(Money)
    price: Mapped[Optional[Decimal]] = mapped_column(Money)
    market_value: Mapped[Optional[Decimal]] = mapped_column(Money)
    market_value_base: Mapped[Optional[Decimal]] = mapped_column(Money)
    cost_basis: Mapped[Optional[Decimal]] = mapped_column(Money)
    unrealized_gain: Mapped[Optional[Decimal]] = mapped_column(Money)
    realized_gain: Mapped[Optional[Decimal]] = mapped_column(Money)
    income: Mapped[Optional[Decimal]] = mapped_column(Money)
    period_return: Mapped[Optional[Decimal]] = mapped_column(Ratio)
    weight: Mapped[Optional[Decimal]] = mapped_column(Ratio)
    security: Mapped[Optional[Security]] = relationship()


class Transaction(TimestampMixin, Base):
    __tablename__ = "transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id"), index=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("uploaded_reports.id", ondelete="CASCADE"), index=True)
    extracted_value_id: Mapped[Optional[int]] = mapped_column(ForeignKey("extracted_values.id", ondelete="SET NULL"))
    trade_date: Mapped[dt.date] = mapped_column(Date)
    txn_type: Mapped[str] = mapped_column(String(40))
    description: Mapped[Optional[str]] = mapped_column(String(512))
    security_id: Mapped[Optional[int]] = mapped_column(ForeignKey("securities.id"))
    quantity: Mapped[Optional[Decimal]] = mapped_column(Money)
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[Optional[str]] = mapped_column(String(3))


class CashFlow(TimestampMixin, Base):
    __tablename__ = "cash_flows"
    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id"), index=True)
    report_id: Mapped[Optional[int]] = mapped_column(ForeignKey("uploaded_reports.id", ondelete="CASCADE"))
    flow_date: Mapped[dt.date] = mapped_column(Date)
    flow_type: Mapped[str] = mapped_column(String(30))  # contribution | withdrawal | fee | income
    amount: Mapped[Decimal] = mapped_column(Money)  # signed: + into portfolio, - out
    currency: Mapped[str] = mapped_column(String(3))
    source: Mapped[Optional[str]] = mapped_column(String(255))


class FinancialMetric(TimestampMixin, Base):
    """Approved, standardized metric for a portfolio at a date (or for a period ending at that date)."""
    __tablename__ = "financial_metrics"
    __table_args__ = (Index("ix_fm_portfolio_metric_date", "portfolio_id", "metric_code", "as_of_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id"), index=True)
    report_id: Mapped[Optional[int]] = mapped_column(ForeignKey("uploaded_reports.id", ondelete="CASCADE"))
    extracted_value_id: Mapped[Optional[int]] = mapped_column(ForeignKey("extracted_values.id", ondelete="SET NULL"))
    metric_code: Mapped[str] = mapped_column(String(64))
    dimension: Mapped[Optional[str]] = mapped_column(String(255))
    period_start: Mapped[Optional[dt.date]] = mapped_column(Date)
    as_of_date: Mapped[dt.date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(Money)
    unit: Mapped[str] = mapped_column(String(20), default="amount")
    currency: Mapped[Optional[str]] = mapped_column(String(3))
    methodology: Mapped[Optional[str]] = mapped_column(String(255))
    source_label: Mapped[Optional[str]] = mapped_column(String(512))


class FxRate(TimestampMixin, Base):
    __tablename__ = "fx_rates"
    __table_args__ = (UniqueConstraint("rate_date", "base_currency", "quote_currency", "source"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    rate_date: Mapped[dt.date] = mapped_column(Date, index=True)
    base_currency: Mapped[str] = mapped_column(String(3))
    quote_currency: Mapped[str] = mapped_column(String(3))
    rate: Mapped[Decimal] = mapped_column(Numeric(24, 10))  # 1 base = rate quote
    source: Mapped[str] = mapped_column(String(100))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)


# --------------------------------------------------------------------------- mapping
class MappingRule(TimestampMixin, Base):
    __tablename__ = "mapping_rules"
    __table_args__ = (Index("ix_mapping_lookup", "normalized_label", "scope", "manager_id", "client_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(20), default="global")  # global | manager | client
    manager_id: Mapped[Optional[int]] = mapped_column(ForeignKey("investment_managers.id"))
    client_id: Mapped[Optional[int]] = mapped_column(ForeignKey("clients.id"))
    source_label: Mapped[str] = mapped_column(String(512))
    normalized_label: Mapped[str] = mapped_column(String(512))
    metric_code: Mapped[str] = mapped_column(String(64))
    methodology_note: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="approved")  # suggested | approved | rejected
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))


class MappingHistory(Base):
    __tablename__ = "mapping_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("mapping_rules.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(30))
    snapshot: Mapped[dict] = mapped_column(JSON)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    comment: Mapped[Optional[str]] = mapped_column(Text)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# --------------------------------------------------------------------------- excel templates
class ExcelTemplate(TimestampMixin, Base):
    __tablename__ = "excel_templates"
    __table_args__ = (UniqueConstraint("client_id", "name", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    version: Mapped[int] = mapped_column(Integer, default=1)
    filename: Mapped[str] = mapped_column(String(512))
    storage_key: Mapped[str] = mapped_column(String(512))
    sha256: Mapped[str] = mapped_column(String(64))
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | archived
    uploaded_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))


class TemplateMapping(TimestampMixin, Base):
    """Maps a template cell (or a holdings table region) to a standard metric. Reusable across periods."""
    __tablename__ = "template_mappings"
    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("excel_templates.id", ondelete="CASCADE"), index=True)
    mapping_type: Mapped[str] = mapped_column(String(20), default="cell")  # cell | period_row | holdings_table
    sheet: Mapped[str] = mapped_column(String(255))
    cell: Mapped[str] = mapped_column(String(20))  # cell ref; for period_row: label cell; table: header row start
    metric_code: Mapped[Optional[str]] = mapped_column(String(64))
    dimension: Mapped[Optional[str]] = mapped_column(String(255))
    portfolio_id: Mapped[Optional[int]] = mapped_column(ForeignKey("portfolios.id"))
    label: Mapped[Optional[str]] = mapped_column(String(512))
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    allow_formula_override: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="suggested")  # suggested | approved | rejected
    confidence: Mapped[Optional[float]] = mapped_column(Float)
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))


class TemplateRun(TimestampMixin, Base):
    __tablename__ = "template_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("excel_templates.id"), index=True)
    package_id: Mapped[Optional[int]] = mapped_column(ForeignKey("reporting_packages.id"))
    portfolio_ids: Mapped[list] = mapped_column(JSON, default=list)
    as_of_date: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(40), default="completed")  # completed | completed_with_exceptions
    change_log: Mapped[list] = mapped_column(JSON, default=list)
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    output_report_id: Mapped[Optional[int]] = mapped_column(ForeignKey("generated_reports.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))


# --------------------------------------------------------------------------- benchmarks
class Benchmark(TimestampMixin, Base):
    __tablename__ = "benchmarks"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    family: Mapped[str] = mapped_column(String(50))  # S&P | MSCI | Tadawul | Bloomberg | Cash | Composite | Custom
    asset_class: Mapped[str] = mapped_column(String(50))
    region: Mapped[str] = mapped_column(String(100))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    return_type: Mapped[str] = mapped_column(String(20), default="total_return")  # total_return | price | net_total_return
    provider: Mapped[Optional[str]] = mapped_column(String(100))
    description: Mapped[Optional[str]] = mapped_column(Text)
    universe: Mapped[Optional[str]] = mapped_column(Text)
    risk_level: Mapped[Optional[str]] = mapped_column(String(20))
    license_required: Mapped[bool] = mapped_column(Boolean, default=True)
    is_composite: Mapped[bool] = mapped_column(Boolean, default=False)
    components: Mapped[list] = mapped_column(JSON, default=list)  # [{benchmark_code, weight}]
    rebalance: Mapped[Optional[str]] = mapped_column(String(20))  # monthly | quarterly | annual | none
    client_id: Mapped[Optional[int]] = mapped_column(ForeignKey("clients.id"))  # custom composites
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class BenchmarkDataset(TimestampMixin, Base):
    __tablename__ = "benchmark_datasets"
    id: Mapped[int] = mapped_column(primary_key=True)
    benchmark_id: Mapped[int] = mapped_column(ForeignKey("benchmarks.id"), index=True)
    provider: Mapped[str] = mapped_column(String(100))
    source_description: Mapped[str] = mapped_column(String(512))
    filename: Mapped[Optional[str]] = mapped_column(String(512))
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | approved | rejected
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    imported_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    benchmark: Mapped[Benchmark] = relationship()


class BenchmarkObservation(Base):
    __tablename__ = "benchmark_observations"
    __table_args__ = (UniqueConstraint("dataset_id", "obs_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    benchmark_id: Mapped[int] = mapped_column(ForeignKey("benchmarks.id"), index=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("benchmark_datasets.id", ondelete="CASCADE"), index=True)
    obs_date: Mapped[dt.date] = mapped_column(Date, index=True)
    level: Mapped[Optional[Decimal]] = mapped_column(Numeric(24, 8))
    period_return: Mapped[Optional[Decimal]] = mapped_column(Ratio)


class BenchmarkAssignment(TimestampMixin, Base):
    __tablename__ = "benchmark_assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id"), index=True)
    benchmark_id: Mapped[int] = mapped_column(ForeignKey("benchmarks.id"))
    status: Mapped[str] = mapped_column(String(20), default="recommended")  # recommended|approved|overridden|rejected
    score: Mapped[Optional[float]] = mapped_column(Float)
    justification: Mapped[dict] = mapped_column(JSON, default=dict)
    analyst_rationale: Mapped[Optional[str]] = mapped_column(Text)
    decided_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    benchmark: Mapped[Benchmark] = relationship()


# --------------------------------------------------------------------------- analytics outputs
class AnalysisRun(TimestampMixin, Base):
    __tablename__ = "analysis_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    package_id: Mapped[Optional[int]] = mapped_column(ForeignKey("reporting_packages.id"))
    kind: Mapped[str] = mapped_column(String(30))  # comparison | benchmark
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))


class CalculatedMetric(TimestampMixin, Base):
    __tablename__ = "calculated_metrics"
    id: Mapped[int] = mapped_column(primary_key=True)
    analysis_run_id: Mapped[int] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"), index=True)
    portfolio_id: Mapped[Optional[int]] = mapped_column(ForeignKey("portfolios.id"))
    benchmark_id: Mapped[Optional[int]] = mapped_column(ForeignKey("benchmarks.id"))
    metric_code: Mapped[str] = mapped_column(String(64))
    value: Mapped[Optional[Decimal]] = mapped_column(Numeric(24, 10))
    methodology: Mapped[Optional[str]] = mapped_column(String(255))
    inputs: Mapped[dict] = mapped_column(JSON, default=dict)


class ReconciliationException(TimestampMixin, Base):
    __tablename__ = "reconciliation_exceptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    package_id: Mapped[Optional[int]] = mapped_column(ForeignKey("reporting_packages.id", ondelete="CASCADE"), index=True)
    report_id: Mapped[Optional[int]] = mapped_column(ForeignKey("uploaded_reports.id", ondelete="CASCADE"), index=True)
    portfolio_id: Mapped[Optional[int]] = mapped_column(ForeignKey("portfolios.id"))
    template_run_id: Mapped[Optional[int]] = mapped_column(ForeignKey("template_runs.id", ondelete="CASCADE"))
    check_code: Mapped[str] = mapped_column(String(64))
    category: Mapped[str] = mapped_column(String(30), default="reconciliation")  # extraction | reconciliation | excel | benchmark
    severity: Mapped[str] = mapped_column(String(10))  # critical | warning | info
    message: Mapped[str] = mapped_column(Text)
    expected: Mapped[Optional[Decimal]] = mapped_column(Money)
    actual: Mapped[Optional[Decimal]] = mapped_column(Money)
    difference: Mapped[Optional[Decimal]] = mapped_column(Money)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | resolved | accepted
    resolution_note: Mapped[Optional[str]] = mapped_column(Text)
    resolved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))


class GeneratedReport(TimestampMixin, Base):
    __tablename__ = "generated_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    package_id: Mapped[Optional[int]] = mapped_column(ForeignKey("reporting_packages.id"))
    kind: Mapped[str] = mapped_column(String(40))  # excel_workbook | change_log | mapping_report | ... | pptx | pdf | package_zip
    title: Mapped[str] = mapped_column(String(512))
    filename: Mapped[str] = mapped_column(String(512))
    storage_key: Mapped[str] = mapped_column(String(512))
    sha256: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | published
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))


class AIInsight(TimestampMixin, Base):
    __tablename__ = "ai_insights"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    package_id: Mapped[Optional[int]] = mapped_column(ForeignKey("reporting_packages.id"))
    question: Mapped[str] = mapped_column(Text)
    intent: Mapped[Optional[str]] = mapped_column(String(50))
    response: Mapped[dict] = mapped_column(JSON, default=dict)
    provider: Mapped[str] = mapped_column(String(50), default="deterministic")
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | rejected
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    reviewed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    review_comment: Mapped[Optional[str]] = mapped_column(Text)


# --------------------------------------------------------------------------- platform operations
class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_entity", "entity", "entity_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity: Mapped[Optional[str]] = mapped_column(String(64))
    entity_id: Mapped[Optional[str]] = mapped_column(String(64))
    client_id: Mapped[Optional[int]] = mapped_column(ForeignKey("clients.id"), index=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64))


class ProcessingJob(TimestampMixin, Base):
    __tablename__ = "processing_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)  # queued|running|succeeded|failed
    client_id: Mapped[Optional[int]] = mapped_column(ForeignKey("clients.id"))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[Optional[str]] = mapped_column(Text)
    started_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))


class PlatformSetting(Base):
    __tablename__ = "platform_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))


class DataProvider(TimestampMixin, Base):
    """Configured market-data / benchmark provider. Secrets are referenced by env-var name, never stored."""
    __tablename__ = "data_providers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    kind: Mapped[str] = mapped_column(String(30))  # csv_import | rest_api | bloomberg | msci | sp | tadawul
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    secret_env_var: Mapped[Optional[str]] = mapped_column(String(100))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    license_note: Mapped[Optional[str]] = mapped_column(Text)
    last_status: Mapped[Optional[str]] = mapped_column(String(255))


class ReportingSchedule(TimestampMixin, Base):
    __tablename__ = "reporting_schedules"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    frequency: Mapped[str] = mapped_column(String(20))  # monthly | quarterly | annual
    day_offset: Mapped[int] = mapped_column(Integer, default=10)  # days after period end
    template_id: Mapped[Optional[int]] = mapped_column(ForeignKey("excel_templates.id"))
    next_run_date: Mapped[dt.date] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
