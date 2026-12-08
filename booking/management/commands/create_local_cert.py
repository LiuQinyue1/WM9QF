"""Generate a CA and a server certificate for local development only; set private key permissions to 0600."""

from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from booking.audit_logging import logged_command

def write_private(path, data):
    with path.open("xb") as stream:
        path.chmod(0o600)
        stream.write(data)


class Command(BaseCommand):
    help = "Generate a local development CA and localhost certificate. Trust only the CA certificate, never share its private key."

    def add_arguments(self, parser):
        parser.add_argument("--directory", default=str(settings.BASE_DIR / "data" / "tls"))

    @logged_command("create_local_cert")
    def handle(self, *args, **options):
        if settings.APP_PRODUCTION:
            raise CommandError(
                "Use a publicly trusted certificate or your organisation's PKI for production."
            )
        directory = Path(options["directory"]).expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        paths = [directory / name for name in ("ca.key", "ca.crt", "localhost.key", "localhost.crt")]
        if any(path.exists() for path in paths):
            raise CommandError(
                "Certificate files already exist. Use a new directory; existing trust material was not overwritten."
            )
        moment = datetime.now(timezone.utc)
        ca_key, server_key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
        ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CampusBooking Local Development CA")])
        ca = (
            x509.CertificateBuilder()
            .subject_name(ca_name)
            .issuer_name(ca_name)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(moment - timedelta(minutes=5))
            .not_valid_after(moment + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
            .sign(ca_key, hashes.SHA256())
        )
        server = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
            .issuer_name(ca_name)
            .public_key(server_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(moment - timedelta(minutes=5))
            .not_valid_after(moment + timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .add_extension(
                x509.SubjectAlternativeName(
                    [
                        x509.DNSName("localhost"),
                        x509.IPAddress(ip_address("127.0.0.1")),
                        x509.IPAddress(ip_address("::1")),
                    ]
                ),
                False,
            )
            .sign(ca_key, hashes.SHA256())
        )
        for path, key in ((paths[0], ca_key), (paths[2], server_key)):
            write_private(
                path,
                key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                ),
            )
        for path, certificate in ((paths[1], ca), (paths[3], server)):
            write_private(path, certificate.public_bytes(serialization.Encoding.PEM))
        self.stdout.write(self.style.SUCCESS(f"Local certificates created in {directory}"))
        self.stdout.write(
            "Trust ca.crt on your own development device, or use curl --cacert ca.crt. Never disable certificate verification."
        )
