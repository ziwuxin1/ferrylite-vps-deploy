"""Exercise Windows DPAPI and byte-range locking with disposable test data."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
if os.name == "nt":
    import monitor
    import win_secret


@unittest.skipUnless(os.name == "nt", "requires Windows")
class WindowsStorageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.node = Path(temp.name) / "test-client"

    def test_dpapi_roundtrip_binary(self):
        for data in (b"", bytes(range(256)), b"sample" * 1024):
            encoded = win_secret.protect(data)
            self.assertNotEqual(data, encoded)
            self.assertEqual(data, win_secret.unprotect(encoded))
            with self.assertRaises(OSError):
                win_secret.unprotect(encoded[:12])

    def test_admin_key_protected_even_in_temp_file(self):
        key = b"fake-test-controller-key-do-not-use"
        config = self.node / "api-key.json"
        replace = os.replace

        def inspect_before_rename(tmp, path):
            payload = Path(tmp).read_bytes()
            self.assertNotIn(key, payload)
            self.assertIn(key, win_secret.unprotect(payload))
            replace(tmp, path)

        with win_secret.exclusive(self.node):
            with patch.object(os, "replace", side_effect=inspect_before_rename):
                monitor._save(config, {"key": key.decode()})
            self.assertNotIn(key, config.read_bytes())
            self.assertEqual(key, monitor._load(config)["key"].encode())
            before = config.read_bytes()
            with patch.object(win_secret, "protect", side_effect=OSError):
                with self.assertRaises(OSError):
                    monitor._save(config, {"key": "replacement"})
            self.assertEqual(before, config.read_bytes())

    def test_same_client_exclusive_other_clients_independent(self):
        with win_secret.exclusive(self.node):
            with self.assertRaises(OSError):
                with win_secret.exclusive(self.node, timeout=0):
                    self.fail("Reentered an active per-node lock")
            with win_secret.exclusive(self.node.parent / "other", timeout=0):
                pass
        with win_secret.exclusive(self.node, timeout=0):
            pass

    def test_hard_linked_state_is_rejected(self):
        with win_secret.exclusive(self.node):
            (self.node / "agent.json").write_bytes(b"test")
        os.link(self.node / "agent.json", self.node / "second-name")
        with self.assertRaises(OSError):
            with win_secret.exclusive(self.node):
                self.fail("Opened an aliased state file")


if __name__ == "__main__":
    unittest.main()
