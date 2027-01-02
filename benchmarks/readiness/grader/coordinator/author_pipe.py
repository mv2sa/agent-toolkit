"""Runs inside the author-only namespace. The committed generator is supplied separately."""
import json
import os
import secrets
import sys


class SinkFailure(ValueError):
    pass


def sink(fd, count):
    stream = os.fdopen(fd, "wb")
    size = 0

    def emit(obj):
        nonlocal count, size
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()+b"\n"
        size += len(line)
        if count < 1 or size > 16 << 20:
            raise SinkFailure("bound")
        count -= 1
        stream.write(line)

    def finish():
        if count:
            raise SinkFailure("missing")
        stream.close()
    return emit, finish


def main():
    import generator
    ports = json.loads(sys.argv[1])
    sinks = [sink(ports[name], n) for name, n in (("traces", 24), ("refs", 24), ("controls", 12))]
    if generator.generate(secrets.token_bytes(32), *(emit for emit, _ in sinks)) is not None:
        raise SinkFailure("return")
    for _, finish in sinks:
        finish()


if __name__ == "__main__":
    try:
        main()
    except SinkFailure:
        sys.exit(82)
    except Exception:
        sys.exit(83)
