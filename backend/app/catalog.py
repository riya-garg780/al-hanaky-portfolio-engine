"""Standard financial data structure: metric catalog, taxonomies, default synonyms and bank profiles."""
from __future__ import annotations

# code -> (name, category, unit, description)
METRICS: dict[str, dict] = {
    "opening_value": {"name": "Opening Portfolio Value", "category": "valuation", "unit": "amount"},
    "closing_value": {"name": "Closing Portfolio Value", "category": "valuation", "unit": "amount"},
    "contributions": {"name": "Contributions", "category": "cash_flow", "unit": "amount"},
    "withdrawals": {"name": "Withdrawals", "category": "cash_flow", "unit": "amount"},
    "net_flows": {"name": "Net Contributions / (Withdrawals)", "category": "cash_flow", "unit": "amount"},
    "dividend_income": {"name": "Dividend Income", "category": "income", "unit": "amount"},
    "interest_income": {"name": "Interest Income", "category": "income", "unit": "amount"},
    "investment_income": {"name": "Total Investment Income", "category": "income", "unit": "amount"},
    "realized_gain": {"name": "Realized Gain/Loss", "category": "gains", "unit": "amount"},
    "unrealized_gain": {"name": "Unrealized Gain/Loss", "category": "gains", "unit": "amount"},
    "change_in_value": {"name": "Change in Market Value (Capital Appreciation)", "category": "gains", "unit": "amount"},
    "management_fees": {"name": "Management Fees", "category": "fees", "unit": "amount"},
    "other_fees": {"name": "Other Fees & Charges", "category": "fees", "unit": "amount"},
    "total_fees": {"name": "Total Fees", "category": "fees", "unit": "amount"},
    "cash_balance": {"name": "Cash Balance", "category": "valuation", "unit": "amount"},
    "accrued_income": {"name": "Accrued Income", "category": "income", "unit": "amount"},
    "period_return": {"name": "Portfolio Return (Period, reported)", "category": "performance", "unit": "percent"},
    "gross_return": {"name": "Portfolio Return (Gross of fees, reported)", "category": "performance", "unit": "percent"},
    "ytd_return": {"name": "Year-to-Date Return (reported)", "category": "performance", "unit": "percent"},
    "itd_return": {"name": "Since-Inception Return (reported)", "category": "performance", "unit": "percent"},
    "reported_benchmark_return": {"name": "Benchmark Return (reported by manager)", "category": "performance", "unit": "percent"},
    "monthly_return": {"name": "Monthly Return (reported history)", "category": "performance", "unit": "percent"},
    "monthly_benchmark_return": {"name": "Monthly Benchmark Return (reported history)", "category": "performance", "unit": "percent"},
    "holdings_total": {"name": "Total of Holdings (reported)", "category": "valuation", "unit": "amount"},
    "allocation_value": {"name": "Asset Allocation — Market Value", "category": "allocation", "unit": "amount"},
    "allocation_weight": {"name": "Asset Allocation — Weight", "category": "allocation", "unit": "percent"},
}

# Metrics for which a matching label does NOT guarantee matching methodology.
METHODOLOGY_SENSITIVE = {"period_return", "gross_return", "ytd_return", "itd_return", "reported_benchmark_return",
                         "monthly_return", "change_in_value", "investment_income", "unrealized_gain", "total_fees"}

