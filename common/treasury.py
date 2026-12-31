"""Daily par yields of the US Treasury (home.treasury.gov), the only place that reads them."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Dict

import httpx

# our name: (column on the site, years)
TERMS = {"1M": ("1 Mo", 1 / 12), "2M": ("2 Mo", 2 / 12), "3M": ("3 Mo", 0.25), "4M": ("4 Mo", 4 / 12), "6M": ("6 Mo", 0.5),
         "1Y": ("1 Yr", 1), "2Y": ("2 Yr", 2), "3Y": ("3 Yr", 3), "5Y": ("5 Yr", 5), "7Y": ("7 Yr", 7), "10Y": ("10 Yr", 10),
         "20Y": ("20 Yr", 20), "30Y": ("30 Yr", 30)}
URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{0}/all"


def year(y: int) -> Dict[date, Dict[str, float]]:
    """{day: {term: percent}} for one calendar year; raises when the site does not answer."""
    r = httpx.get(URL.format(y), params={"type": "daily_treasury_yield_curve", "field_tdr_date_value": y, "page": "", "_format": "csv"},
                  headers={"User-Agent": "Mozilla/5.0"}, timeout=20, follow_redirects=True)
    r.raise_for_status()
    return {datetime.strptime(row["Date"], "%m/%d/%Y").date(): {k: float(row[col]) for k, (col, _) in TERMS.items() if row.get(col)}
            for row in csv.DictReader(io.StringIO(r.text)) if row.get("Date")}
