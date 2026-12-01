import sqlite3

conn = sqlite3.connect("database/wm9qf_group.sqlite")
print("Connected!")

cursor = conn.cursor()

cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")

tables = cursor.fetchall()

for table in tables:
    print(table)

print("----------------------------")
cursor.execute("""
SELECT user_name,password_hash,is_admin
FROM user_info
""")
rows = cursor.fetchall()
for row in rows:
    print(row)

print("----------------------------")
cursor.execute("""
SELECT *
FROM resource_info
""")
rows = cursor.fetchall()
for row in rows:
    print(row)

conn.close()
