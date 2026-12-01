#!/usr/bin/env bash
# Curl demo: proves the 4 protection layers of app.py.
#
# Server must run with:
#   JWT_SECRET_KEY=$SECRET TRUST_PROXY_HOPS=1 FORCE_HTTPS=1
# TRUST_PROXY_HOPS=1 simulates a reverse proxy (nginx) in front of the app:
# we pass X-Forwarded-Proto: https (TLS terminated at proxy) and a distinct
# X-Forwarded-For per section so each section gets its own rate-limit bucket.
set -u
BASE="${BASE:-http://127.0.0.1:8000}"
SECRET="${JWT_SECRET_KEY:?set JWT_SECRET_KEY to the server secret}"
TMP="$(mktemp -d)"
POST_PUBLIC=$(jq -r .public seed.json)
POST_FRIENDS=$(jq -r .friends seed.json)
POST_PRIVATE=$(jq -r .private seed.json)

TLS=(-H "X-Forwarded-Proto: https")
JSON=(-H "Content-Type: application/json")

hr()    { printf '\n%s\n%s\n' "════════════════════════════════════════════════════════════════════" "$1"; }
mask()  { sed -E 's/eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*/<JWT>/g'; }

# show "title" "header-regex" curl-args...
show() {
  local title="$1" hdrs="$2"; shift 2
  printf '\n▶ %s\n' "$title"
  printf '$ curl %s\n' "$*" | mask | cut -c1-230
  curl -s -D "$TMP/h" -o "$TMP/b" "$@"
  head -1 "$TMP/h" | tr -d '\r'
  [ -n "$hdrs" ] && grep -iE "^($hdrs):" "$TMP/h" | tr -d '\r' | sed 's/^/  /'
  if [ -s "$TMP/b" ]; then (jq -c . "$TMP/b" 2>/dev/null || head -c 300 "$TMP/b") | mask | cut -c1-300; fi
}
status() { curl -s -o /dev/null -w '%{http_code}' "$@"; }

# Forge tokens with the server secret (simulates attacker who got a signing
# oracle / misconfigured issuer) - used for scope + expiry tests.
forge() { python3 - "$SECRET" "$@" <<'PY'
import sys, json, time, jwt
secret, base_token, mode = sys.argv[1], sys.argv[2], sys.argv[3]
p = jwt.decode(base_token, options={"verify_signature": False})
if mode == "noscope":  p.pop("scope", None)
if mode == "expired":  p["iat"] = int(time.time()) - 3600; p["exp"] = int(time.time()) - 60
if mode == "algnone":
    print(jwt.encode(p, None, algorithm="none")); sys.exit()
if mode == "wrongkey":
    print(jwt.encode(p, "attacker-guess-secret-attacker-guess", algorithm="HS256")); sys.exit()
print(jwt.encode(p, secret, algorithm="HS256"))
PY
}

###########################################################################
hr "LỚP 1 — FLASK-TALISMAN: ép HTTPS + security headers"
###########################################################################
show "1.1 Gọi bằng HTTP thuần (không qua TLS) -> bị redirect 301 sang https" \
  "location|strict-transport-security" \
  -X POST "$BASE/v1/auth/login" -H "X-Forwarded-For: 10.1.0.1"

show "1.2 Gọi qua HTTPS -> có đủ HSTS, CSP, chống clickjacking, nosniff, no-store" \
  "strict-transport-security|content-security-policy|x-frame-options|x-content-type-options|referrer-policy|permissions-policy|cache-control|cross-origin-resource-policy" \
  "${TLS[@]}" -H "X-Forwarded-For: 10.1.0.1" "$BASE/v1/posts/$POST_PUBLIC"

###########################################################################
hr "LỚP 2 — FLASK-LIMITER: rate limiting"
###########################################################################
printf '\n▶ 2.1 Brute-force login từ 1 IP (10.2.0.1), mỗi lần 1 email khác: giới hạn 10/phút/IP\n'
for i in $(seq 1 12); do
  code=$(status -X POST "$BASE/v1/auth/login" "${TLS[@]}" "${JSON[@]}" -H "X-Forwarded-For: 10.2.0.1" \
         -d "{\"email\":\"user$i@example.com\",\"password\":\"WrongPass$i\"}")
  printf '  request #%-2s -> HTTP %s\n' "$i" "$code"
