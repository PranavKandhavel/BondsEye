"""Raw storage: byte-for-byte saving, checksums, no overwrites, caching."""

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from debtwall.data_sources.sec_client import SecClient, SecResponse
from debtwall.ingestion.raw_store import RawDataIntegrityError, RawStore, fetch_with_cache

T1 = datetime(2026, 1, 5, 10, 0, 0, tzinfo=UTC)
T2 = datetime(2026, 1, 6, 10, 0, 0, tzinfo=UTC)


def response(content: bytes, at: datetime = T1) -> SecResponse:
    return SecResponse("https://data.sec.gov/x.json", 200, content, at)


def test_save_writes_exact_bytes_and_metadata(tmp_path: Path) -> None:
    record = RawStore(tmp_path).save(response(b'{"a": 1}'), "companyfacts", "CIK0000000001")
    assert record.content_path.read_bytes() == b'{"a": 1}'
    metadata = json.loads(record.metadata_path.read_text())
    assert metadata["url"] == "https://data.sec.gov/x.json"
    assert metadata["sha256"] == record.sha256
    assert metadata["size_bytes"] == 8
    assert record.content_path.parent == tmp_path / "sec" / "companyfacts" / "CIK0000000001"


def test_save_never_overwrites(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    store.save(response(b"first"), "companyfacts", "K")
    with pytest.raises(FileExistsError):
        store.save(response(b"second"), "companyfacts", "K")  # same timestamp


def test_latest_returns_newest_download(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    store.save(response(b"old", T1), "companyfacts", "K")
    store.save(response(b"new", T2), "companyfacts", "K")
    latest = store.latest("companyfacts", "K")
    assert latest is not None
    assert store.read_verified(latest) == b"new"


def test_latest_when_nothing_saved(tmp_path: Path) -> None:
    assert RawStore(tmp_path).latest("companyfacts", "K") is None


def test_tampered_file_is_detected(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    record = store.save(response(b"original"), "companyfacts", "K")
    record.content_path.write_bytes(b"edited")
    with pytest.raises(RawDataIntegrityError):
        store.read_verified(record)


def test_fetch_with_cache_downloads_once(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=b"{}")

    client = SecClient("T t@example.com", transport=httpx.MockTransport(handler), sleep=lambda s: None)
    store = RawStore(tmp_path)
    first = fetch_with_cache(client, store, "https://data.sec.gov/x", "companyfacts", "K")
    second = fetch_with_cache(client, store, "https://data.sec.gov/x", "companyfacts", "K")
    assert first == second
    assert len(calls) == 1  # second call served from cache


def test_fetch_with_refresh_downloads_again(tmp_path: Path) -> None:
    times = iter([T1, T2])
    client = SecClient(
        "T t@example.com",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"{}")),
        sleep=lambda s: None,
        now=lambda: next(times),
    )
    store = RawStore(tmp_path)
    fetch_with_cache(client, store, "https://data.sec.gov/x", "companyfacts", "K")
    refreshed = fetch_with_cache(
        client, store, "https://data.sec.gov/x", "companyfacts", "K", refresh=True
    )
    assert refreshed.retrieved_at == T2
