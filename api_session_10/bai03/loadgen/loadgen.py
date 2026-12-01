"""
Sinh tải theo pha để dashboard RED có đường cong đẹp và alert kích hoạt.

  pha 1 (baseline)  : tải bình thường, lỗi thấp
  pha 2 (incident)  : bật chaos -> /api/checkout lỗi 5xx cao, /api/orders chậm
  pha 3 (recovery)  : tắt chaos

Chỉ dùng thư viện chuẩn (urllib) nên chạy được ở bất kỳ đâu.

Dùng:  python loadgen.py --base http://localhost:5000 --baseline 120 --incident 150 --recovery 60
"""
import argparse
import json
import random
import threading
import time
import urllib.error
import urllib.request


def call(base, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        base + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            r.read()
    except urllib.error.HTTPError:
        pass  # 4xx/5xx là bình thường, server đã ghi nhận vào metrics
    except Exception:
        pass


def worker(base, stop, rps):
    """Mỗi worker bắn ~rps request/giây theo tỉ lệ endpoint thực tế."""
    interval = 1.0 / rps
    while not stop.is_set():
        r = random.random()
        if r < 0.45:
            call(base, "GET", "/api/products")
        elif r < 0.70:
            call(base, "GET", "/api/orders")
        elif r < 0.85:
            call(base, "GET", f"/api/orders/{random.choice([1, 2, 3, 42, 2000])}")
        else:
            call(base, "POST", "/api/checkout", {"cart": [1, 2]})
        time.sleep(random.expovariate(1.0 / interval))


def set_chaos(base, **kw):
    call(base, "POST", "/admin/chaos", kw)


def run_phase(name, seconds, base, workers=6, rps=4.0):
    print(f"[loadgen] {name:<9} {seconds}s", flush=True)
    stop = threading.Event()
    ts = [threading.Thread(target=worker, args=(base, stop, rps), daemon=True) for _ in range(workers)]
    for t in ts:
        t.start()
    time.sleep(seconds)
    stop.set()
    for t in ts:
        t.join(timeout=6)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:5000")
    ap.add_argument("--baseline", type=int, default=120)
    ap.add_argument("--incident", type=int, default=150)
    ap.add_argument("--recovery", type=int, default=60)
    a = ap.parse_args()

    set_chaos(a.base, checkout_error_rate=0.02, orders_extra_latency=0.0)
    run_phase("baseline", a.baseline, a.base)

    # checkout chiếm ~15% lưu lượng -> 0.9 cho tỉ lệ 5xx toàn service ~13%, vượt ngưỡng alert 5% rõ ràng
    set_chaos(a.base, checkout_error_rate=0.9, orders_extra_latency=0.25)
    run_phase("incident", a.incident, a.base)

    set_chaos(a.base, checkout_error_rate=0.02, orders_extra_latency=0.0)
    run_phase("recovery", a.recovery, a.base)
    print("[loadgen] xong", flush=True)
