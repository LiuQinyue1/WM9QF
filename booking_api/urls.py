"""保持现有前端的无末尾斜杠 API 地址。"""

from django.urls import path, re_path

from . import views

urlpatterns = [
    path("api/health", views.health, name="health"),
    path("api/public-config", views.public_config, name="public-config"),
    path("api/auth/login", views.login, name="login"),
    path("api/auth/me", views.me, name="me"),
    path("api/auth/logout", views.logout, name="logout"),
    path("api/catalog", views.read_service, {"operation": "catalog"}, name="catalog"),
    path("api/calendar", views.read_service, {"operation": "calendar"}, name="calendar"),
    path("api/analytics", views.read_service, {"operation": "analytics"}, name="analytics"),
    re_path(r"^api/(?P<collection>resources|bookings|users|course-sessions)"
            r"(?:/(?P<identifier>[1-9][0-9]*))?(?:/(?P<action>check-in|check-out|cancel))?$",
            views.collection, name="collection"),
    path("api/<path:path>", views.api_not_found),
    path("", views.existing_web, name="existing-web"),
    path("<path:path>", views.existing_web),
]
