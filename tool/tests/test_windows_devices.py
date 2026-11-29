"""Windows PnP identity tests; never open a serial port or reset hardware."""
import ctypes as ct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from nt26flash import windows_devices as win

LOCATION = "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(2)#USB(1)"


class FakeApi:
    def __init__(self, *, ids=None, parents=None, paths=None, ports=None):
        self.ids = ids or {10: r"USB\VID_3505&PID_0003&MI_03\7&abc&0&0003",
                           20: r"USB\VID_3505&PID_0003\SERIAL"}
        self.parents = parents or {10: 20}
        self.paths = paths if paths is not None else {20: [LOCATION]}
        self.ports = ports if ports is not None else [("COM10", 10)]

    def serial_nodes(self):
        return iter(self.ports)

    def device_id(self, node):
        return self.ids.get(node)

    def parent(self, node):
        return self.parents.get(node)

    def location_paths(self, node):
        return self.paths.get(node, [])


class WindowsIdentityTests(unittest.TestCase):
    def test_com_names_are_not_filesystem_paths(self):
        for source, expected in (("com3", "COM3"), ("COM256", "COM256"),
                                 (r"\\.\COM10", "COM10")):
            self.assertEqual(win.canonical_port(source), expected)
        for source in ("COM0", "COM03", "COM1:", "COM1 ", " COM1", "", None,
                       r"C:\COM3", "/dev/ttyUSB1", r"\\?\COM3", "COM1\n"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                win.canonical_port(source)

    def test_runtime_interface_and_physical_parent(self):
        result = win._identity(FakeApi(), 10)
        self.assertEqual(result, {"vid": 0x3505, "pid": 3, "interface_number": 3,
                                  "physical_location": "windows:" + LOCATION})

    def test_runtime_to_rom_preserves_usb_location_not_vid_or_com(self):
        runtime = win._identity(FakeApi(), 10)
        rom_api = FakeApi(ids={50: r"USB\VID_17D1&PID_0001\5&abc&0&2"},
                          paths={50: [LOCATION]}, ports=[("COM27", 50)])
        rom = win._identity(rom_api, 50)
        self.assertEqual(rom["interface_number"], 0)
        self.assertEqual(rom["physical_location"], runtime["physical_location"])
        self.assertNotEqual(rom["vid"], runtime["vid"])

    def test_driver_child_nodes_are_walked(self):
        api = FakeApi()
        api.ids[5] = r"VENDORBUS\SERIAL\0001"
        api.parents[5] = 10
        self.assertEqual(win._identity(api, 5), win._identity(api, 10))

    def test_diagnostic_interface_is_not_relabelled_as_at(self):
        api = FakeApi()
        api.ids[10] = r"USB\VID_3505&PID_0003&MI_02\CHILD"
        self.assertEqual(win._identity(api, 10)["interface_number"], 2)

    def test_runtime_without_mi_is_not_assumed_to_be_at(self):
        self.assertEqual(win._identity(FakeApi(), 20), {})

    def test_wrong_usb_parent_is_rejected(self):
        api = FakeApi()
        api.ids[20] = r"USB\VID_17D1&PID_0001\WRONG"
        self.assertEqual(win._identity(api, 10), {})

    def test_unknown_usb_bus_node_is_not_skipped(self):
        api = FakeApi()
        api.ids[5] = r"USB\UNRECOGNIZED\CHILD"
        api.parents[5] = 10
        self.assertEqual(win._identity(api, 5), {})

    def test_unknown_id_is_rejected(self):
        api = FakeApi()
        api.ids[10] = r"USB\VID_1234&PID_5678&MI_03\OTHER"
        self.assertEqual(win._identity(api, 10), {})

    def test_missing_node_or_location_is_unusable(self):
        self.assertEqual(win._identity(FakeApi(), 999), {})
        self.assertEqual(win._identity(FakeApi(paths={}), 10), {})

    def test_ambiguous_or_interface_location_is_unusable(self):
        self.assertIsNone(win._physical_location([LOCATION, LOCATION + "#USB(2)"]))
        self.assertIsNone(win._physical_location([LOCATION + "#USBMI(3)"]))
        self.assertIsNone(win._physical_location(["Port_#0002.Hub_#0001"]))
        self.assertEqual(win._physical_location([LOCATION, LOCATION.lower()]),
                         "windows:" + LOCATION)

    def test_parent_cycle_is_bounded(self):
        api = FakeApi(ids={1: r"BUS\ONE", 2: r"BUS\TWO"}, parents={1: 2, 2: 1})
        self.assertEqual(win._identity(api, 1), {})

    def test_duplicate_com_assignment_is_removed(self):
        api = FakeApi(ports=[("COM10", 10), ("com10", 11)])
        api.ids[11] = api.ids[10]
        api.parents[11] = 20
        with patch.object(win, "_WindowsApi", return_value=api):
            self.assertEqual(win.enumerate_identities(), {})

    def test_same_node_seen_twice_is_not_ambiguous(self):
        api = FakeApi(ports=[("COM10", 10), ("com10", 10)])
        with patch.object(win, "_WindowsApi", return_value=api):
            self.assertEqual(set(win.enumerate_identities()), {"COM10"})

    def test_partial_snapshot_is_discarded_if_enumeration_fails(self):
        api = FakeApi()
        def interrupted():
            yield "COM10", 10
            raise OSError("device topology changed")
        api.serial_nodes = interrupted
        with patch.object(win, "_WindowsApi", return_value=api):
            self.assertEqual(win.enumerate_identities(), {})

    def test_disconnected_parent_does_not_produce_identity(self):
        api = FakeApi()
        del api.ids[20]
        with patch.object(win, "_WindowsApi", return_value=api):
            self.assertEqual(win.enumerate_identities(), {})

    def test_windows_struct_sizes(self):
        self.assertEqual(ct.sizeof(win.GUID), 16)
        self.assertEqual(ct.sizeof(win.DEVPROPKEY), 20)
        self.assertEqual(ct.sizeof(win.SP_DEVINFO_DATA), 32 if ct.sizeof(ct.c_void_p) == 8 else 28)
        self.assertEqual(win._LOCATION_PATHS.pid, 37)
        self.assertEqual(bytes(win._LOCATION_PATHS.fmtid).hex(),
                         "4e255ca41cdf fd4e802067d146a850e0".replace(" ", ""))


class WindowsPropertyTests(unittest.TestCase):
    def make_api(self, getter):
        api = win._WindowsApi.__new__(win._WindowsApi)
        api.cm = SimpleNamespace(CM_Get_DevNode_PropertyW=getter)
        return api

    @staticmethod
    def set_value(pointer, value):
        ct.cast(pointer, ct.POINTER(win.DWORD)).contents.value = value

    def test_multisz_uses_byte_count_and_handles_growth(self):
        payload = (LOCATION + "\0\0").encode("utf-16-le")
        calls = []
        def getter(node, key, kind, buffer, size, flags):
            calls.append(buffer is None)
            self.set_value(kind, win.DEVPROP_TYPE_STRING_LIST)
            if buffer is None:
                self.set_value(size, 4)
                return win.CR_BUFFER_SMALL
            if len(buffer) < len(payload):
                self.set_value(size, len(payload))
                return win.CR_BUFFER_SMALL
            ct.memmove(buffer, payload, len(payload))
            self.set_value(size, len(payload))
            return win.CR_SUCCESS
        self.assertEqual(self.make_api(getter).location_paths(20), [LOCATION])
        self.assertEqual(calls, [True, False, False])

    def test_wrong_type_or_malformed_multisz_is_rejected(self):
        for payload, data_type in ((b"x\0\0\0", win.DEVPROP_TYPE_STRING_LIST),
                                   ((LOCATION + "\0\0").encode("utf-16-le"), 0x12),
                                   (b"\x00\xd8\0\0\0\0", win.DEVPROP_TYPE_STRING_LIST),
                                   (b"\0\0\0\0\0", win.DEVPROP_TYPE_STRING_LIST)):
            with self.subTest(payload=payload, data_type=data_type):
                def getter(node, key, kind, buffer, size, flags):
                    self.set_value(size, len(payload))
                    self.set_value(kind, data_type)
                    if buffer is None:
                        return win.CR_BUFFER_SMALL
                    ct.memmove(buffer, payload, len(payload))
                    return win.CR_SUCCESS
                self.assertEqual(self.make_api(getter).location_paths(20), [])

    def test_oversized_property_is_rejected_before_allocation(self):
        def getter(node, key, kind, buffer, size, flags):
            self.assertIsNone(buffer)
            self.set_value(size, win.MAX_PROPERTY_BYTES + 2)
            return win.CR_BUFFER_SMALL
        self.assertEqual(self.make_api(getter).location_paths(20), [])

    def test_disappearance_between_size_and_data_query_is_rejected(self):
        def getter(node, key, kind, buffer, size, flags):
            self.set_value(size, 8)
            return win.CR_BUFFER_SMALL if buffer is None else 0x0D
        self.assertEqual(self.make_api(getter).location_paths(20), [])


@unittest.skipUnless(sys.platform == "win32", "requires native Windows PnP APIs")
class NativeWindowsSmokeTests(unittest.TestCase):
    def test_native_pnp_binding_and_read_only_enumeration(self):
        # Call the native boundary directly so a binding error cannot be hidden
        # by the public API's fail-closed empty result. No COM device is opened.
        api = win._WindowsApi()
        rows = list(api.serial_nodes())
        for port, node in rows:
            self.assertEqual(port, win.canonical_port(port))
            api.device_id(node)
            api.parent(node)
            api.location_paths(node)
        locate = api.cm.CM_Locate_DevNodeW
        locate.argtypes = [ct.POINTER(win.DWORD), ct.c_wchar_p, win.DWORD]
        locate.restype = win.DWORD
        root = win.DWORD()
        self.assertEqual(locate(ct.byref(root), None, 0), win.CR_SUCCESS)
        self.assertTrue(api.device_id(root.value))
        self.assertIsNone(api.parent(root.value))
        self.assertIsInstance(api.location_paths(root.value), list)


if __name__ == "__main__":
    unittest.main()
