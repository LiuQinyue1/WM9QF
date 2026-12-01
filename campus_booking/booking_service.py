"""预约生命周期、隐私日历和持久化爽约处理。"""
from collections import defaultdict
from datetime import datetime
from .errors import AppError
from .models import Resource
from .policy import integer, text
from .repositories import ServiceBase, BOOKING_SELECT, COURSE_SELECT, fields, like


class BookingService(ServiceBase):
    def refresh_no_shows(self):
        with self.db.transaction() as conn:
            return self.refresh_in_transaction(conn,self.now())

    def refresh_in_transaction(self, conn, now):
        """共用现有写事务：截止时间跨越请求边界时也不能通过取消/删除规避爽约。"""
        overdue = self.repo.many(conn, '''SELECT * FROM booking_resource_info
            WHERE booking_status='BOOKED' AND min(start_at+?,end_at)<=?
            ORDER BY min(start_at+?,end_at),booking_id''',
            (self.policy.checkin_grace_minutes*60,now,self.policy.checkin_grace_minutes*60))
        for row in overdue:
            conn.execute("UPDATE booking_resource_info SET booking_status='NO_SHOW',updated_at=? WHERE booking_id=? AND booking_status='BOOKED'",(now,row['booking_id']))
        # 统一重算历史中的第 N 次事件，保证服务重启及延迟扫描不会改变冻结起点。
        groups = defaultdict(list)
        for row in self.repo.many(conn,"SELECT booking_id,user_id,start_at,end_at FROM booking_resource_info WHERE booking_status='NO_SHOW'"):
            deadline = self.policy.deadline(row)
            if deadline > now:
                continue
            month = datetime.fromtimestamp(deadline,self.policy.timezone).strftime('%Y-%m')
            groups[(row['user_id'],month)].append((deadline,row['booking_id']))
        added = 0
        for (user_id,month), events in groups.items():
            if len(events) < self.policy.no_show_limit:
                continue
            start, trigger_id = sorted(events)[self.policy.no_show_limit-1]
            end = self.policy.add_calendar_months(start)
            cursor = conn.execute('''INSERT OR IGNORE INTO booking_suspension
                (user_id,month_key,started_at,ends_at,trigger_booking_id) VALUES (?,?,?,?,?)''',
                (user_id,month,start,end,trigger_id))
            added += cursor.rowcount
        return {'marked_no_show':len(overdue),'suspensions_created':added}

    def suspended_until(self, conn, user_id, now=None):
        now = self.now() if now is None else now
        return conn.execute('SELECT max(ends_at) FROM booking_suspension WHERE user_id=? AND started_at<=? AND ends_at>?',(user_id,now,now)).fetchone()[0]

    def require_unsuspended(self, conn, user_id, now=None):
        until = self.suspended_until(conn,user_id,now)
        if until:
            label = datetime.fromtimestamp(until,self.policy.timezone).strftime('%d %b %Y %H:%M')
            raise AppError(403,'BOOKING_SUSPENDED',f'New and rescheduled bookings are suspended until {label} (Europe/London).')

    @staticmethod
    def in_use(conn, booking, now):
        """签到检查真实占用；同一写事务保证检查与状态修改之间没有竞争窗口。"""
        other = conn.execute('''SELECT 1 FROM booking_resource_info b
            JOIN resource_info br ON br.resource_id=b.resource_id
            JOIN resource_info target ON target.resource_id=?
            WHERE b.booking_id<>? AND
              (b.resource_id=target.resource_id OR br.parent_resource_id=target.resource_id
               OR target.parent_resource_id=b.resource_id)
              AND (b.booking_status='CHECKED_IN' OR
                   (b.booking_status='BOOKED' AND b.start_at<=? AND b.end_at>?)) LIMIT 1''',
            (booking['resource_id'],booking['booking_id'],now,now)).fetchone()
        if other:
            return True
        teaching = conn.execute('''SELECT 1 FROM course_session s
            JOIN resource_info sr ON sr.resource_id=s.resource_id
            JOIN resource_info target ON target.resource_id=?
            WHERE s.session_status='SCHEDULED' AND s.start_at<=? AND s.end_at>?
              AND (s.resource_id=target.resource_id OR sr.parent_resource_id=target.resource_id
                   OR target.parent_resource_id=s.resource_id) LIMIT 1''',
            (booking['resource_id'],now,now)).fetchone()
        return teaching is not None

    def present(self, conn, booking, actor):
        result = dict(booking)
        actions = []
        if actor['is_admin'] or actor['user_id']==booking['user_id']:
            if booking['booking_status']=='BOOKED':
                actions = ['cancel','delete']
                if not self.suspended_until(conn,booking['user_id']):
                    actions.insert(0,'edit')
                resource = self.resource(conn,booking['resource_id'])
                user_active = conn.execute('SELECT is_active FROM user_info WHERE user_id=?',(booking['user_id'],)).fetchone()[0]
                available = resource['resource_status']=='ACTIVE' and resource['parent_status'] in (None,'ACTIVE')
                if available and user_active and self.policy.checkin_opens(booking)<=self.now()<self.policy.deadline(booking) and not self.in_use(conn,booking,self.now()):
                    actions.append('check-in')
            elif booking['booking_status']=='CHECKED_IN':
                actions = ['check-out']
        result['actions'] = actions
        return result

    def bookings(self, actor, params=None):
        params = params or {}
        with self.db.connection() as conn:
            actor = self.actor(conn,actor)
            scope = params.get('scope','mine')
            if scope not in ('mine','all'):
                raise AppError(422,'INVALID_INPUT','scope must be mine or all.')
            if scope=='all':
                self.admin(actor)
            history = params.get('history','0')
            if history not in (0,1,False,True,'0','1'):
                raise AppError(422,'INVALID_INPUT','history must be 0 or 1.')
            history = str(history) in ('1','True')
            clauses = ["b.booking_status IN ('COMPLETED','CANCELLED','NO_SHOW')" if history else "b.booking_status IN ('BOOKED','CHECKED_IN')"]
            values = []
            if scope=='mine':
                clauses.append('b.user_id=?')
                values.append(actor['user_id'])
            if params.get('q'):
                clauses.append("(r.resource_name LIKE ? ESCAPE '\\' OR b.booking_reason LIKE ? ESCAPE '\\' OR u.user_name LIKE ? ESCAPE '\\')")
                values.extend([like(text(params['q'],'q',200))]*3)
            rows = self.repo.many(conn,BOOKING_SELECT+' WHERE '+' AND '.join(clauses)+' ORDER BY b.start_at '+('DESC' if history else 'ASC')+',b.booking_id',values)
            return [self.present(conn,row,actor) for row in rows]

    def _data(self, data, original=None, now=None):
        now = self.now() if now is None else now
        result = fields(data,{'resource_id','start_at','end_at','booking_reason','course_id'},
                        () if original else ('resource_id','start_at','end_at','booking_reason'))
        if 'resource_id' in result:
            result['resource_id'] = integer(result['resource_id'],'resource_id',1)
        if 'course_id' in result and result['course_id'] is not None:
            result['course_id'] = integer(result['course_id'],'course_id',1)
        if 'booking_reason' in result:
            result['booking_reason'] = text(result['booking_reason'],'booking_reason',1000,empty=True)
        merged = {**(original or {}),**result}
        start,end = self.policy.validate_interval(merged['start_at'],merged['end_at'],now=now,future=True,slots=True)
        result.update(start_at=start,end_at=end,updated_at=now)
        return result

    def create_booking(self, actor, data):
        with self.db.transaction() as conn:
            actor = self.actor(conn,actor)
            now = self.now()
            self.refresh_in_transaction(conn,now)
            self.require_unsuspended(conn,actor['user_id'],now)
            data = self._data(data,now=now)
            self.resource(conn,data['resource_id'])
            data.update(user_id=actor['user_id'],created_at=now)
            identifier = self.repo.insert(conn,'booking_resource_info',data)
            return self.present(conn,self.booking(conn,identifier),actor)

    def update_booking(self, actor, identifier, data):
        with self.db.transaction() as conn:
            actor = self.actor(conn,actor)
            now = self.now()
            self.refresh_in_transaction(conn,now)
            original = self.booking(conn,identifier)
            self.own(actor,original)
            if original['booking_status']!='BOOKED':
                raise AppError(409,'INVALID_BOOKING_TRANSITION','Only an unstarted booking can be edited.')
            self.require_unsuspended(conn,original['user_id'],now)
            data = self._data(data,original,now=now)
            self.resource(conn,data.get('resource_id',original['resource_id']))
            self.repo.update(conn,'booking_resource_info',original['booking_id'],data)
            return self.present(conn,self.booking(conn,identifier),actor)

    def delete_booking(self, actor, identifier):
        with self.db.transaction() as conn:
            actor = self.actor(conn,actor)
            self.refresh_in_transaction(conn,self.now())
            original = self.booking(conn,identifier)
            self.own(actor,original)
            if original['booking_status']!='BOOKED':
                raise AppError(409,'BOOKING_DELETE_FORBIDDEN','Only an unstarted booking can be deleted.')
            self.repo.delete(conn,'booking_resource_info',original['booking_id'])
            return {'deleted':True}

    def booking_action(self, actor, identifier, action):
        if action not in ('check-in','check-out','cancel'):
            raise AppError(422,'INVALID_ACTION','Unknown booking action.')
        with self.db.transaction() as conn:
            actor = self.actor(conn,actor)
            now = self.now()
            self.refresh_in_transaction(conn,now)
            original = self.booking(conn,identifier)
            self.own(actor,original)
            data = {'updated_at':now}
            if action=='check-in':
                if original['booking_status']!='BOOKED':
                    raise AppError(409,'INVALID_BOOKING_TRANSITION','This booking cannot be checked in.')
                if not self.policy.checkin_opens(original)<=now<self.policy.deadline(original):
                    raise AppError(409,'CHECKIN_WINDOW_CLOSED','Check-in is only available within the permitted time window.')
                if self.in_use(conn,original,now):
                    raise AppError(409,'RESOURCE_IN_USE','This resource or its related room or seat is still in use. Check in after it becomes free.')
                data.update(booking_status='CHECKED_IN',checkin_at=now)
            elif action=='check-out':
                if original['booking_status']!='CHECKED_IN':
                    raise AppError(409,'INVALID_BOOKING_TRANSITION','Check in before checking out.')
                if now<original['checkin_at']:
                    raise AppError(409,'CLOCK_BEFORE_CHECKIN','Check-out cannot precede check-in.')
                data.update(booking_status='COMPLETED',checkout_at=now)
            else:
                if original['booking_status']!='BOOKED':
                    raise AppError(409,'INVALID_BOOKING_TRANSITION','Only an unstarted booking can be cancelled.')
                data.update(booking_status='CANCELLED')
            self.repo.update(conn,'booking_resource_info',original['booking_id'],data)
            return self.present(conn,self.booking(conn,identifier),actor)

    def calendar(self, actor, params):
        params = params or {}
        identifier = integer(params.get('resource_id'),'resource_id',1)
        start,end = self.policy.validate_interval(params.get('start_at'),params.get('end_at'))
        if end-start>366*86400:
            raise AppError(422,'PERIOD_TOO_LONG','Choose a calendar range of at most 366 days.')
        with self.db.connection() as conn:
            actor = self.actor(conn,actor)
            resource = self.resource(conn,identifier)
            related = [r[0] for r in conn.execute('SELECT resource_id FROM resource_info WHERE resource_id=? OR parent_resource_id=? OR resource_id=?',(identifier,identifier,resource['parent_resource_id']))]
            placeholders = ','.join('?' for _ in related)
            bookings = self.repo.many(conn,BOOKING_SELECT + " WHERE b.booking_status IN ('BOOKED','CHECKED_IN') AND b.start_at<? AND b.end_at>? AND b.resource_id IN ("+placeholders+')',[end,start,*related])
            sessions = self.repo.many(conn,COURSE_SELECT + " WHERE s.session_status='SCHEDULED' AND s.start_at<? AND s.end_at>? AND s.resource_id IN ("+placeholders+')',[end,start,*related])
            events = []
            now = self.now()
            for row in bookings:
                owned = row['user_id']==actor['user_id']
                authorised = owned or actor['is_admin']
                event = dict(id='booking-'+str(row['booking_id']),kind='booking',resource_id=row['resource_id'],resource_name=row['resource_name'],
                    title=(row['booking_reason'] or row['resource_name']) if authorised else 'Reserved',start_at=row['start_at'],end_at=row['end_at'],
                    status=row['booking_status'],colour='occupied' if row['booking_status']=='CHECKED_IN' else 'reserved',
                    booking_id=row['booking_id'] if authorised else None,owned=owned,editable=False)
                if authorised:
                    event['booking'] = self.present(conn,row,actor)
                    event['editable'] = 'edit' in event['booking']['actions']
                events.append(event)
            for row in sessions:
                events.append(dict(id='course-'+str(row['course_session_id']),kind='course',resource_id=row['resource_id'],resource_name=row['resource_name'],
                    title=row['course_name'],start_at=row['start_at'],end_at=row['end_at'],status=row['session_status'],
                    colour='occupied' if row['start_at']<=now<row['end_at'] else 'unavailable',booking_id=None,owned=False,editable=False))
            public_resource = Resource.from_row(resource).as_dict()
            public_resource['can_manage'] = self.can_manage(actor,resource['resource_department_id'])
            return {'resource':public_resource,'events':sorted(events,key=lambda e:(e['start_at'],e['id'])),'settings':self.policy.settings()}
