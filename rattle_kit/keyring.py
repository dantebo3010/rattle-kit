"""rattle-kit keyring: our own encrypted vault + Secret Service daemon.

Why: headless Linux has no org.freedesktop.secrets provider unless
gnome-keyring is installed, and apt packages vanish when a VM is
replaced. Tools like Antigravity CLI (go-keyring) then cannot persist
OAuth tokens. This module is the replacement, in two layers:

1. Vault: one encrypted file, AES-256-GCM (AEAD, tamper-evident),
   key from PBKDF2-HMAC-SHA256. Crypto comes from a real library:
   the ``cryptography`` package if installed, else OpenSSL libcrypto
   via ctypes. If neither exists we refuse to store secrets rather
   than invent cryptography. Passphrases come from the environment,
   never argv. Vault file is 0600, writes are atomic.

2. Daemon: ``keyring serve`` speaks enough of the freedesktop Secret
   Service D-Bus API for go-keyring-style clients (OpenSession plain,
   SearchItems, CreateItem, GetSecrets, Delete, ReadAlias, Lock/
   Unlock, Properties, Introspect) over a pure-Python D-Bus wire
   protocol implementation, because dbus-python is also often absent.
   The default collection is prompt-less and unlocked once the vault
   passphrase is supplied via environment at startup.

Honest limits: plain session algorithm only (no DH transport
encryption; the bus is a local unix socket, same trust boundary as
gnome-keyring's plain mode). Anyone who can read the vault file and
guess the passphrase gets the secrets; PBKDF2 slows guessing, it does
not stop a weak passphrase. This is a local developer keyring, not an
HSM and not audited.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets as _secrets
import time
import uuid
from pathlib import Path

FORMAT = "rattle-keyring-vault"
FORMAT_VERSION = 1
PBKDF2_ITERATIONS = 600_000
DEFAULT_VAULT = "~/.local/share/rattle-kit/keyring-vault.json"
SERVICE_NAME = "org.freedesktop.secrets"
SERVICE_PATH = "/org/freedesktop/secrets"
COLLECTION_PATH = "/org/freedesktop/secrets/collection/login"
ALIAS_DEFAULT_PATH = "/org/freedesktop/secrets/aliases/default"


class KeyringError(Exception):
    """User-facing keyring failure with a fix hint."""

    def __init__(self, message: str, fix: str = ""):
        super().__init__(message)
        self.fix = fix


# ---------------------------------------------------------------- crypto

def _aes_gcm_cryptography(key: bytes, nonce: bytes, data: bytes,
                          aad: bytes, tag: bytes | None):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    aes = AESGCM(key)
    if tag is None:  # encrypt -> (ciphertext, tag)
        out = aes.encrypt(nonce, data, aad)
        return out[:-16], out[-16:]
    return aes.decrypt(nonce, data + tag, aad)


def _aes_gcm_libcrypto(key: bytes, nonce: bytes, data: bytes,
                       aad: bytes, tag: bytes | None):
    """AES-256-GCM via OpenSSL EVP through ctypes (stdlib only)."""
    import ctypes
    import ctypes.util

    libname = ctypes.util.find_library("crypto") or "libcrypto.so.3"
    lib = ctypes.CDLL(libname)
    vp, ip = ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)
    lib.EVP_CIPHER_CTX_new.restype = vp
    lib.EVP_CIPHER_CTX_new.argtypes = []
    lib.EVP_aes_256_gcm.restype = vp
    lib.EVP_aes_256_gcm.argtypes = []
    lib.EVP_CIPHER_CTX_free.argtypes = [vp]
    lib.EVP_CIPHER_CTX_ctrl.argtypes = [vp, ctypes.c_int, ctypes.c_int, vp]
    for name in ("EVP_EncryptInit_ex", "EVP_DecryptInit_ex"):
        getattr(lib, name).argtypes = [vp, vp, vp, vp, vp]
    for name in ("EVP_EncryptUpdate", "EVP_DecryptUpdate"):
        getattr(lib, name).argtypes = [vp, vp, ip, vp, ctypes.c_int]
    for name in ("EVP_EncryptFinal_ex", "EVP_DecryptFinal_ex"):
        getattr(lib, name).argtypes = [vp, vp, ip]
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise KeyringError("libcrypto EVP_CIPHER_CTX_new failed")
    try:
        encrypt = tag is None
        init = lib.EVP_EncryptInit_ex if encrypt else lib.EVP_DecryptInit_ex
        update = lib.EVP_EncryptUpdate if encrypt else lib.EVP_DecryptUpdate
        final = lib.EVP_EncryptFinal_ex if encrypt else lib.EVP_DecryptFinal_ex
        if init(ctx, lib.EVP_aes_256_gcm(), None, None, None) != 1:
            raise KeyringError("libcrypto cipher init failed")
        # EVP_CTRL_GCM_SET_IVLEN = 0x9
        if lib.EVP_CIPHER_CTX_ctrl(ctx, 0x9, len(nonce), None) != 1:
            raise KeyringError("libcrypto IV length set failed")
        if init(ctx, None, None, key, nonce) != 1:
            raise KeyringError("libcrypto key/IV init failed")
        out = ctypes.create_string_buffer(len(data) + 16)
        out_len = ctypes.c_int(0)
        if aad:
            if update(ctx, None, ctypes.byref(out_len), aad, len(aad)) != 1:
                raise KeyringError("libcrypto AAD failed")
        if update(ctx, out, ctypes.byref(out_len), data, len(data)) != 1:
            raise KeyringError("libcrypto cipher update failed")
        total = out_len.value
        if not encrypt:
            # EVP_CTRL_GCM_SET_TAG = 0x11
            if lib.EVP_CIPHER_CTX_ctrl(ctx, 0x11, 16, tag) != 1:
                raise KeyringError("libcrypto tag set failed")
        tail_len = ctypes.c_int(0)
        rc = final(ctx, ctypes.byref(out, total), ctypes.byref(tail_len))
        if rc != 1:
            raise KeyringError(
                "decryption failed: wrong passphrase or tampered vault",
                fix="check the passphrase environment variable; "
                    "if it is right, the vault file was modified")
        total += tail_len.value
        if encrypt:
            tag_buf = ctypes.create_string_buffer(16)
            # EVP_CTRL_GCM_GET_TAG = 0x10
            if lib.EVP_CIPHER_CTX_ctrl(ctx, 0x10, 16, tag_buf) != 1:
                raise KeyringError("libcrypto tag get failed")
            return out.raw[:total], tag_buf.raw
        return out.raw[:total]
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)


def crypto_backend() -> str | None:
    try:
        import cryptography  # noqa: F401
        return "cryptography"
    except ImportError:
        pass
    try:
        import ctypes
        import ctypes.util
        ctypes.CDLL(ctypes.util.find_library("crypto") or "libcrypto.so.3")
        return "openssl-libcrypto"
    except OSError:
        return None


def _aes_gcm(key, nonce, data, aad, tag):
    backend = crypto_backend()
    if backend == "cryptography":
        try:
            return _aes_gcm_cryptography(key, nonce, data, aad, tag)
        except Exception as exc:  # InvalidTag etc.
            raise KeyringError(
                "decryption failed: wrong passphrase or tampered vault",
                fix="check the passphrase environment variable") from exc
    if backend == "openssl-libcrypto":
        return _aes_gcm_libcrypto(key, nonce, data, aad, tag)
    raise KeyringError(
        "no AES-GCM library available (neither the cryptography "
        "package nor OpenSSL libcrypto); refusing to store secrets "
        "with invented cryptography",
        fix="pip install cryptography, or install openssl/libssl")


def _derive_key(passphrase: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, iterations, dklen=32)


# ------------------------------------------------------------------ vault

def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


class Vault:
    """Encrypted item store. Items: dicts with id, label, attributes
    (str->str, includes service/account when set via CLI), secret
    (bytes, in memory only), created, modified (unix seconds)."""

    def __init__(self, path: Path, passphrase: str):
        self.path = Path(path).expanduser()
        self._passphrase = passphrase
        self.items: list[dict] = []
        self._salt = _secrets.token_bytes(16)
        self._iterations = PBKDF2_ITERATIONS

    # -- persistence -------------------------------------------------
    @classmethod
    def create(cls, path: Path, passphrase: str, force: bool = False) -> "Vault":
        vault = cls(path, passphrase)
        if vault.path.exists() and not force:
            raise KeyringError(f"vault already exists: {vault.path}",
                               fix="pass --force to replace it "
                                   "(existing secrets are lost)")
        if crypto_backend() is None:
            _aes_gcm(b"\0" * 32, b"\0" * 12, b"", b"", None)  # raises
        vault.save()
        return vault

    @classmethod
    def load(cls, path: Path, passphrase: str) -> "Vault":
        vault = cls(path, passphrase)
        if not vault.path.exists():
            raise KeyringError(f"no vault at {vault.path}",
                               fix="rattle-kit keyring init")
        try:
            doc = json.loads(vault.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise KeyringError(f"vault unreadable: {exc}") from exc
        if doc.get("format") != FORMAT:
            raise KeyringError("not a rattle-keyring vault file")
        try:
            vault._salt = _unb64(doc["kdf"]["salt"])
            vault._iterations = int(doc["kdf"]["iterations"])
            nonce = _unb64(doc["nonce"])
            ciphertext = _unb64(doc["ciphertext"])
            tag = _unb64(doc["tag"])
        except (KeyError, ValueError, TypeError) as exc:
            raise KeyringError(f"vault file malformed: {exc}") from exc
        key = _derive_key(passphrase, vault._salt, vault._iterations)
        aad = f"{FORMAT}:{FORMAT_VERSION}".encode()
        plaintext = _aes_gcm(key, nonce, ciphertext, aad, tag)
        try:
            payload = json.loads(plaintext.decode("utf-8"))
            vault.items = [
                {**item, "secret": _unb64(item["secret"])}
                for item in payload["items"]
            ]
        except (ValueError, KeyError, TypeError) as exc:
            raise KeyringError(f"vault payload malformed: {exc}") from exc
        return vault

    def save(self) -> None:
        payload = {"items": [
            {**item, "secret": _b64(item["secret"])} for item in self.items
        ]}
        plaintext = json.dumps(payload, sort_keys=True).encode("utf-8")
        key = _derive_key(self._passphrase, self._salt, self._iterations)
        nonce = _secrets.token_bytes(12)
        aad = f"{FORMAT}:{FORMAT_VERSION}".encode()
        ciphertext, tag = _aes_gcm(key, nonce, plaintext, aad, None)
        doc = {
            "format": FORMAT,
            "version": FORMAT_VERSION,
            "cipher": "AES-256-GCM",
            "backend": crypto_backend(),
            "kdf": {"name": "PBKDF2-HMAC-SHA256",
                    "iterations": self._iterations,
                    "salt": _b64(self._salt)},
            "nonce": _b64(nonce),
            "ciphertext": _b64(ciphertext),
            "tag": _b64(tag),
        }
        parent = self.path.parent
        parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(parent, 0o700)
        except OSError:
            pass
        tmp = parent / (self.path.name + f".tmp{os.getpid()}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, (json.dumps(doc, indent=2) + "\n").encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, self.path)
        os.chmod(self.path, 0o600)

    # -- items ---------------------------------------------------------
    def search(self, attributes: dict[str, str]) -> list[dict]:
        return [item for item in self.items
                if all(item["attributes"].get(k) == v
                       for k, v in attributes.items())]

    def set_item(self, label: str, attributes: dict[str, str],
                 secret: bytes, replace: bool = True) -> dict:
        now = int(time.time())
        if replace:
            existing = self.search(attributes)
            if existing:
                item = existing[0]
                item.update(label=label, secret=secret, modified=now)
                self.save()
                return item
        item = {
            "id": uuid.uuid4().hex,
            "label": label,
            "attributes": dict(attributes),
            "secret": secret,
            "created": now,
            "modified": now,
        }
        self.items.append(item)
        self.save()
        return item

    def delete(self, item_id: str) -> bool:
        before = len(self.items)
        self.items = [i for i in self.items if i["id"] != item_id]
        if len(self.items) != before:
            self.save()
            return True
        return False

    def get(self, item_id: str) -> dict | None:
        for item in self.items:
            if item["id"] == item_id:
                return item
        return None


def public_item(item: dict) -> dict:
    """Metadata only; never includes the secret value."""
    return {
        "id": item["id"],
        "label": item["label"],
        "service": item["attributes"].get("service", ""),
        "account": item["attributes"].get("account",
                                        item["attributes"].get("username", "")),
        "attributes": dict(item["attributes"]),
        "created": item["created"],
        "modified": item["modified"],
    }


# ------------------------------------------------- D-Bus wire protocol
# Minimal pure-Python D-Bus client-connection-as-service: enough
# marshaling to serve org.freedesktop.secrets on the session bus
# without dbus-python. Little-endian only (we choose it in the header).

import socket
import struct as _struct

_ALIGN = {"y": 1, "g": 1, "v": 1, "b": 4, "n": 2, "q": 2, "i": 4,
          "u": 4, "h": 4, "x": 8, "t": 8, "d": 8, "s": 4, "o": 4,
          "a": 4, "(": 8, "{": 8}


def _split_sig(sig: str) -> list[str]:
    parts, i = [], 0
    while i < len(sig):
        start = i
        if sig[i] == "a":
            i += 1
            i = _sig_end(sig, i)
        else:
            i = _sig_end(sig, i)
        parts.append(sig[start:i])
    return parts


def _sig_end(sig: str, i: int) -> int:
    if sig[i] in "({":
        close = ")" if sig[i] == "(" else "}"
        depth = 0
        while i < len(sig):
            if sig[i] in "({":
                depth += 1
            elif sig[i] in ")}":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        raise ValueError(f"unbalanced signature {sig!r}")
    if sig[i] == "a":
        return _sig_end(sig, i + 1)
    return i + 1


class _Writer:
    def __init__(self):
        self.buf = bytearray()

    def align(self, n: int):
        pad = (-len(self.buf)) % n
        self.buf += b"\0" * pad

    def write(self, sig: str, value):
        head = sig[0]
        self.align(_ALIGN[head])
        if head == "y":
            self.buf.append(value & 0xFF)
        elif head == "b":
            self.buf += _struct.pack("<I", 1 if value else 0)
        elif head == "n":
            self.buf += _struct.pack("<h", value)
        elif head == "q":
            self.buf += _struct.pack("<H", value)
        elif head == "i":
            self.buf += _struct.pack("<i", value)
        elif head in "uh":
            self.buf += _struct.pack("<I", value)
        elif head == "x":
            self.buf += _struct.pack("<q", value)
        elif head == "t":
            self.buf += _struct.pack("<Q", value)
        elif head == "d":
            self.buf += _struct.pack("<d", value)
        elif head in "so":
            raw = str(value).encode("utf-8")
            self.buf += _struct.pack("<I", len(raw)) + raw + b"\0"
        elif head == "g":
            raw = str(value).encode("ascii")
            self.buf.append(len(raw))
            self.buf += raw + b"\0"
        elif head == "v":
            vsig, vvalue = value
            self.write("g", vsig)
            self.write(vsig, vvalue)
        elif head == "a":
            elem = sig[1:]
            # length placeholder, then align to element, then elements
            len_pos = len(self.buf)
            self.buf += b"\0\0\0\0"
            self.align(_ALIGN[elem[0]])
            start = len(self.buf)
            if elem == "y" and isinstance(value, (bytes, bytearray)):
                self.buf += bytes(value)
            else:
                for entry in value:
                    self.write(elem, entry)
            _struct.pack_into("<I", self.buf, len_pos, len(self.buf) - start)
        elif head in "({":
            inner = sig[1:-1]
            for part, entry in zip(_split_sig(inner), value):
                self.write(part, entry)
        else:
            raise ValueError(f"unsupported signature {sig!r}")


class _Reader:
    def __init__(self, data: bytes, offset: int = 0):
        self.data = data
        self.pos = offset

    def align(self, n: int):
        self.pos += (-self.pos) % n

    def read(self, sig: str):
        head = sig[0]
        self.align(_ALIGN[head])
        data, pos = self.data, self.pos
        if head == "y":
            self.pos += 1
            return data[pos]
        if head == "b":
            self.pos += 4
            return bool(_struct.unpack_from("<I", data, pos)[0])
        fmt = {"n": "<h", "q": "<H", "i": "<i", "u": "<I", "h": "<I",
               "x": "<q", "t": "<Q", "d": "<d"}.get(head)
        if fmt:
            size = _struct.calcsize(fmt)
            self.pos += size
            return _struct.unpack_from(fmt, data, pos)[0]
        if head in "so":
            length = _struct.unpack_from("<I", data, pos)[0]
            self.pos += 4 + length + 1
            return data[pos + 4:pos + 4 + length].decode("utf-8")
        if head == "g":
            length = data[pos]
            self.pos += 1 + length + 1
            return data[pos + 1:pos + 1 + length].decode("ascii")
        if head == "v":
            vsig = self.read("g")
            return (vsig, self.read(vsig))
        if head == "a":
            elem = sig[1:]
            length = _struct.unpack_from("<I", data, pos)[0]
            self.pos += 4
            self.align(_ALIGN[elem[0]])
            end = self.pos + length
            if elem == "y":
                raw = bytes(data[self.pos:end])
                self.pos = end
                return raw
            out = []
            while self.pos < end:
                out.append(self.read(elem))
            return out
        if head in "({":
            return tuple(self.read(part)
                         for part in _split_sig(sig[1:-1]))
        raise ValueError(f"unsupported signature {sig!r}")


def _marshal(sig: str, values) -> bytes:
    writer = _Writer()
    for part, value in zip(_split_sig(sig), values):
        writer.write(part, value)
    return bytes(writer.buf)


def _unmarshal(sig: str, data: bytes, offset: int = 0):
    reader = _Reader(data, offset)
    return [reader.read(part) for part in _split_sig(sig)]


_MSG_CALL, _MSG_RETURN, _MSG_ERROR, _MSG_SIGNAL = 1, 2, 3, 4
_HDR_PATH, _HDR_INTERFACE, _HDR_MEMBER, _HDR_ERROR = 1, 2, 3, 4
_HDR_REPLY_SERIAL, _HDR_DEST, _HDR_SENDER, _HDR_SIG = 5, 6, 7, 8


def _build_message(msg_type: int, serial: int, fields: list,
                   sig: str, values) -> bytes:
    body = _marshal(sig, values) if sig else b""
    header_fields = []
    for code, fsig, value in fields:
        header_fields.append((code, (fsig, value)))
    if sig:
        header_fields.append((_HDR_SIG, ("g", sig)))
    writer = _Writer()
    writer.buf += b"l" + bytes([msg_type, 0, 1])
    writer.buf += _struct.pack("<II", len(body), serial)
    writer.write("a(yv)", header_fields)
    writer.align(8)
    return bytes(writer.buf) + body


def _parse_message(data: bytes):
    """Return (msg, consumed) or (None, 0) if incomplete."""
    if len(data) < 16:
        return None, 0
    if data[0:1] != b"l":
        raise KeyringError("big-endian D-Bus peer not supported")
    msg_type = data[1]
    body_len, serial = _struct.unpack_from("<II", data, 4)
    reader = _Reader(data, 12)
    fields = reader.read("a(yv)")
    reader.align(8)
    total = reader.pos + body_len
    if len(data) < total:
        return None, 0
    header = {code: value for code, (fsig, value) in fields}
    sig = header.get(_HDR_SIG, "")
    body = _unmarshal(sig, data, reader.pos) if sig else []
    return {"type": msg_type, "serial": serial, "header": header,
            "sig": sig, "body": body}, total


def _bus_address() -> str:
    address = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    if not address:
        raise KeyringError(
            "DBUS_SESSION_BUS_ADDRESS is not set; no session bus",
            fix="run under dbus-run-session, or start dbus-daemon "
                "--session and export DBUS_SESSION_BUS_ADDRESS")
    return address.split(";")[0]


def _connect_bus() -> socket.socket:
    address = _bus_address()
    if not address.startswith("unix:"):
        raise KeyringError(f"unsupported bus address {address!r}",
                           fix="only unix: session bus addresses work")
    params = dict(part.split("=", 1) for part in
                  address[len("unix:"):].split(",") if "=" in part)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    if "path" in params:
        sock.connect(params["path"])
    elif "abstract" in params:
        sock.connect("\0" + params["abstract"])
    else:
        raise KeyringError(f"no path in bus address {address!r}")
    # AUTH EXTERNAL with hex-encoded uid, then BEGIN.
    uid_hex = str(os.getuid()).encode().hex()
    sock.sendall(b"\0AUTH EXTERNAL " + uid_hex.encode() + b"\r\n")
    reply = b""
    while b"\r\n" not in reply:
        chunk = sock.recv(4096)
        if not chunk:
            raise KeyringError("session bus closed during AUTH")
        reply += chunk
    if not reply.startswith(b"OK "):
        raise KeyringError(f"session bus AUTH refused: {reply!r}")
    sock.sendall(b"BEGIN\r\n")
    return sock


# ---------------------------------------------------- Secret Service API

def item_path(item: dict) -> str:
    return f"{COLLECTION_PATH}/{item['id']}"


def property_map(vault: Vault, path: str) -> dict | None:
    """org.freedesktop.DBus.Properties values per object path.
    Returns {interface: {name: (sig, value)}} or None if unknown."""
    if path == SERVICE_PATH:
        return {"org.freedesktop.Secret.Service": {
            "Collections": ("ao", [COLLECTION_PATH])}}
    if path in (COLLECTION_PATH, ALIAS_DEFAULT_PATH):
        return {"org.freedesktop.Secret.Collection": {
            "Items": ("ao", [item_path(i) for i in vault.items]),
            "Label": ("s", "Login"),
            "Locked": ("b", False),
            "Created": ("t", 0),
            "Modified": ("t", 0),
        }}
    for item in vault.items:
        if item_path(item) == path:
            return {"org.freedesktop.Secret.Item": {
                "Label": ("s", item["label"]),
                "Attributes": ("a{ss}", list(item["attributes"].items())),
                "Locked": ("b", False),
                "Created": ("t", item["created"]),
                "Modified": ("t", item["modified"]),
            }}
    if path.startswith(SERVICE_PATH + "/session/"):
        return {}
    return None


_INTROSPECT = {
    SERVICE_PATH: """<node><interface name="org.freedesktop.Secret.Service">