done
show "2.2 Request kế tiếp: 429 kèm Retry-After và X-RateLimit-*" \
  "retry-after|x-ratelimit-limit|x-ratelimit-remaining|x-ratelimit-reset" \
  -X POST "$BASE/v1/auth/login" "${TLS[@]}" "${JSON[@]}" -H "X-Forwarded-For: 10.2.0.1" \
  -d '{"email":"user99@example.com","password":"WrongPass99"}'

printf '\n▶ 2.3 Credential stuffing phân tán: 7 IP khác nhau cùng đoán mật khẩu victim@example.com (5/phút/tài khoản)\n'
for i in $(seq 1 7); do
  code=$(status -X POST "$BASE/v1/auth/login" "${TLS[@]}" "${JSON[@]}" -H "X-Forwarded-For: 10.2.1.$i" \
         -d "{\"email\":\"victim@example.com\",\"password\":\"Guess-$i-xyz\"}")
  printf '  IP 10.2.1.%s -> HTTP %s\n' "$i" "$code"
done

show "2.4 IP khác (10.2.9.9) đăng nhập tài khoản khác vẫn bình thường -> limiter không chặn nhầm" \
  "x-ratelimit-remaining" \
  -X POST "$BASE/v1/auth/login" "${TLS[@]}" "${JSON[@]}" -H "X-Forwarded-For: 10.2.9.9" \
  -d '{"email":"carol@example.com","password":"Carol@12345"}'

###########################################################################
hr "LỚP 3 — INPUT VALIDATION (Pydantic strict + kiểm tra HTTP)"
###########################################################################
V=(-X POST "$BASE/v1/auth/login" "${TLS[@]}" -H "X-Forwarded-For: 10.3.0.1")
show "3.1 Sai Content-Type (form thay vì JSON) -> 415" "" "${V[@]}" -d 'email=a@b.co&password=12345678'
show "3.2 JSON hỏng -> 400" "" "${V[@]}" "${JSON[@]}" -d '{"email": "alice@example.com", '
show "3.3 Body là array thay vì object -> 400" "" "${V[@]}" "${JSON[@]}" -d '["alice@example.com","x"]'
show "3.4 Email sai định dạng + password quá ngắn -> 400, chỉ ra từng field" "" \
  "${V[@]}" "${JSON[@]}" -d '{"email":"alice@@example","password":"123"}'
show "3.5 Mass-assignment: thêm field lạ \"role\":\"admin\" -> 400 (extra=forbid)" "" \
  "${V[@]}" "${JSON[@]}" -d '{"email":"alice@example.com","password":"Alice@12345","role":"admin"}'
show "3.6 Type confusion: password là số -> 400 (strict, không ép kiểu)" "" \
  "${V[@]}" "${JSON[@]}" -d '{"email":"alice@example.com","password":12345678}'
show "3.7 SQL injection trong email -> 400 ngay ở biên, không chạm DB" "" \
  "${V[@]}" "${JSON[@]}" -d "{\"email\":\"' OR 1=1 --@x.com\",\"password\":\"anything123\"}"
python3 -c "import json;print(json.dumps({'email':'alice@example.com','password':'A'*20000}))" > "$TMP/big.json"
show "3.8 Body 20KB (> MAX 16KB) -> 413" "" "${V[@]}" "${JSON[@]}" --data-binary "@$TMP/big.json"
show "3.9 refresh_token không đúng dạng JWT -> 400" "" \
  -X POST "$BASE/v1/auth/refresh" "${TLS[@]}" "${JSON[@]}" -H "X-Forwarded-For: 10.3.0.1" \
  -d '{"refresh_token":"<script>alert(1)</script>-not-a-jwt"}'

ALICE=$(curl -s -X POST "$BASE/v1/auth/login" "${TLS[@]}" "${JSON[@]}" -H "X-Forwarded-For: 10.3.0.2" \
        -d '{"email":"  ALICE@Example.com ","password":"Alice@12345"}')
A_AT=$(jq -r .access_token <<<"$ALICE"); A_RT=$(jq -r .refresh_token <<<"$ALICE")
show "3.10 Path id không phải UUID (SQLi qua path: 1' OR '1'='1) -> 400" "" \
  "${TLS[@]}" -H "X-Forwarded-For: 10.3.0.2" -H "Authorization: Bearer $A_AT" "$BASE/v1/posts/1%27%20OR%20%271%27%3D%271"
