"""资源目录、部门管理及教学排课服务。"""
from .errors import AppError
from .models import Resource
from .policy import integer, text
from .repositories import ServiceBase, RESOURCE_SELECT, COURSE_SELECT, fields, like


class ResourceService(ServiceBase):
    def catalog(self, actor):
        with self.db.connection() as conn:
            self.actor(conn, actor)
            return {
                'roles': self.repo.many(conn, 'SELECT * FROM role_info ORDER BY role_id'),
                'programmes': self.repo.many(conn, 'SELECT * FROM programme_info ORDER BY programme_name'),
                'departments': self.repo.many(conn, 'SELECT * FROM resource_department_info ORDER BY resource_department_name'),
                'resource_types': self.repo.many(conn, 'SELECT * FROM resource_type_info ORDER BY resource_type_id'),
                'courses': self.repo.many(conn, 'SELECT * FROM course_info ORDER BY course_code'),
                'settings': self.policy.settings(),
            }

    def present(self, resource, actor):
        result = Resource.from_row(resource).as_dict()
        result['can_manage'] = self.can_manage(actor, result['resource_department_id'])
        return result

    def resources(self, actor, params=None):
        params = params or {}
        with self.db.connection() as conn:
            actor = self.actor(conn, actor)
            clauses, values = [], []
            if params.get('type_code'):
                clauses.append('t.type_code=?')
                values.append(text(params['type_code'], 'type_code', 40))
            if params.get('department_id'):
                clauses.append('r.resource_department_id=?')
                values.append(integer(params['department_id'],'department_id',1))
            if params.get('q'):
                clauses.append("(r.resource_name LIKE ? ESCAPE '\\' OR r.resource_code LIKE ? ESCAPE '\\' OR coalesce(r.location,'') LIKE ? ESCAPE '\\')")
                values.extend([like(text(params['q'],'q',200))] * 3)
            if params.get('available_start') is not None or params.get('available_end') is not None:
                start, end = self.policy.validate_interval(params.get('available_start'), params.get('available_end'))
                clauses.append("r.resource_status='ACTIVE' AND (p.resource_id IS NULL OR p.resource_status='ACTIVE')")
                clauses.append('''NOT EXISTS (
                    SELECT 1 FROM booking_resource_info b JOIN resource_info br ON br.resource_id=b.resource_id
                    WHERE b.booking_status IN ('BOOKED','CHECKED_IN') AND b.start_at<? AND b.end_at>?
                    AND (b.resource_id=r.resource_id OR br.parent_resource_id=r.resource_id OR r.parent_resource_id=b.resource_id))''')
                values.extend([end,start])
                clauses.append('''NOT EXISTS (
                    SELECT 1 FROM course_session s JOIN resource_info sr ON sr.resource_id=s.resource_id
                    WHERE s.session_status='SCHEDULED' AND s.start_at<? AND s.end_at>?
                    AND (s.resource_id=r.resource_id OR sr.parent_resource_id=r.resource_id OR r.parent_resource_id=s.resource_id))''')
                values.extend([end,start])
            sql = RESOURCE_SELECT + (' WHERE ' + ' AND '.join(clauses) if clauses else '') + ' ORDER BY r.resource_code'
            return [self.present(row, actor) for row in self.repo.many(conn, sql, values)]

    def _resource_data(self, data, update=False):
        allowed = {'resource_name','location','resource_status','resource_department_id'}
        required = ()
        if not update:
            allowed |= {'resource_code','resource_type_id','parent_resource_id'}
            required = ('resource_code','resource_name','resource_type_id','resource_department_id')
        result = fields(data, allowed, required)
        for key in ('resource_code','resource_name'):
            if key in result:
                result[key] = text(result[key], key, 200)
        if 'location' in result:
            result['location'] = None if result['location'] is None else text(result['location'],'location',500,empty=True)
        for key in ('resource_type_id','resource_department_id'):
            if key in result:
                result[key] = integer(result[key],key,1)
        if 'parent_resource_id' in result and result['parent_resource_id'] is not None:
            result['parent_resource_id'] = integer(result['parent_resource_id'],'parent_resource_id',1)
        if 'resource_status' in result and result['resource_status'] not in ('ACTIVE','MAINTENANCE','DISABLED'):
            raise AppError(422,'INVALID_INPUT','Unknown resource status.')
        return result

    def create_resource(self, actor, data):
        data = self._resource_data(data)
        with self.db.transaction() as conn:
            actor = self.actor(conn, actor)
            self.manage(actor, data['resource_department_id'])
            if data.get('parent_resource_id') is not None:
                parent = self.resource(conn, data['parent_resource_id'])
                self.manage(actor, parent['resource_department_id'])
            identifier = self.repo.insert(conn, 'resource_info', data)
            return self.present(self.resource(conn, identifier), actor)

    def update_resource(self, actor, identifier, data):
        data = self._resource_data(data, update=True)
        with self.db.transaction() as conn:
            actor = self.actor(conn, actor)
            original = self.resource(conn, identifier)
            self.manage(actor, original['resource_department_id'])
            self.manage(actor, data.get('resource_department_id', original['resource_department_id']))
            self.repo.update(conn, 'resource_info', original['resource_id'], data)
            return self.present(self.resource(conn, identifier), actor)

    def delete_resource(self, actor, identifier):
        with self.db.transaction() as conn:
            actor = self.actor(conn, actor)
            original = self.resource(conn, identifier)
            self.manage(actor, original['resource_department_id'])
            self.repo.delete(conn, 'resource_info', original['resource_id'])
            return {'deleted': True}

    def course_sessions(self, actor, params=None):
        params = params or {}
        with self.db.connection() as conn:
            actor = self.actor(conn, actor)
            clauses, values = [], []
            if params.get('resource_id'):
                clauses.append('s.resource_id=?')
                values.append(integer(params['resource_id'],'resource_id',1))
            if params.get('start_at') is not None:
                clauses.append('s.end_at>?')
                values.append(integer(params['start_at'],'start_at'))
            if params.get('end_at') is not None:
                clauses.append('s.start_at<?')
                values.append(integer(params['end_at'],'end_at'))
            if params.get('start_at') is not None and params.get('end_at') is not None:
                self.policy.validate_interval(params['start_at'], params['end_at'])
            rows = self.repo.many(conn, COURSE_SELECT + (' WHERE '+ ' AND '.join(clauses) if clauses else '') + ' ORDER BY s.start_at,s.course_session_id', values)
            for row in rows:
                row['can_manage'] = self.can_manage(actor, row['resource_department_id'])
            return rows

    def _course_data(self, data, original=None):
        result = fields(data, {'course_id','resource_id','start_at','end_at','session_status'},
                        () if original else ('course_id','resource_id','start_at','end_at'))
        for key in ('course_id','resource_id'):
            if key in result:
                result[key] = integer(result[key],key,1)
        merged = {**(original or {}), **result}
        start, end = self.policy.validate_interval(merged['start_at'], merged['end_at'])
        result.update(start_at=start,end_at=end,updated_at=self.now())
        if result.get('session_status','SCHEDULED') not in ('SCHEDULED','CANCELLED'):
            raise AppError(422,'INVALID_INPUT','Unknown course session status.')
        return result

    def create_course_session(self, actor, data):
        data = self._course_data(data)
        with self.db.transaction() as conn:
            actor = self.actor(conn, actor)
            resource = self.resource(conn, data['resource_id'])
            self.manage(actor, resource['resource_department_id'])
            data['created_at'] = self.now()
            identifier = self.repo.insert(conn, 'course_session', data)
            result = self.session(conn, identifier)
            result['can_manage'] = True
            return result

    def update_course_session(self, actor, identifier, data):
        with self.db.transaction() as conn:
            actor = self.actor(conn, actor)
            original = self.session(conn, identifier)
            data = self._course_data(data, original)
            self.manage(actor, original['resource_department_id'])
            target = self.resource(conn, data.get('resource_id',original['resource_id']))
            self.manage(actor, target['resource_department_id'])
            self.repo.update(conn,'course_session',original['course_session_id'],data)
            result = self.session(conn,identifier)
            result['can_manage'] = True
            return result

    def delete_course_session(self, actor, identifier):
        with self.db.transaction() as conn:
            actor = self.actor(conn, actor)
            original = self.session(conn,identifier)
            self.manage(actor,original['resource_department_id'])
            self.repo.delete(conn,'course_session',original['course_session_id'])
            return {'deleted': True}
