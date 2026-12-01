# Giám sát RED cho Flask với Prometheus + Grafana
```
loadgen ──HTTP──▶ app (Flask + prometheus_flask_exporter, /metrics)
                      ▲ scrape mỗi 5s
                  Prometheus ──(alerts.yml: HighErrorRate)
                      ▲ query
                   Grafana (dashboard "RED - Order Service", 4 panel)
```

## Cách chạy

```bash
docker compose up -d --build                  # app + Prometheus + Grafana + image renderer
docker compose --profile load up -d loadgen   # sinh tải 3 pha: baseline 120s, incident 150s, recovery 90s
```

- App: http://localhost:5000 (`/metrics`, `/healthz`)
- Prometheus: http://localhost:9090 (tab Alerts)
- Grafana: http://localhost:3000 (admin / admin), dashboard tự được nạp qua provisioning

## RED ánh xạ vào metric nào

| Panel | Câu PromQL (rút gọn) | Metric |
|---|---|---|
| Rate | `sum by (url_rule) (rate(flask_http_request_duration_seconds_count[..]))` | histogram `_count` (counter `flask_http_request_total` không có label route) |
| Errors | `sum(rate(flask_http_request_total{status=~"5.."}[..])) / sum(rate(flask_http_request_total[..]))` | `flask_http_request_total` |
| Duration (theo route) | `histogram_quantile(0.95, sum by (le, url_rule) (rate(..._bucket[..])))` | histogram `_bucket` |
| Duration (toàn service) | p50 / p95 / p99 | histogram `_bucket` |

## Ảnh dashboard
![](dashboard.png)