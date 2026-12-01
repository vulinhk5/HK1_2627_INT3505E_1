import os
import random
import threading
import time

from flask import Flask, jsonify, request
from prometheus_flask_exporter import PrometheusMetrics

app = Flask(__name__)

# group_by='url_rule' để /api/orders/<id> gom về 1 label path, tránh bùng nổ cardinality
metrics = PrometheusMetrics(
    app,
    group_by="url_rule",
    default_labels={"service": "order-service"},
    # bucket tuỳ chỉnh: mịn ở vùng 10 ms - 1 s, đủ để tính p50/p95/p99
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
metrics.info("app_info", "Application info", version="1.0.0")

# ---- trạng thái "chaos" để demo alert (thread-safe) ----
_lock = threading.Lock()
_chaos = {
    "checkout_error_rate": float(os.getenv("CHECKOUT_ERROR_RATE", "0.02")),
    "orders_extra_latency": 0.0,
}


@app.get("/api/products")
def list_products():
    time.sleep(random.uniform(0.005, 0.03))
    return jsonify([{"id": i, "name": f"product-{i}"} for i in range(1, 6)])


@app.get("/api/orders")
def list_orders():
    with _lock:
        extra = _chaos["orders_extra_latency"]
    # phân phối lệch phải: đa số nhanh, đuôi dài
    base = random.lognormvariate(-2.3, 0.7)  # median ~100 ms
    time.sleep(min(base, 0.6) + extra)
    return jsonify([{"id": i, "total": random.randint(10, 500)} for i in range(1, 4)])


@app.get("/api/orders/<int:order_id>")
def get_order(order_id: int):
    time.sleep(random.uniform(0.01, 0.06))
    if order_id > 1000:
        return jsonify(error="not found"), 404  # 4xx KHÔNG tính là lỗi hệ thống
    return jsonify(id=order_id, total=random.randint(10, 500))


@app.post("/api/checkout")
def checkout():
    time.sleep(random.uniform(0.02, 0.12))
    with _lock:
        err_rate = _chaos["checkout_error_rate"]
    if random.random() < err_rate:
        return jsonify(error="payment gateway unavailable"), 503
    return jsonify(status="paid")


@app.post("/admin/chaos")
@metrics.do_not_track()  # endpoint điều khiển, không phải lưu lượng người dùng
def set_chaos():
    """Đổi hành vi lúc chạy, vd: curl -XPOST -H 'Content-Type: application/json'
    -d '{"checkout_error_rate":0.4}' localhost:5000/admin/chaos"""
    body = request.get_json(silent=True) or {}
    with _lock:
        for key in _chaos:
            if key in body:
                _chaos[key] = float(body[key])
        snapshot = dict(_chaos)
    return jsonify(snapshot)


@app.get("/healthz")
@metrics.do_not_track()  # health check không nên làm nhiễu số liệu RED
def healthz():
    return jsonify(status="ok")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), threaded=True)
