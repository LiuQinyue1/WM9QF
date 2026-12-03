"""前端入口与 JSON API 同源；保留已有 API 路由及错误响应。"""

from django.urls import include, path

from frontend import views

urlpatterns = [
    path("", views.index, name="frontend-index"),
    path("assets/<path:filename>", views.asset, name="frontend-asset"),
    path("", include("booking.urls")),
]
