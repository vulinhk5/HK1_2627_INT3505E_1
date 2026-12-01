import random, time
from flask import Flask, jsonify
from prometheus_flask_exporter import PrometheusMetrics

app = Flask(__name__)
metrics = PrometheusMetrics(app)       

@app.post("/orders")
def create_order():
    return jsonify({"id": 42}), 201

@app.get("/health")
def health():
    return "ok"

@app.get("/slow")
def slow():
    time.sleep(random.uniform(0.2, 1.8))
    return "slow"

@app.get("/error")
def error():
    return "boom", 500