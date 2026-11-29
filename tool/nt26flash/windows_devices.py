"""Read-only Windows USB identity discovery, without opening any COM port.

COM names come from present PnP devices, not friendly names. Runtime interface
numbers come from USB\\VID_xxxx&PID_xxxx&MI_xx instance IDs. Physical identity
comes from the non-interface USB parent's DEVPKEY_Device_LocationPaths, which
excludes both VID/PID and COM numbering and survives a runtime/ROM transition.

The known 17d1:0001 ROM is also supported as a single-interface USB device: its
USB PDO has no MI component, and interface 0 is assigned only for that profile.
Missing or ambiguous topology is deliberately unusable. This is a physical USB
port identity, not cryptographic device authentication; do not swap boards
while an operation is in progress.

Microsoft references:
https://learn.microsoft.com/windows-hardware/drivers/install/standard-usb-identifiers
https://learn.microsoft.com/windows-hardware/drivers/install/devpkey-device-locationpaths
https://learn.microsoft.com/windows/win32/api/setupapi/nf-setupapi-setupdiopendevregkey
"""
from __future__ import annotations

import ctypes as ct
import re
import sys
import uuid


# Fixed-width types keep the Windows ABI correct on both 32- and 64-bit Python.
DWORD = ct.c_uint32
ULONG_PTR = ct.c_size_t
HANDLE = ct.c_void_p
CR_SUCCESS = 0
CR_BUFFER_SMALL = 0x1A
DEVPROP_TYPE_STRING_LIST = 0x2012
MAX_PROPERTY_BYTES = 65536
MAX_ANCESTORS = 32
INVALID_HANDLE_VALUE = ct.c_void_p(-1).value


class GUID(ct.Structure):
    _fields_ = [("Data1", DWORD), ("Data2", ct.c_uint16),
                ("Data3", ct.c_uint16), ("Data4", ct.c_uint8 * 8)]

    @classmethod
    def parse(cls, text):
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


class DEVPROPKEY(ct.Structure):
    _fields_ = [("fmtid", GUID), ("pid", DWORD)]


class SP_DEVINFO_DATA(ct.Structure):
    _fields_ = [("cbSize", DWORD), ("ClassGuid", GUID),
                ("DevInst", DWORD), ("Reserved", ULONG_PTR)]


_LOCATION_PATHS = DEVPROPKEY(GUID.parse("a45c254e-df1c-4efd-8020-67d146a850e0"), 37)
_USB_ID = re.compile(
    r"USB\\VID_([0-9A-F]{4})&PID_([0-9A-F]{4})"
    r"(?:&REV_[0-9A-F]{4})?(?:&MI_([0-9A-F]{2}))?\\[^\\]+", re.I)
_SUPPORTED = {(0x3505, 0x0003), (0x17D1, 0x0001)}


def canonical_port(port: str) -> str:
    """Normalize COM3 and \\.\\COM3 without treating them as filesystem paths."""
    if not isinstance(port, str):
        raise ValueError("A Windows COM port name is required")
    value = port.upper()
    if value.startswith("\\\\.\\"):
        value = value[4:]
    if not re.fullmatch(r"COM[1-9][0-9]*", value):
        raise ValueError("Expected a COM port such as COM3 or COM10")
    return value


def _physical_location(paths: list[str]) -> str | None:
    # Accept one unambiguous USB device path, never USBMI or a friendly location.
    candidates = set()
    for path in paths:
        value = path.upper()
        if ("#USBROOT(" in value and
                re.fullmatch(r"[^\x00-\x1f]+#USB\([0-9]+\)", value) and
                "#USBMI(" not in value):
            candidates.add(value)
    return "windows:" + next(iter(candidates)) if len(candidates) == 1 else None


def _identity(api, devinst: int) -> dict:
    visited = set()
    usb_id = None
    interface_number = None
    for _ in range(MAX_ANCESTORS):
        if devinst is None or devinst in visited:
            return {}
        visited.add(devinst)
        instance = api.device_id(devinst)
        if not instance:
            return {}
        match = _USB_ID.fullmatch(instance)
        if match:
            current_id = (int(match[1], 16), int(match[2], 16))
            if current_id not in _SUPPORTED or (usb_id and current_id != usb_id):
                return {}
            usb_id = current_id
            if match[3] is not None:
                current_interface = int(match[3], 16)
                if interface_number is not None and current_interface != interface_number:
                    return {}
                interface_number = current_interface
            else:
                if interface_number is None:
                    if usb_id != (0x17D1, 0x0001):
                        return {}
                    interface_number = 0  # Known non-composite ROM profile only.
                location = _physical_location(api.location_paths(devinst))
                if not location:
                    return {}
                return {"vid": usb_id[0], "pid": usb_id[1],
                        "interface_number": interface_number,
                        "physical_location": location}
        elif instance.upper().startswith("USB\\"):
            # Do not walk through an unrecognized USB device to a matching hub.
            return {}
        devinst = api.parent(devinst)
    return {}


