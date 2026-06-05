"""
HidHide kernel driver client.
Communicates directly with the HidHide filter driver via DeviceIoControl.
No admin privileges required. No subprocess. No CLI dependency.

IOCTL codes confirmed from HidHideCLI.exe binary (v1.4.181.0):
    IOCTL_GET_BLACKLIST = 0x80016000
    IOCTL_SET_BLACKLIST = 0x80016004
    IOCTL_GET_WHITELIST = 0x80016008
    IOCTL_SET_WHITELIST = 0x8001600c
    IOCTL_GET_ACTIVE    = 0x80016010
    IOCTL_SET_ACTIVE    = 0x80016014

All string lists are double-null-terminated UTF-16LE wide character buffers.
Only one handle to \\\\.\\HidHide may be open at a time — open, operate, close.
"""

import ctypes
import ctypes.wintypes
import logging

logger = logging.getLogger("HidHide")

# Win32 constants
_GENERIC_READ       = 0x80000000
_FILE_SHARE_READ    = 0x00000001
_FILE_SHARE_WRITE   = 0x00000002
_OPEN_EXISTING      = 3
_FILE_ATTRIBUTE_NORMAL = 0x80
_INVALID_HANDLE     = ctypes.wintypes.HANDLE(-1).value

# HidHide IOCTL codes
_IOCTL_GET_BLACKLIST = 0x80016000
_IOCTL_SET_BLACKLIST = 0x80016004
_IOCTL_GET_WHITELIST = 0x80016008
_IOCTL_SET_WHITELIST = 0x8001600c
_IOCTL_GET_ACTIVE    = 0x80016010
_IOCTL_SET_ACTIVE    = 0x80016014

_kernel32 = ctypes.windll.kernel32


def _open() -> int:
    """Open a handle to the HidHide control device. Returns handle or raises."""
    handle = _kernel32.CreateFileW(
        "\\\\.\\HidHide",
        _GENERIC_READ,
        _FILE_SHARE_READ | _FILE_SHARE_WRITE,
        None,
        _OPEN_EXISTING,
        _FILE_ATTRIBUTE_NORMAL,
        None
    )
    if handle == _INVALID_HANDLE:
        err = _kernel32.GetLastError()
        raise OSError(f"Failed to open HidHide control device: error {err}")
    return handle


def _close(handle: int):
    """Close the HidHide control device handle."""
    _kernel32.CloseHandle(handle)


def _ioctl_get(handle: int, code: int, buf_size: int = 4096) -> bytes:
    """Issue a GET IOCTL — no input buffer, returns output buffer bytes."""
    out_buf = ctypes.create_string_buffer(buf_size)
    bytes_returned = ctypes.wintypes.DWORD(0)
    result = _kernel32.DeviceIoControl(
        handle, code,
        None, 0,
        out_buf, buf_size,
        ctypes.byref(bytes_returned),
        None
    )
    if not result:
        err = _kernel32.GetLastError()
        raise OSError(f"IOCTL GET 0x{code:08x} failed: error {err}")
    return out_buf.raw[:bytes_returned.value]


def _ioctl_set(handle: int, code: int, data: bytes):
    """Issue a SET IOCTL — sends input buffer, no output buffer."""
    in_buf = ctypes.create_string_buffer(data, len(data))
    bytes_returned = ctypes.wintypes.DWORD(0)
    result = _kernel32.DeviceIoControl(
        handle, code,
        in_buf, len(data),
        None, 0,
        ctypes.byref(bytes_returned),
        None
    )
    if not result:
        err = _kernel32.GetLastError()
        raise OSError(f"IOCTL SET 0x{code:08x} failed: error {err}")


def _decode_string_list(raw: bytes) -> list:
    """
    Decode a double-null-terminated UTF-16LE wide string list into a Python list.
    Format: L"string1\0string2\0\0" — each string separated by single null,
    terminated by double null (empty string entry).
    """
    if not raw or len(raw) < 2:
        return []
    try:
        text = raw.decode('utf-16-le')
    except Exception:
        return []
    # Split on null chars, drop empty strings (including the terminal empty)
    parts = text.split('\x00')
    return [p for p in parts if p]


def _encode_string_list(strings: list) -> bytes:
    """
    Encode a Python list into a double-null-terminated UTF-16LE wide string buffer.
    Empty list encodes as just the double-null terminator.
    """
    if not strings:
        return b'\x00\x00'
    result = b''
    for s in strings:
        result += (s + '\x00').encode('utf-16-le')
    result += b'\x00\x00'
    return result


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

def is_available() -> bool:
    """Return True if the HidHide driver is accessible."""
    try:
        h = _open()
        _close(h)
        return True
    except OSError:
        return False


