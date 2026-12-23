"""Paths, the registry choice and pinned downloads shared by the benchmark scripts."""

from __future__ import annotations

import hashlib
import os
import urllib.request
from pathlib import Path

from sdklens.registry import default_root

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("SDKLENS_BENCH", Path.home() / "sdklens-bench"))
# The registry of the installed sdklens; SDKLENS_REGISTRY points at another registry folder.
# scan_args() hands the same folder to sdklens, so scanning and scoring always agree.
REGISTRY_ROOT = Path(os.environ.get("SDKLENS_REGISTRY", default_root()))
USER_AGENT = "benchmark-resolver/1.0"
MAX_DOWNLOAD = 100_000_000  # bytes; the largest pinned file is about 26 MB


class BenchError(RuntimeError):
    """The benchmark cannot go on without giving a wrong or unsafe result."""


def scan_args() -> list[str]:
    args = ["--config", str(HERE / "scan-config.toml")]
    if "SDKLENS_REGISTRY" in os.environ:
        args += ["--registry", str(REGISTRY_ROOT)]
    return args


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise BenchError(f"refusing a redirect away from https: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_HttpsOnly)


def download(url: str) -> bytes:
    """The body of an https URL, refused when it is larger than MAX_DOWNLOAD."""
    if not url.startswith("https://"):
        raise BenchError(f"not an https URL: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with _OPENER.open(req, timeout=120) as r:
        data = r.read(MAX_DOWNLOAD + 1)
    if len(data) > MAX_DOWNLOAD:
        raise BenchError(f"larger than {MAX_DOWNLOAD} bytes: {url}")
    return data


def pinned(url: str, digest: str, dest: Path) -> Path:
    """The file at `dest`, downloaded when absent; its SHA-256 must be `digest` either way."""
    data = dest.read_bytes() if dest.exists() else download(url)
    if sha256(data) != digest:
        raise BenchError(f"SHA-256 mismatch for {dest.name}: expected {digest}, got {sha256(data)}")
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
    return dest
