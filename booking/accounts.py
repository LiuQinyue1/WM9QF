"""Shared validation logic for administrators, CSV imports, and password changes by users themselves; the caller is responsible for handling transactions, permissions, and saving."""

from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from .crypto import blind_index
from .errors import AppError
from .models import User


def validate_new_password(password, user, *, current_password=None):
    "Perform verification only; do not modify users, save passwords, or include secrets in error messages."
    if not isinstance(password, str) or not 8 <= len(password) <= 32:
        raise AppError(422, "INVALID_PASSWORD", "Use a password between 8 and 32 characters.")
    if current_password is not None and password == current_password:
        raise AppError(422, "PASSWORD_UNCHANGED", "Choose a new password different from your current password.")
    try:
        validate_password(password, user)
    except ValidationError as error:
        codes = {item.code for item in error.error_list}
        if "password_too_similar" in codes:
            message = "Choose a password that is not similar to your username, name or email."
        elif "password_entirely_numeric" in codes:
            message = "Your password cannot contain only numbers."
        elif "password_too_common" in codes:
            message = "This password is too common. Choose a less predictable password."
        elif "password_length" in codes:
            message = "Use a password between 8 and 32 characters."
        else:
            message = "Choose a valid password that is not only whitespace."
        raise AppError(422, "INVALID_PASSWORD", message) from None
    # Do not use user.check_password(), as the verification process might trigger an automatic write-back of the old hash. 
    # Validate Unicode first to prevent invalid surrogate characters from reaching the hash function.
    if user.password and check_password(password, user.password):
        raise AppError(422, "PASSWORD_UNCHANGED", "Choose a new password different from your current password.")
    return password


def validate_account(
    user,
    *,
    password=None,
    card_id=None,
    require_programme=False,
    force_password_change=False,
):
    """Returns an unsaved User object; the pre-import check will not calculate a password hash if the password is not provided."""
    try:
        user.username = User.normalized_username(user.username)
    except ValidationError:
        raise AppError(
            422, "INVALID_IDENTIFIER", "Use a university username containing letters, digits, dots, underscores or hyphens."
        ) from None
    duplicate_username = User.objects.filter(username__iexact=user.username)
    if user.pk:
        duplicate_username = duplicate_username.exclude(pk=user.pk)
    if duplicate_username.exists():
        raise AppError(409, "USERNAME_EXISTS", "This university username already belongs to an account.")
    if user.role not in User.Role.values:
        raise AppError(422, "INVALID_ROLE", "Choose a supported role.")
    if not isinstance(user.display_name, str) or not user.display_name.strip() or len(user.display_name) > 150:
        raise AppError(422, "INVALID_INPUT", "Provide a name between 1 and 150 characters.")
    user.display_name = user.display_name.strip()
    if not isinstance(user.email, str) or len(user.email) > 254:
        raise AppError(422, "INVALID_EMAIL", "Provide a valid email address.")
    user.email = user.email.strip().casefold()
    try:
        validate_email(user.email)
    except ValidationError:
        raise AppError(422, "INVALID_EMAIL", "Provide a valid email address.") from None
    duplicate_email = User.objects.filter(email_lookup=blind_index(user.email, "email"))
    if user.pk:
        duplicate_email = duplicate_email.exclude(pk=user.pk)
    if duplicate_email.exists():
        raise AppError(409, "EMAIL_EXISTS", "This email address already belongs to an account.")
    if user.role in {User.Role.STUDENT, User.Role.TEACHER} and user.department_id is None:
        raise AppError(422, "DEPARTMENT_REQUIRED", "Students and teachers must belong to a department.")
    programme = user.programme if user.programme_id else None
    if require_programme and user.role == User.Role.STUDENT and programme is None:
        raise AppError(422, "PROGRAMME_REQUIRED", "Select the student's programme.")
    if programme is not None:
        if programme.department_id != user.department_id:
            raise AppError(422, "PROGRAMME_DEPARTMENT_MISMATCH", "The programme must belong to the selected department.")
        if not programme.is_active:
            raise AppError(422, "PROGRAMME_INACTIVE", "Choose an active programme.")
    if card_id is not None:
        if not isinstance(card_id, str) or not 1 <= len(card_id.strip()) <= 200 or "\x00" in card_id:
            raise AppError(422, "INVALID_CARD", "Provide a card identifier between 1 and 200 characters.")
        user.card_digest = blind_index(card_id.strip(), "card")
    if password is not None:
        user.set_password(validate_new_password(password, user))
    if force_password_change:
        user.must_change_password = True
    # email_lookup is calculated during save(); passwords are handled by the aforementioned shared validation logic, with pre-checks allowing for the password to be omitted temporarily.
    try:
        user.full_clean(exclude=["email_lookup", "password"])
    except ValidationError as error:
        field_errors = getattr(error, "error_dict", {})
        if any(item.code == "unique" for item in field_errors.get("username", [])):
            raise AppError(409, "USERNAME_EXISTS", "This university username already belongs to an account.") from None
        raise AppError(422, "INVALID_ACCOUNT", "Check the account fields and selected department or programme.") from None
    return user
