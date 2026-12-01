"""应用门面：协调小型领域服务，统一处理 SQLite 错误。"""
import sqlite3
import time
from .errors import AppError
from .policy import Policy
from .repositories import ServiceBase
from .resource_service import ResourceService
from .user_service import UserService
from .booking_service import BookingService
from .analytics import AnalyticsService


class CampusService:
    def __init__(self, db, clock=None, policy=None):
        self.db = db
        self.clock = clock or time.time
        self.policy = policy or Policy()
        self.user_service = UserService(db,self.clock,self.policy)
        self.resource_service = ResourceService(db,self.clock,self.policy)
        self.booking_service = BookingService(db,self.clock,self.policy)
        self.analytics_service = AnalyticsService(db,self.clock,self.policy)
        self._base = ServiceBase(db,self.clock,self.policy)

    @staticmethod
    def _database_error(error):
        message = str(error)
        if isinstance(error,sqlite3.IntegrityError):
            if message.startswith('FOREIGN KEY constraint failed'):
                raise AppError(409,'REFERENCE_CONFLICT','This record is referenced by other data, or a related record does not exist.') from error
            if message.startswith('UNIQUE constraint failed'):
                raise AppError(409,'DUPLICATE_RECORD','A record with this identifier already exists.') from error
            if message.startswith(('CHECK constraint failed','NOT NULL constraint failed','cannot store')):
                raise AppError(422,'INVALID_INPUT','The supplied values do not satisfy the database rules.') from error
            token = message.split(':',1)[0]
            if token.isupper() and '_' in token:
                explanations = {
                    'BOOKING_CONFLICT':'The selected time conflicts with another reservation.',
                    'COURSE_CONFLICT':'The selected time conflicts with a teaching allocation.',
                    'RESOURCE_UNAVAILABLE':'The resource or its parent room is unavailable.',
                    'HISTORY_IMMUTABLE':'Final booking records cannot be edited.',
                    'INVALID_RESOURCE_HIERARCHY':'A computer seat must belong to a room or computer lab.',
                    'USER_INACTIVE':'This booking user is inactive.',
                    'BOOKING_DELETE_FORBIDDEN':'Only an unstarted booking can be deleted.',
                }
                raise AppError(403 if token=='USER_INACTIVE' else 409,token,explanations.get(token,'This operation violates the booking or resource rules.')) from error
            raise AppError(422,'INVALID_INPUT','The supplied values are not valid.') from error
        if isinstance(error,sqlite3.OperationalError) and ('locked' in message.lower() or 'busy' in message.lower()):
            raise AppError(503,'DATABASE_BUSY','The database is busy. Please retry the operation.') from error
        if isinstance(error,OverflowError):
            raise AppError(422,'INVALID_INPUT','A numeric value is outside the supported range.') from error
        raise error

    def _invoke(self, method, *args, refresh=True):
        try:
            if refresh:
                self.booking_service.refresh_no_shows()
            return method(*args)
        except (sqlite3.Error,OverflowError) as error:
            self._database_error(error)

    def get_user(self, user_id):
        return self._invoke(self.user_service.get_user,user_id,refresh=False)

    def get_credentials(self, identifier):
        return self._invoke(self.user_service.get_credentials,identifier,refresh=False)

    def catalog(self, actor):
        return self._invoke(self.resource_service.catalog,actor)

    def resources(self, actor, params=None):
        return self._invoke(self.resource_service.resources,actor,params)

    def create_resource(self, actor, data):
        return self._invoke(self.resource_service.create_resource,actor,data)

    def update_resource(self, actor, identifier, data):
        return self._invoke(self.resource_service.update_resource,actor,identifier,data)

    def delete_resource(self, actor, identifier):
        return self._invoke(self.resource_service.delete_resource,actor,identifier)

    def bookings(self, actor, params=None):
        return self._invoke(self.booking_service.bookings,actor,params)

    def create_booking(self, actor, data):
        return self._invoke(self.booking_service.create_booking,actor,data)

    def update_booking(self, actor, identifier, data):
        return self._invoke(self.booking_service.update_booking,actor,identifier,data)

    def delete_booking(self, actor, identifier):
        return self._invoke(self.booking_service.delete_booking,actor,identifier)

    def booking_action(self, actor, identifier, action):
        return self._invoke(self.booking_service.booking_action,actor,identifier,action)

    def calendar(self, actor, params):
        return self._invoke(self.booking_service.calendar,actor,params)

    def analytics(self, actor, params=None):
        with self.db.connection() as conn:
            actor = self._base.actor(conn,actor)
        return self._invoke(self.analytics_service.analytics,actor,params or {})

    def users(self, actor, params=None):
        return self._invoke(self.user_service.users,actor,params)

    def create_user(self, actor, data):
        return self._invoke(self.user_service.create_user,actor,data)

    def update_user(self, actor, identifier, data):
        return self._invoke(self.user_service.update_user,actor,identifier,data)

    def delete_user(self, actor, identifier):
        return self._invoke(self.user_service.delete_user,actor,identifier)

    def course_sessions(self, actor, params=None):
        return self._invoke(self.resource_service.course_sessions,actor,params)

    def create_course_session(self, actor, data):
        return self._invoke(self.resource_service.create_course_session,actor,data)

    def update_course_session(self, actor, identifier, data):
        return self._invoke(self.resource_service.update_course_session,actor,identifier,data)

    def delete_course_session(self, actor, identifier):
        return self._invoke(self.resource_service.delete_course_session,actor,identifier)

    def refresh_no_shows(self):
        return self._invoke(self.booking_service.refresh_no_shows,refresh=False)
