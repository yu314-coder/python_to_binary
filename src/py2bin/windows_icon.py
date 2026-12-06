from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path


RT_ICON = 3
RT_GROUP_ICON = 14
RT_VERSION = 16


@dataclass(frozen=True, slots=True)
class ResourceBlob:
    data: bytes
    codepage: int = 0


def _align(value: int, alignment: int) -> int:
    return (value + alignment - 1) & -alignment


def _pe_layout(image: bytes) -> dict[str, object]:
    if len(image) < 0x100 or image[:2] != b"MZ":
        raise ValueError("Windows icon target is not a PE executable")
    pe_offset = struct.unpack_from("<I", image, 0x3C)[0]
    if image[pe_offset : pe_offset + 4] != b"PE\0\0":
        raise ValueError("Windows icon target has no PE signature")
    coff = pe_offset + 4
    section_count = struct.unpack_from("<H", image, coff + 2)[0]
    optional_size = struct.unpack_from("<H", image, coff + 16)[0]
    optional = coff + 20
    if struct.unpack_from("<H", image, optional)[0] != 0x20B:
        raise ValueError("Windows icon target must be PE32+")
    section_alignment, file_alignment = struct.unpack_from(
        "<II", image, optional + 32
    )
    size_of_headers = struct.unpack_from("<I", image, optional + 60)[0]
    sections_offset = optional + optional_size
    sections: list[tuple[int, int, int, int]] = []
    for index in range(section_count):
        offset = sections_offset + index * 40
        virtual_size, virtual_address, raw_size, raw_offset = struct.unpack_from(
            "<IIII", image, offset + 8
        )
        sections.append((virtual_address, virtual_size, raw_offset, raw_size))
    return {
        "pe": pe_offset,
        "coff": coff,
        "optional": optional,
        "sections_offset": sections_offset,
        "section_count": section_count,
        "section_alignment": section_alignment,
        "file_alignment": file_alignment,
        "size_of_headers": size_of_headers,
        "sections": sections,
    }


def _rva_to_offset(
    rva: int, sections: list[tuple[int, int, int, int]]
) -> int:
    for virtual_address, virtual_size, raw_offset, raw_size in sections:
        extent = max(virtual_size, raw_size)
        if virtual_address <= rva < virtual_address + extent:
            return raw_offset + (rva - virtual_address)
    raise ValueError(f"PE resource RVA 0x{rva:x} is outside every section")


def _existing_resources(
    image: bytes, layout: dict[str, object]
) -> dict[tuple[int, int, int], ResourceBlob]:
    optional = int(layout["optional"])
    resource_rva, resource_size = struct.unpack_from("<II", image, optional + 112 + 16)
    if not resource_rva or not resource_size:
        return {}
    sections = list(layout["sections"])
    resource_offset = _rva_to_offset(resource_rva, sections)
    resources: dict[tuple[int, int, int], ResourceBlob] = {}

    def walk(directory_offset: int, identifiers: tuple[int, ...]) -> None:
        absolute = resource_offset + directory_offset
        if absolute + 16 > len(image):
            raise ValueError("PE resource directory is truncated")
        named, numeric = struct.unpack_from("<HH", image, absolute + 12)
        count = named + numeric
        for index in range(count):
            entry = absolute + 16 + index * 8
            if entry + 8 > len(image):
                raise ValueError("PE resource entry is truncated")
            name, child = struct.unpack_from("<II", image, entry)
            if name & 0x80000000:
                # Python's executable resources use numeric identifiers. Skip
                # an unfamiliar named leaf rather than mis-encoding its name.
                continue
            identifier = name & 0xFFFF
            if child & 0x80000000:
                walk(child & 0x7FFFFFFF, identifiers + (identifier,))
                continue
            data_entry = resource_offset + child
            if data_entry + 16 > len(image):
                raise ValueError("PE resource data entry is truncated")
            data_rva, size, codepage, _reserved = struct.unpack_from(
                "<IIII", image, data_entry
            )
            data_offset = _rva_to_offset(data_rva, sections)
            if data_offset + size > len(image):
                raise ValueError("PE resource data points outside the executable")
            if len(identifiers) == 2:
                key = (identifiers[0], identifiers[1], identifier)
                resources[key] = ResourceBlob(
                    image[data_offset : data_offset + size], codepage
                )

    walk(0, ())
    return resources


