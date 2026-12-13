"""
scripts/residual_alpha_report.py — is our alpha skill or exposure? (WP-025, ADR-006)

Regresses realised alpha on characteristics known at entry (beta, 6-month
momentum vs the Nifty, market cap, turnover, sector) for three datasets: resolved
recommendation outcomes (t+90), closed paper positions, and the labelled candidate
ledger (t+30, provisional). Prints the intercept (residual alpha) with a 90 %
weekly-cluster interval. Read-only: writes nothing to the database.

    python scripts/residual_alpha_report.py

Needs SUPABASE_URL / SUPABASE_SERVICE_KEY and network access for yfinance prices.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents import residual_alpha as ra  # noqa: E402


def main(argv: list[str] | None = None, client=None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    if client is None:
        from data.candidate_ledger import get_client
        client = get_client()
    if client is None:
        print("cannot run: no Supabase client (SUPABASE_URL / SUPABASE_SERVICE_KEY not set)")
        return 2
    print("# Residual alpha\n")
    print(ra.report(client))
    return 0


if __name__ == "__main__":
    sys.exit(main())
