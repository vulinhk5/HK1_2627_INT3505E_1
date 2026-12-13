# Lab 01 — `/pricing` + `/usage`

API Flask trả bảng giá 3 tier (có version header, cache 60s) và tính chi phí theo từng khách hàng.

## Endpoint

| Method | Path | Mô tả | Cache |
|---|---|---|---|
| GET | `/api/v1/pricing` | Bảng giá free / pro / ent, kèm header `X-Pricing-Version` | `public, max-age=60` |
| GET | `/api/v1/usage/<cid>?tier=free` | Số call và `cost_usd` của khách `cid` | Không cache |

- Đổi giá thì bump `VERSION` trong `app.py` để invalidate cache.
- `tier` không hợp lệ thì trả `400`.
- Chi phí = `(calls - quota) / 1000 * rate`. Chỉ tính phần vượt quota; tier `ent` không có quota nên chi phí là 0.

## Cài đặt và chạy

```powershell
pip install flask pytest
flask --app app run --port 5000
```

## Chạy thử

```powershell
curl.exe -i http://127.0.0.1:5000/api/v1/pricing
curl.exe http://127.0.0.1:5000/api/v1/usage/c1?tier=free
```

## Test

```powershell
pytest -q
```

3 case trong `test_pricing.py`:
1. `/pricing` trả 200
2. Header `X-Pricing-Version` bằng `2026-08-31`
3. `usage/c1?tier=free` có `cost_usd == 0.0`

## Minh chứng chạy
![](img/server.png)

![](img/test.png)