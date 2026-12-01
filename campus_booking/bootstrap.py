"""首位管理员初始化；沿用原业务表和密码格式。"""
from getpass import getpass
from .auth import hash_password


def create_first_admin(db):
    """只允许在没有启用管理员时，通过本机终端初始化首个管理员。"""
    with db.connection() as connection:
        if connection.execute("SELECT 1 FROM user_info WHERE is_admin=1 AND is_active=1 LIMIT 1").fetchone():
            raise ValueError("An active administrator already exists. Use the Users screen instead.")
        programmes = list(connection.execute("SELECT programme_id,programme_name FROM programme_info ORDER BY programme_id"))
    print("Create the first local administrator. Password input is hidden.")
    school_id = input("University/staff ID: ").strip()
    name = input("Display name: ").strip()
    email = input("Email address: ").strip()
    if not school_id or len(school_id) > 50 or not name or len(name) > 150 or "@" not in email or len(email) > 254:
        raise ValueError("Provide a valid ID, display name and email address.")
    if programmes:
        for row in programmes:
            print(f"  {row['programme_id']}: {row['programme_name']}")
        try:
            programme_id = int(input("Programme ID: ").strip())
        except ValueError:
            raise ValueError("Select one of the programme IDs shown above.") from None
        if programme_id not in {row["programme_id"] for row in programmes}:
            raise ValueError("Select one of the programme IDs shown above.")
        programme_name = None
    else:
        programme_id = None
        programme_name = input("Academic programme name: ").strip()
        if not programme_name or len(programme_name) > 200:
            raise ValueError("A programme name is required.")
    password = getpass("Password (10–256 characters): ")
    if password != getpass("Confirm password: "):
        raise ValueError("The two passwords do not match.")
    encoded = hash_password(password)
    with db.transaction() as connection:
        # 再检查一次，避免两个启动过程同时创建首个管理员。
        if connection.execute("SELECT 1 FROM user_info WHERE is_admin=1 AND is_active=1 LIMIT 1").fetchone():
            raise ValueError("An active administrator was created by another process.")
        if programme_id is None:
            programme_id = connection.execute(
                "INSERT INTO programme_info(programme_code,programme_name) VALUES (?,?)",
                ("LOCAL-ADMIN", programme_name)).lastrowid
        role = connection.execute("SELECT role_id FROM role_info WHERE role_code='TEACHER'").fetchone()
        if role is None:
            raise ValueError("The database has no TEACHER role. Check the original schema.")
        connection.execute("INSERT INTO user_info(school_id,user_name,email_address,password_hash,role_id,programme_id,is_admin) "
                           "VALUES (?,?,?,?,?,?,1)", (school_id, name, email, encoded, role[0], programme_id))
    print("Administrator created. Sign in using the email address or university/staff ID.")


