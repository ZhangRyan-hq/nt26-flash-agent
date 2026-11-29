"""Windows platform integration with fake USB/serial peers, never real I/O.

The one native Windows serial test constructs a CLOSED pyserial object only.
Flash backup tests read a deterministic in-memory peer into a temporary folder.
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from nt26flash import devices
from nt26flash import __main__ as cli
from nt26flash import windows_devices
from nt26flash.package import FLASH_BASE, FLASH_SIZE


LOCATION = "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(3)"
OTHER_LOCATION = "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(4)"


def runtime(port="COM3", location=LOCATION, interface=3):
    return devices.DevicePort(port, port, 0x3505, 3, "runtime", interface, location)


def rom(port="COM10", location=LOCATION):
    return devices.DevicePort(port, port, 0x17D1, 1, "rom", 0, location)


def identity(device):
    return {"vid": device.vid, "pid": device.pid,
            "interface_number": device.interface_number,
            "physical_location": device.physical_location}


class ClosedSerialPeer:
    """Record the exact settings at open; serve fixed AT replies afterward."""
    def __init__(self):
        self.port = None
        self.dtr = True
        self.rts = True
        self.settings_at_open = None
        self.writes = []
        self.closed = False
        self.replies = iter([b"OK\r\n", b"F6D_A_V0101\r\n", b"OK\r\n"])

    def open(self):
        self.settings_at_open = (self.port, self.dtr, self.rts)

    def close(self):
        self.closed = True

    def reset_input_buffer(self):
        pass

    def flush(self):
        pass

    def write(self, data):
        self.writes.append(data)
        return len(data)

    def readline(self):
        return next(self.replies)


class WindowsIntegrationTests(unittest.TestCase):
    def setUp(self):
        platform_patch = patch.object(devices, "_WINDOWS", True)
        platform_patch.start()
        self.addCleanup(platform_patch.stop)

    def test_enumeration_uses_usb_identity_without_opening_serial(self):
        enumeration = SimpleNamespace(comports=Mock(return_value=[
            SimpleNamespace(device="com3", vid=0x3505, pid=3),
            SimpleNamespace(device=r"\\.\COM10", vid=0x17D1, pid=1),
            SimpleNamespace(device="COM10", vid=0x17D1, pid=1),
            SimpleNamespace(device="COM8", vid=0x0403, pid=0x6010),
        ]))
        with patch.object(windows_devices, "enumerate_identities", return_value={
                "COM3": identity(runtime()), "COM10": identity(rom())}), \
                patch.object(devices.importlib, "import_module", return_value=enumeration) as imports:
            ports = devices.enumerate_devices()
        imports.assert_called_once_with("serial.tools.list_ports")
        self.assertEqual(len(ports), 3)
        self.assertEqual(devices.select_device(ports, port="com3").realpath, "COM3")
        self.assertEqual(devices.select_device(ports, "rom", port=r"\\.\COM10").realpath, "COM10")
        self.assertEqual(next(p for p in ports if p.realpath == "COM8").role, "other")

    def test_pyserial_vid_alone_does_not_authorize_port(self):
        enumeration = SimpleNamespace(comports=Mock(return_value=[
            SimpleNamespace(device="COM3", vid=0x3505, pid=3)]))
        with patch.object(windows_devices, "enumerate_identities", return_value={}), \
                patch.object(devices.importlib, "import_module", return_value=enumeration):
            ports = devices.enumerate_devices()
        self.assertEqual(ports[0].role, "runtime")
        self.assertIsNone(ports[0].physical_location)
        with self.assertRaises(devices.DeviceError):
            devices.select_device(ports, port="COM3")

    def test_selection_rejects_diagnostic_missing_identity_and_ambiguity(self):
        for bad in (runtime(interface=2), runtime(interface=4),
                    runtime(interface=None), runtime(location=None)):
            with self.subTest(bad=bad), self.assertRaises(devices.DeviceError):
                devices.select_device([bad], port="COM3")
        ports = [runtime(), runtime("COM7", OTHER_LOCATION)]
        with self.assertRaises(devices.DeviceError):
            devices.select_device(ports)
        self.assertEqual(devices.select_device(ports, port="com7"), ports[1])

    def test_com_reassignment_fails_before_serial_import_or_open(self):
        for changed in ({}, identity(runtime(location=OTHER_LOCATION)), identity(runtime(interface=2)),
                        identity(rom("COM3"))):
            with self.subTest(changed=changed), \
                    patch.object(windows_devices, "enumerate_identities", return_value={"COM3": changed}), \
                    patch.object(devices.importlib, "import_module") as imports:
                with self.assertRaises(devices.DeviceError):
                    devices.probe_at(runtime())
                imports.assert_not_called()

    def test_probe_sets_closed_port_modem_lines_and_exclusivity(self):
        peer = ClosedSerialPeer()
        serial_module = SimpleNamespace(Serial=Mock(return_value=peer), SerialException=OSError)
        with patch.object(windows_devices, "enumerate_identities", return_value={"COM3": identity(runtime())}), \
                patch.object(devices.importlib, "import_module", return_value=serial_module):
            result = devices.probe_at(runtime())
        kwargs = serial_module.Serial.call_args.kwargs
        self.assertIsNone(kwargs["port"])
        self.assertIs(kwargs["exclusive"], True)
        self.assertFalse(kwargs["rtscts"])
        self.assertFalse(kwargs["dsrdtr"])
        self.assertEqual(peer.settings_at_open, ("COM3", False, False))
        self.assertEqual(peer.writes, [b"AT\r\n", b"AT+CGMR\r\n"])
        self.assertTrue(peer.closed)
        self.assertEqual(result["firmware_version"], "F6D_A_V0101")

    def test_busy_windows_port_closes_without_commands(self):
        peer = ClosedSerialPeer()
        peer.open = Mock(side_effect=PermissionError("COM3 is in use"))
        serial_module = SimpleNamespace(Serial=Mock(return_value=peer), SerialException=OSError)
        with patch.object(windows_devices, "enumerate_identities", return_value={"COM3": identity(runtime())}), \
                patch.object(devices.importlib, "import_module", return_value=serial_module):
            with self.assertRaises(devices.DeviceError):
                devices.probe_at(runtime())
        self.assertEqual(peer.writes, [])
        self.assertTrue(peer.closed)

    def test_rom_change_selects_new_com_at_same_usb_location(self):
        args = SimpleNamespace(port=None, at_port="com3", enter_rom=True)
        unrelated = rom("COM12", OTHER_LOCATION)
        with patch.object(cli, "enumerate_devices", side_effect=[
                [runtime(), unrelated], [unrelated], [unrelated, rom()]]), \
                patch.object(cli, "enter_rom", return_value={"physical_location": LOCATION}) as enter, \
                patch.object(cli.time, "monotonic", side_effect=[0, 0, 1]), \
                patch.object(cli.time, "sleep"), contextlib.redirect_stderr(io.StringIO()):
            selected = cli.wait_rom(args)
        enter.assert_called_once_with(runtime())
        self.assertEqual(selected.realpath, "COM10")
        self.assertEqual(selected.physical_location, LOCATION)

    def test_other_board_rom_times_out_without_fallback(self):
        args = SimpleNamespace(port=None, at_port="COM3", enter_rom=True)
        with patch.object(cli, "enumerate_devices", side_effect=[
                [runtime()], [rom("COM12", OTHER_LOCATION)]]), \
                patch.object(cli, "enter_rom", return_value={"physical_location": LOCATION}), \
                patch.object(cli.time, "monotonic", side_effect=[0, 0, 21]), \
                patch.object(cli.time, "sleep"), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(devices.DeviceError):
                cli.wait_rom(args)

    def test_rom_identity_is_rechecked_before_transport_open(self):
        args = SimpleNamespace(agent=None)
        changed = rom("COM10", OTHER_LOCATION)
        with patch.object(cli, "load_agent_file", return_value=b"agent"), \
                patch.object(cli, "wait_rom", return_value=rom()), \
                patch.object(cli, "enumerate_devices", return_value=[changed]), \
                patch.object(cli.SerialTransport, "open") as transport:
            with self.assertRaises(devices.DeviceError):
                with cli.connected(args):
                    self.fail("Changed USB identity must not connect")
        transport.assert_not_called()


class BinaryBackupTests(unittest.TestCase):
    def test_full_backup_preserves_every_byte_and_records_persisted_hash(self):
        # Includes LF, CR, CRLF across repetitions, NUL and Ctrl-Z throughout.
        block = bytes(range(256)) + b"\r\n\x1a\x00"
        data = (block * ((FLASH_SIZE + len(block) - 1) // len(block)))[:FLASH_SIZE]
        reads = []

        def read_memory(address, size):
            reads.append((address, size))
            start = address - FLASH_BASE
            return data[start:start + size]

        session = SimpleNamespace(read_memory=read_memory)
        with tempfile.TemporaryDirectory(prefix="nt26 binary ") as tmp:
            directory = Path(tmp) / "备份 with spaces"
            directory.mkdir()
            with patch.object(cli.os, "open", wraps=os.open) as opened, \
                    contextlib.redirect_stderr(io.StringIO()):
                returned = cli.backup_flash(session, directory)
            self.assertEqual(returned, data)
            self.assertEqual((directory / "flash-before.bin").read_bytes(), data)
            record = json.loads((directory / "backup.json").read_text(encoding="utf-8"))
            self.assertEqual(record["size"], FLASH_SIZE)
            self.assertEqual(record["sha256"], hashlib.sha256(data).hexdigest())
            self.assertEqual(sum(size for _, size in reads), FLASH_SIZE)
            self.assertEqual(reads[0][0], FLASH_BASE)
            self.assertEqual(reads[-1][0] + reads[-1][1], FLASH_BASE + FLASH_SIZE)
            if hasattr(os, "O_BINARY"):
                self.assertTrue(opened.call_args.args[1] & os.O_BINARY)

    @unittest.skipUnless(sys.platform == "win32", "Native Windows pyserial construction")
    def test_native_pyserial_accepts_exclusive_closed_port(self):
        import serial
        peer = serial.Serial(port=None, exclusive=True, rtscts=False, dsrdtr=False)
        try:
            self.assertFalse(peer.is_open)
            self.assertTrue(peer.exclusive)
            peer.dtr = False
            peer.rts = False
        finally:
            peer.close()


if __name__ == "__main__":
    unittest.main()
