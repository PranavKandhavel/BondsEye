"""FRED client and parser tests. All HTTP is simulated: no network, no real key."""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from debtwall.config import MissingConfigurationError, Settings, require_fred_api_key
from debtwall.data_sources.fred_client import (
    FredBadRequestError,
    FredClient,
    FredClientError,
    observations_url,
)
from debtwall.ingestion.fred_observations import FredParseError, parse_observations
from debtwall.ingestion.raw_store import RawStore, fetch_with_cache

KEY = "test-key-123"
T1 = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(handler: Callable[[httpx.Request], httpx.Response], fake: FakeTime) -> FredClient:
    return FredClient(KEY, transport=httpx.MockTransport(handler), sleep=fake.sleep,
                      clock=fake.clock, now=lambda: T1)


def payload(*rows: tuple[str, str], vintage: str = "2026-01-05") -> bytes:
    return json.dumps({"observations": [
        {"realtime_start": vintage, "realtime_end": vintage, "date": d, "value": v}
        for d, v in rows
    ]}).encode()


def test_observations_url_has_no_key_and_sets_vintage() -> None:
    url = observations_url("DGS5", date(2023, 12, 1), date(2023, 12, 31), date(2023, 12, 31))
    assert "api_key" not in url
    assert "realtime_start=2023-12-31" in url and "realtime_end=2023-12-31" in url


def test_observations_url_rejects_reversed_dates() -> None:
    with pytest.raises(ValueError):
        observations_url("DGS5", date(2024, 1, 2), date(2024, 1, 1))


def test_key_is_sent_but_not_returned_or_stored(tmp_path: Path) -> None:
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        return httpx.Response(200, content=payload(("2023-12-29", "3.84")))

    client = make_client(handler, FakeTime())
    record = fetch_with_cache(client, RawStore(tmp_path, source="fred"),
                              observations_url("DGS5"), "observations", "DGS5")
    assert f"api_key={KEY}" in sent[0]          # the key reached FRED...
    assert KEY not in record.url                # ...but is not in the returned URL
    stored = "".join(p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.json"))
    assert KEY not in stored                    # ...nor in anything written to disk
    assert record.content_path.parts[-4] == "fred"


def test_key_is_added_without_dropping_query_parameters() -> None:
    # Regression: httpx >= 0.28 replaces a URL's query when `params=` is passed,
    # which silently sent FRED only the api_key (HTTP 400 on real requests).
    sent: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.url)
        return httpx.Response(200, content=payload(("2023-12-29", "3.84")))

    client = make_client(handler, FakeTime())
    client.get_observations("DGS5", date(2023, 12, 1), date(2023, 12, 31), date(2023, 12, 31))
    params = sent[0].params
    assert params["series_id"] == "DGS5"
    assert params["file_type"] == "json"
    assert params["observation_start"] == "2023-12-01"
    assert params["realtime_start"] == params["realtime_end"] == "2023-12-31"
    assert params["api_key"] == KEY


def test_url_containing_key_is_refused() -> None:
    client = make_client(lambda r: httpx.Response(200), FakeTime())
    with pytest.raises(ValueError):
        client.get("https://api.stlouisfed.org/fred/series?api_key=x")


def test_bad_request_reports_fred_message() -> None:
    body = json.dumps({"error_code": 400, "error_message": "The series does not exist."})
    client = make_client(lambda r: httpx.Response(400, content=body.encode()), FakeTime())
    with pytest.raises(FredBadRequestError, match="does not exist"):
        client.get_observations("NOPE")


def test_retries_then_succeeds_on_429() -> None:
    responses = iter([httpx.Response(429), httpx.Response(200, content=payload())])
    fake = FakeTime()
    client = make_client(lambda r: next(responses), fake)
    assert client.get_observations("DGS5").status_code == 200
    assert 1.0 in fake.sleeps  # backoff wait before the retry


def test_gives_up_after_max_retries() -> None:
    client = make_client(lambda r: httpx.Response(503), FakeTime())
    with pytest.raises(FredClientError, match="503"):
        client.get_observations("DGS5")


def test_invalid_key_message() -> None:
    client = make_client(lambda r: httpx.Response(403), FakeTime())
    with pytest.raises(FredClientError, match="FRED_API_KEY"):
        client.get_observations("DGS5")


def test_throttle_spaces_requests() -> None:
    fake = FakeTime()
    client = make_client(lambda r: httpx.Response(200, content=payload()), fake)
    client.get_observations("DGS5")
    client.get_observations("DGS5")
    assert fake.sleeps == [pytest.approx(0.6)]


def test_parse_turns_dot_into_none_not_zero() -> None:
    obs = parse_observations(payload(("2023-12-25", "."), ("2023-12-26", "3.91")),
                             "DGS5", T1, "u")
    assert obs[0].value_percent is None
    assert obs[1].value_percent == Decimal("3.91")
    assert obs[1].vintage_start == date(2026, 1, 5)


def test_parse_rejects_garbage() -> None:
    with pytest.raises(FredParseError):
        parse_observations(b'{"seriess": []}', "DGS5", T1, "u")
    with pytest.raises(FredParseError):
        parse_observations(payload(("2023-12-26", "abc")), "DGS5", T1, "u")


def test_require_fred_api_key() -> None:
    with pytest.raises(MissingConfigurationError, match="FRED_API_KEY"):
        require_fred_api_key(Settings(_env_file=None, fred_api_key=None))
    assert require_fred_api_key(Settings(_env_file=None, fred_api_key="k")) == "k"
