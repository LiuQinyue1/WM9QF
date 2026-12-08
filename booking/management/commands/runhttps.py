"""HTTPS demo server for local use; for production, use a reverse proxy and Gunicorn."""

import socketserver
import ssl
import threading
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.servers.basehttp import WSGIRequestHandler, WSGIServer, get_internal_wsgi_application

from booking.audit_logging import logged_command
from booking.observability import emit_event

class HTTPSHandler(WSGIRequestHandler):
    def get_environ(self):
        environ = super().get_environ()
        environ["HTTPS"] = "on"
        return environ


class LocalTLSServer(socketserver.ThreadingMixIn, WSGIServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(16)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        self._slots.acquire()
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(15)
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class Command(BaseCommand):
    help = "Run a loopback-only HTTPS development server with TLS 1.2 or newer."

    def add_arguments(self, parser):
        parser.add_argument("--host", choices=("127.0.0.1", "localhost"), default="127.0.0.1")
        parser.add_argument("--port", type=int, default=8443)
        parser.add_argument("--cert", default=str(settings.BASE_DIR / "data" / "tls" / "localhost.crt"))
        parser.add_argument("--key", default=str(settings.BASE_DIR / "data" / "tls" / "localhost.key"))

    @logged_command("runhttps")
    def handle(self, *args, **options):
        if settings.APP_PRODUCTION:
            raise CommandError(
                "Use the production reverse proxy and WSGI server; runhttps is local development only."
            )
        if not 1 <= options["port"] <= 65535:
            raise CommandError("Port must be between 1 and 65535.")
        if not Path(options["cert"]).is_file() or not Path(options["key"]).is_file():
            raise CommandError("Run manage.py create_local_cert first, or provide --cert and --key.")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(options["cert"], options["key"])
        settings.SESSION_COOKIE_SECURE = True
        settings.CSRF_COOKIE_SECURE = True
        settings.SECURE_SSL_REDIRECT = True
        with LocalTLSServer((options["host"], options["port"]), HTTPSHandler) as server:
            server.socket = context.wrap_socket(server.socket, server_side=True)
            server.set_app(get_internal_wsgi_application())
            emit_event("server.started", command="runhttps", outcome="success")
            self.stdout.write(
                self.style.SUCCESS(f"HTTPS API: https://localhost:{options['port']}/api/health")
            )
            self.stdout.write("Local development only. Press Ctrl+C to stop.")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                emit_event("server.stopped", command="runhttps", outcome="cancelled")
                self.stdout.write("HTTPS server stopped.")
