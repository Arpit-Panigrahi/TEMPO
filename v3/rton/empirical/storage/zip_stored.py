"""Minimal bounded binary ZIP_STORED parser with ZIP64 & consistency checks.

Never uses ``zipfile.ZipFile.extract``, never calls ``np.load``, never computes
full-member CRC32 scans, and performs only bounded range reads via
``TrackedArchiveReader``.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from v3.rton.empirical.storage.errors import (
    BlockedStorageAccessError,
    ZipFormatError,
)
from v3.rton.empirical.storage.io_tracker import ByteRange, TrackedArchiveReader

_EOCD_SIG = b"PK\x05\x06"
_ZIP64_LOCATOR_SIG = b"PK\x06\x07"
_ZIP64_EOCD_SIG = b"PK\x06\x06"
_CDFH_SIG = b"PK\x01\x02"
_LFH_SIG = b"PK\x03\x04"

_EOCD_STRUCT = struct.Struct("<4sHHHHIIH")
_ZIP64_LOCATOR_STRUCT = struct.Struct("<4sIQI")
_ZIP64_EOCD_STRUCT = struct.Struct("<4sQHHIIQQQQ")
_CDFH_STRUCT = struct.Struct("<4sHHHHHHIIIHHHHHII")
_LFH_STRUCT = struct.Struct("<4sHHHHHIIIHH")

_ZIP_STORED = 0
_FLAG_ENCRYPTED = 0x0001
_FLAG_DATA_DESCRIPTOR = 0x0008
_FLAG_STRONG_ENCRYPTED = 0x0040
_FLAG_UTF8 = 0x0800
_ALLOWED_FLAGS_MASK = _FLAG_UTF8
_MAX_EOCD_TAIL_BYTES = 65535 + 22


@dataclass(frozen=True)
class ZipMemberMeta:
    """Validated Central Directory metadata for a single stored ZIP member."""

    name: str
    name_bytes: bytes
    flags: int
    method: int
    crc32: int
    compressed_size: int
    uncompressed_size: int
    lfh_offset: int
    next_bound_offset: int  # Either next member's lfh_offset or cd_offset


@dataclass(frozen=True)
class ZipStoredMember:
    """Validated Central + Local Header view of a single ``ZIP_STORED`` member."""

    meta: ZipMemberMeta
    data_offset: int
    data_end: int

    @property
    def size(self) -> int:
        return self.data_end - self.data_offset


@dataclass(frozen=True)
class ZipArchiveDirectory:
    """Parsed bounded Central Directory for a ``ZIP_STORED`` archive."""

    archive_size: int
    cd_offset: int
    cd_size: int
    eocd_offset: int
    zip64_used: bool
    members: Dict[str, ZipMemberMeta]
    ordered_members: Tuple[ZipMemberMeta, ...]


def validate_member_name(raw_name_bytes: bytes, *, flags: int) -> str:
    """Decode and strictly reject path traversal, absolute paths, or control chars."""
    if not raw_name_bytes:
        raise ZipFormatError("UNSAFE_MEMBER_NAME", "Empty member filename in ZIP directory")
    if b"\x00" in raw_name_bytes:
        raise ZipFormatError("UNSAFE_MEMBER_NAME", "NUL byte in ZIP member filename")

    encoding = "utf-8" if (flags & _FLAG_UTF8) else "ascii"
    try:
        name = raw_name_bytes.decode(encoding, errors="strict")
    except UnicodeDecodeError as exc:
        raise ZipFormatError(
            "UNSAFE_MEMBER_NAME",
            f"Non-{encoding} member filename rejected: {raw_name_bytes!r}",
        ) from exc

    if name.startswith("/") or name.startswith("\\") or name.endswith("/"):
        raise ZipFormatError("UNSAFE_MEMBER_NAME", f"Absolute or directory member name rejected: {name!r}")
    if "\\" in name or ":" in name:
        raise ZipFormatError("UNSAFE_MEMBER_NAME", f"Windows separator or drive token rejected: {name!r}")
    if any(ord(ch) < 32 for ch in name):
        raise ZipFormatError("UNSAFE_MEMBER_NAME", f"Control character in member name rejected: {name!r}")

    segments = name.split("/")
    for seg in segments:
        if not seg or seg in (".", ".."):
            raise ZipFormatError("UNSAFE_MEMBER_NAME", f"Path traversal or empty segment rejected: {name!r}")
    return name


def _validate_zip_flags_and_method(*, name: str, flags: int, method: int) -> None:
    if (flags & _FLAG_ENCRYPTED) or (flags & _FLAG_STRONG_ENCRYPTED):
        raise ZipFormatError("ENCRYPTED_MEMBER_REJECTED", f"Encrypted member {name!r} rejected (flags={flags:#x})")
    if flags & _FLAG_DATA_DESCRIPTOR:
        raise ZipFormatError(
            "DATA_DESCRIPTOR_REJECTED",
            f"Data descriptor flag (bit 3) rejected for member {name!r} (flags={flags:#x})",
        )
    if flags & ~_ALLOWED_FLAGS_MASK:
        raise ZipFormatError(
            "UNSUPPORTED_ZIP_FLAGS",
            f"Unsupported ZIP flags {flags:#x} for member {name!r}",
        )
    if method != _ZIP_STORED:
        raise ZipFormatError(
            "COMPRESSED_MEMBER_REJECTED",
            f"Only ZIP_STORED (method=0) is supported; member {name!r} has method={method}",
        )


def _iter_extra_fields(extra: bytes) -> List[Tuple[int, bytes]]:
    fields: List[Tuple[int, bytes]] = []
    pos = 0
    while pos < len(extra):
        if pos + 4 > len(extra):
            raise ZipFormatError("CORRUPT_ARCHIVE", "Truncated ZIP extra field header")
        header_id, data_size = struct.unpack_from("<HH", extra, pos)
        pos += 4
        if pos + data_size > len(extra):
            raise ZipFormatError("CORRUPT_ARCHIVE", f"Truncated ZIP extra field 0x{header_id:04x}")
        fields.append((header_id, extra[pos : pos + data_size]))
        pos += data_size
    return fields


def _resolve_zip64_cd_fields(
    *,
    extra: bytes,
    uncomp_size_32: int,
    comp_size_32: int,
    lfh_offset_32: int,
    disk_start_16: int,
) -> Tuple[int, int, int, int, bool]:
    need_uncomp = uncomp_size_32 == 0xFFFFFFFF
    need_comp = comp_size_32 == 0xFFFFFFFF
    need_off = lfh_offset_32 == 0xFFFFFFFF
    need_disk = disk_start_16 == 0xFFFF
    if not (need_uncomp or need_comp or need_off or need_disk):
        return uncomp_size_32, comp_size_32, lfh_offset_32, disk_start_16, False

    zip64_payload: Optional[bytes] = None
    for header_id, payload in _iter_extra_fields(extra):
        if header_id == 0x0001:
            if zip64_payload is not None:
                raise ZipFormatError("CORRUPT_ZIP64", "Duplicate ZIP64 extra field in Central Directory")
            zip64_payload = payload

    if zip64_payload is None:
        raise ZipFormatError("CORRUPT_ZIP64", "Missing ZIP64 extra field for sentinel Central Directory values")

    pos = 0
    uncomp_size = uncomp_size_32
    comp_size = comp_size_32
    lfh_offset = lfh_offset_32
    disk_start = disk_start_16

    if need_uncomp:
        if pos + 8 > len(zip64_payload):
            raise ZipFormatError("CORRUPT_ZIP64", "Truncated ZIP64 uncompressed size in CD")
        uncomp_size = struct.unpack_from("<Q", zip64_payload, pos)[0]
        pos += 8
    if need_comp:
        if pos + 8 > len(zip64_payload):
            raise ZipFormatError("CORRUPT_ZIP64", "Truncated ZIP64 compressed size in CD")
        comp_size = struct.unpack_from("<Q", zip64_payload, pos)[0]
        pos += 8
    if need_off:
        if pos + 8 > len(zip64_payload):
            raise ZipFormatError("CORRUPT_ZIP64", "Truncated ZIP64 local header offset in CD")
        lfh_offset = struct.unpack_from("<Q", zip64_payload, pos)[0]
        pos += 8
    if need_disk:
        if pos + 4 > len(zip64_payload):
            raise ZipFormatError("CORRUPT_ZIP64", "Truncated ZIP64 disk start in CD")
        disk_start = struct.unpack_from("<I", zip64_payload, pos)[0]
        pos += 4

    if pos != len(zip64_payload):
        raise ZipFormatError("CORRUPT_ZIP64", "Unexpected trailing bytes in CD ZIP64 extra field")
    return uncomp_size, comp_size, lfh_offset, disk_start, True


def _resolve_zip64_lfh_fields(
    *,
    extra: bytes,
    uncomp_size_32: int,
    comp_size_32: int,
) -> Tuple[int, int]:
    need_uncomp = uncomp_size_32 == 0xFFFFFFFF
    need_comp = comp_size_32 == 0xFFFFFFFF
    if not (need_uncomp or need_comp):
        return uncomp_size_32, comp_size_32

    zip64_payload: Optional[bytes] = None
    for header_id, payload in _iter_extra_fields(extra):
        if header_id == 0x0001:
            if zip64_payload is not None:
                raise ZipFormatError("CORRUPT_ZIP64", "Duplicate ZIP64 extra field in Local File Header")
            zip64_payload = payload

    if zip64_payload is None:
        raise ZipFormatError("CORRUPT_ZIP64", "Missing ZIP64 extra field in Local File Header")

    pos = 0
    uncomp_size = uncomp_size_32
    comp_size = comp_size_32
    if need_uncomp:
        if pos + 8 > len(zip64_payload):
            raise ZipFormatError("CORRUPT_ZIP64", "Truncated ZIP64 uncompressed size in LFH")
        uncomp_size = struct.unpack_from("<Q", zip64_payload, pos)[0]
        pos += 8
    if need_comp:
        if pos + 8 > len(zip64_payload):
            raise ZipFormatError("CORRUPT_ZIP64", "Truncated ZIP64 compressed size in LFH")
        comp_size = struct.unpack_from("<Q", zip64_payload, pos)[0]
        pos += 8
    if pos != len(zip64_payload):
        raise ZipFormatError("CORRUPT_ZIP64", "Unexpected trailing bytes in LFH ZIP64 extra field")
    return uncomp_size, comp_size


def _locate_eocd(reader: TrackedArchiveReader) -> Tuple[int, int, int, int, int, int, int]:
    """Read bounded tail of archive and parse EOCD."""
    archive_size = reader.archive_size
    if archive_size < _EOCD_STRUCT.size:
        raise ZipFormatError("TRUNCATED_ARCHIVE", f"Archive size {archive_size} < 22 bytes")

    fast_start = archive_size - _EOCD_STRUCT.size
    fast_tail = reader.read_range(fast_start, archive_size, category="metadata", label="zip_eocd")
    if fast_tail[:4] == _EOCD_SIG:
        sig, disk_num, cd_disk, disk_entries, total_entries, cd_size, cd_offset, comment_len = _EOCD_STRUCT.unpack(
            fast_tail
        )
        if comment_len == 0:
            return fast_start, disk_num, cd_disk, disk_entries, total_entries, cd_size, cd_offset

    # Fallback bounded scan if archive has a ZIP comment
    tail_start = max(0, archive_size - _MAX_EOCD_TAIL_BYTES)
    prefix = reader.read_range(tail_start, fast_start, category="metadata", label="zip_eocd_tail")
    tail = prefix + fast_tail
    matches: List[Tuple[int, Tuple[int, int, int, int, int, int]]] = []
    pos = tail.rfind(_EOCD_SIG)
    while pos != -1:
        if pos + _EOCD_STRUCT.size <= len(tail):
            _, disk_num, cd_disk, disk_entries, total_entries, cd_size, cd_offset, comment_len = _EOCD_STRUCT.unpack_from(
                tail, pos
            )
            if pos + _EOCD_STRUCT.size + comment_len == len(tail):
                matches.append(
                    (
                        tail_start + pos,
                        (disk_num, cd_disk, disk_entries, total_entries, cd_size, cd_offset),
                    )
                )
        pos = tail.rfind(_EOCD_SIG, 0, pos)

    if len(matches) != 1:
        raise ZipFormatError(
            "CORRUPT_ARCHIVE",
            f"Expected unique EOCD record in archive tail, found {len(matches)}",
        )
    eocd_off, fields = matches[0]
    return (eocd_off, *fields)


def parse_zip_directory(reader: TrackedArchiveReader) -> ZipArchiveDirectory:
    """Read and strictly validate the EOCD, optional ZIP64 EOCD, and Central Directory."""
    eocd_off, disk_num, cd_disk, disk_entries, total_entries, cd_size, cd_offset = _locate_eocd(reader)
    if disk_num != 0 or cd_disk != 0 or disk_entries != total_entries:
        raise ZipFormatError("CORRUPT_ARCHIVE", "Multi-disk ZIP archives are rejected")

    zip64_used = (
        disk_entries == 0xFFFF
        or total_entries == 0xFFFF
        or cd_size == 0xFFFFFFFF
        or cd_offset == 0xFFFFFFFF
    )
    metadata_upper_bound = eocd_off

    if zip64_used:
        loc_start = eocd_off - _ZIP64_LOCATOR_STRUCT.size
        if loc_start < 0:
            raise ZipFormatError("CORRUPT_ZIP64", "EOCD has ZIP64 sentinels without space for ZIP64 locator")
        loc_bytes = reader.read_range(loc_start, eocd_off, category="metadata", label="zip64_locator")
        sig, disk_zip64, zip64_eocd_off, total_disks = _ZIP64_LOCATOR_STRUCT.unpack(loc_bytes)
        if sig != _ZIP64_LOCATOR_SIG or disk_zip64 != 0 or total_disks != 1:
            raise ZipFormatError("CORRUPT_ZIP64", "Invalid or multi-disk ZIP64 EOCD Locator")
        if zip64_eocd_off + _ZIP64_EOCD_STRUCT.size > loc_start:
            raise ZipFormatError("CORRUPT_ZIP64", "ZIP64 EOCD offset out of bounds")
        z64_bytes = reader.read_range(
            zip64_eocd_off,
            zip64_eocd_off + _ZIP64_EOCD_STRUCT.size,
            category="metadata",
            label="zip64_eocd",
        )
        (
            zsig,
            record_size,
            _ver_made,
            _ver_need,
            z_disk,
            z_cd_disk,
            z_disk_entries,
            z_total_entries,
            z_cd_size,
            z_cd_offset,
        ) = _ZIP64_EOCD_STRUCT.unpack(z64_bytes)
        if zsig != _ZIP64_EOCD_SIG or record_size < 44:
            raise ZipFormatError("CORRUPT_ZIP64", "Invalid ZIP64 EOCD record")
        if z_disk != 0 or z_cd_disk != 0 or z_disk_entries != z_total_entries:
            raise ZipFormatError("CORRUPT_ZIP64", "Multi-disk ZIP64 archive rejected")
        if zip64_eocd_off + 12 + record_size > loc_start:
            raise ZipFormatError("CORRUPT_ZIP64", "ZIP64 EOCD record overlaps locator")
        total_entries = z_total_entries
        cd_size = z_cd_size
        cd_offset = z_cd_offset
        metadata_upper_bound = zip64_eocd_off

    if cd_offset < 0 or cd_size < 0 or cd_offset + cd_size > metadata_upper_bound:
        raise ZipFormatError(
            "CORRUPT_ARCHIVE",
            f"Central Directory [{cd_offset}, {cd_offset + cd_size}) out of bounds (limit={metadata_upper_bound})",
        )

    cd_bytes = reader.read_range(cd_offset, cd_offset + cd_size, category="metadata", label="zip_central_directory")
    cursor = 0
    raw_members: List[ZipMemberMeta] = []
    seen_names: set[str] = set()

    for idx in range(total_entries):
        if cursor + _CDFH_STRUCT.size > len(cd_bytes):
            raise ZipFormatError("TRUNCATED_ARCHIVE", f"Truncated Central Directory entry #{idx}")
        (
            sig,
            _ver_made,
            _ver_need,
            flags,
            method,
            _mtime,
            _mdate,
            crc32,
            comp_32,
            uncomp_32,
            name_len,
            extra_len,
            comment_len,
            disk_start_16,
            _int_attr,
            _ext_attr,
            lfh_off_32,
        ) = _CDFH_STRUCT.unpack_from(cd_bytes, cursor)
        cursor += _CDFH_STRUCT.size
        if sig != _CDFH_SIG:
            raise ZipFormatError("CORRUPT_ARCHIVE", f"Invalid CDFH signature at entry #{idx}")
        if cursor + name_len + extra_len + comment_len > len(cd_bytes):
            raise ZipFormatError("TRUNCATED_ARCHIVE", f"Truncated variable fields in CD entry #{idx}")

        name_bytes = cd_bytes[cursor : cursor + name_len]
        cursor += name_len
        extra_bytes = cd_bytes[cursor : cursor + extra_len]
        cursor += extra_len
        cursor += comment_len

        name = validate_member_name(name_bytes, flags=flags)
        if name in seen_names:
            raise ZipFormatError("DUPLICATE_MEMBER_NAME", f"Duplicate member name in Central Directory: {name!r}")
        seen_names.add(name)

        _validate_zip_flags_and_method(name=name, flags=flags, method=method)

        uncomp_size, comp_size, lfh_offset, disk_start, entry_zip64 = _resolve_zip64_cd_fields(
            extra=extra_bytes,
            uncomp_size_32=uncomp_32,
            comp_size_32=comp_32,
            lfh_offset_32=lfh_off_32,
            disk_start_16=disk_start_16,
        )
        zip64_used = zip64_used or entry_zip64
        if disk_start != 0:
            raise ZipFormatError("CORRUPT_ARCHIVE", f"Non-zero disk_start={disk_start} for member {name!r}")
        if comp_size != uncomp_size:
            raise ZipFormatError(
                "INCONSISTENT_STORED_SIZE",
                f"Member {name!r} has comp_size={comp_size} != uncomp_size={uncomp_size}",
            )
        if lfh_offset < 0 or lfh_offset + _LFH_STRUCT.size > cd_offset:
            raise ZipFormatError(
                "CORRUPT_ARCHIVE",
                f"Member {name!r} LFH offset {lfh_offset} out of bounds (cd_offset={cd_offset})",
            )

        raw_members.append(
            ZipMemberMeta(
                name=name,
                name_bytes=name_bytes,
                flags=flags,
                method=method,
                crc32=crc32,
                compressed_size=comp_size,
                uncompressed_size=uncomp_size,
                lfh_offset=lfh_offset,
                next_bound_offset=cd_offset,
            )
        )

    if cursor != len(cd_bytes):
        raise ZipFormatError(
            "CORRUPT_ARCHIVE",
            f"Central Directory trailing bytes mismatch: parsed {cursor}, total {len(cd_bytes)}",
        )

    # Sort by LFH offset and verify strict non-overlapping minimal member spans.
    sorted_members = sorted(raw_members, key=lambda m: m.lfh_offset)
    bounded_members: List[ZipMemberMeta] = []
    for idx, m in enumerate(sorted_members):
        next_bound = sorted_members[idx + 1].lfh_offset if idx + 1 < len(sorted_members) else cd_offset
        min_end = m.lfh_offset + _LFH_STRUCT.size + len(m.name_bytes) + m.uncompressed_size
        if min_end > next_bound:
            raise ZipFormatError(
                "MEMBER_OVERLAP_REJECTED",
                f"Member {m.name!r} minimal span [{m.lfh_offset}, {min_end}) exceeds next boundary {next_bound}",
            )
        bounded_members.append(
            ZipMemberMeta(
                name=m.name,
                name_bytes=m.name_bytes,
                flags=m.flags,
                method=m.method,
                crc32=m.crc32,
                compressed_size=m.compressed_size,
                uncompressed_size=m.uncompressed_size,
                lfh_offset=m.lfh_offset,
                next_bound_offset=next_bound,
            )
        )

    return ZipArchiveDirectory(
        archive_size=reader.archive_size,
        cd_offset=cd_offset,
        cd_size=cd_size,
        eocd_offset=eocd_off,
        zip64_used=zip64_used,
        members={m.name: m for m in bounded_members},
        ordered_members=tuple(bounded_members),
    )


def open_stored_member(
    reader: TrackedArchiveReader,
    directory: ZipArchiveDirectory,
    member_name: str,
) -> ZipStoredMember:
    """Read and validate Local File Header consistency for a single ``ZIP_STORED`` member."""
    meta = directory.members.get(member_name)
    if meta is None:
        raise ZipFormatError("MEMBER_NOT_FOUND", f"Member {member_name!r} not found in ZIP directory")

    lfh_fixed = reader.read_range(
        meta.lfh_offset,
        meta.lfh_offset + _LFH_STRUCT.size,
        category="metadata",
        label=f"zip_lfh:{member_name}",
    )
    (
        sig,
        _ver_need,
        flags,
        method,
        _mtime,
        _mdate,
        crc32,
        comp_32,
        uncomp_32,
        name_len,
        extra_len,
    ) = _LFH_STRUCT.unpack(lfh_fixed)
    if sig != _LFH_SIG:
        raise ZipFormatError("CORRUPT_ARCHIVE", f"Invalid LFH signature for {member_name!r}")

    if flags != meta.flags:
        raise ZipFormatError(
            "HEADER_MISMATCH",
            f"LFH flags {flags:#x} != CD flags {meta.flags:#x} for {member_name!r}",
        )
    if method != meta.method or method != _ZIP_STORED:
        raise ZipFormatError(
            "HEADER_MISMATCH",
            f"LFH method {method} != CD method {meta.method} for {member_name!r}",
        )
    if crc32 != meta.crc32:
        raise ZipFormatError(
            "HEADER_MISMATCH",
            f"LFH crc32 {crc32:#010x} != CD crc32 {meta.crc32:#010x} for {member_name!r}",
        )

    var_start = meta.lfh_offset + _LFH_STRUCT.size
    var_end = var_start + name_len + extra_len
    if var_end > meta.next_bound_offset:
        raise ZipFormatError(
            "MEMBER_OVERLAP_REJECTED",
            f"LFH variable fields for {member_name!r} exceed next boundary {meta.next_bound_offset}",
        )

    var_bytes = reader.read_range(var_start, var_end, category="metadata", label=f"zip_lfh_var:{member_name}")
    lfh_name_bytes = var_bytes[:name_len]
    lfh_extra_bytes = var_bytes[name_len:]

    if lfh_name_bytes != meta.name_bytes:
        raise ZipFormatError(
            "HEADER_MISMATCH",
            f"LFH filename {lfh_name_bytes!r} != CD filename {meta.name_bytes!r}",
        )

    lfh_uncomp, lfh_comp = _resolve_zip64_lfh_fields(
        extra=lfh_extra_bytes,
        uncomp_size_32=uncomp_32,
        comp_size_32=comp_32,
    )
    if lfh_uncomp != meta.uncompressed_size or lfh_comp != meta.compressed_size:
        raise ZipFormatError(
            "HEADER_MISMATCH",
            f"LFH sizes ({lfh_comp}, {lfh_uncomp}) != CD sizes ({meta.compressed_size}, {meta.uncompressed_size}) "
            f"for {member_name!r}",
        )

    data_offset = var_end
    data_end = data_offset + meta.uncompressed_size
    if data_end > meta.next_bound_offset or data_end > directory.cd_offset or data_end > directory.archive_size:
        raise ZipFormatError(
            "MEMBER_OVERLAP_REJECTED",
            f"Member {member_name!r} data [{data_offset}, {data_end}) overlaps next member or Central Directory",
        )

    return ZipStoredMember(meta=meta, data_offset=data_offset, data_end=data_end)


def refuse_full_archive_load(*args: object, **kwargs: object) -> None:
    """Explicit fail-closed guard refusing whole-archive materialization."""
    raise BlockedStorageAccessError(
        "BLOCKED_FULL_ARCHIVE_LOAD_FORBIDDEN",
        "Whole-archive loading is forbidden by bounded synthetic storage invariants.",
    )


def build_forbidden_member_ranges(
    member: ZipStoredMember,
    *,
    payload_offset: int,
    row_stride_bytes: int,
    total_rows: int,
    allowed_row_start: int,
    allowed_row_end: int,
) -> Tuple[ByteRange, ...]:
    """Return byte ranges before and after ``[allowed_row_start, allowed_row_end)`` as forbidden."""
    forbidden: List[ByteRange] = []
    if allowed_row_start > 0:
        forbidden.append(
            ByteRange(
                payload_offset,
                payload_offset + allowed_row_start * row_stride_bytes,
                label=f"prior_rows:{member.meta.name}",
            )
        )
    if allowed_row_end < total_rows:
        forbidden.append(
            ByteRange(
                payload_offset + allowed_row_end * row_stride_bytes,
                member.data_end,
                label=f"future_rows:{member.meta.name}",
            )
        )
    return tuple(forbidden)
