import json
import os

from app import DATABASE_PATH, add_friendship, create_post, create_user, init_db

for suffix in ("", "-wal", "-shm"):
    if os.path.exists(DATABASE_PATH + suffix):
        os.remove(DATABASE_PATH + suffix)
init_db()

alice = create_user("alice@example.com", "Alice@12345", "Alice")
bob = create_user("bob@example.com", "Bob@123456", "Bob")
carol = create_user("carol@example.com", "Carol@12345", "Carol")
add_friendship(alice, bob)

ids = {
    "public": create_post(bob, "Bài công khai của Bob", "public"),
    "friends": create_post(bob, "Chỉ bạn bè của Bob mới thấy", "friends"),
    "private": create_post(bob, "Nhật ký riêng của Bob", "private"),
}
with open("seed.json", "w") as f:
    json.dump(ids, f, indent=2)
print(json.dumps(ids, indent=2))
