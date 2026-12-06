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
        from py2bin.cli import _identity_from, _parser

        parser = _parser()
        said = [
            "--publisher", "Example Studio",
            "--product", "Example",
            "--description", "Example editor",
            "--app-version", "2.1.0",
            "--copyright", "(c) 2026 Example Studio",
        ]
        for command in (
            ["freeze", "app.py", "-o", "out.exe"],
            ["compile-capi", "app.py", "-o", "out.exe"],
            ["make"],
        ):
            identity = _identity_from(parser.parse_args([*command, *said]))
            # Spelled back as the options that said it, which is how the
            # three questions hand it on to the command underneath.
            self.assertEqual(identity.arguments(), said)
            self.assertIsNone(_identity_from(parser.parse_args(command)))

    def test_all_of_what_it_says_of_itself(self):
        from py2bin.windows_icon import Identity

        blob = _version_resources(
            "app",
            "1.0.0.0",
            Identity(
                publisher="Example Studio",
                product="Example",
                description="Example editor",
                version="2.1.0",
                copyright="(c) 2026 Example Studio",
            ),
        )[(RT_VERSION, 1, 0x0409)].data
        self.assertEqual(_string(blob, "CompanyName"), "Example Studio")
        self.assertEqual(_string(blob, "ProductName"), "Example")
        self.assertEqual(_string(blob, "FileDescription"), "Example editor")
        self.assertEqual(_string(blob, "FileVersion"), "2.1.0")
        self.assertEqual(_string(blob, "ProductVersion"), "2.1.0")
        self.assertEqual(_string(blob, "LegalCopyright"), "(c) 2026 Example Studio")
        # The name the file was built under is not something to choose.
        self.assertEqual(_string(blob, "OriginalFilename"), "app.exe")
        # And the numbers a reader compares, beside the text it shows.
        signature = blob.index(struct.pack("<I", 0xFEEF04BD))
        most, least = struct.unpack_from("<II", blob, signature + 8)
        self.assertEqual((most >> 16, most & 0xFFFF, least >> 16, least & 0xFFFF), (2, 1, 0, 0))

    def test_no_copyright_line_unless_one_is_given(self):
        blob = _version_resources("app", "1.0.0.0", "Example Studio")[
            (RT_VERSION, 1, 0x0409)
        ].data
        self.assertNotIn("LegalCopyright".encode("utf-16-le"), blob)

    def test_a_version_that_does_not_fit_is_refused(self):
        from py2bin.windows_icon import Identity

        for version in ("2.1-beta", "1.2.3.4.5", "70000.1", "v2", "1..2"):
            with self.assertRaises(ValueError, msg=version):
                Identity(version=version).checked()
        self.assertEqual(Identity(version="2.1").checked().version, "2.1")

    def test_build_py_takes_every_one_and_explains_it(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "py2bin_build_script", Path(__file__).resolve().parents[1] / "build.py"
        )
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        answers = script._read_arguments(
            [
                "app.cpp",
                "--publisher", "Example Studio",
                "--product", "Example",
                "--description", "Example editor",
                "--app-version", "2.1.0",
                "--copyright", "(c) 2026 Example Studio",
            ]
        )
        self.assertEqual(answers["publisher"], "Example Studio")
        self.assertEqual(answers["app_version"], "2.1.0")
        self.assertEqual(answers["copyright"], "(c) 2026 Example Studio")
        # Every option it takes is one --help explains, and the other way.
        explained = {
            piece.rstrip(",")
            for _heading, options in script._EXPLAINED
            for spelled, _why in options
            for piece in spelled.split()
            if piece.startswith("-")
        }
        taken = set(script._TAKES_A_VALUE) | set(script._SWITCHES)
        self.assertEqual(explained, taken)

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
