"""Local Windows storage and short-lived Google access tokens."""
import ctypes
import json
import os
import tempfile
from pathlib import Path

import httpx

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def protected(data, *, decrypt=False):
    """Current-user DPAPI, no machine-wide key or interactive prompts."""
    dll = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    transform = dll.CryptUnprotectData if decrypt else dll.CryptProtectData
    buf = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(buf))
    result = Blob()
    if not transform(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError("Windows could not unlock or protect the connection.")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(result.data, 0, result.size)
        kernel.LocalFree(ctypes.c_void_p(result.data))


def save(path, record):
    encrypted = protected(json.dumps(record).encode())
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, suffix=".dpapi", delete=False)
    name = Path(tmp.name)
    try:
        with tmp:
            tmp.write(encrypted)
            tmp.flush()
            os.fsync(tmp.fileno())
        name.replace(path)
    finally:
        name.unlink(missing_ok=True)


def load(path):
    return json.loads(protected(path.read_bytes(), decrypt=True))


def renew(path, refresh):
    client = json.loads(path.read_text(encoding="utf-8-sig"))["installed"]
    response = httpx.post(TOKEN_URL, timeout=8, trust_env=False, follow_redirects=False,
                          data=dict(client_id=client["client_id"], client_secret=client["client_secret"],
                                    grant_type="refresh_token", refresh_token=refresh))
    response.raise_for_status()
    return response.json()


def access(grant, *, renewal=False):
    scope = grant.get("scope", SCOPE if renewal else "")
    if isinstance(scope, str):
        scope = scope.split()
    seconds = min(3600, int(grant["expires_in"]) - 30)
    if set(scope) != {SCOPE} or seconds <= 0 or not grant["access_token"]:
        raise ValueError("Unexpected grant")
    return grant["access_token"], seconds
