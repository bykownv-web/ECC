#!/usr/bin/env python3
"""Pack an unsigned .app into an IPA Sideloadly can re-sign.

The archive root is Payload/<display>.app. File names inside the zip are
UTF-8 (flag bit 11). The Mach-O keeps its executable bit. Code signature
leftovers are dropped so Sideloadly can sign a clean bundle.
"""

from __future__ import annotations

import argparse
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path

SKIP_NAMES = {"_CodeSignature", "embedded.mobileprovision", ".DS_Store", "__MACOSX"}


def _zip_info(name: str, mode: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name)
    info.flag_bits |= 0x800
    info.external_attr = mode << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    return info


def package(app: Path, output: Path, bundle_name: str) -> None:
    if not app.is_dir():
        raise SystemExit(f"App bundle not found: {app}")
    executable = app / "Jarvis"
    if not executable.is_file():
        raise SystemExit(f"Missing executable: {executable}")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="jarvis-ipa-") as temp:
        payload = Path(temp) / "Payload"
        dest = payload / bundle_name
        shutil.copytree(app, dest, symlinks=True)
        for skip in SKIP_NAMES:
            leftover = dest / skip
            if leftover.is_dir():
                shutil.rmtree(leftover)
            elif leftover.exists():
                leftover.unlink()

        with zipfile.ZipFile(output, "w") as archive:
            payload_info = _zip_info("Payload/", 0o40755)
            payload_info.compress_type = zipfile.ZIP_STORED
            archive.writestr(payload_info, b"")
            bundle_info = _zip_info(f"Payload/{bundle_name}/", 0o40755)
            bundle_info.compress_type = zipfile.ZIP_STORED
            archive.writestr(bundle_info, b"")

            files = sorted(path for path in dest.rglob("*") if path.is_file() and not _skipped(path, dest))
            for path in files:
                relative = path.relative_to(payload.parent).as_posix()
                mode = 0o100755 if path.stat().st_mode & stat.S_IXUSR else 0o100644
                info = _zip_info(relative, mode)
                archive.writestr(info, path.read_bytes())

    _verify(output, bundle_name)


def _skipped(path: Path, bundle: Path) -> bool:
    return any(part in SKIP_NAMES for part in path.relative_to(bundle).parts)


def _verify(ipa: Path, bundle_name: str) -> None:
    with zipfile.ZipFile(ipa) as archive:
        names = archive.namelist()
        plist = f"Payload/{bundle_name}/Info.plist"
        binary = f"Payload/{bundle_name}/Jarvis"
        if plist not in names or binary not in names:
            raise SystemExit(f"IPA is missing {plist} or {binary}")
        for required in (plist, binary):
            info = archive.getinfo(required)
            if not info.flag_bits & 0x800:
                raise SystemExit(f"{required} is not marked UTF-8")
        binary_info = archive.getinfo(binary)
        unix_mode = binary_info.external_attr >> 16
        if unix_mode & 0o111 == 0:
            raise SystemExit("Jarvis executable is not marked executable in the IPA")
    print(f"wrote {ipa} ({ipa.stat().st_size} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bundle-name", default="Джарвис.app")
    args = parser.parse_args()
    package(args.app, args.output, args.bundle_name)


if __name__ == "__main__":
    main()