def _ico_resources(icon: bytes) -> dict[tuple[int, int, int], ResourceBlob]:
    if len(icon) < 6:
        raise ValueError("ICO header is truncated")
    reserved, image_type, count = struct.unpack_from("<HHH", icon)
    if reserved != 0 or image_type != 1 or not count:
        raise ValueError("Windows executable icon must be a non-empty ICO file")
    if 6 + count * 16 > len(icon):
        raise ValueError("ICO directory is truncated")
    group = bytearray(struct.pack("<HHH", 0, 1, count))
    resources: dict[tuple[int, int, int], ResourceBlob] = {}
    for index in range(count):
        entry = struct.unpack_from("<BBBBHHII", icon, 6 + index * 16)
        width, height, colors, reserved_byte, planes, bits, size, offset = entry
        if offset < 6 + count * 16 or offset + size > len(icon):
            raise ValueError(f"ICO frame {index} points outside the file")
        resource_id = index + 1
        resources[(RT_ICON, resource_id, 0x0409)] = ResourceBlob(
            icon[offset : offset + size]
        )
        group.extend(
            struct.pack(
                "<BBBBHHIH",
                width,
                height,
                colors,
                reserved_byte,
                planes,
                bits,
                size,
                resource_id,
            )
        )
    resources[(RT_GROUP_ICON, 1, 0x0409)] = ResourceBlob(bytes(group))
    return resources


def _version_block(
    key: str,
    *,
    value: bytes = b"",
    value_length: int = 0,
    value_type: int = 0,
    children: tuple[bytes, ...] = (),
) -> bytes:
    output = bytearray(b"\0" * 6)
    output.extend(key.encode("utf-16-le") + b"\0\0")
    while len(output) % 4:
        output.append(0)
    output.extend(value)
    while len(output) % 4:
        output.append(0)
    for child in children:
        output.extend(child)
        while len(output) % 4:
            output.append(0)
    struct.pack_into("<HHH", output, 0, len(output), value_length, value_type)
    return bytes(output)


def _version_string(key: str, value: str) -> bytes:
    encoded = value.encode("utf-16-le") + b"\0\0"
    return _version_block(
        key,
        value=encoded,
        value_length=len(encoded) // 2,
        value_type=1,
    )


#: What an executable says of who made it when nobody said.
DEFAULT_PUBLISHER = "python-to-binary"


@dataclass(frozen=True, slots=True)
class Identity:
    """What a Windows executable says of itself, as far as somebody chose.

    Each is a string in the file's version resource, and each is shown
    somewhere: `publisher` is `CompanyName` (Company in Explorer, Publisher
    in Task Manager's start-up list), `product` is `ProductName`,
    `description` is `FileDescription` - the name Task Manager gives the
    running process - `version` is both `FileVersion` and `ProductVersion`
    and the four numbers beside them, and `copyright` is `LegalCopyright`.
    Anything left unsaid is what it was before there was a choice: the
    program's name, version 1.0.0.0, and no copyright line at all.
    """

    publisher: str | None = None
    product: str | None = None
    description: str | None = None
    version: str | None = None
    copyright: str | None = None

    #: The option each is given by, in the order `--help` lists them.
    OPTIONS = (
        ("publisher", "--publisher"),
        ("product", "--product"),
        ("description", "--description"),
        ("version", "--app-version"),
        ("copyright", "--copyright"),
    )

    @classmethod
    def chosen(cls, **said: "str | None") -> "Identity | None":
        """An identity out of what was said, or None when nothing was."""

        if all(value is None for value in said.values()):
            return None
        return cls(**said).checked()

    @classmethod
    def of(cls, given: "Identity | str | None") -> "Identity | None":
        """A bare name is a publisher: the one thing most builds say."""

        if given is None or isinstance(given, Identity):
            return given.checked() if given is not None else None
        return cls(publisher=given).checked()

    def checked(self) -> "Identity":
        cleaned = {}
        for field, option in self.OPTIONS:
            value = getattr(self, field)
            if value is None:
                cleaned[field] = None
                continue
            value = value.strip()
            if not value:
                raise ValueError(f"{option} needs something after it")
            if any(ord(character) < 32 for character in value):
                raise ValueError(f"{option} is one line of text")
            cleaned[field] = value
        version = cleaned["version"]
        if version is not None:
            pieces = version.split(".")
            if len(pieces) > 4 or not all(
                piece.isdigit() and int(piece) <= 0xFFFF for piece in pieces
            ):
                # The resource holds four 16-bit numbers. A version that does
                # not fit would be written as something else without a word.
                raise ValueError(
                    f"--app-version is up to four numbers, each at most 65535, "
                    f"with dots between - not {version!r}"
                )
        return Identity(**cleaned)

    def arguments(self) -> list[str]:
        """This, spelled as the options that would say it again."""

        spelled: list[str] = []
        for field, option in self.OPTIONS:
            value = getattr(self, field)
            if value is not None:
                spelled += [option, value]
        return spelled

    def said(self) -> str:
        """What was chosen, for the line a build prints about it."""

        return ", ".join(
            f"{field} {getattr(self, field)}"
            for field, _ in self.OPTIONS
            if getattr(self, field) is not None
        )