show "3.11 Path traversal ../../etc/passwd -> 404 (router không khớp, không tới handler)" "" \
  "${TLS[@]}" -H "X-Forwarded-For: 10.3.0.2" -H "Authorization: Bearer $A_AT" "$BASE/v1/posts/..%2F..%2Fetc%2Fpasswd"

###########################################################################
hr "LỚP 4 — AUTHENTICATION & AUTHORIZATION (JWT + scope + quyền theo đối tượng)"
###########################################################################
A=("${TLS[@]}" -H "X-Forwarded-For: 10.4.0.1")
printf '\n▶ 4.0 Đăng nhập alice (email "  ALICE@Example.com " đã được chuẩn hoá ở lớp 3) -> 200\n'
jq -c '{token_type, expires_in, scope, access_token: "<JWT>", refresh_token: "<JWT>"}' <<<"$ALICE"

show "4.1 Không có token -> 401" "www-authenticate" "${A[@]}" "$BASE/v1/posts/$POST_PUBLIC"
show "4.2 Token ký bằng secret đoán mò -> 401" "" "${A[@]}" -H "Authorization: Bearer $(forge "$A_AT" wrongkey)" "$BASE/v1/posts/$POST_PUBLIC"
show "4.3 Token alg=none (bỏ chữ ký) -> 401" "" "${A[@]}" -H "Authorization: Bearer $(forge "$A_AT" algnone)" "$BASE/v1/posts/$POST_PUBLIC"
show "4.4 Token hết hạn -> 401" "" "${A[@]}" -H "Authorization: Bearer $(forge "$A_AT" expired)" "$BASE/v1/posts/$POST_PUBLIC"
show "4.5 Dùng refresh token thay access token -> 401 (sai typ)" "" "${A[@]}" -H "Authorization: Bearer $A_RT" "$BASE/v1/posts/$POST_PUBLIC"
show "4.6 Token hợp lệ nhưng thiếu scope posts:read -> 403" "www-authenticate" \
  "${A[@]}" -H "Authorization: Bearer $(forge "$A_AT" noscope)" "$BASE/v1/posts/$POST_PUBLIC"

AUTH=(-H "Authorization: Bearer $A_AT")
show "4.7 alice đọc bài PUBLIC của bob -> 200" "" "${A[@]}" "${AUTH[@]}" "$BASE/v1/posts/$POST_PUBLIC"
show "4.8 alice (bạn của bob) đọc bài FRIENDS -> 200" "" "${A[@]}" "${AUTH[@]}" "$BASE/v1/posts/$POST_FRIENDS"
show "4.9 alice đọc bài PRIVATE của bob -> 404 (không lộ là bài có tồn tại)" "" "${A[@]}" "${AUTH[@]}" "$BASE/v1/posts/$POST_PRIVATE"
C_AT=$(curl -s -X POST "$BASE/v1/auth/login" "${TLS[@]}" "${JSON[@]}" -H "X-Forwarded-For: 10.4.0.2" \
       -d '{"email":"carol@example.com","password":"Carol@12345"}' | jq -r .access_token)
show "4.10 carol (không phải bạn) đọc bài FRIENDS của bob -> 404 (chống BOLA/IDOR)" "" \
  "${A[@]}" -H "Authorization: Bearer $C_AT" "$BASE/v1/posts/$POST_FRIENDS"

R=(-X POST "$BASE/v1/auth/refresh" "${A[@]}" "${JSON[@]}")
NEW=$(curl -s "${R[@]}" -d "{\"refresh_token\":\"$A_RT\"}")
printf '\n▶ 4.11 Refresh lần đầu bằng RT1 -> 200, nhận RT2 (rotation)\n'
jq -c '{scope, refresh_token: (if .refresh_token then "<JWT RT2>" else null end)}' <<<"$NEW"
A_RT2=$(jq -r .refresh_token <<<"$NEW"); A_AT2=$(jq -r .access_token <<<"$NEW")
show "4.12 Kẻ trộm replay RT1 đã dùng -> 401 + thu hồi cả phiên" "" "${R[@]}" -d "{\"refresh_token\":\"$A_RT\"}"
show "4.13 Ngay cả RT2 (mới nhất) giờ cũng chết -> 401" "" "${R[@]}" -d "{\"refresh_token\":\"$A_RT2\"}"
show "4.14 Access token của phiên bị thu hồi -> 401 ngay, không đợi hết hạn" "" \
  "${A[@]}" -H "Authorization: Bearer $A_AT2" "$BASE/v1/posts/$POST_PUBLIC"

hr "XONG"
rm -rf "$TMP"
