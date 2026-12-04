"""Start the optional local database services used by the batch test runner."""

import secrets
import socket
import subprocess
import time
from contextlib import ExitStack, contextmanager


LOOPBACK = "127.0.0.1"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def free_port():
    with socket.socket() as listener:
        listener.bind((LOOPBACK, 0))
        return listener.getsockname()[1]


def run_command(command, environment, timeout):
    return subprocess.run(
        command, env=environment, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace", timeout=timeout,
        creationflags=NO_WINDOW,
    )


def stop_service(process, command, environment):
    if process.poll() is not None:
        return
    try:
        run_command(command, environment, timeout=10)
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def start_service(cleanup, command, status, shutdown, ready_output, environment, directory):
    log_path = directory / "server.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            command, cwd=directory, env=environment, stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
        )
    cleanup.callback(stop_service, process, shutdown, environment)

    deadline = time.monotonic() + 30
    output = ""
    while process.poll() is None and time.monotonic() < deadline:
        try:
            check = run_command(status, environment, timeout=2)
        except subprocess.TimeoutExpired:
            continue
        output = check.stdout.strip()
        if check.returncode == 0 and output == ready_output:
            return
        time.sleep(0.2)

    log_tail = log_path.read_text(encoding="utf-8", errors="replace").strip()[-2000:]
    raise RuntimeError(f"{command[0].stem}: {log_tail or output or 'startup timed out'}")


def start_postgres(cleanup, bin_dir, directory, environment):
    directory.mkdir(parents=True)
    data = directory / "cluster"
    password = secrets.token_hex(24)
    password_file = directory / "password"
    password_file.write_text(password + "\n", encoding="ascii")
    try:
        init = run_command(
            [
                bin_dir / "initdb.exe", "-D", data, "--username=campus_test",
                "--auth=scram-sha-256", "--no-locale", "--encoding=UTF8",
                f"--pwfile={password_file}",
            ],
            environment,
            timeout=60,
        )
    finally:
        password_file.unlink()
    if init.returncode:
        raise RuntimeError(f"initdb: {init.stdout.strip()}")

    port = str(free_port())
    start_service(
        cleanup,
        command=[bin_dir / "postgres.exe", "-D", data, "-h", LOOPBACK, "-p", port],
        status=[
            bin_dir / "psql.exe", "-X", "-w", "-qAt", "-h", LOOPBACK, "-p", port,
            "-U", "campus_test", "-d", "postgres", "-c", "SELECT 1",
        ],
        shutdown=[bin_dir / "pg_ctl.exe", "-D", data, "-m", "fast", "-w", "-t", "8", "stop"],
        ready_output="1",
        environment=dict(environment, PGPASSWORD=password, PGCONNECT_TIMEOUT="2"),
        directory=directory,
    )
    return f"postgresql://campus_test:{password}@{LOOPBACK}:{port}/postgres"


def start_redis(cleanup, bin_dir, directory, environment):
    directory.mkdir(parents=True)
    port = str(free_port())
    password = secrets.token_hex(24)
    config = directory / "redis.conf"
    config.write_text(
        f'bind {LOOPBACK}\nport {port}\nprotected-mode yes\nrequirepass {password}\nsave ""\nappendonly no\n',
        encoding="ascii",
    )
    client = [bin_dir / "redis-cli.exe", "-h", LOOPBACK, "-p", port]
    start_service(
        cleanup,
        command=[bin_dir / "redis-server.exe", config.name],
        status=[*client, "PING"],
        shutdown=[*client, "SHUTDOWN", "NOSAVE"],
        ready_output="PONG",
        environment=dict(environment, REDISCLI_AUTH=password),
        directory=directory,
    )
    return f"redis://:{password}@{LOOPBACK}:{port}/0"


@contextmanager
def local_test_environment(runtimes, directory, environment):
    """Fill in missing test URLs from the portable services in this environment."""
    postgres = runtimes / "postgres" / "bin"
    redis = runtimes / "redis"
    environment = environment.copy()

    with ExitStack() as cleanup:
        if not environment.get("DATABASE_URL") and (postgres / "postgres.exe").is_file():
            environment = {key: value for key, value in environment.items() if not key.startswith("PG")}
            environment["DATABASE_URL"] = start_postgres(cleanup, postgres, directory / "postgres", environment)
        if environment.get("DATABASE_URL") and not environment.get("REDIS_URL") and (redis / "redis-server.exe").is_file():
            environment["REDIS_URL"] = start_redis(cleanup, redis, directory / "redis", environment)
        yield environment
