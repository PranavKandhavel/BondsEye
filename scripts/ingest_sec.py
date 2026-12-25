"""Download (or reuse cached) SEC Company Facts and extract facts for each airline.

Run from the project root:
    python scripts/ingest_sec.py              # all verified companies, use cache
    python scripts/ingest_sec.py --refresh    # download fresh copies
    python scripts/ingest_sec.py --company SPIRIT
"""

import argparse
import sys
from pathlib import Path

from debtwall.config import MissingConfigurationError, get_settings, require_sec_user_agent
from debtwall.data_sources.sec_client import SecClient, SecClientError
from debtwall.ingestion.csv_loader import load_records_from_csv
from debtwall.ingestion.raw_store import RawStore
from debtwall.ingestion.sec_pipeline import UnverifiedCompanyError, ingest_company, processed_paths
from debtwall.models.company import Company

ROOT = Path(__file__).parents[1]
PROCESSED = ROOT / "data/processed/sec"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--company", help="company_id from data/reference/airlines.csv")
    parser.add_argument("--refresh", action="store_true", help="download even if cached")
    args = parser.parse_args()

    try:
        user_agent = require_sec_user_agent(get_settings())
    except MissingConfigurationError as exc:
        print(f"Cannot contact the SEC: {exc}")
        return 1

    companies = load_records_from_csv(ROOT / "data/reference/airlines.csv", Company)
    if args.company:
        companies = [c for c in companies if c.company_id == args.company]
        if not companies:
            print(f"Unknown company_id {args.company!r}")
            return 1

    status = 0
    with SecClient(user_agent) as client:
        for company in companies:
            try:
                raw, result = ingest_company(client, RawStore(ROOT / "data/raw"), company,
                                             PROCESSED, refresh=args.refresh)
            except (UnverifiedCompanyError, SecClientError) as exc:
                print(f"{company.company_id}: {exc}")
                status = 1
                continue
            paths = processed_paths(PROCESSED, company.company_id)
            print(f"{company.company_id}: {len(result.facts)} facts, {len(result.maturities)} "
                  f"maturity entries, {len(result.issues)} issues")
            print(f"   raw:    {raw.content_path}")
            print(f"   facts:  {paths.facts}")
            print(f"   issues: {paths.issues}   <- read this")
    return status


if __name__ == "__main__":
    sys.exit(main())
