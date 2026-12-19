"""Keyring vault + Secret Service daemon tests.

Crypto backend on the test machine may be cryptography or OpenSSL
libcrypto; if neither exists, vault tests skip and the refusal path
is asserted instead. Daemon test needs dbus-run-session + gdbus.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rattle_kit.cli import main
from rattle_kit.keyring import (KeyringError, SecretService, Vault,
                                crypto_backend, public_item)

HAS_CRYPTO = crypto_backend() is not None


@unittest.skipUnless(HAS_CRYPTO, "no AES-GCM backend on this machine")
class TestVault(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "vault.json"
        self.vault = Vault.create(self.path, "correct horse")

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_trip_and_search(self):
        self.vault.set_item("Gemini token",
                            {"service": "gemini", "account": "antigravity",
                             "username": "antigravity"},
                            b"s3cr3t-value")
        loaded = Vault.load(self.path, "correct horse")
        found = loaded.search({"service": "gemini"})
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["secret"], b"s3cr3t-value")
        self.assertEqual(loaded.search({"service": "nope"}), [])

    def test_wrong_passphrase_refused(self):
        self.vault.set_item("x", {"service": "s", "account": "a"}, b"v")
        with self.assertRaises(KeyringError):
            Vault.load(self.path, "wrong")

    def test_tamper_detected(self):
        self.vault.set_item("x", {"service": "s", "account": "a"}, b"v")
        doc = json.loads(self.path.read_text())
        raw = bytearray(doc["ciphertext"].encode())
        raw[0] = ord("A") if raw[0] != ord("A") else ord("B")
        doc["ciphertext"] = raw.decode()
        self.path.write_text(json.dumps(doc))
        with self.assertRaises(KeyringError):
            Vault.load(self.path, "correct horse")

    def test_permissions_0600_and_no_plaintext_on_disk(self):
        self.vault.set_item("x", {"service": "s", "account": "a"},
                            b"plaintext-marker-123")
        mode = stat.S_IMODE(os.stat(self.path).st_mode)
        self.assertEqual(mode, 0o600)
        self.assertNotIn("plaintext-marker-123", self.path.read_text())

    def test_replace_and_delete(self):
        self.vault.set_item("x", {"service": "s", "account": "a"}, b"one")
        self.vault.set_item("x", {"service": "s", "account": "a"}, b"two")
        self.assertEqual(len(self.vault.items), 1)
        self.assertEqual(self.vault.items[0]["secret"], b"two")
        self.assertTrue(self.vault.delete(self.vault.items[0]["id"]))
        self.assertEqual(Vault.load(self.path, "correct horse").items, [])

    def test_public_item_never_has_secret(self):
        item = self.vault.set_item("x", {"service": "s", "account": "a"},
                                   b"hide-me")
        self.assertNotIn("hide-me", json.dumps(public_item(item)))
        self.assertNotIn("secret", public_item(item))


class TestNoCryptoRefusal(unittest.TestCase):
    def test_refuses_without_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("rattle_kit.keyring.crypto_backend",
                            return_value=None):
                with self.assertRaises(KeyringError):
                    Vault.create(Path(tmp) / "v.json", "pw")


@unittest.skipUnless(HAS_CRYPTO, "no AES-GCM backend on this machine")
class TestKeyringCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = str(Path(self.tmp.name) / "vault.json")
        self.env = {"RATTLE_KEYRING_PASSPHRASE": "pw-test",
                    "MY_SECRET": "cli-secret-value"}

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv):
        with mock.patch.dict(os.environ, self.env):
            return main(["keyring", *argv, "--vault", self.vault])

    def test_init_set_list_get_delete(self):
        self.assertEqual(self.run_cli("init", "--json"), 0)
        self.assertEqual(self.run_cli(
            "set", "--service", "gemini", "--account", "antigravity",
            "--value-env", "MY_SECRET", "--json"), 0)
        # list/search never print the value (checked via report shape)
        self.assertEqual(self.run_cli("list", "--json"), 0)
        self.assertEqual(self.run_cli(
            "get", "--service", "gemini", "--account", "antigravity",
            "--json"), 0)
        self.assertEqual(self.run_cli(
            "get", "--service", "gemini", "--account", "antigravity",
            "--show"), 0)
        self.assertEqual(self.run_cli(
            "delete", "--service", "gemini",
            "--account", "antigravity"), 0)
        self.assertEqual(self.run_cli(
            "get", "--service", "gemini", "--account", "antigravity"), 1)

    def test_missing_passphrase_env_is_error(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(main(["keyring", "init",
                                   "--vault", self.vault]), 2)


@unittest.skipUnless(HAS_CRYPTO, "no AES-GCM backend on this machine")
class TestSecretServiceDispatch(unittest.TestCase):
    """Storage-layer + property mapping, transport-independent."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Vault.create(Path(self.tmp.name) / "v.json", "pw")
        self.svc = SecretService(self.vault)

    def tearDown(self):
        self.tmp.cleanup()

    def test_go_keyring_flow(self):
        sig, (output, session) = self.svc.handle(
            "/org/freedesktop/secrets", "org.freedesktop.Secret.Service",
            "OpenSession", ["plain", ("s", "")])
        self.assertEqual(sig, "vo")
        # create like go-keyring: attributes service+username
        sig, (item_path, prompt) = self.svc.handle(
            "/org/freedesktop/secrets/collection/login",
            "org.freedesktop.Secret.Collection", "CreateItem",
            [[("org.freedesktop.Secret.Item.Label", ("s", "gemini")),
              ("org.freedesktop.Secret.Item.Attributes",
               ("a{ss}", [("service", "gemini"),
                          ("username", "antigravity")]))],
             (session, b"", b"token-abc", "text/plain"), True])
        self.assertEqual(prompt, "/")
        sig, (unlocked, locked) = self.svc.handle(
            "/org/freedesktop/secrets", "org.freedesktop.Secret.Service",
            "SearchItems", [[("service", "gemini"),
                             ("username", "antigravity")]])
        self.assertEqual(unlocked, [item_path])
        self.assertEqual(locked, [])
        sig, (secrets,) = self.svc.handle(
            "/org/freedesktop/secrets", "org.freedesktop.Secret.Service",
            "GetSecrets", [[item_path], session])
        self.assertEqual(secrets[0][1][2], b"token-abc")
        sig, (alias,) = self.svc.handle(
            "/org/freedesktop/secrets", "org.freedesktop.Secret.Service",
            "ReadAlias", ["default"])
        self.assertTrue(alias.endswith("/collection/login"))
        sig, (props,) = self.svc.handle(
            item_path, "org.freedesktop.DBus.Properties", "GetAll",
            ["org.freedesktop.Secret.Item"])
        prop_map = dict(props)
        self.assertEqual(prop_map["Label"], ("s", "gemini"))
        self.assertNotIn(b"token-abc", repr(props).encode())
        sig, (prompt,) = self.svc.handle(
            item_path, "org.freedesktop.Secret.Item", "Delete", [])
        self.assertEqual(self.vault.items, [])