# Default reusable synonyms (seeded as approved *global* mapping rules).
DEFAULT_SYNONYMS: dict[str, list[str]] = {
    "opening_value": ["Beginning Market Value", "Opening Value", "Opening Portfolio Value", "Beginning Value",
                      "Starting Value", "Opening Balance", "Value at Start of Period", "Opening Net Assets"],
    "closing_value": ["Ending Market Value", "Closing Value", "Closing Portfolio Value", "Ending Value",
                      "Total Portfolio Value", "Closing Balance", "Value at End of Period", "Closing Net Assets",
                      "Total Market Value", "Portfolio Total"],
    "contributions": ["Contributions", "Deposits", "Additions", "Cash In", "Inflows", "Capital Contributions",
                      "Net Additions"],
    "withdrawals": ["Withdrawals", "Distributions", "Cash Out", "Outflows", "Redemptions", "Capital Withdrawals"],
    "net_flows": ["Net Contributions/Withdrawals", "Net Cash Flow", "Net Flows", "Net Deposits/Withdrawals"],
    "dividend_income": ["Dividends", "Dividend Income", "Dividends Received"],
    "interest_income": ["Interest", "Interest Income", "Coupon Income", "Coupons Received", "Interest Received"],
    "investment_income": ["Income Earned", "Investment Income", "Total Income", "Income", "Net Income Received"],
    "realized_gain": ["Realized Gain/Loss", "Realized Profit/Loss", "Realised Gain/Loss", "Realised Gains",
                      "Realized Gains", "Net Realized Gain/Loss", "Realised P&L", "Realized P&L"],
    "unrealized_gain": ["Unrealized Gain/Loss", "Unrealized Profit/Loss", "Unrealized Capital Appreciation",
                        "Unrealised P&L", "Unrealized P&L", "Unrealised Gain/Loss", "Unrealized Gains"],
    "change_in_value": ["Change in Investment Value", "Change in Market Value", "Market Appreciation",
                        "Capital Appreciation", "Market Movement", "Investment Gain/Loss", "Change in Value"],
    "management_fees": ["Management Fees", "Advisory Fees", "Management Fee", "Investment Management Fees",
                        "Portfolio Management Fees"],
    "other_fees": ["Custody Fees", "Other Fees", "Transaction Charges", "Bank Charges", "Other Charges"],
    "total_fees": ["Total Fees", "Fees and Charges", "Total Fees & Charges"],
    "cash_balance": ["Cash Balance", "Cash", "Cash & Equivalents Balance", "Cash Holdings", "Available Cash"],
    "accrued_income": ["Accrued Income", "Accrued Interest"],
    "period_return": ["Net Return", "Portfolio Return", "Time-Weighted Return", "Period Return",
                      "Performance (Net)", "Net Performance", "Return Net of Fees", "Net TWR", "Quarter Return"],
    "gross_return": ["Gross Return", "Performance (Gross)", "Return Gross of Fees", "Gross TWR"],
    "ytd_return": ["YTD Return", "Year to Date Return", "Return YTD", "Performance YTD"],
    "itd_return": ["Since Inception Return", "Return Since Inception", "ITD Return"],
    "reported_benchmark_return": ["Benchmark Return", "Reference Index Return", "Benchmark Performance",
                                  "Index Return"],
}

ASSET_CLASSES = ["Equities", "Fixed Income", "Cash", "Real Estate", "Private Equity", "Alternatives", "Commodities", "Other"]

ASSET_CLASS_SYNONYMS: dict[str, list[str]] = {
    "Equities": ["equity", "equities", "stocks", "shares", "common stock", "listed equity", "equity funds",
                 "global equities", "us equities", "emerging market equities", "gcc equities"],
    "Fixed Income": ["fixed income", "bonds", "bond", "fixed-income", "credit", "government bonds", "corporate bonds",
                     "sukuk", "treasuries", "bond funds", "debt"],
    "Cash": ["cash", "cash & equivalents", "cash and equivalents", "money market", "liquidity", "deposits",
             "cash & cash equivalents", "short-term investments"],
    "Real Estate": ["real estate", "property", "reits", "reit", "real assets"],
    "Private Equity": ["private equity", "pe", "private markets", "venture capital", "buyout"],
    "Alternatives": ["alternatives", "alternative investments", "hedge funds", "hedge fund", "absolute return",
                     "structured products", "private credit", "infrastructure"],
    "Commodities": ["commodities", "commodity", "gold", "precious metals"],
}

GEOGRAPHY_SYNONYMS: dict[str, list[str]] = {
    "United States": ["us", "usa", "united states", "u.s.", "north america", "america"],
    "Saudi Arabia": ["saudi arabia", "ksa", "sa", "saudi"],
    "GCC (ex-KSA)": ["uae", "united arab emirates", "kuwait", "qatar", "bahrain", "oman", "gcc"],
    "Europe": ["europe", "eurozone", "uk", "united kingdom", "germany", "france", "switzerland", "netherlands"],
    "Japan": ["japan"],
    "Asia Pacific ex-Japan": ["asia", "asia pacific", "apac", "china", "hong kong", "india", "singapore", "australia",
                              "korea", "taiwan"],
    "Emerging Markets": ["emerging markets", "em", "latin america", "brazil", "mexico", "south africa"],
    "Global": ["global", "world", "international", "multi-region"],
}

