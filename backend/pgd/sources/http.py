"""Shared HTTP client with per-host throttling and retry on 429/5xx."""

from __future__ import annotations

import logging
import time
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "pgd-powergrid-dashboard/0.1"

# Minimum seconds between calls to the same host.
MIN_INTERVAL = {
    "api.energy-charts.info": 5.0,
    "www.mavir.hu": 3.0,
    "previous-runs-api.open-meteo.com": 0.5,
}
_last_call: dict[str, float] = {}


class SourceError(RuntimeError):
    pass


class NoData(SourceError):
    """The source answered but publishes nothing for this request (e.g. HTTP 404 'no content')."""


def get(url: str, params: dict | None = None, timeout: float = 120.0, retries: int = 4) -> httpx.Response:
    host = urlparse(url).netloc
    delay = 20.0
    for attempt in range(retries + 1):
        wait = _last_call.get(host, 0) + MIN_INTERVAL.get(host, 0) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call[host] = time.monotonic()
        try:
            r = httpx.get(url, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
        except httpx.TransportError as e:
            if attempt == retries:
                raise SourceError(f"{host}: {e}") from e
            log.warning("%s: %s, retrying in %.0fs", host, e, delay)
            time.sleep(delay)
            delay *= 2
            continue
        if r.status_code == 429 or r.status_code >= 500:
            if attempt == retries:
                raise SourceError(f"{host}: HTTP {r.status_code}")
            log.warning("%s: HTTP %s, retrying in %.0fs", host, r.status_code, delay)
            time.sleep(delay)
            delay *= 2
            continue
        if r.status_code == 404:
            raise NoData(f"{host}: {r.text[:120]}")
        if r.status_code >= 400:
            raise SourceError(f"{host}: HTTP {r.status_code}: {r.text[:200]}")
        return r
    raise SourceError(f"{host}: retries exhausted")
