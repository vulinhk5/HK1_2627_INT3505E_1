# uetshop_sdk/client.py — retry 429 / 5xx
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, Optional

import requests


class APIError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(f"{status} {code}: {message}")
        self.code, self.status = code, status


# ③ Typed responses
@dataclass(frozen=True)
class Tier:
    quota: Optional[int]      # None = không giới hạn
    usd_per_1k: float


@dataclass(frozen=True)
class Pricing:
    version: str
    tiers: Dict[str, Tier]


@dataclass(frozen=True)
class Usage:
    cid: str
    calls: int
    cost_usd: float
    version: str


class UetShopClient:
    def __init__(self, api_key,
                 base="http://localhost:5000",
                 retries=3, timeout=10):
        if not api_key.startswith(("sk_live_", "sk_test_")):
            raise ValueError(
                "key phải sk_test_ hoặc sk_live_")
        self.session = requests.Session()
        self.session.headers["Authorization"] = (
            f"Bearer {api_key}")
        self.base = base.rstrip("/")
        self.retries, self.timeout = retries, timeout

    # ① Wrapper — ẩn URL/HTTP, ② Retry — 429/5xx, không retry 4xx
    def _request(self, method, path, **kw):
        for i in range(self.retries):
            last = i == self.retries - 1
            try:
                r = self.session.request(
                    method, f"{self.base}{path}",
                    timeout=self.timeout, **kw)
            except (requests.ConnectionError, requests.Timeout):
                if last:
                    break
                time.sleep(2 ** i)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                if last:
                    break
                time.sleep(2 ** i)  # exp backoff
                continue
            if r.ok:
                return r.json()
            try:
                err = r.json().get("error", {})
            except ValueError:
                err = {}
            raise APIError(
                err.get("code", "?"),
                err.get("message", r.text),
                r.status_code)
        raise APIError("max_retries", "exhausted")

    # --- endpoints (khớp Lab 1) ---
    def pricing(self) -> dict:
        return self._request("GET", "/api/v1/pricing")

    def pricing_typed(self) -> Pricing:
        d = self.pricing()
        return Pricing(
            version=d["v"],
            tiers={k: Tier(quota=v[0], usd_per_1k=v[1])
                   for k, v in d["tiers"].items()})

    def usage(self, cid: str, tier: str = "free") -> Usage:
        d = self._request("GET", f"/api/v1/usage/{cid}",
                          params={"tier": tier})
        return Usage(d["cid"], d["calls"], d["cost_usd"], d["v"])