CURRENCY_SYMBOLS = {"$": "USD", "US$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "SAR": "SAR", "SR": "SAR",
                    "AED": "AED", "CHF": "CHF", "KWD": "KWD", "QAR": "QAR", "BHD": "BHD", "OMR": "OMR"}
ISO_CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CHF", "SAR", "AED", "KWD", "QAR", "BHD", "OMR", "CAD", "AUD", "HKD",
                  "SGD", "CNY", "INR", "EGP"}

# Holdings-table column header synonyms -> standard field.
HOLDING_COLUMNS: dict[str, list[str]] = {
    "name": ["security", "security name", "description", "instrument", "holding", "asset name", "security description",
             "investment", "name", "asset"],
    "isin": ["isin", "isin code"],
    "ticker": ["ticker", "symbol", "bloomberg ticker"],
    "identifier": ["cusip", "sedol", "identifier", "security id", "valor"],
    "asset_class": ["asset class", "asset type", "category", "class", "asset category"],
    "sector": ["sector", "industry", "gics sector"],
    "geography": ["country", "region", "geography", "domicile", "country of risk"],
    "currency": ["ccy", "currency", "curr", "local ccy", "local currency"],
    "quantity": ["quantity", "units", "shares", "nominal", "qty", "holding qty", "position", "face value"],
    "price": ["price", "market price", "unit price", "close price", "last price"],
    "market_value": ["market value", "value", "mkt value", "current value", "valuation", "market value (base)",
                     "total value", "market val", "mv"],
    "cost_basis": ["cost", "cost basis", "book cost", "total cost", "book value", "cost value", "average cost total"],
    "unrealized_gain": ["unrealized gain/loss", "unrealized p&l", "unrealised p&l", "unrealized", "unrealised gain/loss",
                        "unrealized profit/loss", "unrealized capital appreciation", "gain/loss"],
    "realized_gain": ["realized gain/loss", "realised p&l", "realized p&l", "realized"],
    "income": ["income", "income received", "dividends", "accrued income", "income earned"],
    "weight": ["% of portfolio", "weight", "allocation", "% of total", "portfolio %", "% port", "weight %", "% of assets"],
    "period_return": ["return", "period return", "performance", "return %", "total return"],
}

# Bank / manager profiles: detection keywords and methodology conventions.
MANAGER_PROFILES = [
    {"code": "JPM", "name": "J.P. Morgan", "keywords": ["j.p. morgan", "jpmorgan", "jp morgan", "j.p.morgan"],
     "profile": {"return_methodology": "Time-weighted, net of fees", "fees_in_change_in_value": False,
                 "statement_style": "Portfolio Summary / Holdings"}},
    {"code": "CITI", "name": "Citi Private Bank", "keywords": ["citi private bank", "citigroup", "citibank", "citi "],
     "profile": {"return_methodology": "Time-weighted, gross of fees", "fees_in_change_in_value": False,
                 "statement_style": "Account Overview / Positions"}},
    {"code": "BARC", "name": "Barclays", "keywords": ["barclays"],
     "profile": {"return_methodology": "Modified Dietz, net of fees", "fees_in_change_in_value": False,
                 "statement_style": "Valuation Report"}},
    {"code": "OTHER", "name": "Other / Unidentified Manager", "keywords": [],
     "profile": {"return_methodology": "Unknown — confirm with manager", "fees_in_change_in_value": False}},
]

REPORT_TYPE_KEYWORDS = {
    "portfolio_statement": ["statement", "portfolio summary", "account overview", "valuation report"],
    "performance_report": ["performance report", "performance review", "investment review"],
    "holdings_report": ["holdings report", "position report", "positions statement"],
    "transaction_report": ["transaction report", "activity statement", "transaction history"],
}
