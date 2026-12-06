"""The company a Windows executable names, chosen by whoever builds it."""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from py2bin.windows_icon import (  # noqa: E402
    DEFAULT_PUBLISHER,
    RT_VERSION,
    _version_resources,
    install_windows_identity,
)


def _string(blob: bytes, key: str) -> str:
    """A value out of a version resource's string table."""

    spelled = key.encode("utf-16-le") + b"\0\0"
    at = blob.index(spelled)
    start = (at + len(spelled) + 3) & ~3
    end = start
    while blob[end : end + 2] != b"\0\0":
        end += 2
    return blob[start:end].decode("utf-16-le")


def _version_blob(image: bytes) -> bytes:
    """The version resource of a PE, found the way a reader finds it."""

    pe = struct.unpack_from("<I", image, 0x3C)[0]
    count = struct.unpack_from("<H", image, pe + 6)[0]
    optional_size = struct.unpack_from("<H", image, pe + 20)[0]
    optional = pe + 24
    wide = struct.unpack_from("<H", image, optional)[0] == 0x20B
    rva = struct.unpack_from("<I", image, optional + (112 if wide else 96) + 16)[0]
    sections = []
    for index in range(count):
        at = optional + optional_size + index * 40
        size, address, raw_size, raw = struct.unpack_from("<IIII", image, at + 8)
        sections.append((address, max(size, raw_size), raw))

    def offset(address: int) -> int:
        for start, size, raw in sections:
            if start <= address < start + size:
                return raw + address - start
        raise AssertionError("an address outside every section")

    base = offset(rva)

    def walk(at: int, path: list[int]):
        named, numbered = struct.unpack_from("<HH", image, at + 12)
        for index in range(named + numbered):
            identity, child = struct.unpack_from("<II", image, at + 16 + index * 8)
            if child & 0x80000000:
                yield from walk(base + (child & 0x7FFFFFFF), [*path, identity])
            else:
                where, size = struct.unpack_from("<II", image, base + child)
                yield [*path, identity], image[offset(where) : offset(where) + size]

    for path, blob in walk(base, []):
        if path[0] == RT_VERSION:
            return blob
    raise AssertionError("no version resource")


class ThePublisherOfAnExecutable(unittest.TestCase):
    def test_it_is_the_name_given(self):
        blob = _version_resources("App", "1.0.0.0", "Example Studio 工作室")[
            (RT_VERSION, 1, 0x0409)
        ].data
        self.assertEqual(_string(blob, "CompanyName"), "Example Studio 工作室")
        self.assertEqual(_string(blob, "ProductName"), "App")

    def test_nothing_said_is_what_it_was(self):
        blob = _version_resources("App", "1.0.0.0")[(RT_VERSION, 1, 0x0409)].data
        self.assertEqual(_string(blob, "CompanyName"), DEFAULT_PUBLISHER)

    def test_a_name_of_nothing_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "none.exe"
            for name in ("", "   ", "two\nlines"):
                with self.assertRaises(ValueError):
                    install_windows_identity(
                        missing, "App", version="1.0.0.0", publisher=name
                    )

    def test_a_compiled_c_program_names_it(self):
        """Read back out of the file, not out of what was meant to go in."""

        from py2bin.c_native import compile_c_native

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "hello.c"
            source.write_text("int main(void){ return 0; }\n")
            built = compile_c_native(
                source, root / "hello.exe", target="windows-x86_64", clean=True
            )
            install_windows_identity(
                built.artifact, "hello", version="1.0.0.0", publisher="Example Studio"
            )
            blob = _version_blob(built.artifact.read_bytes())
            self.assertEqual(_string(blob, "CompanyName"), "Example Studio")
            self.assertEqual(_string(blob, "OriginalFilename"), "hello.exe")

    def test_the_file_everything_is_folded_into_names_it_too(self):
        """Folding makes a new executable around the program.

        The program inside named its publisher and the one file somebody is
        handed said `python-to-binary`.
        """

        from py2bin.c_native import compile_c_native
        from py2bin.onefile import pack_beside_executable

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "hello.c"
            source.write_text("int main(void){ return 0; }\n")
            (root / "dist" / "web").mkdir(parents=True)
            (root / "dist" / "web" / "index.html").write_text("<p>hi</p>\n")
            built = compile_c_native(
                source, root / "dist" / "hello.exe", target="windows-x86_64"
            )
            pack_beside_executable(
                built.artifact, "windows-x86_64", ["web"], "Example Studio"
            )
            blob = _version_blob(built.artifact.read_bytes())
            self.assertEqual(_string(blob, "CompanyName"), "Example Studio")

    def test_the_commands_take_it(self):
        from py2bin.cli import _parser

        parser = _parser()
        for command in (
            ["freeze", "app.py", "-o", "out.exe"],
            ["compile-capi", "app.py", "-o", "out.exe"],
            ["make"],
        ):
            options = parser.parse_args([*command, "--publisher", "Example Studio"])
            self.assertEqual(options.publisher, "Example Studio")

    @unittest.skipIf(sys.platform == "win32", "Windows has somewhere to say it")
    def test_a_target_with_nowhere_to_say_it_is_told(self):
        from py2bin.freezer import freeze

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "app.py"
            entry.write_text("print(1)\n")
            with self.assertRaises(ValueError) as refused:
                # The host's own target, so nothing else is in the way.
                freeze(entry, root / "out", publisher="Example Studio")
            self.assertIn("--publisher", str(refused.exception))


if __name__ == "__main__":
    unittest.main()
