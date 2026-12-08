"""Standardize on a UTC clock; this function can be replaced for testing purposes."""

from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc)
