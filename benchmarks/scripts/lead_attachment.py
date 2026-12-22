"""Exercise OpenChamber's explicit skill attachment path on a disposable OpenCode server."""

import base64
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import re
import secrets
import select
import subprocess


@contextmanager
def private_api(exe, work, env):
    # Same private lease as `opencode run --standalone`, kept across prompt and wait.
    password = secrets.token_urlsafe(32)
    auth = base64.b64encode(f"opencode:{password}".encode()).decode()
    with subprocess.Popen([exe, "serve", "--stdio", "--hostname", "127.0.0.1", "--port", "0"],
                          cwd=work, env=dict(env, OPENCODE_PASSWORD=password), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            if not select.select([proc.stdout], [], [], 20)[0]:
                raise ValueError("server startup")
            ready = json.loads(proc.stdout.readline())
            endpoint = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})/?", ready["url"])
            if not endpoint or not 0 < int(endpoint[1]) <= 65535:
                raise ValueError("unexpected server address")

            def api(path, data=None):
                with closing(HTTPConnection("127.0.0.1", int(endpoint[1]), timeout=150)) as conn:
                    conn.request("POST" if data is not None else "GET", "/api/" + path,
                                 json.dumps(data) if data is not None else None,
                                 {"Authorization": "Basic " + auth, "Content-Type": "application/json"})
                    response = conn.getresponse()
                    raw = response.read()
                    if response.status not in (200, 204):
                        raise ValueError("session request")
                    return json.loads(raw)["data"] if raw else None

            yield api
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()


def receipts(history, messages, skill, body):
    """Require one persisted attachment at kickoff and none on subsequent turns."""
    history = list(reversed(history))  # session.message returns newest first
    users = [msg for msg in history if msg["type"] == "user"]
    if [u["text"] for u in users] != messages:
        raise ValueError("message count or content")
    answers, loads = [], []
    for i, user in enumerate(users):
        attached = user.get("skills", [])
        if skill and i == 0:
            if (len(attached) != 1 or attached[0]["id"] != skill
                    or attached[0]["text"].count(body) != 1):
                raise ValueError("missing, duplicate or stale attachment")
        elif attached:
            raise ValueError("unexpected attachment")
    for msg in history:
        if msg["type"] == "assistant":
            for part in msg["content"]:
                if part["type"] == "tool" and part["name"] == "skill":
                    if part["state"]["status"] == "completed":
                        loads.append(part["state"]["input"]["id"])
            if msg.get("finish") == "stop":
                answers.append("".join(p["text"] for p in msg["content"] if p["type"] == "text"))
    if len(answers) != len(users) or not all(a.strip() for a in answers):
        raise ValueError("incomplete response")
    return answers, loads


def native_turns(exe, work, env, model, provider, messages, installed, attach, body):
    with private_api(exe, work, env) as api:
        sid = api("session", {"agent": "build",
                              "model": {"id": model, "providerID": provider, "variant": "high"}})["id"]
        for i, text in enumerate(messages):
            payload = {"text": text}
            if i == 0 and attach:
                payload["skills"] = [{"id": attach}]
            api(f"session/{sid}/prompt", payload)
            api(f"experimental/session/{sid}/wait", {})
        if installed:
            entries = [s for s in api("skill") if s["id"] == installed]
            if len(entries) != 1 or entries[0]["autoinvoke"] is not False:
                raise ValueError("manual skill registration")
        return receipts(api(f"session/{sid}/message"), messages, attach, body)
