"""Validation of actual TLS and process restarts; all tests utilize ephemeral databases and temporary certificates."""

import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

project = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="campus_https_") as folder:
        directory = Path(folder)
        env = dict(
            os.environ,
            CAMPUS_DATA_DIR=str(directory / "data"),
            SQLITE_PATH=str(directory / "data" / "source.sqlite3"),
            APP_PRODUCTION="false",
            PYTHONUNBUFFERED="1",
            DJANGO_SETTINGS_MODULE="config.settings",
        )
        env.pop("DATABASE_URL", None)
        env.pop("REDIS_URL", None)

        def manage(*args):
            result = subprocess.run(
                [sys.executable, "manage.py", *args],
                cwd=project,
                env=env,
                capture_output=True,
                text=True,
                timeout=90,
            )
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
            return result.stdout

        manage("migrate", "--noinput")
        manage("seed_demo")
        manage("startup_check")
        certificate = directory / "tls"
        manage("create_local_cert", "--directory", str(certificate))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        base = f"https://localhost:{port}"
        session = requests.Session()
        session.trust_env = False
        session.verify = str(certificate / "ca.crt")
        session.headers.update({"Origin": base, "Referer": base + "/"})
        log_path = directory / "server.log"

        def start(log):
            process = subprocess.Popen(
                [
                    sys.executable,
                    "manage.py",
                    "runhttps",
                    "--port",
                    str(port),
                    "--cert",
                    str(certificate / "localhost.crt"),
                    "--key",
                    str(certificate / "localhost.key"),
                ],
                cwd=project,
                env=env,
                stdout=log,
                stderr=log,
            )
            last_error = "No response received"
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError(log_path.read_text())
                try:
                    response = session.get(base + "/api/health", timeout=1)
                    last_error = f"HTTP {response.status_code}: {response.text[:200]}"
                    if response.status_code == 200:
                        return process
                except requests.RequestException as exc:
                    last_error = str(exc)
                time.sleep(0.1)
            process.terminate()
            process.wait(timeout=10)
            raise RuntimeError(log_path.read_text() + "\nLast client error: " + last_error)

        def stop(process):
            process.terminate()
            process.wait(timeout=10)

        with log_path.open("w", encoding="utf-8") as log:
            server = start(log)
            try:
                context = ssl.create_default_context(cafile=str(certificate / "ca.crt"))
                with context.wrap_socket(
                    socket.create_connection(("127.0.0.1", port)), server_hostname="localhost"
                ) as secured:
                    tls_version = secured.version()
                    assert tls_version in {"TLSv1.2", "TLSv1.3"}
                boot = session.get(base + "/api/auth/csrf", timeout=5)
                assert boot.status_code == 200, boot.text
                assert "secure" in boot.headers["set-cookie"].lower()
                session.headers["X-CSRF-Token"] = boot.json()["data"]["csrf_token"]
                login = session.post(
                    base + "/api/auth/login",
                    json={"identifier": "student-cs", "password": "DemoCampus!2026"},
                    timeout=5,
                )
                assert login.status_code == 200, login.text
                session.headers["X-CSRF-Token"] = login.json()["data"]["csrf_token"]
                resources = session.get(base + "/api/resources?limit=100", timeout=5).json()["data"]["items"]
                room = next(item for item in resources if item["type_code"] == "STUDY_ROOM")
                begin = (datetime.now(timezone.utc) + timedelta(days=1)).replace(
                    hour=10, minute=0, second=0, microsecond=0
                )
                data = {
                    "resource_id": room["resource_id"],
                    "start_at": int(begin.timestamp()),
                    "end_at": int((begin + timedelta(hours=1)).timestamp()),
                    "booking_reason": "TLS integration validation",
                }
                key = uuid.uuid4().hex
                booking = session.post(
                    base + "/api/bookings", json=data, headers={"Idempotency-Key": key}, timeout=5
                )
                assert booking.status_code == 201, booking.text
                replay = session.post(
                    base + "/api/bookings", json=data, headers={"Idempotency-Key": key}, timeout=5
                )
                assert replay.status_code == 201 and replay.json() == booking.json(), replay.text
            finally:
                stop(server)
            server = start(log)
            try:
                response = session.get(base + "/api/auth/me", timeout=5)
                assert response.status_code == 200, response.text
                session.headers["X-CSRF-Token"] = response.json()["data"]["csrf_token"]
                response = session.post(base + "/api/auth/logout", json={}, timeout=5)
                assert response.status_code == 200, response.text
                assert session.get(base + "/api/auth/me", timeout=5).status_code == 401
            finally:
                stop(server)
        backup = directory / "snapshot.cbk"
        restored = directory / "restored.sqlite3"
        manage("backup_db", str(backup))
        manage("restore_db", str(backup))
        manage("restore_db", str(backup), "--target", str(restored))
        env["SQLITE_PATH"] = str(restored)
        manage("startup_check")
        print(
            json.dumps(
                {
                    "TLS": tls_version,
                    "certificate_verified": True,
                    "Secure_cookie": True,
                    "login_booking_replay": "passed",
                    "session_across_restart": "passed",
                    "encrypted_backup_restore_startup_check": "passed",
                }
            )
        )


if __name__ == "__main__":
    main()
