#!/usr/bin/env python3
"""Maintainer helper: regenerate integrity manifest and portable ZIP offline."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOP_FILES = ("LICENSE", "AGENTS.md", "SKILL.md", "README.md", "requirements.txt",
             "agent-tool.json", "PACKAGE_VALIDATION.json", ".gitignore", ".gitattributes")
DIRECTORIES = ("agents", "references", "scripts", "tool", ".github")


def package_files():
    files = [ROOT / name for name in TOP_FILES]
    for name in DIRECTORIES:
        files.extend(p for p in (ROOT / name).rglob("*") if p.is_file()
                     and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".pyo"))
    return sorted(files, key=lambda p: p.relative_to(ROOT).as_posix())


def main():
    version = json.loads((ROOT / "agent-tool.json").read_text(encoding="utf-8"))["package_version"]
    files = package_files()
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(ROOT).as_posix()}\n"
             for p in files]
    manifest = ROOT / "SHA256SUMS"
    manifest.write_bytes("".join(lines).encode("utf-8"))
    destination = ROOT / "releases" / f"nt26-flash-agent-{version}.zip"
    destination.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files + [manifest]:
            relative = path.relative_to(ROOT).as_posix()
            entry = zipfile.ZipInfo(f"nt26-flash-agent-{version}/{relative}", (2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            mode = 0o755 if (relative in ("scripts/nt26-flash", "tool/nt26-flash") or
                                (relative.startswith("scripts/") and relative.endswith(".py"))) else 0o644
            entry.external_attr = (0o100000 | mode) << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, path.read_bytes())
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    destination.with_suffix(".zip.sha256").write_bytes(f"{digest}  {destination.name}\n".encode("ascii"))
    print(json.dumps({"archive": str(destination), "sha256": digest, "files": len(files) + 1}))


if __name__ == "__main__":
    main()
