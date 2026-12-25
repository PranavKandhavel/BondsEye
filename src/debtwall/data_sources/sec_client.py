"""Minimal SEC EDGAR client that follows the SEC's fair-access rules.

Rules implemented (https://www.sec.gov/os/accessing-edgar-data):
- Every request carries a User-Agent identifying the requester.
- Requests are throttled well below the SEC limit of 10 per second.
- Temporary failures (429 Too Many Requests, 5xx) are retried with
  exponentially increasing waits; other failures raise clear errors.

The client only downloads bytes. Saving, parsing and interpreting happen in
the ingestion layer.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

SEC_DATA_BASE = "https://data.sec.gov"
SEC_ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"
COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"

# 5 requests/second: half the SEC maximum, leaving a safety margin.
DEFAULT_MIN_INTERVAL_SECONDS = 0.2
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class SecClientError(Exception):
    """A request to the SEC failed."""


class SecNotFoundError(SecClientError):
    """The SEC has no resource at this URL (e.g. wrong CIK)."""


@dataclass(frozen=True)
class SecResponse:
    url: str
    status_code: int
    content: bytes
    retrieved_at: datetime  # UTC


def format_cik(cik: int | str) -> str:
    """Return the 10-digit, zero-padded CIK the SEC APIs expect."""
    text = str(cik).strip()
    if not text.isdigit() or len(text) > 10:
        raise ValueError(f"CIK must be up to 10 digits, got {cik!r}")
    return text.zfill(10)


def company_facts_url(cik: int | str) -> str:
    return f"{SEC_DATA_BASE}/api/xbrl/companyfacts/CIK{format_cik(cik)}.json"


def submissions_url(cik: int | str) -> str:
    return f"{SEC_DATA_BASE}/submissions/CIK{format_cik(cik)}.json"


def filing_index_url(cik: int | str, accession_number: str) -> str:
    """Human-readable index page of one filing: the link used for verification."""
    folder = accession_number.replace("-", "")
    return f"{SEC_ARCHIVES_BASE}/{int(format_cik(cik))}/{folder}/{accession_number}-index.htm"


class SecClient:
    def __init__(
        self,
        user_agent: str,
        *,
        transport: httpx.BaseTransport | None = None,
        min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        timeout_seconds: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if not user_agent.strip():
            raise ValueError("user_agent must not be empty")
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=timeout_seconds,
            transport=transport,
            follow_redirects=True,
        )
        self._min_interval = min_interval_seconds
        self._max_retries = max_retries
        self._backoff = backoff_seconds
        self._sleep = sleep
        self._clock = clock
        self._now = now
        self._last_request_at: float | None = None

    def __enter__(self) -> "SecClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _throttle(self) -> None:
        if self._last_request_at is not None:
            wait = self._min_interval - (self._clock() - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._clock()

    def _retry_wait(self, attempt: int, response: httpx.Response | None) -> float:
        # Honour the server's Retry-After (seconds) when it gives one.
        if response is not None:
            retry_after = response.headers.get("Retry-After", "")
            if retry_after.isdigit():
                return float(retry_after)
        return self._backoff * (2**attempt)

    def get(self, url: str) -> SecResponse:
        for attempt in range(self._max_retries + 1):
            self._throttle()
            try:
                response = self._client.get(url)
            except httpx.TransportError as exc:
                if attempt == self._max_retries:
                    raise SecClientError(f"network error fetching {url}: {exc}") from exc
                self._sleep(self._retry_wait(attempt, None))
                continue

            status = response.status_code
            if status == 200:
                return SecResponse(url, status, response.content, self._now())
            if status == 404:
                raise SecNotFoundError(f"SEC has no resource at {url} (check the CIK)")
            if status == 403:
                raise SecClientError(
                    f"SEC refused {url} (HTTP 403). Check that SEC_USER_AGENT identifies you "
                    "with a contact email, and that requests are not too frequent."
                )
            if status in RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                self._sleep(self._retry_wait(attempt, response))
                continue
            raise SecClientError(f"SEC returned HTTP {status} for {url}")
        raise AssertionError("unreachable")  # the loop always returns or raises

    def get_company_facts(self, cik: int | str) -> SecResponse:
        return self.get(company_facts_url(cik))

    def get_submissions(self, cik: int | str) -> SecResponse:
        return self.get(submissions_url(cik))

    def get_company_tickers(self) -> SecResponse:
        return self.get(COMPANY_TICKERS_URL)
