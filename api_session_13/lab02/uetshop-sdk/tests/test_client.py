from unittest.mock import MagicMock

import pytest
import requests

from uetshop_sdk import APIError, UetShopClient


def resp(status, body=None):
    r = MagicMock()
    r.status_code = status
    r.ok = status < 400
    r.json.return_value = body if body is not None else {}
    r.text = str(body)
    return r


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    calls = []
    monkeypatch.setattr("uetshop_sdk.client.time.sleep", calls.append)
    return calls


def make(responses):
    c = UetShopClient("sk_test_abc")
    c.session.request = MagicMock(side_effect=responses)
    return c


def test_bad_key_prefix():
    with pytest.raises(ValueError):
        UetShopClient("abc")


def test_auth_header_and_url():
    c = make([resp(200, {"v": "x", "tiers": {}})])
    c.pricing()
    assert c.session.headers["Authorization"] == "Bearer sk_test_abc"
    assert c.session.request.call_args.args == (
        "GET", "http://localhost:5000/api/v1/pricing")


def test_retry_429_then_ok(no_sleep):
    c = make([resp(429), resp(503), resp(200, {"v": "x", "tiers": {}})])
    assert c.pricing()["v"] == "x"
    assert c.session.request.call_count == 3
    assert no_sleep == [1, 2]            # exp backoff


def test_no_retry_on_4xx():
    c = make([resp(400, {"error": {"code": "bad_tier", "message": "no"}})])
    with pytest.raises(APIError) as e:
        c.usage("c1", tier="xxx")
    assert (e.value.code, e.value.status) == ("bad_tier", 400)
    assert c.session.request.call_count == 1


def test_exhausted(no_sleep):
    c = make([resp(500)] * 3)
    with pytest.raises(APIError) as e:
        c.pricing()
    assert e.value.code == "max_retries"
    assert c.session.request.call_count == 3
    assert no_sleep == [1, 2]            # không sleep sau lần cuối


def test_retry_on_network_error():
    c = make([requests.ConnectionError(), resp(200, {"v": "x", "tiers": {}})])
    assert c.pricing()["v"] == "x"


def test_typed_results():
    c = make([
        resp(200, {"v": "2026-08-31",
                   "tiers": {"free": [10000, 0.5], "ent": [None, 0.1]}}),
        resp(200, {"cid": "c1", "calls": 8000, "cost_usd": 0.0, "v": "v"}),
    ])
    p = c.pricing_typed()
    assert p.tiers["ent"].quota is None and p.tiers["free"].usd_per_1k == 0.5
    u = c.usage("c1")
    assert (u.cid, u.calls, u.cost_usd) == ("c1", 8000, 0.0)
