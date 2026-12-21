"""Offline tests for the trusted controller. No request may reach a network."""

import contextlib
import io
import json
import os
from pathlib import Path
import ssl
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import monitor


KEY = "example-only-controller-key"
NODE = "c36053b8-bca9-43bf-a2ff-374f9a7436c0"
TOKEN = "A" * 22
STATE = dict(limit=2**40, day=31, mode="up", nic="ens3")
ROOT = getattr(os, "geteuid", lambda: -1)() == 0


class MonitorTest(unittest.TestCase):
    def setUp(self):
        host = patch.object(monitor, 'HOST', 'monitor.example.invalid')
        host.start()
        self.addCleanup(host.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "client"
        self.registration = self.base / "registration.json"
        self.agent = self.base / "agent.json"
        if os.name != "nt" and not ROOT:
            self.base.mkdir(mode=0o700)
            unlock = patch.object(monitor, "_private_directory", contextlib.nullcontext)
            unlock.start()
            self.addCleanup(unlock.stop)
        transport = patch.object(monitor.http.client, "HTTPSConnection")
        self.transport = transport.start()
        self.addCleanup(transport.stop)
        self.conn = self.transport.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.read.side_effect = self.reply
        self.client = dict(uuid=NODE, token=TOKEN)
        self.calls = []
        self.fault = None

    def reply(self, size):
        args, kwargs = self.conn.request.call_args
        self.assertEqual(("POST", "/api/rpc2"), args)
        self.assertEqual("Bearer " + KEY, kwargs["headers"]["Authorization"])
        self.assertNotIn(KEY, kwargs["body"])
        request = json.loads(kwargs["body"])
        method, params = request["method"], request["params"]
        self.calls.append((method, params))
        if method == self.fault:
            raise TimeoutError(KEY)
        reply = dict(jsonrpc="2.0", id=request["id"])
        if method == "common:getMe":
            reply["result"] = dict(logged_in=True, username="api_key")
        elif method == "admin:addClient":
            self.assertEqual({"name"}, set(params))
            reply["result"] = dict(uuid=NODE, token=TOKEN)
        elif method == "admin:getClient":
            self.assertEqual({"uuid": NODE}, params)
            reply["result"] = self.client
        elif method == "admin:editClient":
            self.assertEqual({"uuid", "traffic_limit", "traffic_limit_type"}, set(params))
            self.assertEqual(NODE, params["uuid"])
            if self.fault != "readback":
                self.client.update(params)
            # 1.6.2 serializes a nil edit result without a result field.
        else:
            self.fail("Unexpected RPC: " + method)
        return json.dumps(reply).encode()

    def run_sync(self, **changes):
        return monitor.sync({**STATE, **changes}, self.base, KEY, "Ferry VPS")

    def test_private_origin_only(self):
        self.assertEqual(monitor.validated_host('https://Panel.example.invalid:9443/'), 'panel.example.invalid:9443')
        for value in ('', None, 'http://panel.example.invalid', 'abc.invalid:99999',
                      'https://test@other.invalid', 'test.invalid?secret', 'test.invalid/path',
                      'test.invalid#fragment', 'test.invalid\\x', 'test.invalid\nOther: test'):
            with self.assertRaises(monitor.MonitorError):
                monitor.configure_host(value)
        monitor.HOST = None
        with self.assertRaises(monitor.MonitorError):
            self.run_sync()
        self.transport.assert_not_called()

    def test_create_sync_and_retry(self):
        self.assertEqual(NODE, self.run_sync())
        self.assertRegex(self.calls[1][1]["name"], r"^Ferry VPS-[0-9a-f]{12}$")
        args, kwargs = self.transport.call_args
        self.assertEqual(("monitor.example.invalid",), args)
        self.assertTrue(kwargs["context"].check_hostname)
        self.assertEqual(ssl.CERT_REQUIRED, kwargs["context"].verify_mode)
        self.assertEqual(json.loads(monitor.agent_payload(self.base)), {
            "endpoint": "https://monitor.example.invalid", "token": TOKEN,
            "month_rotate": 31, "include_nics": "ens3",
            "disable_web_ssh": True, "disable_auto_update": True,
        })
        self.assertEqual(2**40, self.client["traffic_limit"])
        self.assertEqual("up", self.client["traffic_limit_type"])
        self.assertEqual(NODE, self.run_sync())
        self.assertEqual(NODE, self.run_sync(mode="sum", day=7))
        self.assertEqual("sum", self.client["traffic_limit_type"])
        self.assertEqual(7, json.loads(monitor.agent_payload(self.base))["month_rotate"])
        methods = [method for method, _ in self.calls]
        self.assertEqual(1, methods.count("admin:addClient"))
        self.assertEqual(2, methods.count("admin:editClient"))
        for file in self.base.iterdir():
            self.assertNotIn(KEY.encode(), file.read_bytes())
            if os.name == "nt":
                self.assertNotIn(TOKEN.encode(), file.read_bytes())
            if os.name == "posix":
                self.assertEqual(0o600, file.stat().st_mode & 0o777)
        if os.name == "posix":
            self.assertEqual(self.agent.read_bytes(), monitor.agent_payload(self.base))

    def test_lost_creation_response_never_duplicates(self):
        self.fault = "admin:addClient"
        for _ in range(2):
            with self.assertRaisesRegex(monitor.MonitorError, "uncertain") as raised:
                self.run_sync()
            self.assertNotIn(KEY, str(raised.exception))
        self.assertTrue(monitor._load(self.registration)["pending"])
        self.assertEqual(2, len(self.calls))
        self.assertFalse(self.agent.exists())

    def test_failed_update_reuses_uuid(self):
        for fault in ("admin:editClient", "readback"):
            self.fault = fault
            with self.assertRaises(monitor.MonitorError):
                self.run_sync()
            self.assertFalse(self.agent.exists())
        self.fault = None
        self.assertEqual(NODE, self.run_sync())
        self.assertEqual(1, sum(m == "admin:addClient" for m, _ in self.calls))

    def test_identity_mismatch_rejected_before_edit(self):
        self.client["token"] = "B" * 22
        with self.assertRaises(monitor.MonitorError):
            self.run_sync()
        self.assertNotIn("admin:editClient", [m for m, _ in self.calls])
        self.assertFalse(self.agent.exists())

    def test_invalid_settings_never_sent(self):
        for changes in (dict(day=32), dict(day=True), dict(limit=-1), dict(mode="max"),
                        dict(nic="*"), dict(nic="eth0,eth1"), dict(limit=2**53)):
            with self.assertRaises(monitor.MonitorError):
                self.run_sync(**changes)
        self.transport.assert_not_called()

    def test_invalid_credentials_and_arguments(self):
        with patch.object(sys, "argv", ["monitor.py", "sync", KEY]):
            with self.assertRaises(SystemExit) as raised:
                monitor.main()
            self.assertNotIn(KEY, str(raised.exception))
        for key in ("", "short", KEY + "\n", KEY + "\rX-Header"):
            with self.assertRaises(monitor.MonitorError):
                monitor.sync(STATE, self.base, key)
        self.transport.assert_not_called()

    def test_orphan_agent_never_causes_new_registration(self):
        self.base.mkdir(mode=0o700, exist_ok=True)
        monitor._save(self.agent, {"token": TOKEN})
        with self.assertRaises(monitor.MonitorError):
            self.run_sync()
        self.transport.assert_not_called()

    def test_do_not_forward_stale_or_unexpected_fields(self):
        self.run_sync()
        agent = monitor._load(self.agent)
        for change in ({"token": "B" * 22}, {"disable_web_ssh": False},
                       {"disable_auto_update": 1}, {"admin_key": "not-for-the-agent"},
                       {"month_rotate": False}, {"include_nics": "*"}):
            monitor._save(self.agent, {**agent, **change})
            with self.assertRaises(monitor.MonitorError):
                monitor.agent_payload(self.base)

    @unittest.skipUnless(os.name == "nt", "requires Windows DPAPI")
    def test_reject_unprotected_or_corrupt_node_state(self):
        self.run_sync()
        seen = len(self.calls)
        for invalid in (b"{}", self.registration.read_bytes()[:24]):
            self.registration.write_bytes(invalid)
            with self.assertRaises(monitor.MonitorError):
                self.run_sync()
            with self.assertRaises(monitor.MonitorError):
                monitor.agent_payload(self.base)
        self.assertEqual(seen, len(self.calls))

    def test_deny_redirect_or_invalid_responses(self):
        self.response.status = 307
        with self.assertRaises(monitor.MonitorError):
            self.run_sync()
        self.assertEqual(1, self.conn.request.call_count)
        self.response.status = 200
        self.response.read.side_effect = None
        for raw in (b"{}", b"not json", b"a" * 1048577, b'{"id":"wrong", "jsonrpc":"2.0"}',
                    json.dumps({"error": {"message": KEY}}).encode()):
            self.response.read.return_value = raw
            with self.assertRaises(monitor.MonitorError) as raised:
                self.run_sync()
            self.assertNotIn(KEY, str(raised.exception))
        self.assertFalse(self.registration.exists())

    def test_cli_reads_stdin_only(self):
        state = self.base.parent / "state.json"
        state.write_text(json.dumps(STATE), encoding="utf-8")
        log = io.StringIO()
        with patch.object(monitor, "STATE", state), patch.object(monitor, "DIRECTORY", self.base), \
             patch.object(os, "geteuid", return_value=0, create=True), \
             patch.object(sys, "argv", ["monitor.py", "sync"]), \
             patch.object(sys, "stdin", io.StringIO(KEY + "\n")), \
             contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            monitor.main()
        self.assertNotIn(KEY, log.getvalue())
        self.assertNotIn(TOKEN, log.getvalue())
        self.assertTrue(self.agent.exists())

    @unittest.skipUnless(ROOT, "requires root and POSIX")
    def test_reject_unsafe_registration(self):
        self.base.mkdir(mode=0o700)
        self.registration.symlink_to(self.base / "missing")
        with self.assertRaises(monitor.MonitorError):
            self.run_sync()
        self.transport.assert_not_called()


if __name__ == "__main__":
    unittest.main()
