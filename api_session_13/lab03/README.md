# Lab 03 - Middleware đo calls, latency và MAU
Middleware Flask ghi mỗi request vào SQLAlchemy (SQLite) và có endpoint `/api/v1/admin/metrics` để xem thống kê.
## Cách hoạt động
- `before_request`: lưu thời điểm bắt đầu (`g.t0`).
- `after_request`: ghi một event vào bảng `api_events` gồm `customer_id` (header `X-Customer-Id`, mặc định `anon`), `endpoint`, `status`, `latency_ms`, `ts`.
- `/health` và mọi endpoint `/admin` bị bỏ qua, để không đo chính mình.
- Nếu ghi DB lỗi thì `rollback`, response vẫn trả bình thường.
## Endpoint
`GET /api/v1/admin/metrics`
```json
{"api_mau_30d": 3, "today_calls": 4}
```
- `today_calls`: số request trong ngày hôm nay.
- `api_mau_30d`: số khách khác nhau trong 30 ngày gần nhất (không tính `anon`).
## Cấu trúc
```
lab03/
├── analytics.py        # model ApiEvent + middleware + metrics
├── app.py              # app Lab 01 đã gắn install_analytics
├── conftest.py         # test dùng DB in-memory
└── test_analytics.py   # 4 test
```
## Chạy
```powershell
pip install flask sqlalchemy pytest
pytest -q                                  
flask --app app run --port 5000
```
Gọi thử (terminal khác):
```powershell
curl.exe -H "X-Customer-Id: c1" http://127.0.0.1:5000/api/v1/pricing
curl.exe -H "X-Customer-Id: c2" "http://127.0.0.1:5000/api/v1/usage/c2?tier=pro"
curl.exe http://127.0.0.1:5000/api/v1/admin/metrics
```
## Minh chứng chạy
![](img/server.png)

![](img/test.png)

![](img/pass.png)
