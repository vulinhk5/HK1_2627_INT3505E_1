from flask import Flask, jsonify, request, abort

VERSION = "2026-08-31"  
T = {"free": (10_000, 0.50),
     "pro": (1_000_000, 0.30),
     "ent": (None, 0.10)}

app = Flask(__name__)

CALLS = {"c1": 8_000, "c2": 1_250_000}


@app.errorhandler(400)
def bad_request(_):
    return jsonify({"error": {"code": "invalid_tier",
                              "message": "tier không hợp lệ"}}), 400


def _call_count(cid):
    return CALLS.get(cid, 0)


@app.get("/api/v1/pricing")  
def get_pricing():
    r = jsonify({"v": VERSION, "tiers": T})
    r.headers["X-Pricing-Version"] = VERSION
    r.headers["Cache-Control"] = "public, max-age=60"
    return r


@app.get("/api/v1/usage/<cid>")  
def get_usage(cid):
    info = T.get(request.args.get("tier", "free"))
    if info is None:
        abort(400)
    q, rate = info
    calls = _call_count(cid)  
    billable = 0 if q is None else max(0, calls - q)
    return jsonify({
        "cid": cid, "calls": calls,
        "cost_usd": round(billable / 1000 * rate, 4),
        "v": VERSION})
