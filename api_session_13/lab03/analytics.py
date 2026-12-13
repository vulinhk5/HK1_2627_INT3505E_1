import random
import time
from datetime import datetime, timedelta, timezone

from flask import g, jsonify, request
from sqlalchemy import (Column, DateTime, Float, Integer, String,
                        create_engine, func)
from sqlalchemy.orm import declarative_base, scoped_session, sessionmaker
from sqlalchemy.pool import StaticPool

Base = declarative_base()

SKIP_PREFIXES = ("/health",)
METRICS_PATH = "/api/v1/admin/metrics"


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ApiEvent(Base):
    __tablename__ = "api_events"
    id = Column(Integer, primary_key=True)
    ts = Column(DateTime, default=_utcnow, index=True)
    customer_id = Column(String(64), index=True)
    endpoint = Column(String(128), index=True)
    status = Column(Integer, index=True)
    latency_ms = Column(Float)


def make_db(url="sqlite:///analytics.db"):
    """Trả về scoped_session (dùng như `db.add`, `db.query`)."""
    kw = {}
    if url.startswith("sqlite") and ":memory:" in url or url == "sqlite://":
        kw = {"connect_args": {"check_same_thread": False},
              "poolclass": StaticPool}      
    engine = create_engine(url, **kw)
    Base.metadata.create_all(engine)
    return scoped_session(sessionmaker(bind=engine))


def _skip(path):
    return path.startswith(SKIP_PREFIXES) or "/admin" in path


def install_analytics(app, db, sample=1.0):
    """sample: tỉ lệ event được ghi (1.0 = tất cả; production: 0.01–0.1)."""

    @app.before_request
    def _t0():
        g.t0 = time.perf_counter()

    @app.after_request
    def _log(response):
        if _skip(request.path):
            return response
        if sample < 1.0 and random.random() > sample:
            return response
        try:
            db.add(ApiEvent(
                customer_id=request.headers.get("X-Customer-Id", "anon"),
                endpoint=request.endpoint or "?",
                status=response.status_code,
                latency_ms=(time.perf_counter() - g.t0) * 1000))
            db.commit()  
        except Exception:       
            db.rollback()
        return response

    @app.teardown_appcontext
    def _cleanup(_exc):
        db.remove()

    @app.get(METRICS_PATH)
    def _metrics():
        now = _utcnow()
        start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today = (db.query(func.count(ApiEvent.id))
                 .filter(ApiEvent.ts >= start_today).scalar())
        mau = (db.query(func.count(func.distinct(ApiEvent.customer_id)))
               .filter(ApiEvent.ts >= now - timedelta(days=30),
                       ApiEvent.customer_id != "anon").scalar())
        return {"today_calls": today, "api_mau_30d": mau}
