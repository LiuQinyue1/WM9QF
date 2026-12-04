"""统一的项目密码长度规则；允许密码短语，不强制字符种类组合。"""

from django.core.exceptions import ValidationError


class PasswordLengthValidator:
    """按 Unicode 码点计算，不裁剪空格、不截断密码。"""

    def validate(self, password, user=None):
        if not isinstance(password, str) or not 8 <= len(password) <= 32:
            raise ValidationError("Use a password between 8 and 32 characters.", code="password_length")
        if not password.strip() or "\x00" in password:
            raise ValidationError("Choose a password that is not only whitespace.", code="password_blank")
        try:
            password.encode("utf-8")
        except UnicodeError:
            raise ValidationError("Use valid Unicode characters in your password.", code="password_unicode") from None

    def get_help_text(self):
        return "Use 8–32 characters. Spaces and Unicode characters are allowed."
