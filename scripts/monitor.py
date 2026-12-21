#!/usr/bin/env python3
"""Register a fresh Komari 1.6.2 node from a trusted controller only."""

import contextlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import sys
import tempfile

HOST = "monitor.ferrylite.cc"
STATE = Path("/var/lib/ferrylite-quota/state.json")
DIRECTORY = Path("/etc/ferrylite-monitor")
PENDING = ("Registration outcome uncertain. Check registration.json and Komari "
           "manually before retrying. No additional node will be created.")


class MonitorError(Exception):
    """Safe to display. Never include response data or credentials."""


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise MonitorError("Ambiguous Komari response.")
    return result


def _rpc(key, method, params):
    request_id = secrets.token_hex(12)
    body = json.dumps(dict(jsonrpc="2.0", method=method, id=request_id, params=params))
    # Direct TLS with certificate and hostname verification, no redirects or proxies.
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_default_certs()
    with contextlib.closing(http.client.HTTPSConnection(HOST, timeout=15, context=tls)) as conn:
        conn.request("POST", "/api/rpc2", body=body, headers={
            "Authorization": "Bearer " + key, "Content-Type": "application/json",
        })
        response = conn.getresponse()
        if response.status != 200:
            raise MonitorError("Komari HTTP request failed.")
        raw = response.read(1048577)
        if len(raw) > 1048576:
            raise MonitorError("Oversized Komari response.")
    reply = json.loads(raw, object_pairs_hook=_unique_fields)
    if (not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0"
            or reply.get("id") != request_id or "error" in reply):
        raise MonitorError("Invalid or rejected Komari RPC response.")
    result = reply.get("result")
    # Komari 1.6.2 omits result for nil returns (Go omitempty).
    if method == "admin:editClient":
        if result is not None or not reply.keys() <= {"id", "jsonrpc", "result"}:
            raise MonitorError("Unexpected Komari update response.")
    elif not isinstance(result, dict):
        raise MonitorError("Missing Komari response data.")
    return result


def _save(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        if os.name == "posix":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextlib.contextmanager
def _private_directory(directory):
    """The controller supplies a dedicated directory in a trusted parent."""
    import fcntl
    directory.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
            raise MonitorError("Monitor directory must be root-owned and mode 0700.")
        fcntl.flock(fd, fcntl.LOCK_EX)
        for name in ("registration.json", "agent.json"):
            try:
                current = (directory / name).lstat()
            except FileNotFoundError:
                continue
            if (not stat.S_ISREG(current.st_mode) or current.st_uid != 0
                    or stat.S_IMODE(current.st_mode) != 0o600 or current.st_nlink != 1):
                raise MonitorError("Unsafe monitor state file.")
        yield
    finally:
        os.close(fd)


def _valid_registration(record, key):
    if not isinstance(record, dict):
        return False
    token = record.get("token")
    node = record.get("uuid")
    return (isinstance(node, str)
            and re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", node)
            and isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9]{22}", token)
            and key not in token and key not in node)


def _register(path, key, prefix):
    if path.exists():
        record = json.loads(path.read_bytes())
        if isinstance(record, dict) and record.get("pending"):
            raise MonitorError(PENDING)
        if not _valid_registration(record, key):
            raise MonitorError("Invalid registration. Refusing to create another node.")
        return record
    if path.with_name("agent.json").exists():
        raise MonitorError("Missing registration for existing agent. Check manually.")
    me = _rpc(key, "common:getMe", {})
    if me.get("logged_in") is not True or me.get("username") != "api_key":
        raise MonitorError("Komari API authentication failed.")
    name = prefix + "-" + secrets.token_hex(6)
    # The server does not support idempotency keys. A lost create response must
    # never lead to a second POST or to adopting other clients by name or IP.
    _save(path, {"pending": True, "name": name})
    try:
        result = _rpc(key, "admin:addClient", {"name": name})
        if not _valid_registration(result, key):
            raise MonitorError(PENDING)
        record = {"name": name, "uuid": result["uuid"], "token": result["token"]}
        _save(path, record)
    except (ValueError, OSError, http.client.HTTPException, MonitorError, RecursionError):
        raise MonitorError(PENDING) from None
    return record


def _verify(key, record):
    client = _rpc(key, "admin:getClient", {"uuid": record["uuid"]})
    if client.get("uuid") != record["uuid"] or client.get("token") != record["token"]:
        raise MonitorError("Registration mismatch. Check Komari manually.")
    return client


def sync(state, directory, key, prefix="Ferry"):
    """Return UUID. Use a different private directory per VPS, never per name."""
    try:
        limit, day, mode, nic = (state[k] for k in ("limit", "day", "mode", "nic"))
        if (type(limit) is not int or not 10**6 <= limit < 2**53
                or type(day) is not int or not 1 <= day <= 31 or mode not in ("sum", "up")
                or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,14}", nic)
                or not re.fullmatch(r"[\w. -]{1,64}", prefix) or not prefix.strip()):
            raise MonitorError("Invalid quota, network interface, or client prefix.")
        if not re.fullmatch(r"[!-~]{12,4096}", key) or key in prefix or key in nic:
            raise MonitorError("Invalid Komari API credentials.")
        directory = Path(directory)
        if not directory.is_absolute():
            raise MonitorError("An absolute per-node directory is required.")
        with _private_directory(directory):
            record = _register(directory / "registration.json", key, prefix)
            client = _verify(key, record)
            quota = {"traffic_limit": limit, "traffic_limit_type": mode}
            if any(client.get(k) != v for k, v in quota.items()):
                _rpc(key, "admin:editClient", {"uuid": record["uuid"], **quota})
                client = _verify(key, record)
            if (type(client.get("traffic_limit")) is not int
                    or any(client.get(k) != v for k, v in quota.items())):
                raise MonitorError("Komari quota readback mismatch.")
            _save(directory / "agent.json", {
                "endpoint": "https://" + HOST, "token": record["token"],
                "month_rotate": day, "include_nics": nic,
                "disable_web_ssh": True, "disable_auto_update": True,
            })
            return record["uuid"]
    except (KeyError, TypeError, ValueError, OSError, http.client.HTTPException, RecursionError):
        raise MonitorError("Monitor state or communication error. Check and retry.") from None


def main():
    # Never echo unexpected arguments, even if a caller makes a mistake.
    args = sys.argv[1:]
    if args != ["sync"] and not (len(args) == 3 and args[:2] == ["sync", "--prefix"]):
        sys.exit("Usage: monitor.py sync [--prefix NAME] (API key on stdin)")
    if getattr(os, "geteuid", lambda: -1)() != 0 or sys.stdin.isatty():
        sys.exit("Run on the trusted controller as root with the API key on stdin.")
    try:
        state = json.loads(STATE.read_bytes())
        sync(state, DIRECTORY, sys.stdin.readline(4098).rstrip("\r\n"),
             args[2] if len(args) == 3 else "Ferry")
    except (OSError, ValueError, RecursionError):
        sys.exit("Cannot read quota state or credentials.")
    except MonitorError as exc:
        sys.exit(str(exc))
    print("Komari quota verified and agent configuration ready.")


if __name__ == "__main__":
    main()
