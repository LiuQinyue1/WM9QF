"""后端只提供 JSON API，不托管新的前端页面。"""

from django.urls import include, path

urlpatterns = [path("", include("booking.urls"))]
