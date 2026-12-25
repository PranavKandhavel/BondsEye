"""Confirm each registry CIK against the SEC submissions API.

Run from the project root:  python scripts/verify_companies.py

Prints what the SEC says about each CIK (legal name, tickers, fiscal year
end, recent 10-K filings). It does NOT edit the registry: you compare the
output with data/reference/airlines.csv and, if it matches, set
cik_verification=verified and verified_on=<today> yourself.
"""

import json
import sys
from pathlib import Path

from debtwall.config import MissingConfigurationError, get_settings, require_sec_user_agent
from debtwall.data_sources.sec_client import SecClient, SecClientError, format_cik, submissions_url
from debtwall.ingestion.csv_loader import load_records_from_csv
from debtwall.ingestion.raw_store import RawStore, fetch_with_cache
from debtwall.models.company import Company

ROOT = Path(__file__).parents[1]


def main() -> int:
    try:
        user_agent = require_sec_user_agent(get_settings())
    except MissingConfigurationError as exc:
        print(f"Cannot contact the SEC: {exc}")
        return 1

    companies = load_records_from_csv(ROOT / "data/reference/airlines.csv", Company)
    store = RawStore(ROOT / "data/raw")
    with SecClient(user_agent) as client:
        for company in companies:
            print(f"== {company.company_id}: registry says {company.name}, CIK {company.cik}, "
                  f"ticker {company.ticker}, FYE {company.fiscal_year_end}")
            try:
                raw = fetch_with_cache(client, store, submissions_url(company.cik), "submissions",
                                       f"CIK{format_cik(company.cik)}")
            except SecClientError as exc:
                print(f"   ERROR: {exc}\n")
                continue
            data = json.loads(store.read_verified(raw))
            recent = data.get("filings", {}).get("recent", {})
            tenks = [
                (form, filed, accession)
                for form, filed, accession in zip(
                    recent.get("form", []), recent.get("filingDate", []),
                    recent.get("accessionNumber", []),
                )
                if form in ("10-K", "10-K/A")
            ]
            fye = data.get("fiscalYearEnd") or ""
            print(f"   SEC name:        {data.get('name')}")
            print(f"   SEC tickers:     {data.get('tickers')}")
            print(f"   SEC FYE (MMDD):  {fye}  -> registry expects {company.fiscal_year_end.replace('-', '')}")
            print(f"   Recent 10-Ks:    {tenks[:4]}")
            print(f"   Raw file:        {raw.content_path}\n")
    print("If every line matches, edit data/reference/airlines.csv: cik_verification=verified, "
          "verified_on=<today>. Then run scripts/ingest_sec.py.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
