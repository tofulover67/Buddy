"""One generic password for Buddy's API key encryption, in the login Keychain.

Use Security.framework in process so no secret is passed as a command-line
argument. The Keychain holds a random key, separate from Buddy Network's.
"""

import ctypes as ct
import os
from contextlib import ExitStack
from functools import lru_cache

_NOT_FOUND = -25300
_DUPLICATE = -25299
_SIZE = 32


@lru_cache(maxsize=1)
def _frameworks():
    """Cache the native bindings only. Each operation checks Keychain access."""
    cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    sec = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
    ptr = ct.c_void_p
    cf.CFRelease.argtypes = [ptr]
    cf.CFRelease.restype = None
    cf.CFStringCreateWithCString.argtypes = [ptr, ct.c_char_p, ct.c_uint32]
    cf.CFStringCreateWithCString.restype = ptr
    cf.CFDataCreate.argtypes = [ptr, ct.c_char_p, ct.c_long]
    cf.CFDataCreate.restype = ptr
    cf.CFDataGetLength.argtypes = [ptr]
    cf.CFDataGetLength.restype = ct.c_long
    cf.CFDataGetBytePtr.argtypes = [ptr]
    cf.CFDataGetBytePtr.restype = ptr
    cf.CFDictionaryCreate.argtypes = [ptr, ct.POINTER(ptr), ct.POINTER(ptr), ct.c_long, ptr, ptr]
    cf.CFDictionaryCreate.restype = ptr
    for func in (sec.SecItemCopyMatching, sec.SecItemAdd):
        func.argtypes = [ptr, ct.POINTER(ptr)]
        func.restype = ct.c_int32
    return cf, sec


def _item(data=None):
    """Read the generic password, or add it without replacing an existing one."""
    cf, sec = _frameworks()
    return _request(cf, sec, data)


def _request(cf, sec, data):
    ptr = ct.c_void_p
    with ExitStack() as stack:
        def own(obj):
            if not obj:
                raise OSError("Couldn't create a Keychain request.")
            stack.callback(cf.CFRelease, obj)
            return obj

        def string(value):
            return own(cf.CFStringCreateWithCString(None, value, 0x08000100))  # UTF-8

        fields = {
            "kSecClass": ptr.in_dll(sec, "kSecClassGenericPassword").value,
            "kSecAttrService": string(b"Buddy API keys"),
            "kSecAttrAccount": string(b"settings encryption"),
        }
        if data is None:
            fields["kSecReturnData"] = ptr.in_dll(cf, "kCFBooleanTrue").value
        else:
            fields["kSecValueData"] = own(cf.CFDataCreate(None, data, len(data)))
        array = ptr * len(fields)
        keys = array(*(ptr.in_dll(sec, name).value for name in fields))
        values = array(*fields.values())
        query = own(cf.CFDictionaryCreate(
            None, keys, values, len(fields),
            ct.byref(ct.c_byte.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")),
            ct.byref(ct.c_byte.in_dll(cf, "kCFTypeDictionaryValueCallBacks"))))
        if data is not None:
            return sec.SecItemAdd(query, None), None
        result = ptr()
        status = sec.SecItemCopyMatching(query, ct.byref(result))
        if status:
            return status, None
        own(result)
        if cf.CFDataGetLength(result) != _SIZE:
            raise OSError("Buddy's API encryption key isn't readable.")
        address = cf.CFDataGetBytePtr(result)
        if not address:
            raise OSError("Buddy's API encryption key isn't readable.")
        return 0, ct.string_at(address, _SIZE)


def key(create):
    """Create only for a save. Read back the winning key after a concurrent add."""
    status, value = _item()
    if status == _NOT_FOUND and create:
        status, _ = _item(os.urandom(_SIZE))
        if status in (0, _DUPLICATE):
            status, value = _item()
    if status or not value:
        raise OSError(f"Couldn't access Buddy's API encryption key ({status}).")
    return value
