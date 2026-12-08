from django.apps import AppConfig


class BookingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "booking"

    def ready(self):
        # Register signals only; do not access the database during application initialization.
        from .audit_logging import register_receivers

        register_receivers()
