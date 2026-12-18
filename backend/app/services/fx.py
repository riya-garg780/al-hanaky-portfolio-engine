"""Currency conversion using stored FX rates only. Missing rates raise — rates are never assumed."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import FxRate

MAX_STALENESS_DAYS = 7


class FxRateMissing(Exception):
    pass


def get_rate(db: Session, from_ccy: str, to_ccy: str, on: dt.date) -> tuple[Decimal, dict]:
    if from_ccy == to_ccy:
        return Decimal(1), {"rate": "1", "source": "identity", "date": on.isoformat()}
    lo = on - dt.timedelta(days=MAX_STALENESS_DAYS)
    for base, quote, invert in ((from_ccy, to_ccy, False), (to_ccy, from_ccy, True)):
        r = db.execute(select(FxRate).where(FxRate.base_currency == base, FxRate.quote_currency == quote,
                                            FxRate.rate_date <= on, FxRate.rate_date >= lo)
                       .order_by(FxRate.rate_date.desc())).scalars().first()
        if r:
            rate = (Decimal(1) / Decimal(str(r.rate))) if invert else Decimal(str(r.rate))
            return rate, {"rate": str(rate), "pair": f"{base}/{quote}", "inverted": invert, "date": r.rate_date.isoformat(),
                          "source": r.source, "synthetic": r.is_synthetic}
    raise FxRateMissing(f"No FX rate {from_ccy}->{to_ccy} within {MAX_STALENESS_DAYS} days before {on}")


def convert(db: Session, amount: Decimal, from_ccy: str, to_ccy: str, on: dt.date) -> tuple[Decimal, dict]:
    rate, info = get_rate(db, from_ccy, to_ccy, on)
    return (Decimal(str(amount)) * rate), info
