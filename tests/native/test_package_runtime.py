"""Tests for the platform library header checks of the runtime packager."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tools/native/package_runtime.py"
SPEC = importlib.util.spec_from_file_location("package_runtime", MODULE_PATH)
assert SPEC and SPEC.loader
packager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packager)


def elf(cls: int = 2, machine: int = 183, kind: int = 3) -> bytes:
    """ELF header per the System V gABI: EI_CLASS 2 is ELF64, EI_DATA 1 little-endian, e_type 3 ET_DYN."""
    ident = b"\x7fELF" + bytes([cls, 1, 1]) + bytes(9)
    return ident + struct.pack("<HH", kind, machine) + bytes(40)


def pe(machine: int = 0x8664, characteristics: int = 0x2022, magic: int = 0x20B) -> bytes:
    """PE image per the Microsoft PE format: MZ stub, e_lfanew at 0x3C, signature, COFF header, optional header magic."""
    stub = b"MZ" + bytes(0x3A) + struct.pack("<I", 0x40)
    coff = struct.pack("<HHIIIHH", machine, 1, 0, 0, 0, 240, characteristics)
    return stub + b"PE\0\0" + coff + struct.pack("<H", magic) + bytes(64)


class LibraryHeaderTests(unittest.TestCase):
    def check(self, platform: str, data: bytes) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "lib"
            path.write_bytes(data)
            packager.validate_library(platform, path)

    def test_platform_file_names(self) -> None:
        """Protects: the file names the .gdextension maps for the new platforms.
        Truth: the platform keys and names the packet fixes (windows.x86_64, android.arm64)."""
        self.assertEqual(packager.PLATFORMS["windows.x86_64"], "libov_toolkit.windows.x86_64.dll")
        self.assertEqual(packager.PLATFORMS["android.arm64"], "libov_toolkit.android.arm64.so")

    def test_windows_accepts_x86_64_dll(self) -> None:
        """Protects: a valid Windows x86-64 DLL is packaged.
        Truth: PE format: machine 0x8664, DLL characteristic 0x2000, optional magic 0x20B."""
        self.check("windows.x86_64", pe())

    def test_windows_rejects_wrong_machine(self) -> None:
        """Protects: an ARM64 or x86 PE is not packaged as x86_64.
        Truth: PE machine 0xAA64 is ARM64 and 0x14C is x86."""
        for machine in (0xAA64, 0x14C):
            with self.assertRaises(ValueError):
                self.check("windows.x86_64", pe(machine=machine))

    def test_windows_rejects_executable(self) -> None:
        """Protects: an .exe is not packaged as a library.
        Truth: PE characteristics without IMAGE_FILE_DLL (0x2000)."""
        with self.assertRaises(ValueError):
            self.check("windows.x86_64", pe(characteristics=0x0022))

    def test_windows_rejects_pe32_and_non_pe(self) -> None:
        """Protects: a 32-bit image, an ELF or an archive is not packaged as a Windows library.
        Truth: PE32 optional magic is 0x10B; a DOS header begins 'MZ'; an ELF begins 0x7F 'ELF'."""
        for data in (pe(magic=0x10B), pe().replace(b"MZ", b"ZM", 1), elf(), b"!<arch>\n" + bytes(300)):
            with self.assertRaises(ValueError):
                self.check("windows.x86_64", data)

    def test_windows_truncated_or_out_of_range_headers_raise_value_error(self) -> None:
        """Protects: short files and bad e_lfanew values give ValueError, never struct.error.
        Truth: the optional header magic is 2 bytes at e_lfanew + 24; e_lfanew must be >= 0x40, past the DOS header."""
        good = pe()
        pe_at = 0x40
        coff = struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, 240, 0x2022)
        overlapped = b"MZ" + bytes(0x1E) + b"PE\0\0" + coff + struct.pack("<H", 0x20B) + bytes(2) + struct.pack("<I", 0x20) + bytes(64)
        cases = {
            "cut after COFF header": good[:pe_at + 24],
            "cut inside magic": good[:pe_at + 25],
            "empty": b"",
            "shorter than e_lfanew field": b"MZ" + bytes(10),
            "e_lfanew at end of 256 bytes": good[:0x3C] + struct.pack("<I", 254) + good[0x40:].ljust(256, b"\0")[:216],
            "e_lfanew beyond header": good[:0x3C] + struct.pack("<I", 0x10000) + good[0x40:],
            "e_lfanew inside DOS header": overlapped,
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.check("windows.x86_64", data)

    def test_android_error_names_android(self) -> None:
        """Protects: an Android failure is not reported as a Linux one.
        Truth: the packet requires the Android branch message to say Android."""
        with self.assertRaisesRegex(ValueError, "^Android"):
            self.check("android.arm64", elf(machine=62))
        with self.assertRaisesRegex(ValueError, "^Linux"):
            self.check("linux.arm64", elf(machine=62))

    def test_android_accepts_arm64_elf_shared_object(self) -> None:
        """Protects: a valid Android arm64 library is packaged.
        Truth: ELF64 little-endian ET_DYN with e_machine 183 (EM_AARCH64)."""
        self.check("android.arm64", elf())

    def test_android_rejects_wrong_class_machine_and_type(self) -> None:
        """Protects: ELF32, x86-64 and non-shared-object files are not packaged as Android arm64.
        Truth: EI_CLASS 1 is ELF32, EI_DATA 2 is big-endian, EM_X86_64 is 62, ET_EXEC is 2."""
        big_endian = elf()[:5] + b"\x02" + elf()[6:]
        for data in (elf(cls=1), big_endian, elf(machine=62), elf(kind=2), pe()):
            with self.assertRaises(ValueError):
                self.check("android.arm64", data)

    def test_existing_linux_checks_unchanged(self) -> None:
        """Protects: Linux validation keeps accepting its own machines and rejecting the other one.
        Truth: EM_AARCH64 183 and EM_X86_64 62."""
        self.check("linux.arm64", elf(machine=183))
        self.check("linux.x86_64", elf(machine=62))
        with self.assertRaises(ValueError):
            self.check("linux.x86_64", elf(machine=183))


if __name__ == "__main__":
    unittest.main()
