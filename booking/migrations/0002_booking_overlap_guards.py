"""Enforce booking conflict protection at the database level to prevent concurrent transactions from observing the same free slot."""

from django.db import migrations

HOLDING = "'PENDING','CONFIRMED','CHECKED_IN','CANCEL_PENDING'"


def install_guards(apps, schema_editor):
    vendor = schema_editor.connection.vendor
    if vendor == "postgresql":
        for column, name in (
            ("resource_id", "booking_resource_no_overlap"),
            ("owner_id", "booking_owner_no_overlap"),
        ):
            # Overlapping single-element integer ranges are equivalent to matching IDs; built-in GiST support is sufficient without additional extensions.
            schema_editor.execute(
                f"ALTER TABLE booking_booking ADD CONSTRAINT {name} "
                f"EXCLUDE USING gist (int8range({column},{column},'[]') WITH &&, "
                f"tstzrange(start_at,end_at,'[)') WITH &&) "
                f"WHERE (status IN ({HOLDING}))"
            )
    elif vendor == "sqlite":
        for operation in ("INSERT", "UPDATE"):
            schema_editor.execute(f"""
                CREATE TRIGGER booking_overlap_{operation.lower()}
                BEFORE {operation} ON booking_booking
                WHEN NEW.status IN ({HOLDING})
                BEGIN
                    SELECT CASE WHEN EXISTS (
                        SELECT 1 FROM booking_booking AS other
                        WHERE other.id != NEW.id AND other.status IN ({HOLDING})
                          AND other.start_at < NEW.end_at AND other.end_at > NEW.start_at
                          AND (other.resource_id = NEW.resource_id OR other.owner_id = NEW.owner_id)
                    ) THEN RAISE(ABORT, 'BOOKING_CONFLICT') END;
                END
            """)
    else:
        raise RuntimeError("CampusBooking supports PostgreSQL and SQLite only.")


def uninstall_guards(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        for name in ("booking_resource_no_overlap", "booking_owner_no_overlap"):
            schema_editor.execute(f"ALTER TABLE booking_booking DROP CONSTRAINT IF EXISTS {name}")
    elif schema_editor.connection.vendor == "sqlite":
        for operation in ("insert", "update"):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS booking_overlap_{operation}")


class Migration(migrations.Migration):
    dependencies = [("booking", "0001_initial")]
    operations = [migrations.RunPython(install_guards, uninstall_guards)]
