"""学校编号／邮箱认证；使用 Django 的密码校验和会话撤销机制。"""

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
            # 未知账号仍进行一次密码哈希，避免通过廉价请求探测学校编号。
            users().set_password(password)
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
