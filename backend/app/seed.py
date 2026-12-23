"""Seed reference data and (optionally) clearly labelled SYNTHETIC demo data.

Usage:
    python -m app.seed                       # reference data + admin (SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD)
    python -m app.seed --demo                # also synthetic demo users, client and portfolios (development only)
    python -m app.seed --purge-synthetic     # remove the synthetic demo client, its data and the demo users' access
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from .catalog import MANAGER_PROFILES
from .db import Base, SessionLocal, engine
from .models import Client, DataProvider, InvestmentManager, Portfolio, User, UserClientAccess
from .security import hash_password, validate_password_strength
from .services.benchmarks import seed_catalog
from .services.mapping import seed_default_rules

DEMO_CLIENT = "Synthetic Family Office Alpha"
DEMO_PORTFOLIOS = [
    ("JPM", "JPM Global Balanced", "JPM-100245", "USD", "balanced"),
    ("CITI", "Citi US Growth", "CITI-778812", "USD", "growth"),
    ("BARC", "Barclays GCC Income", "BARC-55120", "SAR", "income"),
]
PROVIDERS = [
    ("Manual CSV import (approved files)", "csv_import", None, True, "Analyst uploads vendor files obtained under the firm's licences."),
    ("S&P Dow Jones Indices API", "rest_api", "SPDJI_API_KEY", False, "Licensed. Requires an S&P DJI data licence and API credentials."),
    ("MSCI Index API", "rest_api", "MSCI_API_KEY", False, "Licensed. Requires an MSCI index data licence."),
    ("Bloomberg Data License", "rest_api", "BLOOMBERG_API_KEY", False, "Licensed. Requires Bloomberg Data License / B-PIPE entitlements."),
    ("Saudi Exchange (Tadawul) data feed", "rest_api", "TADAWUL_API_KEY", False, "Licensed. Requires a Saudi Exchange market-data agreement."),
]


def upsert_user(db: Session, email: str, name: str, role: str, password: str) -> User:
    u = db.execute(select(User).where(User.email == email.lower())).scalars().first()
    if u:
        return u
    u = User(email=email.lower(), full_name=name, role=role, password_hash=hash_password(password))
    db.add(u)
    db.flush()
    return u


def seed_reference(db: Session) -> dict:
    out = {"managers": 0, "providers": 0}
    for m in MANAGER_PROFILES:
        if not db.execute(select(InvestmentManager).where(InvestmentManager.code == m["code"])).scalars().first():
            db.add(InvestmentManager(code=m["code"], name=m["name"], detection_keywords=m["keywords"], profile=m["profile"]))
            out["managers"] += 1
    for name, kind, env, enabled, note in PROVIDERS:
        if not db.execute(select(DataProvider).where(DataProvider.name == name)).scalars().first():
            db.add(DataProvider(name=name, kind=kind, secret_env_var=env, enabled=enabled, license_note=note,
                                config={} if kind == "csv_import" else {"base_url": "", "series_path": "", "auth_header": "Authorization"},
                                last_status="not configured" if kind != "csv_import" else "ready"))
            out["providers"] += 1
    db.flush()
    out["mapping_rules"] = seed_default_rules(db)
    out["benchmarks"] = seed_catalog(db)
    return out


def seed_demo(db: Session, password: str) -> dict:
    users = {
        "analyst": upsert_user(db, "analyst@synthetic.example", "Synthetic Analyst", "analyst", password),
        "reviewer": upsert_user(db, "reviewer@synthetic.example", "Synthetic Reviewer", "reviewer", password),
        "readonly": upsert_user(db, "readonly@synthetic.example", "Synthetic Read-only", "readonly", password),
    }
    c = db.execute(select(Client).where(Client.name == DEMO_CLIENT)).scalars().first()
    if not c:
        c = Client(name=DEMO_CLIENT, code="SYN-ALPHA", client_type="family_office", base_currency="USD", is_synthetic=True,
                   investment_objective="Long-term real capital growth with moderate income (SYNTHETIC)", risk_profile="moderate",
                   aliases=["Synthetic FO Alpha", "SYNTHETIC FAMILY OFFICE ALPHA"])
        db.add(c)
        db.flush()
    for u in users.values():
        if not db.execute(select(UserClientAccess).where(UserClientAccess.user_id == u.id, UserClientAccess.client_id == c.id)).first():
            db.add(UserClientAccess(user_id=u.id, client_id=c.id))
    mgr = {m.code: m.id for m in db.execute(select(InvestmentManager)).scalars()}
    for code, name, acct, ccy, strat in DEMO_PORTFOLIOS:
        if not db.execute(select(Portfolio).where(Portfolio.client_id == c.id, Portfolio.name == name)).scalars().first():
            db.add(Portfolio(client_id=c.id, manager_id=mgr[code], name=name, account_number=acct, base_currency=ccy, strategy=strat,
                             inception_date=dt.date(2020, 1, 1)))
    db.flush()
    return {"client_id": c.id, "users": list(users)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="Create SYNTHETIC demo users/client/portfolios (development only)")
    ap.add_argument("--purge-synthetic", action="store_true", help="Delete the SYNTHETIC demo client and its data, deactivate demo users")
    ap.add_argument("--create-tables", action="store_true", help="Create tables directly (dev/test). Production uses Alembic.")
    a = ap.parse_args(argv)
    if a.create_tables:
        Base.metadata.create_all(engine)
    email, pw = os.getenv("SEED_ADMIN_EMAIL"), os.getenv("SEED_ADMIN_PASSWORD")
    with SessionLocal() as db:
        print("reference:", seed_reference(db))
        if email and pw:
            validate_password_strength(pw)
            upsert_user(db, email, "Platform Administrator", "admin", pw)
            print("admin user ensured:", email)
        elif not db.execute(select(User).where(User.role == "admin")).first():
            print("WARNING: no administrator exists. Set SEED_ADMIN_EMAIL and SEED_ADMIN_PASSWORD and re-run.", file=sys.stderr)
        if a.purge_synthetic:
            from .services.simple import purge_synthetic
            print("removed demo data:", purge_synthetic(db))
        if a.demo:
            dpw = os.getenv("DEMO_PASSWORD")
            if not dpw:
                print("--demo requires DEMO_PASSWORD (min 10 chars, mixed case + digit)", file=sys.stderr)
                return 2
            validate_password_strength(dpw)
            print("SYNTHETIC demo:", seed_demo(db, dpw))
        db.commit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
