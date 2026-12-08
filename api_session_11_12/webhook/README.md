# Webhook cho hệ thống thanh toán
Demo cổng thanh toán gửi sự kiện payment.paid cho merchant: retry khi lỗi, xác thực HMAC, chống xử lý trùng.
## Cấu trúc

| File | Vai trò |
|---|---|
| `receiver.py` | Merchant, chạy ở cổng 5001 |
| `sender.py` | Cổng thanh toán, retry với exponential backoff |
| `webhook_demo.postman_collection.json` | Bộ request Postman |

## Chạy
```powershell
.venv\Scripts\python receiver.py        
.venv\Scripts\python sender.py evt_demo_001  
```
Lần 1 receiver trả `500`, sender gửi lại, lần 2 nhận `200 duplicate`.
Xem `http://127.0.0.1:5001/state`: sổ doanh thu chỉ có một dòng.
Giả lập lỗi trước khi commit: `.venv\Scripts\python receiver.py before`.
Postman: khởi động lại receiver, import collection, gửi lần lượt request 1 → 5

## Thiết kế
- Header: `Webhook-Id`, `Webhook-Timestamp`, `Webhook-Signature`
- Chữ ký: `v1=HMAC-SHA256(secret, id.timestamp.raw_body)`, timestamp lệch tối đa 5 phút
- Retry: mọi phản hồi khác `2xx` đều được gửi lại
- Chống trùng: `event_id` là khoá chính, ghi cùng transaction với nghiệp vụ

## Kết quả chạy
![](.img/res.png)
