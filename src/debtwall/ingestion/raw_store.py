"""Store raw source responses exactly as received, with a checksum.

Raw files are never edited or overwritten. Each download gets its own
timestamped file plus a small metadata file recording the URL, retrieval
time and SHA-256 checksum. Any later processing can be re-run from these
files, and the checksum proves the file has not changed since download.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from debtwall.data_sources.sec_client import SecClient, SecResponse

METADATA_SUFFIX = ".meta.json"


class RawDataIntegrityError(Exception):
    """A raw file no longer matches the checksum recorded at download time."""


@dataclass(frozen=True)
class RawRecord:
    content_path: Path
    metadata_path: Path
    url: str
    retrieved_at: datetime
    sha256: str


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class RawStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _folder(self, dataset: str, key: str) -> Path:
        return self.root / "sec" / dataset / key

    def save(self, response: SecResponse, dataset: str, key: str) -> RawRecord:
        folder = self._folder(dataset, key)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = response.retrieved_at.strftime("%Y%m%dT%H%M%S%fZ")
        content_path = folder / f"{stamp}.json"
        metadata_path = folder / f"{stamp}{METADATA_SUFFIX}"
        if content_path.exists():
            raise FileExistsError(f"refusing to overwrite raw file {content_path}")

        checksum = _sha256(response.content)
        content_path.write_bytes(response.content)
        metadata = {
            "url": response.url,
            "retrieved_at": response.retrieved_at.isoformat(),
            "status_code": response.status_code,
            "sha256": checksum,
            "size_bytes": len(response.content),
        }
        metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        return RawRecord(content_path, metadata_path, response.url, response.retrieved_at, checksum)

    def latest(self, dataset: str, key: str) -> RawRecord | None:
        """Most recent download for this dataset and key, or None."""
        folder = self._folder(dataset, key)
        if not folder.exists():
            return None
        contents = sorted(
            p for p in folder.glob("*.json") if not p.name.endswith(METADATA_SUFFIX)
        )
        if not contents:
            return None
        content_path = contents[-1]
        metadata_path = content_path.with_name(content_path.stem + METADATA_SUFFIX)
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        return RawRecord(
            content_path,
            metadata_path,
            metadata["url"],
            datetime.fromisoformat(metadata["retrieved_at"]),
            metadata["sha256"],
        )

    def read_verified(self, record: RawRecord) -> bytes:
        """Read a raw file, refusing if it changed since it was downloaded."""
        content = record.content_path.read_bytes()
        if _sha256(content) != record.sha256:
            raise RawDataIntegrityError(f"checksum mismatch for {record.content_path}")
        return content


def fetch_with_cache(
    client: SecClient,
    store: RawStore,
    url: str,
    dataset: str,
    key: str,
    refresh: bool = False,
) -> RawRecord:
    """Return the cached raw file, downloading only if absent or refresh=True."""
    if not refresh:
        cached = store.latest(dataset, key)
        if cached is not None:
            return cached
    return store.save(client.get(url), dataset, key)
