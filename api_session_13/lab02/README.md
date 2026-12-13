# Lab 02 - `uetshop-sdk`
SDK Python (`pip install`) cho UETShop API của Lab 01. Người dùng không cần tự ghép URL hay xử lý HTTP.

## Tính năng

1. Wrapper: `c.pricing()`, `c.pricing_typed()`, `c.usage(cid, tier)`. URL, header `Authorization: Bearer ...` và timeout nằm trong `_request`.
2. Retry: gặp 429, 5xx hoặc lỗi mạng thì retry với backoff 1s, 2s, 4s. Gặp 4xx khác thì raise `APIError` ngay. Hết lượt retry thì ném `APIError("max_retries", "exhausted")`.
3. Typed: các dataclass `Pricing`, `Tier` và `Usage`.
4. README:*có hướng dẫn `pip install` rồi gọi API.

## Cấu trúc
```
lab02/
├── app.py              # server Lab 01
├── demo.py             # gọi thử SDK
└── uetshop-sdk/
    ├── pyproject.toml
    ├── uetshop_sdk/    # __init__.py, client.py
    └── tests/          # test_client.py
```
## Chạy
Terminal 1 — server:
```powershell
cd lab02
flask --app app run --port 5000
```
Terminal 2 — cài SDK, test và gọi thử:
```powershell
cd lab02\uetshop-sdk
pip install -e .[dev]
python -m pytest -q         
cd ..
python demo.py
```
## Sử dụng

```python
from uetshop_sdk import UetShopClient, APIError

c = UetShopClient(api_key="sk_test_...")
print(c.pricing_typed().tiers["pro"])   # Tier(quota=1000000, usd_per_1k=0.3)
print(c.usage("c2", tier="pro"))        # Usage(cid='c2', calls=1250000, cost_usd=75.0, ...)

try:
    c.usage("c1", tier="xxx")
except APIError as e:
    print(e.status, e.code)          
```
## Minh chứng chạy
![](img/server.png)

![](img/test.png)