"""School ID/email verification; utilizes Django’s password validation and session revocation mechanisms."""

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

from .crypto import blind_index


class UniversityBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = (username or kwargs.get("identifier") or "").strip()
        if not identifier or not isinstance(password, str):
            return None
        users = get_user_model()
        lookup = (
            {"email_lookup": blind_index(identifier.casefold(), "email")}
            if "@" in identifier
            else {"username__iexact": identifier}
        )
        user = users.objects.filter(**lookup).first()
        if user is None:
            # Even for unknown accounts, a password hash is still computed; this prevents the enumeration of school IDs via low-cost requests.
            users().set_password(password)
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
