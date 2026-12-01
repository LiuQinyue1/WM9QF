"""项目路由；业务 API 由独立 Django app 管理。"""
from django.urls import include, path

urlpatterns = [path("", include("booking_api.urls"))]
handler404 = "booking_api.security.not_found"
handler500 = "booking_api.security.server_error"
