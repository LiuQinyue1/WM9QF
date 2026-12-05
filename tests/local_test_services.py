"""Start and stop isolated loopback services for the test runner."""

import os
import secrets
import socket
import subprocess
import time
from contextlib import ExitStack, contextmanager


LOOPBACK = "127.0.0.1"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EXECUTABLE_SUFFIX = ".exe" if os.name == "nt" else ""
POSTGRES_TOOLS = ("initdb", "postgres", "psql", "pg_ctl", "pg_dump", "pg_restore")
REDIS_TOOLS = ("redis-server", "redis-cli")


def executable(directory, name):
    return directory / (name + EXECUTABLE_SUFFIX)


def services_available(runtime):
    return all(executable(runtime / "postgres" / "bin", name).is_file() for name in POSTGRES_TOOLS) and all(
        executable(runtime / "redis", name).is_file() for name in REDIS_TOOLS
    )


def free_port():
    with socket.socket() as listener:
        listener.bind((LOOPBACK, 0))
        return str(listener.getsockname()[1])


def command_result(command, environment, timeout):
    return subprocess.run(
        command, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW,
    )


def stop_service(process, command, environment):
    if process.poll() is not None:
        return
    try:
        command_result(command, environment, timeout=10)
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def start_service(cleanup, command, check, shutdown, expected, environment, directory):
    log_path = directory / "server.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            command, cwd=directory, env=environment, stdin=subprocess.DEVNULL, stdout=log,
            stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
        )
    cleanup.callback(stop_service, process, shutdown, environment)
    deadline = time.monotonic() + 30
    while process.poll() is None and time.monotonic() < deadline:
        try:
            result = command_result(check, environment, timeout=2)
        except subprocess.TimeoutExpired:
            continue
        if result.returncode == 0 and result.stdout.strip() == expected:
            return
        time.sleep(0.2)
    log_tail = log_path.read_text(encoding="utf-8", errors="replace").strip()[-2000:]
    raise RuntimeError(f"{command[0].stem} did not become ready. {log_tail}")


def start_postgres(cleanup, bin_dir, directory, environment):
    directory.mkdir(parents=True)
    cluster = directory / "cluster"
    password = secrets.token_hex(24)
    password_file = directory / "password"
    password_file.write_text(password + "\n", encoding="ascii")
    password_file.chmod(0o600)
    try:
        result = command_result(
            [executable(bin_dir, "initdb"), "-D", cluster, "--username=campus_test", "--auth=scram-sha-256",
             "--no-locale", "--encoding=UTF8", f"--pwfile={password_file}"],
            environment, timeout=60,
        )
    finally:
        password_file.unlink()
    if result.returncode:
        raise RuntimeError(f"initdb failed. {result.stdout.strip()}")

    port = free_port()
    start_service(
        cleanup,
        [executable(bin_dir, "postgres"), "-D", cluster, "-h", LOOPBACK, "-p", port],
        [executable(bin_dir, "psql"), "-X", "-w", "-qAt", "-h", LOOPBACK, "-p", port,
         "-U", "campus_test", "-d", "postgres", "-c", "SELECT 1"],
        [executable(bin_dir, "pg_ctl"), "-D", cluster, "-m", "fast", "-w", "-t", "8", "stop"],
        "1", dict(environment, PGPASSWORD=password, PGCONNECT_TIMEOUT="2"), directory,
    )
    return f"postgresql://campus_test:{password}@{LOOPBACK}:{port}/postgres"


def start_redis(cleanup, bin_dir, directory, environment):
    directory.mkdir(parents=True)
    port = free_port()
    password = secrets.token_hex(24)
    config = directory / "redis.conf"
    config.write_text(
        f'bind {LOOPBACK}\nport {port}\nprotected-mode yes\nrequirepass {password}\nsave ""\nappendonly no\n',
        encoding="ascii",
    )
    config.chmod(0o600)
    client = [executable(bin_dir, "redis-cli"), "-h", LOOPBACK, "-p", port]
    start_service(
        cleanup, [executable(bin_dir, "redis-server"), config.name], [*client, "PING"],
        [*client, "SHUTDOWN", "NOSAVE"], "PONG", dict(environment, REDISCLI_AUTH=password), directory,
    )
    return f"redis://:{password}@{LOOPBACK}:{port}/0"


@contextmanager
def local_test_environment(runtime, directory, environment):
    """Use the provided binaries with a fresh cluster, or keep the SQLite defaults."""
    environment = environment.copy()
    if runtime is None:
        yield environment
        return
    if not services_available(runtime):
        raise RuntimeError(f"PostgreSQL and Redis test binaries are missing from {runtime}.")

    postgres = runtime / "postgres" / "bin"
    with ExitStack() as cleanup:
        environment["PATH"] = os.pathsep.join((str(postgres), environment.get("PATH", "")))
        environment["DATABASE_URL"] = start_postgres(cleanup, postgres, directory / "postgres", environment)
        environment["REDIS_URL"] = start_redis(cleanup, runtime / "redis", directory / "redis", environment)
        yield environment
