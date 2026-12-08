"""The API maintains a trailing-slash-free style; the academic catalog is separated from appointment-based reservations."""

from django.urls import path

from . import api, auth_api

urlpatterns = [
    path("api/health", api.health),
    path("api/public-config", api.public_config),
    path("api/auth/csrf", api.csrf),
    path("api/auth/login", api.login),
    path("api/auth/me", api.me),
    path("api/auth/logout", api.logout),
    path("api/auth/change-password", auth_api.change_password),
    path("api/catalog", api.catalog),
    path("api/resources", api.resources),
    path("api/resources/<int:identifier>", api.resources),
    path("api/bookings", api.bookings),
    path("api/bookings/<int:identifier>", api.bookings),
    path("api/bookings/<int:identifier>/check-in", api.bookings, {"action": "check-in"}),
    path("api/bookings/<int:identifier>/check-out", api.bookings, {"action": "check-out"}),
    path("api/bookings/<int:identifier>/cancel", api.bookings, {"action": "cancel"}),
    path("api/bookings/<int:identifier>/decision", api.decision),
    path("api/approvals", api.approvals),
    path("api/no-shows", api.no_shows),
    path("api/no-shows/<int:identifier>/revoke", api.no_shows),
    path("api/notifications", api.notifications),
    path("api/notifications/<int:identifier>/read", api.notifications),
    path("api/evidence", api.evidence),
    path("api/evidence/<int:identifier>", api.evidence),
    path("api/users", api.users),
    path("api/users/<int:identifier>", api.users),
    path("api/courses", api.courses),
    path("api/courses/<int:identifier>", api.courses),
    path("api/course-sessions", api.removed_course_sessions),
    path("api/course-sessions/<int:identifier>", api.removed_course_sessions),
    path("api/calendar", api.calendar),
    path("api/analytics", api.analytics),
    path("api/audit", api.audits),
    path("", api.missing),
    path("<path:path>", api.missing),
]
