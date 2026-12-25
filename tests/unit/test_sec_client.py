"""SEC client tests. All HTTP is simulated with httpx.MockTransport: no network."""

from collections.abc import Callable

import httpx
import pytest

from debtwall.config import MissingConfigurationError, Settings, require_sec_user_agent
from debtwall.data_sources.sec_client import (
    SecClient,
    SecClientError,
    SecNotFoundError,
    company_facts_url,
    filing_index_url,
    format_cik,
    submissions_url,
)

UA = "TestApp test@example.com"


class FakeTime:
    """Deterministic clock and sleep so retry/throttle tests run instantly."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(handler: Callable[[httpx.Request], httpx.Response], fake: FakeTime) -> SecClient:
    return SecClient(
        UA, transport=httpx.MockTransport(handler), sleep=fake.sleep, clock=fake.clock
    )


# --- URL helpers ---


@pytest.mark.parametrize(("cik", "expected"), [(1498710, "0001498710"), ("92380", "0000092380")])
def test_format_cik_zero_pads(cik: int | str, expected: str) -> None:
    assert format_cik(cik) == expected


@pytest.mark.parametrize("bad", ["SAVE", "12345678901", "-5"])
def test_format_cik_rejects_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        format_cik(bad)


def test_urls() -> None:
    assert company_facts_url(1) == "https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json"
    assert submissions_url(1) == "https://data.sec.gov/submissions/CIK0000000001.json"
    assert filing_index_url("0000000001", "0000000001-23-000010") == (
        "https://www.sec.gov/Archives/edgar/data/1/000000000123000010/0000000001-23-000010-index.htm"
    )


# --- Requests ---


def test_user_agent_is_sent_and_content_returned() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b'{"ok": true}')

    response = make_client(handler, FakeTime()).get_company_facts(1)
    assert response.content == b'{"ok": true}'
    assert seen[0].headers["User-Agent"] == UA


def test_retries_429_then_succeeds() -> None:
    fake = FakeTime()
    statuses = iter([429, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(statuses), content=b"{}")

    assert make_client(handler, fake).get("https://data.sec.gov/x").status_code == 200
    assert 1.0 in fake.sleeps  # first back-off: 1 s


def test_retry_after_header_is_honoured() -> None:
    fake = FakeTime()
    responses = iter([httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200)])
    make_client(lambda r: next(responses), fake).get("https://data.sec.gov/x")
    assert 7.0 in fake.sleeps


def test_backoff_doubles_and_gives_up() -> None:
    fake = FakeTime()
    with pytest.raises(SecClientError, match="HTTP 503"):
        make_client(lambda r: httpx.Response(503), fake).get("https://data.sec.gov/x")
    backoffs = [s for s in fake.sleeps if s >= 1.0]
    assert backoffs == [1.0, 2.0, 4.0]  # 3 retries, then error


def test_404_raises_not_found_without_retry() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404)

    with pytest.raises(SecNotFoundError, match="check the CIK"):
        make_client(handler, FakeTime()).get("https://data.sec.gov/x")
    assert len(calls) == 1


def test_403_explains_user_agent() -> None:
    with pytest.raises(SecClientError, match="SEC_USER_AGENT"):
        make_client(lambda r: httpx.Response(403), FakeTime()).get("https://data.sec.gov/x")


def test_network_error_is_retried_then_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    with pytest.raises(SecClientError, match="network error"):
        make_client(handler, FakeTime()).get("https://data.sec.gov/x")


def test_requests_are_throttled() -> None:
    fake = FakeTime()
    client = make_client(lambda r: httpx.Response(200), fake)
    client.get("https://data.sec.gov/a")
    client.get("https://data.sec.gov/b")  # immediately after: must wait 0.2 s
    assert fake.sleeps == [pytest.approx(0.2)]


def test_empty_user_agent_is_rejected() -> None:
    with pytest.raises(ValueError):
        SecClient("   ")


# --- Configuration guard ---


def test_missing_user_agent_stops_before_any_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    with pytest.raises(MissingConfigurationError, match="SEC_USER_AGENT is not set"):
        require_sec_user_agent(Settings(_env_file=None))


def test_user_agent_without_email_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEC_USER_AGENT", "JustAName")
    with pytest.raises(MissingConfigurationError) as excinfo:
        require_sec_user_agent(Settings(_env_file=None))
    assert "JustAName" not in str(excinfo.value)  # never echo the configured value


def test_valid_user_agent_is_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEC_USER_AGENT", UA)
    assert require_sec_user_agent(Settings(_env_file=None)) == UA
