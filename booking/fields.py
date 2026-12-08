"""Transparent field-level encryption in ORM; strictly prohibit reading ciphertext as if it were plaintext."""

from django.db import models

from .crypto import decrypt, encrypt


class EncryptedTextField(models.TextField):
    def from_db_value(self, value, expression, connection):
        return None if value is None else decrypt(value.encode("ascii")).decode("utf-8")

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        return None if value is None else encrypt(value.encode("utf-8")).decode("ascii")


class EncryptedBinaryField(models.BinaryField):
    def from_db_value(self, value, expression, connection):
        return None if value is None else decrypt(bytes(value))

    def get_db_prep_value(self, value, connection, prepared=False):
        if value is None:
            return None
        return connection.Database.Binary(encrypt(bytes(value)))
