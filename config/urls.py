"""The frontend entry point shares the same origin as the JSON API; existing API routes and error responses are preserved."""

from django.urls import include, path

from frontend import views

urlpatterns = [
    path("", views.index, name="frontend-index"),
    path("assets/<path:filename>", views.asset, name="frontend-asset"),
    path("", include("booking.urls")),
]
