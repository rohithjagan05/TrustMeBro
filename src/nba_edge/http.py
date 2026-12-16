"""HTTP helper that keeps keys out of logs and records quota use (NFR-02, NFR-04)."""
from __future__ import annotations

import csv
import gzip
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

from .config import ROOT, load_config

_KEY_PARAM = re.compile(r"(?i)(api_?key=)[^&\s'\"]+")


def redact(text: str) -> str:
    """Replace any apiKey/api_key query value with ***."""
    return _KEY_PARAM.sub(r"\1***", text)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get(source: str, url: str, params: dict, key_param: str, key: str,
        timeout: float = 30) -> requests.Response:
    """GET with the key added only to the outgoing request; log a redacted line."""
    try:
        resp = requests.get(url, params={**params, key_param: key}, timeout=timeout)
    except requests.RequestException as exc:  # messages can contain the full URL
        raise RuntimeError(redact(str(exc))) from None
    log_quota(source, redact(resp.url), resp)
    return resp


def log_quota(source: str, safe_url: str, resp: requests.Response) -> None:
    cfg = load_config()
    path = ROOT / cfg["paths"]["quota_log"]
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    h = resp.headers
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["utc_time", "source", "status", "url", "requests_used",
                        "requests_remaining", "requests_last"])
        w.writerow([utc_now().isoformat(), source, resp.status_code, safe_url,
                    h.get("x-requests-used", ""), h.get("x-requests-remaining", ""),
                    h.get("x-requests-last", "")])


def save_raw(source: str, name: str, payload, meta: dict | None = None, compress: bool = False) -> Path:
    """Keep the raw response with its UTC fetch time (FR-01 keeps raw responses).

    compress=True writes compact gzip JSON (.json.gz) for large responses."""
    cfg = load_config()
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    path = ROOT / cfg["paths"]["raw_dir"] / source / f"{stamp}_{name}.json{'.gz' if compress else ''}"
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"fetched_utc": utc_now().isoformat(), "meta": meta or {}, "data": payload}
    if compress:
        path.write_bytes(gzip.compress(json.dumps(body, separators=(",", ":"), default=str).encode(), 6))
    else:
        path.write_text(json.dumps(body, indent=1, default=str), encoding="utf-8")
    return path
