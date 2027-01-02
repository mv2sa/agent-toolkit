"""Bounded Docker calls and exact-name teardown for this one-use canary."""

import os
import secrets
import selectors
import subprocess
import time


ENV = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "HOME": "/nonexistent",
    "DOCKER_HOST": "unix:///var/run/docker.sock",
    "DOCKER_CONFIG": "/nonexistent",
}
IMAGE = "node:22-bookworm@sha256:a9d1a8d55c021ed343f07bf360b214da01a663c00e1ea1ab925e64b296611a31"


class OutputLimit(ValueError):
    """The combined container stdout and stderr limit was exceeded."""


def container_name():
    return "readiness46-" + secrets.token_hex(8)


def base(name):
    return [
        "docker", "run", "--name", name, "--rm", "--pull=never", "--network=none", "--read-only",
        "--tmpfs", "/tmp:rw,nosuid,size=192m", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--user", f"{os.getuid()}:{os.getgid()}", "--pids-limit", "128", "--memory", "2g",
        "-e", "HOME=/tmp", "-e", "HTTP_PROXY=", "-e", "HTTPS_PROXY=", "-e", "ALL_PROXY=",
        "-e", "http_proxy=", "-e", "https_proxy=", "-e", "all_proxy=",
    ]


def remove(name):
    try:
        subprocess.run(["docker", "rm", "-f", name], env=ENV, capture_output=True, timeout=12, check=False)
        result = subprocess.run(
            ["docker", "ps", "-a", "--filter", f"name=^/{name}$", "--format", "{{.ID}}"],
            env=ENV, capture_output=True, timeout=8, check=False,
        )
        return result.returncode == 0 and not result.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return False


def bounded_run(command, limit, deadline):
    """Read both streams in memory up to a single hard byte ceiling."""
    out, err = bytearray(), bytearray()
    with subprocess.Popen(command, env=ENV, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            with selectors.DefaultSelector() as fds:
                fds.register(proc.stdout, selectors.EVENT_READ, out)
                fds.register(proc.stderr, selectors.EVENT_READ, err)
                while fds.get_map():
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise TimeoutError("container output deadline")
                    for entry, _ in fds.select(left):
                        chunk = os.read(entry.fd, 16384)
                        if len(chunk) + len(out) + len(err) > limit:
                            raise OutputLimit("container output limit")
                        if chunk:
                            entry.data.extend(chunk)
                        else:
                            fds.unregister(entry.fileobj)
            return proc.wait(max(0, deadline - time.monotonic())), bytes(out), bytes(err)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
