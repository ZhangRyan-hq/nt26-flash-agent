#!/usr/bin/env python3
"""Offline distribution checks from a relocated Unicode/space path. No USB I/O."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]


def run(root, script, *args, expected=0):
    result = subprocess.run([sys.executable, str(root / "scripts" / script), *args],
                            cwd=root.parent, capture_output=True, encoding="utf-8",
                            env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"},
                            timeout=60)
    if result.returncode != expected:
        raise AssertionError(f"{script}: exit {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result


def main():
    metadata = json.loads((ROOT / "agent-tool.json").read_text(encoding="utf-8"))
    version = metadata["package_version"]
    archive = ROOT / "releases" / f"nt26-flash-agent-{version}.zip"
    with tempfile.TemporaryDirectory(prefix="nt26 offline ") as tmp:
        relocated = Path(tmp) / "中文 package with spaces"
        relocated.mkdir()
        manifest = (ROOT / "SHA256SUMS").read_text(encoding="utf-8")
        names = [line.split("  ", 1)[1] for line in manifest.splitlines()]
        for name in names + ["SHA256SUMS"]:
            target = relocated / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        status = json.loads(run(relocated, "check-environment.py").stdout)
        assert status["ready_hardware_dependencies"] and not status["serial_ports_opened"]
        assert run(relocated, "nt26-flash", "--version").stdout.strip() == metadata["tool_version"]
        run(relocated, "nt26-flash", "--help")
        run(relocated, "nt26-flash", "flash", "missing.binpkg", expected=2)
        # Synthetic container is deliberately created only in the temporary test area.
        sys.path[:0] = [str(ROOT / "tool"), str(ROOT / "tool/tests")]
        from test_package import fixture
        firmware = Path(tmp) / "测试 firmware.binpkg"
        firmware.write_bytes(fixture()[0])
        for mode in ("full", "app"):
            plan = json.loads(run(relocated, "nt26-flash", "inspect", str(firmware), "--mode", mode).stdout)
            assert plan["mode"] == mode and plan["whole_flash_erase"] is False
        # Hash mismatch is rejected before any device enumeration/open.
        run(relocated, "nt26-flash", "flash", str(firmware), "--confirm-sha256", "0" * 64,
            "--backup-dir", str(Path(tmp) / "must not exist"), expected=1)
        assert not (Path(tmp) / "must not exist").exists()
        (relocated / "tool/assets/ec718pm-agentboot-usb.bin").write_bytes(b"corrupt fixture")
        failed = json.loads(run(relocated, "check-environment.py", expected=1).stdout)
        assert not failed["integrity"]["ok"]
        assert not failed["ready_hardware_dependencies"]
        if archive.exists():
            expected_digest = archive.with_suffix(".zip.sha256").read_text().split()[0]
            assert hashlib.sha256(archive.read_bytes()).hexdigest() == expected_digest
            with zipfile.ZipFile(archive) as zipped:
                prefix = f"nt26-flash-agent-{version}/"
                assert set(zipped.namelist()) == {prefix + n for n in names + ["SHA256SUMS"]}
                for name in names + ["SHA256SUMS"]:
                    assert zipped.read(prefix + name) == (ROOT / name).read_bytes(), name
    print(json.dumps({"success": True, "relocated_unicode_paths": True,
                      "synthetic_inspect_modes": ["full", "app"],
                      "bad_hash_rejected": True, "corrupt_asset_rejected": True,
                      "archive_checked": archive.exists(), "hardware_accessed": False}))


if __name__ == "__main__":
    main()
