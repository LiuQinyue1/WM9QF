from django.apps import AppConfig


class BookingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "booking"

    def ready(self):
        # 仅注册信号，不在应用初始化期间访问数据库。
        from .audit_logging import register_receivers

        register_receivers()
