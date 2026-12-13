from datetime import timedelta

import pytest
from flask import Flask

from analytics import ApiEvent, _utcnow, install_analytics, make_db


@pytest.fixture
def env():
    app = Flask(__name__)
    db = make_db("sqlite://")
    install_analytics(app, db)

    @app.get("/api/v1/ping")
    def ping():
        return {"ok": True}

    @app.get("/health")
    def health():
        return "ok"

    return app.test_client(), db


def test_event_logged(env):
    c, db = env
    c.get("/api/v1/ping", headers={"X-Customer-Id": "c1"})
    e = db.query(ApiEvent).one()
    assert (e.customer_id, e.endpoint, e.status) == ("c1", "ping", 200)
    assert e.latency_ms >= 0


def test_health_and_admin_not_logged(env):
    c, db = env
    c.get("/health")
    c.get("/api/v1/admin/metrics")       
    assert db.query(ApiEvent).count() == 0


def test_metrics_calls_and_mau(env):
    c, db = env
    for cid in ["a", "a", "b", "c"]:
        c.get("/api/v1/ping", headers={"X-Customer-Id": cid})
    c.get("/api/v1/ping")               
    db.add(ApiEvent(customer_id="old", endpoint="ping", status=200,
                    latency_ms=1, ts=_utcnow() - timedelta(days=40)))
    db.commit()
    r = c.get("/api/v1/admin/metrics").get_json()
    assert r == {"today_calls": 5, "api_mau_30d": 3}


def test_404_still_logged_with_status(env):
    c, db = env
    c.get("/nope", headers={"X-Customer-Id": "x"})
    assert db.query(ApiEvent).one().status == 404
