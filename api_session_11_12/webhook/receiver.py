"""Merchant: nhận webhook, xác thực chữ ký, chống xử lý trùng.

Chạy:
    python receiver.py          # lần đầu: COMMIT xong mới trả 500 (mất ACK)
    python receiver.py before   # lần đầu: lỗi TRƯỚC commit (rollback)
"""
import hashlib
import hmac
import json
import sqlite3
import sys
import time

from flask import Flask, jsonify, request

SECRET = b"whsec_demo_secret"  # demo; thực tế đọc từ biến môi trường
DB = "merchant.db"
TOLERANCE = 300  # giây, chống replay
FAIL_MODE = "after"

app = Flask(__name__)
failed_once = False


def connect():
    # isolation_level=None: tự điều khiển BEGIN / COMMIT / ROLLBACK
    return sqlite3.connect(DB, isolation_level=None, timeout=5)


def init_db():
    """Xoá dữ liệu cũ mỗi lần khởi động để demo luôn sạch."""
    db = connect()
    db.executescript("""
        DROP TABLE IF EXISTS processed_events;
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS ledger;
        CREATE TABLE processed_events (event_id TEXT PRIMARY KEY, received_at INTEGER);
        CREATE TABLE orders (order_id TEXT PRIMARY KEY, status TEXT);
        CREATE TABLE ledger (event_id TEXT, order_id TEXT, amount INTEGER);
        INSERT INTO orders VALUES ('ORD-1001', 'pending');
    """)
    db.close()


def verify(headers, raw_body):
    event_id = headers.get("Webhook-Id", "")
    timestamp = headers.get("Webhook-Timestamp", "")
    signature = headers.get("Webhook-Signature", "")
    try:
        if abs(time.time() - int(timestamp)) > TOLERANCE:
            return False
    except ValueError:
        return False
    signed = f"{event_id}.{timestamp}.".encode() + raw_body
    expected = "v1=" + hmac.new(SECRET, signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())


@app.post("/webhooks/payments")
def webhook():
    global failed_once
    raw = request.get_data()  # phải ký trên byte gốc, không serialize lại
    if not verify(request.headers, raw):
        print("[receiver] 401 chữ ký sai hoặc timestamp quá hạn", flush=True)
        return jsonify(error="invalid_signature"), 401

    event = json.loads(raw)
    event_id = request.headers["Webhook-Id"]
    if event.get("id") != event_id:
        return jsonify(error="id_mismatch"), 400

    db = connect()
    try:
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("INSERT INTO processed_events VALUES (?, ?)",
                       (event_id, int(time.time())))
        except sqlite3.IntegrityError:
            db.execute("ROLLBACK")
            print(f"[receiver] {event_id} đã xử lý -> bỏ qua, 200", flush=True)
            return jsonify(status="duplicate"), 200

        if event["type"] == "payment.paid":
            data = event["data"]
            changed = db.execute(
                "UPDATE orders SET status='paid' "
                "WHERE order_id=? AND status='pending'",
                (data["order_id"],)).rowcount
            if changed:
                db.execute("INSERT INTO ledger VALUES (?, ?, ?)",
                           (event_id, data["order_id"], data["amount"]))
                print(f"[receiver] {event_id} XỬ LÝ: ghi sổ {data['amount']} VND (chờ commit)",
                      flush=True)
            else:
                print(f"[receiver] {event_id} đơn không còn pending -> không ghi tiền",
                      flush=True)

        if FAIL_MODE == "before" and not failed_once:
            failed_once = True
            db.execute("ROLLBACK")
            print("[receiver] giả lập lỗi TRƯỚC commit -> rollback, 500", flush=True)
            return jsonify(error="simulated"), 500

        db.execute("COMMIT")  # đánh dấu đã xử lý + nghiệp vụ: cùng 1 transaction
        print(f"[receiver] {event_id} đã COMMIT", flush=True)

        if FAIL_MODE == "after" and not failed_once:
            failed_once = True
            print("[receiver] giả lập mất ACK SAU commit -> 500", flush=True)
            return jsonify(error="simulated"), 500

        return jsonify(status="processed"), 200
    finally:
        db.close()  # đóng khi còn transaction dở sẽ tự rollback


@app.get("/state")
def state():
    db = connect()
    try:
        return jsonify(
            orders=db.execute("SELECT * FROM orders").fetchall(),
            ledger=db.execute("SELECT * FROM ledger").fetchall(),
            processed_events=[r[0] for r in db.execute(
                "SELECT event_id FROM processed_events")],
        )
    finally:
        db.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        FAIL_MODE = sys.argv[1]
    init_db()
    app.run(port=5001)
