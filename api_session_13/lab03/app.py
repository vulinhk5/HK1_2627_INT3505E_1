# app.py — cache + version header
import os

from flask import Flask, jsonify, request, abort

from analytics import install_analytics, make_db

VERSION = "2026-08-31"  # bump để invalidate cache

# (quota, USD/1k calls over quota)
T = {"free": (10_000, 0.50),
     "pro": (1_000_000, 0.30),
     "ent": (None, 0.10)}

app = Flask(__name__)

# Lab 3: middleware đo calls + latency + MAU
install_analytics(app, make_db(os.environ.get("ANALYTICS_DB", "sqlite:///analytics.db")))

# Giả lập nguồn đếm số call (thực tế: Redis / DB)
CALLS = {"c1": 8_000, "c2": 1_250_000}


@app.errorhandler(400)
def bad_request(_):
    # Lỗi dạng JSON để SDK đọc được err["code"] / err["message"]
    return jsonify({"error": {"code": "invalid_tier",
                              "message": "tier không hợp lệ"}}), 400


def _call_count(cid):
    return CALLS.get(cid, 0)


@app.get("/api/v1/pricing")  # CDN cache 60s
def get_pricing():
    r = jsonify({"v": VERSION, "tiers": T})
    r.headers["X-Pricing-Version"] = VERSION
    # client tự check
    r.headers["Cache-Control"] = "public, max-age=60"
    return r


@app.get("/api/v1/usage/<cid>")  # KHÔNG cache
def get_usage(cid):
    info = T.get(request.args.get("tier", "free"))
    if info is None:
        abort(400)
    q, rate = info
    calls = _call_count(cid)  # từ Redis / DB
    billable = 0 if q is None else max(0, calls - q)
    return jsonify({
        "cid": cid, "calls": calls,
        "cost_usd": round(billable / 1000 * rate, 4),
        "v": VERSION})
