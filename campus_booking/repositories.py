"""SQL 只负责数据访问；动态表名与字段名来自固定白名单。"""
import time
from datetime import datetime
from .errors import AppError
from .policy import Policy, integer

USER_SELECT = '''SELECT u.*, r.role_code, p.programme_name
FROM user_info u JOIN role_info r USING(role_id) JOIN programme_info p USING(programme_id)'''
RESOURCE_SELECT = '''SELECT r.*, t.type_code,t.type_name,d.resource_department_name,
p.resource_status AS parent_status
FROM resource_info r JOIN resource_type_info t USING(resource_type_id)
JOIN resource_department_info d USING(resource_department_id)
LEFT JOIN resource_info p ON p.resource_id=r.parent_resource_id'''
BOOKING_SELECT = '''SELECT b.*,r.resource_name,r.resource_code,t.type_code,u.user_name,c.course_name
FROM booking_resource_info b JOIN resource_info r USING(resource_id)
JOIN resource_type_info t USING(resource_type_id) JOIN user_info u USING(user_id)
LEFT JOIN course_info c ON c.course_id=b.course_id'''
COURSE_SELECT = '''SELECT s.*,c.course_name,c.course_code,r.resource_name,r.resource_code,
r.resource_department_id FROM course_session s JOIN course_info c USING(course_id)
JOIN resource_info r USING(resource_id)'''


class Repository:
    FIELDS = {
        'resource_info': {'resource_code','resource_name','resource_type_id','resource_department_id','parent_resource_id','resource_status','location'},
        'user_info': {'school_id','user_name','email_address','password_hash','role_id','programme_id','is_admin','is_active','created_at'},
        'booking_resource_info': {'user_id','resource_id','start_at','end_at','booking_status','checkin_at','checkout_at','course_id','booking_reason','created_at','updated_at'},
        'course_session': {'course_id','resource_id','start_at','end_at','session_status','created_at','updated_at'},
    }
    IDS = dict(resource_info='resource_id',user_info='user_id',booking_resource_info='booking_id',course_session='course_session_id')

    @staticmethod
    def one(conn, sql, params=()):
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    @staticmethod
    def many(conn, sql, params=()):
        return [dict(row) for row in conn.execute(sql, params)]

    @classmethod
    def insert(cls, conn, table, data):
        if table not in cls.FIELDS or not data or set(data) - cls.FIELDS[table]:
            raise ValueError('Unapproved repository fields')
        columns = list(data)
        sql = 'INSERT INTO ' + table + ' (' + ','.join(columns) + ') VALUES (' + ','.join('?' for _ in columns) + ')'
        return conn.execute(sql, [data[c] for c in columns]).lastrowid

    @classmethod
    def update(cls, conn, table, identifier, data):
        if table not in cls.FIELDS or set(data) - cls.FIELDS[table]:
            raise ValueError('Unapproved repository fields')
        if data:
            sql = 'UPDATE ' + table + ' SET ' + ','.join(c + '=?' for c in data) + ' WHERE ' + cls.IDS[table] + '=?'
            conn.execute(sql, [*data.values(), identifier])

    @classmethod
    def delete(cls, conn, table, identifier):
        conn.execute('DELETE FROM ' + table + ' WHERE ' + cls.IDS[table] + '=?', (identifier,))

    @classmethod
    def public_user(cls, conn, identifier):
        result = cls.one(conn, USER_SELECT + ' WHERE u.user_id=?', (identifier,))
        if result is None:
            return None
        result.pop('password_hash', None)
        result['is_admin'] = bool(result['is_admin'])
        result['is_active'] = bool(result['is_active'])
        result['managed_department_ids'] = [r[0] for r in conn.execute('SELECT resource_department_id FROM department_manager WHERE user_id=? ORDER BY resource_department_id', (identifier,))]
        return result


def fields(data, allowed, required=()):
    if not isinstance(data, dict):
        raise AppError(422, 'INVALID_INPUT', 'A JSON object is required.')
    unknown = set(data) - set(allowed)
    missing = set(required) - set(data)
    if unknown:
        raise AppError(422, 'INVALID_INPUT', 'Unsupported fields: ' + ', '.join(sorted(unknown)))
    if missing:
        raise AppError(422, 'INVALID_INPUT', 'Missing fields: ' + ', '.join(sorted(missing)))
    return dict(data)


def boolean(value, name):
    if value is True or value == 1 and type(value) is int:
        return 1
    if value is False or value == 0 and type(value) is int:
        return 0
    raise AppError(422, 'INVALID_INPUT', f'{name} must be a boolean.')


def like(value):
    return '%' + value.replace('\\','\\\\').replace('%','\\%').replace('_','\\_') + '%'


class ServiceBase:
    def __init__(self, db, clock=None, policy=None):
        self.db = db
        self.clock = clock or time.time
        self.policy = policy or Policy()
        self.repo = Repository

    def now(self):
        value = self.clock()
        return int(value.timestamp() if isinstance(value, datetime) else value)

    def actor(self, conn, actor):
        if not isinstance(actor, dict) or not actor.get('user_id'):
            raise AppError(401, 'AUTH_REQUIRED', 'Please sign in.')
        current = self.repo.public_user(conn, integer(actor['user_id'], 'user_id', 1))
        if current is None:
            raise AppError(401, 'AUTH_REQUIRED', 'Please sign in again.')
        if not current['is_active']:
            raise AppError(403, 'USER_INACTIVE', 'Your account is inactive.')
        return current

    @staticmethod
    def required(row, kind):
        if row is None:
            raise AppError(404, 'NOT_FOUND', f'{kind} was not found.')
        return row

    @staticmethod
    def admin(actor):
        if not actor['is_admin']:
            raise AppError(403, 'ADMIN_REQUIRED', 'Administrator access is required.')

    @staticmethod
    def can_manage(actor, department):
        return actor['is_admin'] or department in actor['managed_department_ids']

    def manage(self, actor, department):
        if not self.can_manage(actor, department):
            raise AppError(403, 'DEPARTMENT_FORBIDDEN', 'You cannot manage resources in this department.')

    @staticmethod
    def own(actor, booking):
        if not actor['is_admin'] and actor['user_id'] != booking['user_id']:
            raise AppError(403, 'BOOKING_FORBIDDEN', 'You can only change your own bookings.')

    def resource(self, conn, identifier):
        return self.required(self.repo.one(conn, RESOURCE_SELECT + ' WHERE r.resource_id=?', (integer(identifier,'resource_id',1),)), 'Resource')

    def booking(self, conn, identifier):
        return self.required(self.repo.one(conn, BOOKING_SELECT + ' WHERE b.booking_id=?', (integer(identifier,'booking_id',1),)), 'Booking')

    def session(self, conn, identifier):
        return self.required(self.repo.one(conn, COURSE_SELECT + ' WHERE s.course_session_id=?', (integer(identifier,'course_session_id',1),)), 'Course session')