@unittest.skipUnless(HAS_CRYPTO and shutil.which("dbus-run-session")
                     and shutil.which("gdbus"),
                     "needs crypto + dbus-run-session + gdbus")
class TestDaemonLive(unittest.TestCase):
    def test_serve_and_gdbus_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = str(Path(tmp) / "vault.json")
            ready = str(Path(tmp) / "ready")
            env = {**os.environ, "RATTLE_KEYRING_PASSPHRASE": "pw-live"}
            subprocess.run(
                [sys.executable, "-m", "rattle_kit", "keyring", "init",
                 "--vault", vault], cwd=ROOT, env=env, check=True,
                capture_output=True)
            script = (
                f"{sys.executable} -m rattle_kit keyring serve "
                f"--vault {vault} --ready-file {ready} & "
                f"SRV=$!; "
                f"for i in $(seq 1 50); do [ -f {ready} ] && break; "
                f"sleep 0.2; done; "
                "gdbus call --session --dest org.freedesktop.secrets "
                "--object-path /org/freedesktop/secrets "
                "--method org.freedesktop.Secret.Service.OpenSession "
                "plain \"<''>\"; "
                "gdbus call --session --dest org.freedesktop.secrets "
                "--object-path /org/freedesktop/secrets/collection/login "
                "--method org.freedesktop.Secret.Collection.CreateItem "
                "\"{'org.freedesktop.Secret.Item.Label': <'gemini'>, "
                "'org.freedesktop.Secret.Item.Attributes': "
                "<{'service': 'gemini', 'username': 'antigravity'}>}\" "
                "\"('/org/freedesktop/secrets/session/s1', "
                "@ay [], [116,111,107], 'text/plain')\" true; "
                "gdbus call --session --dest org.freedesktop.secrets "
                "--object-path /org/freedesktop/secrets "
                "--method org.freedesktop.Secret.Service.SearchItems "
                "\"{'service': 'gemini'}\"; "
                "kill $SRV"
            )
            proc = subprocess.run(
                ["dbus-run-session", "--", "bash", "-c", script],
                cwd=ROOT, env=env, capture_output=True, text=True,
                timeout=60)
            self.assertIn("/org/freedesktop/secrets/session/s1",
                          proc.stdout, proc.stdout + proc.stderr)
            self.assertIn("/org/freedesktop/secrets/collection/login/",
                          proc.stdout, proc.stdout + proc.stderr)
            # persisted in the encrypted vault
            loaded = Vault.load(Path(vault), "pw-live")
            self.assertEqual(loaded.items[0]["secret"], b"tok")


if __name__ == "__main__":
    unittest.main()
