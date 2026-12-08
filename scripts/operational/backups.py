"""Consistent snapshots and streaming AES-GCM backups; the recovery target is never modified until authentication succeeds."""

import base64
import json
import os
import secrets
import shutil
import sqlite3
import struct
import subprocess
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.core.management.base import CommandError

MAGIC = b"CAMPUS-BACKUP-2\n"
CHUNK = 1024 * 1024


def backup_key(encoded):
    key = base64.b64decode(encoded, altchars=b"-_", validate=True)
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"campus-booking-v2-backup").derive(key)


def pg_arguments(database=None):
    config = settings.DATABASES["default"]
    args = [
        "--host",
        str(config.get("HOST") or "localhost"),
        "--port",
        str(config.get("PORT") or 5432),
        "--username",
        config.get("USER") or "postgres",
        "--dbname",
        database or str(config["NAME"]),
    ]
    env = dict(os.environ, PGPASSWORD=config.get("PASSWORD", ""), PGCONNECT_TIMEOUT="5")
    if config.get("OPTIONS", {}).get("sslmode"):
        env["PGSSLMODE"] = config["OPTIONS"]["sslmode"]
    return args, env


def pg_program(name):
    configured = os.environ.get("POSTGRES_BIN")
    path = str(Path(configured) / name) if configured else shutil.which(name)
    if not path or not Path(path).is_file():
        raise CommandError(f"Install PostgreSQL client utilities or set POSTGRES_BIN ({name} is missing).")
    return path


def snapshot_database(destination):
    config = settings.DATABASES["default"]
    if config["ENGINE"].endswith("sqlite3"):
        source = Path(config["NAME"])
        if not source.is_file():
            raise CommandError("The source database does not exist.")
        with (
            closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original,
            closing(sqlite3.connect(destination)) as snapshot,
            snapshot,
        ):
            original.backup(snapshot, pages=256, sleep=0.01)
            if snapshot.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise CommandError("The source database failed its integrity check.")
        destination.chmod(0o600)
        return "sqlite"
    args, env = pg_arguments()
    result = subprocess.run(
        [
            pg_program("pg_dump"),
            *args,
            "--format=custom",
            "--no-owner",
            "--no-acl",
            "--file",
            str(destination),
        ],
        env=env,
        capture_output=True,
    )
    if result.returncode:
        raise CommandError(
            "pg_dump failed; no backup was published. Check database connectivity and client/server versions."
        )
    destination.chmod(0o600)
    return "postgresql"


def encrypt_file(source, destination, vendor):
    nonce = secrets.token_bytes(12)
    metadata = {
        "vendor": vendor,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "nonce": base64.b64encode(nonce).decode(),
        "size": source.stat().st_size,
    }
    header = json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode()
    aad = MAGIC + struct.pack(">I", len(header)) + header
    encryptor = Cipher(
        algorithms.AES(backup_key(settings.FIELD_ENCRYPTION_KEYS[0])), modes.GCM(nonce)
    ).encryptor()
    encryptor.authenticate_additional_data(aad)
    with source.open("rb") as incoming, destination.open("xb") as outgoing:
        destination.chmod(0o600)
        outgoing.write(aad)
        while chunk := incoming.read(CHUNK):
            outgoing.write(encryptor.update(chunk))
        outgoing.write(encryptor.finalize())
        outgoing.write(encryptor.tag)
        outgoing.flush()
        os.fsync(outgoing.fileno())


def decrypt_file(source, destination):
    try:
        with source.open("rb") as incoming:
            if incoming.read(len(MAGIC)) != MAGIC:
                raise ValueError
            encoded_size = incoming.read(4)
            length = struct.unpack(">I", encoded_size)[0]
            if not 1 <= length <= 4096:
                raise ValueError
            header = incoming.read(length)
            metadata = json.loads(header)
            if metadata.get("vendor") not in {"sqlite", "postgresql"}:
                raise ValueError
            nonce = base64.b64decode(metadata["nonce"], validate=True)
            if len(nonce) != 12:
                raise ValueError
            offset = incoming.tell()
            ciphertext_size = source.stat().st_size - offset - 16
            if ciphertext_size < 0 or ciphertext_size != metadata["size"]:
                raise ValueError
            incoming.seek(-16, 2)
            tag = incoming.read(16)
            aad = MAGIC + encoded_size + header
            for encoded_key in settings.FIELD_ENCRYPTION_KEYS:
                decryptor = Cipher(algorithms.AES(backup_key(encoded_key)), modes.GCM(nonce, tag)).decryptor()
                decryptor.authenticate_additional_data(aad)
                incoming.seek(offset)
                remaining = ciphertext_size
                try:
                    with destination.open("wb") as outgoing:
                        destination.chmod(0o600)
                        while remaining:
                            chunk = incoming.read(min(CHUNK, remaining))
                            if not chunk:
                                raise ValueError
                            outgoing.write(decryptor.update(chunk))
                            remaining -= len(chunk)
                        outgoing.write(decryptor.finalize())
                    return metadata
                except InvalidTag:
                    destination.unlink(missing_ok=True)
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError, struct.error) as exc:
        destination.unlink(missing_ok=True)
        raise CommandError(
            "Backup authentication failed: wrong key, damaged file or unsupported format. Target unchanged."
        ) from exc


def validate_snapshot(path, vendor):
    if vendor == "sqlite":
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as database:
                if (
                    database.execute("PRAGMA quick_check").fetchone()[0] != "ok"
                    or database.execute("PRAGMA foreign_key_check").fetchone()
                ):
                    raise ValueError
                tables = {
                    row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                if not {"booking_user", "booking_booking", "django_migrations"} <= tables:
                    raise ValueError
        except (sqlite3.Error, ValueError) as exc:
            raise CommandError(
                "Backup is not a valid CampusBooking SQLite database. Target unchanged."
            ) from exc
    else:
        with path.open("rb") as stream:
            if stream.read(5) != b"PGDMP":
                raise CommandError("Backup is not a PostgreSQL custom-format dump.")
        result = subprocess.run([pg_program("pg_restore"), "--list", str(path)], capture_output=True)
        if result.returncode or b"booking_booking" not in result.stdout:
            raise CommandError("PostgreSQL backup structure is not valid.")


def publish_without_overwrite(source, destination):
    """Publish a prepared file atomically, without replacing a concurrent destination.

    Windows rename refuses an existing destination; POSIX rename would replace it,
    so POSIX uses an exclusive hard link. Both paths require the same filesystem.
    """
    if os.name == "nt":
        os.rename(source, destination)
    else:
        os.link(source, destination)


def publish_backup(output):
    output = Path(output).expanduser().resolve()
    if output.exists():
        raise CommandError("Backup destination already exists; choose a new filename.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".campus-backup-", dir=output.parent) as folder:
        snapshot = Path(folder) / "snapshot"
        vendor = snapshot_database(snapshot)
        encrypted = Path(folder) / "encrypted"
        encrypt_file(snapshot, encrypted, vendor)
        try:
            publish_without_overwrite(encrypted, output)
        except FileExistsError as exc:
            raise CommandError("Backup destination appeared during backup; it was not replaced.") from exc
    return output