def _version_resources(
    name: str,
    version: str,
    publisher: "Identity | str | None" = None,
) -> dict[tuple[int, int, int], ResourceBlob]:
    identity = Identity.of(publisher) or Identity()
    version = identity.version or version
    parts = []
    for value in version.split(".")[:4]:
        match = ""
        for character in value:
            if not character.isdigit():
                break
            match += character
        parts.append(min(int(match or 0), 0xFFFF))
    parts.extend([0] * (4 - len(parts)))
    version_ms = (parts[0] << 16) | parts[1]
    version_ls = (parts[2] << 16) | parts[3]
    fixed = struct.pack(
        "<13I",
        0xFEEF04BD,
        0x00010000,
        version_ms,
        version_ls,
        version_ms,
        version_ls,
        0x3F,
        0,
        0x00040004,
        1,
        0,
        0,
        0,
    )
    strings = (
        _version_string("CompanyName", identity.publisher or DEFAULT_PUBLISHER),
        _version_string("FileDescription", identity.description or name),
        _version_string("FileVersion", version),
        _version_string("InternalName", name),
        *(
            (_version_string("LegalCopyright", identity.copyright),)
            if identity.copyright
            else ()
        ),
        _version_string("OriginalFilename", f"{name}.exe"),
        _version_string("ProductName", identity.product or name),
        _version_string("ProductVersion", version),
    )
    string_table = _version_block(
        "040904B0",
        value_type=1,
        children=strings,
    )
    string_file_info = _version_block(
        "StringFileInfo",
        value_type=1,
        children=(string_table,),
    )
    translation = _version_block(
        "Translation",
        value=struct.pack("<HH", 0x0409, 1200),
        value_length=4,
    )
    var_file_info = _version_block(
        "VarFileInfo",
        value_type=1,
        children=(translation,),
    )
    root = _version_block(
        "VS_VERSION_INFO",
        value=fixed,
        value_length=len(fixed),
        children=(string_file_info, var_file_info),
    )
    return {(RT_VERSION, 1, 0x0409): ResourceBlob(root, 1200)}


def _resource_section(
    resources: dict[tuple[int, int, int], ResourceBlob],
    section_rva: int,
) -> bytes:
    tree: dict[int, dict[int, dict[int, ResourceBlob]]] = {}
    for (resource_type, name, language), blob in resources.items():
        tree.setdefault(resource_type, {}).setdefault(name, {})[language] = blob
    output = bytearray()
    data_entries: list[tuple[int, ResourceBlob]] = []

    def emit_directory(node, depth: int) -> int:
        offset = len(output)
        items = sorted(node.items())
        output.extend(struct.pack("<IIHHHH", 0, 0, 0, 0, 0, len(items)))
        entries_offset = len(output)
        output.extend(b"\0" * (8 * len(items)))
        for index, (identifier, child) in enumerate(items):
            if depth < 2:
                child_offset = emit_directory(child, depth + 1)
                target = 0x80000000 | child_offset
            else:
                data_entry = len(output)
                output.extend(b"\0" * 16)
                data_entries.append((data_entry, child))
                target = data_entry
            struct.pack_into(
                "<II", output, entries_offset + index * 8, identifier, target
            )
        return offset

    emit_directory(tree, 0)
    while len(output) % 4:
        output.append(0)
    for data_entry, blob in data_entries:
        data_offset = len(output)
        output.extend(blob.data)
        while len(output) % 4:
            output.append(0)
        struct.pack_into(
            "<IIII",
            output,
            data_entry,
            section_rva + data_offset,
            len(blob.data),
            blob.codepage,
            0,
        )
    return bytes(output)


