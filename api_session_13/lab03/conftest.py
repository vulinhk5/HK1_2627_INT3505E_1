import os

# Test dùng DB in-memory, không tạo file analytics.db
os.environ.setdefault("ANALYTICS_DB", "sqlite://")