def get_active() -> bool:
    """Return True if device hiding is currently enabled."""
    h = _open()
    try:
        raw = _ioctl_get(h, _IOCTL_GET_ACTIVE, buf_size=1)
        return bool(raw[0]) if raw else False
    finally:
        _close(h)


def set_active(enabled: bool):
    """Enable or disable HidHide device hiding globally."""
    h = _open()
    try:
        _ioctl_set(h, _IOCTL_SET_ACTIVE, bytes([1 if enabled else 0]))
    finally:
        _close(h)


def get_blacklist() -> list:
    """Return the current list of hidden device instance IDs."""
    h = _open()
    try:
        raw = _ioctl_get(h, _IOCTL_GET_BLACKLIST)
        return _decode_string_list(raw)
    finally:
        _close(h)


def set_blacklist(device_ids: list):
    """Replace the hidden device list with the given instance IDs."""
    h = _open()
    try:
        _ioctl_set(h, _IOCTL_SET_BLACKLIST, _encode_string_list(device_ids))
    finally:
        _close(h)


def get_whitelist() -> list:
    """Return the current list of whitelisted process paths (DOS device notation)."""
    h = _open()
    try:
        raw = _ioctl_get(h, _IOCTL_GET_WHITELIST)
        return _decode_string_list(raw)
    finally:
        _close(h)


def set_whitelist(process_paths: list):
    """Replace the whitelisted process list with the given DOS device paths."""
    h = _open()
    try:
        _ioctl_set(h, _IOCTL_SET_WHITELIST, _encode_string_list(process_paths))
    finally:
        _close(h)


def exe_path_to_dos_device(path: str) -> str:
    """
    Convert a normal Windows path (e.g. C:\\foo\\bar.exe) to a DOS device path
    (e.g. \\Device\\HarddiskVolume3\\foo\\bar.exe) as required by HidHide's whitelist.
    """
    import os
    path = os.path.abspath(path)
    drive = os.path.splitdrive(path)[0]  # e.g. 'C:'
    rest = path[len(drive):]             # e.g. '\foo\bar.exe'

    buf = ctypes.create_unicode_buffer(1024)
    result = _kernel32.QueryDosDeviceW(drive, buf, 1024)
    if not result:
        err = _kernel32.GetLastError()
        raise OSError(f"QueryDosDeviceW failed for {drive}: error {err}")
    device = buf.value  # e.g. '\Device\HarddiskVolume3'
    return device + rest


def hide_physical(device_instance_ids: list, python_exe_path: str):
    """
    Hide all physical controller nodes from all processes except our Python executable.
    - Adds every ID in device_instance_ids to the blacklist
    - Adds python_exe_path to the whitelist (so recorder still works)
    - Enables hiding

    Preserves any existing entries in both lists.
    """
    try:
        python_dos_path = exe_path_to_dos_device(python_exe_path)
    except OSError as e:
        logger.error(f"HidHide: could not convert python path: {e}")
        python_dos_path = None

    blacklist = get_blacklist()
    whitelist = get_whitelist()

    changed = False
    for device_id in device_instance_ids:
        if device_id not in blacklist:
            blacklist.append(device_id)
            changed = True
            logger.info(f"HidHide: added to blacklist: {device_id}")
    if changed:
        set_blacklist(blacklist)

    if python_dos_path and python_dos_path not in whitelist:
        whitelist.append(python_dos_path)
        set_whitelist(whitelist)
        logger.info(f"HidHide: added to whitelist: {python_dos_path}")

    set_active(True)
    logger.info("HidHide: hiding enabled")


def reveal_physical(device_instance_ids: list, python_exe_path: str):
    """
    Remove all physical controller nodes from the blacklist and clean up.
    - Removes every ID in device_instance_ids from the blacklist
    - Removes python_exe_path from the whitelist
    - Disables hiding if blacklist is now empty

    Preserves any other existing entries in both lists.
    """
    try:
        python_dos_path = exe_path_to_dos_device(python_exe_path)
    except OSError as e:
        logger.error(f"HidHide: could not convert python path: {e}")
        python_dos_path = None

    blacklist = get_blacklist()
    whitelist = get_whitelist()

    changed = False
    for device_id in device_instance_ids:
        if device_id in blacklist:
            blacklist.remove(device_id)
            changed = True
            logger.info(f"HidHide: removed from blacklist: {device_id}")
    if changed:
        set_blacklist(blacklist)

    if python_dos_path and python_dos_path in whitelist:
        whitelist.remove(python_dos_path)
        set_whitelist(whitelist)
        logger.info(f"HidHide: removed from whitelist: {python_dos_path}")

    if not blacklist:
        set_active(False)
        logger.info("HidHide: hiding disabled (blacklist empty)")

    logger.info("HidHide: physical controller revealed")