def _install_windows_resources(
    executable: Path,
    replacements: dict[tuple[int, int, int], ResourceBlob],
    replace_types: set[int],
) -> None:
    executable = executable.expanduser().resolve()
    image = bytearray(executable.read_bytes())
    layout = _pe_layout(image)
    resources = {
        key: value
        for key, value in _existing_resources(image, layout).items()
        if key[0] not in replace_types
    }
    resources.update(replacements)

    sections = list(layout["sections"])
    section_alignment = int(layout["section_alignment"])
    file_alignment = int(layout["file_alignment"])
    section_count = int(layout["section_count"])
    sections_offset = int(layout["sections_offset"])
    size_of_headers = int(layout["size_of_headers"])
    header_offset = sections_offset + section_count * 40
    if header_offset + 40 > size_of_headers:
        raise ValueError("PE headers have no room for an icon resource section")
    section_rva = _align(
        max(rva + max(virtual_size, raw_size) for rva, virtual_size, _raw, raw_size in sections),
        section_alignment,
    )
    section_data = _resource_section(resources, section_rva)
    raw_offset = _align(len(image), file_alignment)
    raw_size = _align(len(section_data), file_alignment)
    image.extend(b"\0" * (raw_offset - len(image)))
    image.extend(section_data)
    image.extend(b"\0" * (raw_size - len(section_data)))

    section_header = struct.pack(
        "<8sIIIIIIHHI",
        b".p2rsrc\0",
        len(section_data),
        section_rva,
        raw_size,
        raw_offset,
        0,
        0,
        0,
        0,
        0x40000040,
    )
    image[header_offset : header_offset + 40] = section_header
    coff = int(layout["coff"])
    optional = int(layout["optional"])
    struct.pack_into("<H", image, coff + 2, section_count + 1)
    struct.pack_into(
        "<I",
        image,
        optional + 56,
        _align(section_rva + len(section_data), section_alignment),
    )
    struct.pack_into("<II", image, optional + 112 + 16, section_rva, len(section_data))
    struct.pack_into("<I", image, optional + 64, 0)  # checksum
    struct.pack_into("<II", image, optional + 112 + 32, 0, 0)  # certificate table
    executable.write_bytes(image)


def install_windows_icon(executable: Path, icon: Path) -> None:
    """Replace PE icon resources without invoking a Windows resource compiler."""

    icon = icon.expanduser().resolve()
    if icon.suffix.lower() != ".ico":
        raise ValueError("Windows executable icons must be .ico files")
    _install_windows_resources(
        executable,
        _ico_resources(icon.read_bytes()),
        {RT_ICON, RT_GROUP_ICON},
    )


def install_windows_identity(
    executable: Path,
    name: str,
    *,
    version: str,
    icon: Path | None = None,
    publisher: "Identity | str | None" = None,
) -> None:
    """Give a PE its own icon and version-resource identity.

    `publisher` is a name, or an `Identity` saying more than a name. The
    name is the version resource's `CompanyName`: what Explorer's
    tooltip calls Company and Task Manager's start-up list calls Publisher.
    It is a statement the file makes about itself. The publisher Windows
    names when it asks whether to run a downloaded program comes from a
    signature, which this is not - an unsigned executable is from an
    "Unknown publisher" there whatever it says here.
    """

    replacements = _version_resources(name, version, Identity.of(publisher))
    if icon is not None:
        icon = icon.expanduser().resolve()
        if icon.suffix.lower() != ".ico":
            raise ValueError("Windows executable icons must be .ico files")
        replacements.update(_ico_resources(icon.read_bytes()))
    _install_windows_resources(
        executable,
        replacements,
        {RT_ICON, RT_GROUP_ICON, RT_VERSION},
    )
