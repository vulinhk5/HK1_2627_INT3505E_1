"""Cổng thanh toán: gửi webhook payment.paid, retry với exponential backoff.

Chạy:
    python sender.py                 # sự kiện mới
    python sender.py evt_demo_001    # chọn event ID (chạy lại để gửi trùng)
"""
import hashlib
import hmac
import json
import random
import sys
import time
import uuid

import requests

URL = "http://127.0.0.1:5001/webhooks/payments"
SECRET = b"whsec_demo_secret"
DELAYS = [1, 2, 4, 8]  # giây; thực tế: 1m, 5m, 30m, 2h, 6h, 12h, 24h


def build_event(event_id):
    return {
        "id": event_id,
        "type": "payment.paid",
        "api_version": "2026-12-01",
        "created_at": "2026-12-08T12:17:00Z",
        "data": {
            "payment_id": "pay_7Hk2mQ",
            "merchant_id": "mch_123",
            "order_id": "ORD-1001",
            "amount": 250000,
            "currency": "VND",
            "status": "paid",
            "previous_status": "pending",
            "payment_method": "bank_transfer",
            "paid_at": "2026-12-08T12:16:58Z",
        },
    }


def send(event):
    body = json.dumps(event, separators=(",", ":")).encode()  # giữ nguyên khi retry
    total = len(DELAYS) + 1
    for attempt in range(1, total + 1):
        timestamp = str(int(time.time()))  # mới ở mỗi lần gửi -> ký lại
        signed = f"{event['id']}.{timestamp}.".encode() + body
        headers = {
            "Content-Type": "application/json",
            "Webhook-Id": event["id"],  # KHÔNG đổi giữa các lần retry
            "Webhook-Timestamp": timestamp,
            "Webhook-Signature": "v1=" + hmac.new(SECRET, signed, hashlib.sha256).hexdigest(),
        }
        try:
            r = requests.post(URL, data=body, headers=headers,
                              timeout=5, allow_redirects=False)
            result, ok = f"{r.status_code} {r.text.strip()}", 200 <= r.status_code < 300
        except requests.RequestException as e:
            result, ok = type(e).__name__, False

        print(f"[sender] lần {attempt}/{total} {event['id']} -> {result}", flush=True)
        if ok:
            return True
        if attempt < total:
            wait = DELAYS[attempt - 1] * random.uniform(1.0, 1.2)  # jitter
            print(f"[sender] thử lại sau {wait:.1f}s", flush=True)
            time.sleep(wait)

    print("[sender] hết lượt -> đưa vào dead-letter, cảnh báo merchant", flush=True)
    return False


if __name__ == "__main__":
    event_id = sys.argv[1] if len(sys.argv) > 1 else f"evt_{uuid.uuid4().hex}"
    sys.exit(0 if send(build_event(event_id)) else 1)
