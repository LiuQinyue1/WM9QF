"""用户管理；业务用户和数据库连接账户分开处理。"""
import re
from .errors import AppError
from .policy import integer, text
from .repositories import ServiceBase, USER_SELECT, fields, boolean, like


class UserService(ServiceBase):
    def get_user(self, identifier):
        with self.db.connection() as conn:
            result = self.repo.public_user(conn, integer(identifier,'user_id',1))
            if result:
                result['booking_suspended_until'] = conn.execute('SELECT max(ends_at) FROM booking_suspension WHERE user_id=? AND started_at<=? AND ends_at>?', (result['user_id'],self.now(),self.now())).fetchone()[0]
            return result

    def get_credentials(self, identifier):
        identifier = text(identifier,'identifier',254)
        with self.db.connection() as conn:
            return self.repo.one(conn, USER_SELECT + ' WHERE u.school_id=? OR lower(trim(u.email_address))=lower(?) ORDER BY (u.school_id=?) DESC LIMIT 1', (identifier,identifier,identifier))

    def users(self, actor, params=None):
        params = params or {}
        with self.db.connection() as conn:
            actor = self.actor(conn, actor)
            self.admin(actor)
            sql, values = 'SELECT user_id FROM user_info', []
            if params.get('q'):
                sql += " WHERE user_name LIKE ? ESCAPE '\\' OR school_id LIKE ? ESCAPE '\\'"
                values = [like(text(params['q'],'q',200))] * 2
            return [self.repo.public_user(conn,row[0]) for row in conn.execute(sql+' ORDER BY user_name,user_id',values)]

    def _data(self, data, update=False):
        allowed = {'user_name','email_address','password_hash','role_id','programme_id','is_admin','is_active','managed_department_ids'}
        required = ()
        if not update:
            allowed.add('school_id')
            required = ('school_id','user_name','email_address','password_hash','role_id','programme_id')
        result = fields(data,allowed,required)
        for key, maximum in (('school_id',50),('user_name',150),('email_address',254),('password_hash',2048)):
            if key in result:
                result[key] = text(result[key],key,maximum)
        if 'email_address' in result:
            result['email_address'] = result['email_address'].lower()
            if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', result['email_address']):
                raise AppError(422,'INVALID_EMAIL','Enter a valid email address.')
        for key in ('role_id','programme_id'):
            if key in result:
                result[key] = integer(result[key],key,1)
        for key in ('is_admin','is_active'):
            if key in result:
                result[key] = boolean(result[key],key)
        managers = result.pop('managed_department_ids', None)
        if managers is not None:
            if not isinstance(managers,list):
                raise AppError(422,'INVALID_INPUT','managed_department_ids must be a list.')
            managers = sorted({integer(i,'department_id',1) for i in managers})
        return result, managers

    def _managers(self, conn, identifier, managers):
        if managers is None:
            return
        for department in managers:
            if not conn.execute('SELECT 1 FROM resource_department_info WHERE resource_department_id=?',(department,)).fetchone():
                raise AppError(422,'INVALID_DEPARTMENT','A selected department does not exist.')
        conn.execute('DELETE FROM department_manager WHERE user_id=?',(identifier,))
        conn.executemany('INSERT INTO department_manager(user_id,resource_department_id) VALUES (?,?)',[(identifier,d) for d in managers])

    def create_user(self, actor, data):
        data, managers = self._data(data)
        with self.db.transaction() as conn:
            actor = self.actor(conn,actor)
            self.admin(actor)
            data['created_at'] = self.now()
            identifier = self.repo.insert(conn,'user_info',data)
            self._managers(conn,identifier,managers)
            return self.repo.public_user(conn,identifier)

    def _protect(self, conn, actor, original, replacement, deleting=False):
        if original['user_id'] == actor['user_id'] and (deleting or not replacement['is_active']):
            raise AppError(409,'SELF_ACCOUNT_PROTECTED','You cannot delete or deactivate your own account.')
        loses_admin = deleting or not replacement['is_admin'] or not replacement['is_active']
        if original['is_admin'] and original['is_active'] and loses_admin:
            count = conn.execute('SELECT count(*) FROM user_info WHERE is_admin=1 AND is_active=1 AND user_id<>?',(original['user_id'],)).fetchone()[0]
            if not count:
                raise AppError(409,'LAST_ADMIN_REQUIRED','At least one active administrator must remain.')

    def update_user(self, actor, identifier, data):
        data, managers = self._data(data,update=True)
        identifier = integer(identifier,'user_id',1)
        with self.db.transaction() as conn:
            actor = self.actor(conn,actor)
            self.admin(actor)
            original = self.required(self.repo.public_user(conn,identifier),'User')
            self._protect(conn,actor,original,{**original,**data})
            self.repo.update(conn,'user_info',identifier,data)
            self._managers(conn,identifier,managers)
            return self.repo.public_user(conn,identifier)

    def delete_user(self, actor, identifier):
        identifier = integer(identifier,'user_id',1)
        with self.db.transaction() as conn:
            actor = self.actor(conn,actor)
            self.admin(actor)
            original = self.required(self.repo.public_user(conn,identifier),'User')
            self._protect(conn,actor,original,original,deleting=True)
            conn.execute('DELETE FROM department_manager WHERE user_id=?',(identifier,))
            self.repo.delete(conn,'user_info',identifier)
            return {'deleted':True}
