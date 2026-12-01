"""SQLite 连接与事务边界；每次连接都重新启用外键。"""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import threading
import uuid


class Database:
    def __init__(self, path, schema_path=None):
        self.path = str(path)
        self.schema_path = Path(schema_path) if schema_path else Path(__file__).resolve().parents[1] / 'SQL' / '01_schema_sqlite.sql'
        self._initialize_lock = threading.Lock()
        self._uri = self.path == ':memory:'
        self._target = 'file:campus_' + uuid.uuid4().hex + '?mode=memory&cache=shared' if self._uri else self.path
        self._keeper = self._connect() if self._uri else None

    def _connect(self):
        conn = sqlite3.connect(self._target, uri=self._uri, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        conn.execute('PRAGMA busy_timeout = 5000')
        return conn

    @contextmanager
    def connection(self):
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self):
        with self.connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def initialize(self):
        if not self._uri:
            Path(self.path).resolve().parent.mkdir(parents=True, exist_ok=True)
        with self._initialize_lock, self.connection() as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if 'booking_resource_info' not in tables:
                if tables:
                    raise ValueError('The selected database is not an empty CampusBooking database.')
                try:
                    conn.executescript(self.schema_path.read_text(encoding='utf-8-sig'))
                except BaseException:
                    conn.rollback()
                    raise
            expected = {
                'role_info': {'role_id','role_code','role_name'},
                'programme_info': {'programme_id','programme_code','programme_name'},
                'user_info': {'user_id','school_id','user_name','email_address','password_hash','role_id','programme_id','is_admin','is_active','created_at'},
                'resource_department_info': {'resource_department_id','department_code','resource_department_name'},
                'department_manager': {'user_id','resource_department_id'},
                'resource_type_info': {'resource_type_id','type_code','type_name'},
                'resource_info': {'resource_id','resource_code','resource_name','resource_type_id','resource_department_id','parent_resource_id','resource_status','location'},
                'course_info': {'course_id','course_code','course_name'},
                'course_session': {'course_session_id','course_id','resource_id','start_at','end_at','session_status','created_at','updated_at'},
                'booking_resource_info': {'booking_id','user_id','resource_id','start_at','end_at','booking_status','checkin_at','checkout_at','course_id','booking_reason','created_at','updated_at'},
            }
            for table, required in expected.items():
                columns = {row['name'] for row in conn.execute('PRAGMA table_info(' + table + ')')}
                if not required <= columns:
                    raise ValueError('Incompatible CampusBooking schema: ' + table + '. Original data was not changed.')
            extension = Path(__file__).resolve().parents[1] / 'SQL' / '02_app_extensions.sql'
            try:
                conn.executescript('BEGIN IMMEDIATE;\n' + extension.read_text(encoding='utf-8-sig') + '\nCOMMIT;')
            except BaseException:
                conn.rollback()
                raise
        return self

    def close(self):
        if self._keeper is not None:
            self._keeper.close()
            self._keeper = None
