import sys

from sqlalchemy import text

from app.db import SessionLocal

username = sys.argv[1] if len(sys.argv) > 1 else "family01"
email = sys.argv[2] if len(sys.argv) > 2 else "m18798330209@163.com"

db = SessionLocal()
db.execute(text("UPDATE users SET email = :e WHERE username = :u"), {"e": email, "u": username})
db.commit()
for row in db.execute(text("SELECT username, email FROM users WHERE username = :u"), {"u": username}):
    print("now", row[0], row[1])
print("SET_EMAIL_OK")