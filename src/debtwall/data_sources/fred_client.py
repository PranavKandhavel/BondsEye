"""Minimal FRED (Federal Reserve Economic Data) API client.

FRED is run by the Federal Reserve Bank of St. Louis. It republishes series
from original sources (e.g. Treasury yields from the Federal Reserve Board's
H.15 release, SOFR from the New York Fed).

Rules implemented (https://fred.stlouisfed.org/docs/api/fred/):
- Every request carries an API key, passed as a query parameter.
- The key is a secret: it is added only at send time and is NEVER part of the
  URL we return, log or save. Saved metadata shows `api_key=REDACTED`.
- Requests are throttled (FRED allows roughly 120 requests per minute).
- Temporary failures (429, 5xx) are retried with exponential backoff.

Like the SEC client, this only downloads bytes. Parsing lives in
`debtwall.ingestion.fred_observations`.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from urllib.parse import urlencode

import httpx

FRED_API_BASE = "https://api.stlouisfed.org/fred"
FRED_SERIES_PAGE = "https://fred.stlouisfed.org/series"

# One request every 0.6 s = 100 per minute, below FRED's ~120/minute limit.
DEFAULT_MIN_INTERVAL_SECONDS = 0.6
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class FredClientError(Exception):
    """A request to FRED failed."""


class FredBadRequestError(FredClientError):
    """FRED rejected the request (HTTP 400), e.g. an unknown series id."""


@dataclass(frozen=True)
class FredResponse:
    url: str  # without the API key: safe to store
    status_code: int
    content: bytes
    retrieved_at: datetime  # UTC


def series_page_url(series_id: str) -> str:
    """Human-readable FRED page for a series: the link shown to analysts."""
    return f"{FRED_SERIES_PAGE}/{series_id}"


def observations_url(
    series_id: str,
    observation_start: date | None = None,
    observation_end: date | None = None,
    vintage_date: date | None = None,
) -> str:
    """URL for a series' observations, WITHOUT the API key.

    `vintage_date` asks for the data *as it was published on that date*
    (FRED's "real-time period", backed by ALFRED, the archival database).
    Use it for backtests: some series are revised after first publication.
    """
    if not series_id.strip():
        raise ValueError("series_id must not be empty")
    params: dict[str, str] = {"series_id": series_id, "file_type": "json"}
    if observation_start is not None:
        params["observation_start"] = observation_start.isoformat()
    if observation_end is not None:
        params["observation_end"] = observation_end.isoformat()
    if observation_start and observation_end and observation_start > observation_end:
        raise ValueError("observation_start must not be after observation_end")
    if vintage_date is not None:
        params["realtime_start"] = vintage_date.isoformat()
        params["realtime_end"] = vintage_date.isoformat()
    return f"{FRED_API_BASE}/series/observations?{urlencode(params)}"


def series_info_url(series_id: str) -> str:
    """URL for series metadata (title, units, frequency, last update)."""
    return f"{FRED_API_BASE}/series?{urlencode({'series_id': series_id, 'file_type': 'json'})}"


class FredClient:
    def __init__(
        self,
        api_key: str,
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
        if not api_key.strip():
            raise ValueError("api_key must not be empty")
        self._api_key = api_key
        self._client = httpx.Client(timeout=timeout_seconds, transport=transport)
        self._min_interval = min_interval_seconds
        self._max_retries = max_retries
        self._backoff = backoff_seconds
        self._sleep = sleep
        self._clock = clock
        self._now = now
        self._last_request_at: float | None = None

    def __enter__(self) -> "FredClient":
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

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        # FRED explains errors in JSON: {"error_code": 400, "error_message": "..."}
        try:
            return str(json.loads(response.content).get("error_message", "")).strip()
        except (ValueError, AttributeError):
            return ""

    def get(self, url: str) -> FredResponse:
        """GET a FRED API URL (built without a key); the key is added here."""
        if "api_key=" in url:
            raise ValueError("pass URLs without api_key; the client adds it")
        for attempt in range(self._max_retries + 1):
            self._throttle()
            try:
                # The key is merged in only here, so it is never part of `url`.
                # Merge explicitly: since httpx 0.28, `get(url, params=...)`
                # REPLACES the URL's query string instead of adding to it.
                request_url = httpx.URL(url).copy_merge_params({"api_key": self._api_key})
                response = self._client.get(request_url)
            except httpx.TransportError as exc:
                if attempt == self._max_retries:
                    raise FredClientError(f"network error fetching {url}: {exc}") from exc
                self._sleep(self._backoff * (2**attempt))
                continue

            status = response.status_code
            if status == 200:
                return FredResponse(url, status, response.content, self._now())
            if status == 400:
                detail = self._error_message(response) or "bad request"
                raise FredBadRequestError(f"FRED rejected {url}: {detail}")
            if status in (401, 403):
                raise FredClientError(
                    f"FRED refused {url} (HTTP {status}). Check that FRED_API_KEY is valid."
                )
            if status in RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                self._sleep(self._backoff * (2**attempt))
                continue
            raise FredClientError(f"FRED returned HTTP {status} for {url}")
        raise AssertionError("unreachable")  # the loop always returns or raises

    def get_observations(
        self,
        series_id: str,
        observation_start: date | None = None,
        observation_end: date | None = None,
        vintage_date: date | None = None,
    ) -> FredResponse:
        return self.get(observations_url(series_id, observation_start, observation_end, vintage_date))

    def get_series_info(self, series_id: str) -> FredResponse:
        return self.get(series_info_url(series_id))
