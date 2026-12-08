# Phân tích GitHub REST API: pattern và antipattern

**Đối tượng:** GitHub REST API

## Các pattern được sử dụng

API này dùng các pattern, phục vụ bốn mục tiêu: mô hình hóa tài nguyên, truyền tải hiệu quả, bảo vệ dịch vụ và tiến hóa hợp đồng.

| Pattern | Biểu hiện ở GitHub | Lợi ích |
| :--- | :--- | :--- |
| **Resource Collection / Item** | `/repos/{owner}/{repo}/issues` và `/issues/{issue_number}`, thao tác bằng phương thức HTTP | Giao diện thống nhất, dễ đoán |
| **Link Element (hypermedia)** | Trường `*_url` theo URI template RFC 6570, ví dụ `labels{/name}` | Client bớt phụ thuộc cấu trúc URL |
| **Content Negotiation** | Header `Accept` chọn `raw+json`, `text+json`, `html+json` hoặc `full+json` cho nội dung issue | Một tài nguyên, nhiều biểu diễn |
| **Pagination** | Header `Link` (`next`, `prev`, `first`, `last`); tham số `page`, `before`/`after` hoặc `since` | Giới hạn kích thước phản hồi |
| **Conditional Request** | `ETag` + `If-None-Match` trả `304`; request có xác thực nhận `304` không bị trừ hạn mức chính | Tiết kiệm băng thông và hạn mức |
| **Rate Limit** | 60 request/giờ khi ẩn danh, 5.000 với token người dùng; header `x-ratelimit-*` | Bảo vệ dịch vụ, chia tài nguyên công bằng |
| **Token Authentication** | Token gửi trong header `Authorization` | Phi trạng thái, phân quyền theo token |
| **Version Identifier** | Header `X-GitHub-Api-Version` theo ngày, ví dụ `2026-03-10`; mặc định `2022-11-28` | Thay đổi phá vỡ không làm hỏng client cũ |
| **Limited Lifetime Guarantee** | Bản cũ được hỗ trợ ít nhất 24 tháng; có header `Deprecation`, `Sunset`; bản hết hạn trả `410` | Client có lịch di chuyển rõ ràng |
| **Event Notification (webhook)** | GitHub khuyến nghị đăng ký webhook thay vì polling | Giảm tải, nhận thay đổi sớm hơn |

## Antipattern 1: Tài nguyên đa nghĩa ở endpoint issues

`GET /repos/{owner}/{repo}/issues` trả về cả issue lẫn pull request, dù tên tài nguyên chỉ nói "issues". GitHub ghi rõ rằng mọi pull request được coi là issue.

* **Biểu hiện:**
  * Client phải kiểm tra sự tồn tại của khóa `pull_request` để phân biệt hai loại.
  * Danh sách tham số không có bộ lọc loại bỏ pull request. Tham số `type` lọc theo loại issue, không giải quyết việc này.
  * `id` của pull request lấy từ endpoint `issues` là `id` của issue, khác `id` lấy từ endpoint `pulls`.
* **Tác động:** Một trang `per_page=30` có thể chứa rất ít issue thật. Client tốn hạn mức để tải dữ liệu rồi bỏ đi, và dễ đếm sai nếu quên lọc. Đây là trừu tượng bị rò rỉ: quan hệ *"pull request là một loại issue"* trong mô hình miền lộ thẳng ra hợp đồng API.
* **Phản biện:** Hai loại dùng chung dãy số, nhãn và bình luận, nên gộp chúng giúp tái sử dụng endpoint. Lý do này hợp lý cho thao tác trên từng phần tử, nhưng yếu với thao tác liệt kê.
* **Khắc phục:**
  1. Thêm tham số `kind=issue|pull_request|all`, mặc định `all`. Đây là thay đổi bổ sung, không phá vỡ client cũ.
  2. Thêm trường phân biệt tường minh `kind` vào mỗi phần tử.
  3. Ở phiên bản API mới, đổi mặc định thành `issue`.

---

## Antipattern 2: Mã lỗi giới hạn tần suất không nhất quán

Khi vượt hạn mức, API có thể trả `403` hoặc `429`. `403` vốn mang nghĩa từ chối quyền, nên client phải đọc thêm header và thông báo lỗi để quyết định có thử lại không. 

* **Cách sửa:** Luôn dùng `429` kèm `Retry-After`, và áp dụng thay đổi này qua một phiên bản mới.
* **Ngoại lệ:** Ngược lại, việc trả `404` thay vì `403` cho tài nguyên riêng tư không bị xếp là antipattern. Đó là đánh đổi có chủ đích để không tiết lộ repository có tồn tại.

---

## Cách kiểm chứng
```python
import json, urllib.request

url = "https://api.github.com/repos/octocat/Hello-World/issues?per_page=30"
with urllib.request.urlopen(url) as r:
    items = json.load(r)
    for h in ("Link", "ETag", "X-RateLimit-Remaining"):
        print(h, ":", r.headers.get(h))

prs = sum("pull_request" in x for x in items)
print(len(items), "phần tử, trong đó", prs, "là pull request")
```

---

## Kết luận

GitHub REST API mạnh ở quản trị vòng đời và bảo vệ dịch vụ: phiên bản theo ngày, thời hạn hỗ trợ rõ ràng, conditional request và rate limit. Điểm yếu chính nằm ở ranh giới tài nguyên giữa issue và pull request