<method name="OpenSession"><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="v" direction="out"/><arg type="o" direction="out"/></method>
<method name="SearchItems"><arg type="a{ss}" direction="in"/><arg type="ao" direction="out"/><arg type="ao" direction="out"/></method>
<method name="ReadAlias"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
<method name="GetSecrets"><arg type="ao" direction="in"/><arg type="o" direction="in"/><arg type="a{o(oayays)}" direction="out"/></method>
<method name="Lock"><arg type="ao" direction="in"/><arg type="ao" direction="out"/><arg type="o" direction="out"/></method>
<method name="Unlock"><arg type="ao" direction="in"/><arg type="ao" direction="out"/><arg type="o" direction="out"/></method>
<property name="Collections" type="ao" access="read"/></interface></node>""",
    COLLECTION_PATH: """<node><interface name="org.freedesktop.Secret.Collection">
<method name="SearchItems"><arg type="a{ss}" direction="in"/><arg type="ao" direction="out"/></method>
<method name="CreateItem"><arg type="a{sv}" direction="in"/><arg type="oayays" direction="in"/><arg type="b" direction="in"/><arg type="o" direction="out"/><arg type="o" direction="out"/></method>
<method name="Delete"><arg type="o" direction="out"/></method>
<property name="Items" type="ao" access="read"/><property name="Label" type="s" access="readwrite"/><property name="Locked" type="b" access="read"/></interface></node>""",
}
_ITEM_INTROSPECT = """<node><interface name="org.freedesktop.Secret.Item">
<method name="Delete"><arg type="o" direction="out"/></method>
<method name="GetSecret"><arg type="o" direction="in"/><arg type="oayays" direction="out"/></method>
<property name="Label" type="s" access="readwrite"/><property name="Attributes" type="a{ss}" access="readwrite"/><property name="Locked" type="b" access="read"/></interface></node>"""


class SecretService:
    """Storage + method dispatch, transport-independent for tests."""

    def __init__(self, vault: Vault):
        self.vault = vault
        self._sessions = 0

    def _secret_struct(self, item: dict, session: str):
        return (session, b"", item["secret"], "text/plain; charset=utf8")

    def handle(self, path: str, interface: str, member: str, body: list):
        """Return (sig, values) or raise _DbusError."""
        vault = self.vault
        if interface == "org.freedesktop.DBus.Properties":
            return self._properties(path, member, body)
        if interface == "org.freedesktop.DBus.Introspectable" \
                and member == "Introspect":
            xml = _INTROSPECT.get(path)
            if xml is None and any(item_path(i) == path
                                   for i in vault.items):
                xml = _ITEM_INTROSPECT
            if xml is None:
                raise _DbusError("org.freedesktop.DBus.Error.UnknownObject",
                                 f"no object at {path}")
            return "s", [xml]
        if interface == "org.freedesktop.DBus.Peer" and member == "Ping":
            return "", []
        if path == SERVICE_PATH and \
                interface == "org.freedesktop.Secret.Service":
            return self._service(member, body)
        if path in (COLLECTION_PATH, ALIAS_DEFAULT_PATH) and \
                interface == "org.freedesktop.Secret.Collection":
            return self._collection(member, body)
        if interface == "org.freedesktop.Secret.Item":
            return self._item(path, member, body)
        if interface == "org.freedesktop.Secret.Session" \
                and member == "Close":
            return "", []
        raise _DbusError("org.freedesktop.DBus.Error.UnknownMethod",
                         f"{interface}.{member} at {path}")

    def _properties(self, path, member, body):
        props = property_map(self.vault, path)
        if props is None:
            raise _DbusError("org.freedesktop.DBus.Error.UnknownObject",
                             f"no object at {path}")
        if member == "Get":
            iface, name = body
            try:
                sig, value = props[iface][name]
            except KeyError:
                raise _DbusError(
                    "org.freedesktop.DBus.Error.InvalidArgs",
                    f"no property {iface}.{name}") from None
            return "v", [(sig, value)]
        if member == "GetAll":
            iface = body[0]
            entries = [(name, value) for name, value
                       in props.get(iface, {}).items()]
            return "a{sv}", [entries]
        if member == "Set":
            iface, name, (sig, value) = body
            item = next((i for i in self.vault.items
                         if item_path(i) == path), None)
            if item is not None and iface == "org.freedesktop.Secret.Item":
                if name == "Label":
                    item["label"] = value
                elif name == "Attributes":
                    item["attributes"] = dict(value)
                else:
                    raise _DbusError(
                        "org.freedesktop.DBus.Error.PropertyReadOnly", name)
                item["modified"] = int(time.time())
                self.vault.save()
                return "", []
            raise _DbusError(
                "org.freedesktop.DBus.Error.PropertyReadOnly",
                f"{iface}.{name}")
        raise _DbusError("org.freedesktop.DBus.Error.UnknownMethod", member)

    def _service(self, member, body):
        vault = self.vault
        if member == "OpenSession":
            algorithm = body[0]
            if algorithm != "plain":
                raise _DbusError(
                    "org.freedesktop.Secret.Error.NotSupported",
                    f"session algorithm {algorithm!r}; only plain")
            self._sessions += 1
            session = f"{SERVICE_PATH}/session/s{self._sessions}"
            return "vo", [("s", ""), session]
        if member == "SearchItems":
            attrs = dict(body[0])
            paths = [item_path(i) for i in vault.search(attrs)]
            return "aoao", [paths, []]  # unlocked, locked
        if member == "ReadAlias":
            return "o", [COLLECTION_PATH if body[0] in ("default", "login")
                         else "/"]
        if member == "GetSecrets":
            paths, session = body
            out = []
            for path in paths:
                item = next((i for i in vault.items
                             if item_path(i) == path), None)
                if item is not None:
                    out.append((path,
                                self._secret_struct(item, session)))
            return "a{o(oayays)}", [out]
        if member in ("Lock", "Unlock"):
            return "aoo", [[], "/"]  # prompt-less, already unlocked
        raise _DbusError("org.freedesktop.DBus.Error.UnknownMethod", member)

    def _collection(self, member, body):
        vault = self.vault
        if member == "SearchItems":
            attrs = dict(body[0])
            return "ao", [[item_path(i) for i in vault.search(attrs)]]
        if member == "CreateItem":
            props, secret_struct, replace = body
            prop_map = {k: v for k, (sig, v) in props}
            label = prop_map.get(
                "org.freedesktop.Secret.Item.Label", "")
            attrs = dict(prop_map.get(
                "org.freedesktop.Secret.Item.Attributes", []))
            secret = bytes(secret_struct[2])
            item = vault.set_item(label, attrs, secret, replace=bool(replace))
            return "oo", [item_path(item), "/"]
        if member == "Delete":
            return "o", ["/"]  # default collection is never deleted
        raise _DbusError("org.freedesktop.DBus.Error.UnknownMethod", member)

    def _item(self, path, member, body):
        vault = self.vault
        item = next((i for i in vault.items if item_path(i) == path), None)
        if item is None:
            raise _DbusError("org.freedesktop.DBus.Error.UnknownObject",
                             f"no item at {path}")
        if member == "Delete":
            vault.delete(item["id"])
            return "o", ["/"]
        if member == "GetSecret":
            return "(oayays)", [self._secret_struct(item, body[0])]
        raise _DbusError("org.freedesktop.DBus.Error.UnknownMethod", member)


class _DbusError(Exception):
    def __init__(self, name: str, message: str):
        super().__init__(message)
        self.name = name


def serve(vault: Vault, ready_file: str | None = None) -> int:
    """Claim org.freedesktop.secrets on the session bus and serve
    until killed. Returns non-zero if the name cannot be claimed."""
    sock = _connect_bus()
    service = SecretService(vault)
    serial = 0
    buffer = b""
    pending: dict[int, str] = {}

    def send(msg_type, fields, sig, values):
        nonlocal serial
        serial += 1
        sock.sendall(_build_message(msg_type, serial, fields, sig, values))
        return serial

    def call_bus(member, sig, values):
        return send(_MSG_CALL, [
            (_HDR_PATH, "o", "/org/freedesktop/DBus"),
            (_HDR_INTERFACE, "s", "org.freedesktop.DBus"),
            (_HDR_MEMBER, "s", member),
            (_HDR_DEST, "s", "org.freedesktop.DBus"),
        ], sig, values)

    hello_serial = call_bus("Hello", "", [])
    name_serial = None
    claimed = False
    while True:
        chunk = sock.recv(65536)
        if not chunk:
            return 1
        buffer += chunk
        while True:
            msg, consumed = _parse_message(buffer)
            if msg is None:
                break
            buffer = buffer[consumed:]
            header = msg["header"]
            if msg["type"] == _MSG_RETURN:
                reply_to = header.get(_HDR_REPLY_SERIAL)
                if reply_to == hello_serial:
                    name_serial = call_bus(
                        "RequestName", "su", [SERVICE_NAME, 0])
                elif reply_to == name_serial:
                    result = msg["body"][0] if msg["body"] else 0
                    if result != 1:
                        raise KeyringError(
                            f"could not claim {SERVICE_NAME} "
                            f"(RequestName={result}); another Secret "
                            "Service provider is probably running",
                            fix="stop gnome-keyring or the other "
                                "provider first")
                    claimed = True
                    if ready_file:
                        Path(ready_file).write_text("ready\n")
                continue
            if msg["type"] != _MSG_CALL:
                continue
            sender = header.get(_HDR_SENDER, "")
            path = header.get(_HDR_PATH, "/")
            interface = header.get(_HDR_INTERFACE, "")
            member = header.get(_HDR_MEMBER, "")
            try:
                if not claimed:
                    raise _DbusError(
                        "org.freedesktop.Secret.Error.IsLocked",
                        "service still starting")
                sig, values = service.handle(path, interface, member,
                                             msg["body"])
                send(_MSG_RETURN, [
                    (_HDR_REPLY_SERIAL, "u", msg["serial"]),
                    (_HDR_DEST, "s", sender),
                ], sig, values)
            except _DbusError as exc:
                send(_MSG_ERROR, [
                    (_HDR_ERROR, "s", exc.name),
                    (_HDR_REPLY_SERIAL, "u", msg["serial"]),
                    (_HDR_DEST, "s", sender),
                ], "s", [str(exc)])
            except Exception as exc:  # never crash the daemon on one call
                send(_MSG_ERROR, [
                    (_HDR_ERROR, "s", "org.freedesktop.DBus.Error.Failed"),
                    (_HDR_REPLY_SERIAL, "u", msg["serial"]),
                    (_HDR_DEST, "s", sender),
                ], "s", [f"{type(exc).__name__}: {exc}"])