class _WindowsApi:
    """Small ctypes boundary. Registry keys are opened with read-only access."""

    def __init__(self):
        if sys.platform != "win32":
            raise OSError("Windows device APIs are unavailable")
        self.setup = ct.WinDLL("setupapi", use_last_error=True)
        self.cm = ct.WinDLL("cfgmgr32", use_last_error=True)
        self._bind(self.setup, "SetupDiGetClassDevsW", HANDLE,
                   [ct.POINTER(GUID), ct.c_wchar_p, HANDLE, DWORD])
        self._bind(self.setup, "SetupDiEnumDeviceInfo", ct.c_int,
                   [HANDLE, DWORD, ct.POINTER(SP_DEVINFO_DATA)])
        self._bind(self.setup, "SetupDiOpenDevRegKey", HANDLE,
                   [HANDLE, ct.POINTER(SP_DEVINFO_DATA), DWORD, DWORD, DWORD, DWORD])
        self._bind(self.setup, "SetupDiDestroyDeviceInfoList", ct.c_int, [HANDLE])
        self._bind(self.cm, "CM_Get_Device_ID_Size", DWORD,
                   [ct.POINTER(DWORD), DWORD, DWORD])
        self._bind(self.cm, "CM_Get_Device_IDW", DWORD,
                   [DWORD, ct.c_wchar_p, DWORD, DWORD])
        self._bind(self.cm, "CM_Get_Parent", DWORD,
                   [ct.POINTER(DWORD), DWORD, DWORD])
        self._bind(self.cm, "CM_Get_DevNode_PropertyW", DWORD,
                   [DWORD, ct.POINTER(DEVPROPKEY), ct.POINTER(DWORD),
                    ct.POINTER(ct.c_uint8), ct.POINTER(DWORD), DWORD])

    @staticmethod
    def _bind(library, name, restype, argtypes):
        function = getattr(library, name)
        function.restype = restype
        function.argtypes = argtypes

    def serial_nodes(self):
        import winreg
        # Include all setup classes: some vendor serial drivers use Modem or a
        # custom setup class rather than Ports. Only valid PortName values pass.
        handle = self.setup.SetupDiGetClassDevsW(None, None, None, 0x2 | 0x4)
        if handle in (None, INVALID_HANDLE_VALUE):
            raise OSError("Cannot enumerate present Windows devices")
        try:
            for index in range(65536):
                record = SP_DEVINFO_DATA()
                record.cbSize = ct.sizeof(record)
                if not self.setup.SetupDiEnumDeviceInfo(handle, index, ct.byref(record)):
                    if ct.get_last_error() == 259:  # ERROR_NO_MORE_ITEMS
                        return
                    raise OSError("Windows device enumeration changed or failed")
                key = self.setup.SetupDiOpenDevRegKey(
                    handle, ct.byref(record), 1, 0, 1, winreg.KEY_QUERY_VALUE)
                if key in (None, INVALID_HANDLE_VALUE):
                    continue
                try:
                    value, kind = winreg.QueryValueEx(key, "PortName")
                    if kind != winreg.REG_SZ:
                        continue
                    port = canonical_port(value)
                except (OSError, ValueError):
                    continue
                finally:
                    winreg.CloseKey(key)
                yield port, int(record.DevInst)
            raise OSError("Windows device enumeration exceeded its bound")
        finally:
            self.setup.SetupDiDestroyDeviceInfoList(handle)

    def device_id(self, devinst):
        length = DWORD()
        if self.cm.CM_Get_Device_ID_Size(ct.byref(length), devinst, 0) != CR_SUCCESS:
            return None
        if not 0 < length.value < 32768:
            return None
        buffer = ct.create_unicode_buffer(length.value + 1)
        result = self.cm.CM_Get_Device_IDW(devinst, buffer, len(buffer), 0)
        return buffer.value if result == CR_SUCCESS else None

    def parent(self, devinst):
        value = DWORD()
        result = self.cm.CM_Get_Parent(ct.byref(value), devinst, 0)
        return value.value if result == CR_SUCCESS else None

    def location_paths(self, devinst):
        size = DWORD()
        kind = DWORD()
        result = self.cm.CM_Get_DevNode_PropertyW(
            devinst, ct.byref(_LOCATION_PATHS), ct.byref(kind), None, ct.byref(size), 0)
        if result != CR_BUFFER_SMALL or not 4 <= size.value <= MAX_PROPERTY_BYTES:
            return []
        # Property length can change during a PnP transition. Retry a bounded
        # number of times using the byte count returned by Configuration Manager.
        for _ in range(3):
            allocated = size.value
            buffer = (ct.c_uint8 * allocated)()
            result = self.cm.CM_Get_DevNode_PropertyW(
                devinst, ct.byref(_LOCATION_PATHS), ct.byref(kind), buffer, ct.byref(size), 0)
            if result == CR_BUFFER_SMALL:
                if not allocated < size.value <= MAX_PROPERTY_BYTES:
                    return []
                continue
            if (result != CR_SUCCESS or kind.value != DEVPROP_TYPE_STRING_LIST or
                    not 4 <= size.value <= allocated or size.value % 2):
                return []
            try:
                value = bytes(buffer[:size.value]).decode("utf-16-le")
            except UnicodeError:
                return []
            if not value.endswith("\0\0"):
                return []
            return value[:-2].split("\0")
        return []


def enumerate_identities() -> dict[str, dict]:
    """Return verified present COM identities, or no usable identities on error.

    Each call takes a fresh PnP snapshot. No handles to COM devices are opened.
    Duplicate COM assignments are omitted even if their identity strings match.
    """
    result = {}
    seen = {}
    duplicates = set()
    try:
        api = _WindowsApi()
        for port, node in api.serial_nodes():
            port = canonical_port(port)
            if port in seen:
                if seen[port] != node:
                    duplicates.add(port)
                    result.pop(port, None)
                continue
            seen[port] = node
            identity = _identity(api, node)
            if identity and port not in duplicates:
                result[port] = identity
    except (OSError, ValueError, AttributeError):
        return {}
    return result
