set -euo pipefail

GRAFANA_URL="${GRAFANA_URL:-http://localhost:3000}"
GRAFANA_USER="${GRAFANA_USER:-admin}"
GRAFANA_PASS="${GRAFANA_PASS:-admin}"
UID_DASH="red-order-service"
FROM="${FROM:-now-10m}"
WIDTH="${WIDTH:-1800}"
HEIGHT="${HEIGHT:-1100}"
OUT="${OUT:-dashboard_grafana.png}"

curl -fsS -u "${GRAFANA_USER}:${GRAFANA_PASS}" \
  "${GRAFANA_URL}/render/d/${UID_DASH}/red-order-service?orgId=1&from=${FROM}&to=now&width=${WIDTH}&height=${HEIGHT}&theme=dark&kiosk&timeout=60" \
  -o "${OUT}"

echo "đã ghi ${OUT}"
