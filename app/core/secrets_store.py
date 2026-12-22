#!/usr/bin/env python3
"""
Keeping a secret (an AI provider's API key) out of a plain settings file.

Windows uses DPAPI. On macOS a separate random key in the login Keychain
protects each value with authenticated encryption. Only the sealed values
belong in settings and backups. Both formats are recognised on either OS,
so a restore on another platform never treats ciphertext as a provider key.

No Qt, so it's unit-tested.
"""

import base64
import ctypes
import os
import sys

PREFIX = "dpapi:"
MAC_PREFIX = "keychain:v1:"
_ENTROPY = b"Buddy secrets v1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data):
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _dpapi(data, encrypt):
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    source, _keep = _blob(data)
    entropy, _keep2 = _blob(_ENTROPY)
    out = _Blob()
    run = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    # CRYPTPROTECT_UI_FORBIDDEN: never a prompt.
    if not run(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 0x1, ctypes.byref(out)):
        raise OSError(ctypes.GetLastError(), "DPAPI refused")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


IS_MAC = sys.platform == "darwin"
available = sys.platform == "win32" or IS_MAC


def _mac_crypt(data, encrypt):
    from core import mac_keychain
    try:
        from cryptography.exceptions import InvalidTag, UnsupportedAlgorithm
        from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    except ImportError as exc:
        raise OSError("API key protection needs the cryptography package.") from exc
    if not encrypt and len(data) < 12 + 16:
        raise ValueError("Incomplete protected key.")
    try:
        cipher = ChaCha20Poly1305(mac_keychain.key(create=encrypt))
        if encrypt:
            nonce = os.urandom(12)
            return nonce + cipher.encrypt(nonce, data, _ENTROPY)
        return cipher.decrypt(data[:12], data[12:], _ENTROPY)
    except (InvalidTag, UnsupportedAlgorithm, ValueError, AttributeError) as exc:
        raise OSError("Couldn't use the protected API key.") from exc


def is_locked(text):
    return isinstance(text, str) and text.startswith((PREFIX, MAC_PREFIX))


def lock(text):
    """Seal a key once. A protection failure must stop the save."""
    text = (text or "").strip() if isinstance(text, str) else ""
    if not text or is_locked(text) or not available:
        return text
    if IS_MAC:
        return MAC_PREFIX + base64.b64encode(_mac_crypt(text.encode("utf-8"), True)).decode("ascii")
    return PREFIX + base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode("ascii")


def unlock(text):
    """The secret `text` holds. A locked value that this account can't open
    (another PC's or user's file) is "" - the key has to be entered again."""
    if not isinstance(text, str):
        return ""
    if not is_locked(text):
        return text
    if not available or IS_MAC != text.startswith(MAC_PREFIX):
        return ""
    try:
        prefix = MAC_PREFIX if IS_MAC else PREFIX
        blob = base64.b64decode(text[len(prefix):], validate=True)
        return (_mac_crypt(blob, False) if IS_MAC else _dpapi(blob, False)).decode("utf-8")
    except (OSError, ValueError):
        return ""


def _key_field(name):
    return name in ("api_key", "embed_api_key") or name.startswith("api_key_")


def protected_settings(values):
    """May the old settings be copied to .bak without exposing a key?"""
    return isinstance(values, dict) and all(not value or is_locked(value) for name, value in values.items()
                                            if _key_field(name))


def locked_settings(values):
    """Protect every provider, including older fields and the embedding server.
    Return a copy so a failed migration leaves the original values intact."""
    result = dict(values)
    for name, value in values.items():
        if _key_field(name):
            result[name] = lock(value)
    return result
