"""Bounded NPY header parser and C-order row-slice reader (zero pickle, zero full-array load)."""

from __future__ import annotations

import ast
import math
import mmap
import struct
from dataclasses import dataclass
from typing import Any, Literal, Tuple

import numpy as np

from v3.rton.empirical.storage.errors import (
    BlockedStorageAccessError,
    NpyFormatError,
)
from v3.rton.empirical.storage.io_tracker import ByteRange, TrackedArchiveReader
from v3.rton.empirical.storage.zip_stored import ZipStoredMember

_NPY_MAGIC = b"\x93NUMPY"
_DEFAULT_MAX_NPY_HEADER_BYTES = 10_000
_EXPECTED_HEADER_KEYS = frozenset({"descr", "fortran_order", "shape"})

# Strict primitive numeric/boolean scalar allowlist (little-endian or byte-order neutral).
# Excludes object ('O'), void/structured ('V'), strings ('S'/'U'), datetime ('M'/'m'),
# complex ('c'), float16 ('f2'), and big-endian ('>') / non-canonical ('=') descriptors.
ALLOWED_NPY_DESCRS = frozenset(
    {
        "|b1",
        "|i1",
        "<i1",
        "|u1",
        "<u1",
        "<i2",
        "<i4",
        "<i8",
        "<u2",
        "<u4",
        "<u8",
        "<f4",
        "<f8",
    }
)

SliceReadMode = Literal["seek_read", "mmap_limited"]


@dataclass(frozen=True)
class NpyMemberLayout:
    """Validated bounded layout of an uncompressed C-order ``.npy`` ZIP member."""

    member_name: str
    version: Tuple[int, int]
    shape: Tuple[int, ...]
    descr: str
    dtype: np.dtype
    fortran_order: bool
    header_offset: int
    data_offset: int
    data_end: int
    row_stride_bytes: int

    @property
    def num_rows(self) -> int:
        return self.shape[0]


def _validate_npy_descr(descr: Any, *, member_name: str) -> np.dtype:
    if not isinstance(descr, str):
        raise NpyFormatError(
            "UNSAFE_DTYPE_REJECTED",
            f"Member {member_name!r} has non-scalar/structured descr {descr!r}; rejected",
        )
    if len(descr) < 2:
        raise NpyFormatError("UNSAFE_DTYPE_REJECTED", f"Malformed descr {descr!r} in {member_name!r}")
    if "O" in descr:
        raise NpyFormatError(
            "UNSAFE_DTYPE_REJECTED",
            f"Object/pickle dtype {descr!r} rejected for {member_name!r}",
        )
    if descr[0] in (">", "="):
        raise NpyFormatError(
            "UNSUPPORTED_ENDIAN",
            f"Unsupported endian prefix in descr {descr!r} for {member_name!r}",
        )
    if descr not in ALLOWED_NPY_DESCRS:
        raise NpyFormatError(
            "UNSAFE_DTYPE_REJECTED",
            f"Unsupported or unsafe dtype descr {descr!r} for {member_name!r}",
        )
    dt = np.dtype(descr)
    if dt.hasobject or dt.fields is not None or dt.subdtype is not None:
        raise NpyFormatError(
            "UNSAFE_DTYPE_REJECTED",
            f"Unsafe dtype {dt!r} rejected for {member_name!r}",
        )
    return dt


def parse_npy_member_header(
    reader: TrackedArchiveReader,
    member: ZipStoredMember,
    *,
    max_header_bytes: int = _DEFAULT_MAX_NPY_HEADER_BYTES,
) -> NpyMemberLayout:
    """Parse and validate a bounded NPY header inside a ``ZIP_STORED`` member."""
    if type(max_header_bytes) is not int or max_header_bytes < 16:
        raise NpyFormatError("CORRUPT_NPY_HEADER", f"Invalid max_header_bytes={max_header_bytes!r}")
    if member.size < 10:
        raise NpyFormatError(
            "CORRUPT_NPY_HEADER",
            f"Member {member.meta.name!r} size {member.size} < 10 bytes",
        )

    head10 = reader.read_range(
        member.data_offset,
        member.data_offset + 10,
        category="header",
        label=f"npy_magic:{member.meta.name}",
    )
    if head10[:6] != _NPY_MAGIC:
        raise NpyFormatError(
            "CORRUPT_NPY_HEADER",
            f"Member {member.meta.name!r} missing NPY magic prefix",
        )

    major, minor = head10[6], head10[7]
    version = (major, minor)
    if version == (1, 0):
        prefix_len = 10
        header_len = struct.unpack("<H", head10[8:10])[0]
        encoding = "latin1"
    elif version in ((2, 0), (3, 0)):
        prefix_len = 12
        if member.size < 12:
            raise NpyFormatError("CORRUPT_NPY_HEADER", f"Truncated NPY v{major}.{minor} header")
        extra2 = reader.read_range(
            member.data_offset + 10,
            member.data_offset + 12,
            category="header",
            label=f"npy_hlen:{member.meta.name}",
        )
        header_len = struct.unpack("<I", head10[8:10] + extra2)[0]
        encoding = "latin1" if major == 2 else "utf-8"
    else:
        raise NpyFormatError(
            "UNSUPPORTED_NPY_VERSION",
            f"Unsupported NPY version {major}.{minor} in {member.meta.name!r}",
        )

    if header_len == 0 or header_len > max_header_bytes:
        raise NpyFormatError(
            "NPY_HEADER_TOO_LARGE",
            f"Member {member.meta.name!r} NPY header_len={header_len} exceeds cap {max_header_bytes} or is 0",
        )
    if prefix_len + header_len > member.size:
        raise NpyFormatError(
            "CORRUPT_NPY_HEADER",
            f"Member {member.meta.name!r} header ({prefix_len + header_len} B) exceeds member size {member.size} B",
        )

    header_raw = reader.read_range(
        member.data_offset + prefix_len,
        member.data_offset + prefix_len + header_len,
        category="header",
        label=f"npy_dict:{member.meta.name}",
    )
    try:
        header_str = header_raw.decode(encoding, errors="strict")
    except UnicodeDecodeError as exc:
        raise NpyFormatError("CORRUPT_NPY_HEADER", f"Invalid {encoding} in NPY header: {exc}") from exc

    try:
        parsed = ast.literal_eval(header_str)
    except Exception as exc:
        raise NpyFormatError("CORRUPT_NPY_HEADER", f"Malformed NPY header literal: {exc}") from exc

    if not isinstance(parsed, dict) or frozenset(parsed.keys()) != _EXPECTED_HEADER_KEYS:
        raise NpyFormatError(
            "CORRUPT_NPY_HEADER",
            f"NPY header keys invalid for {member.meta.name!r}",
        )

    fortran_order = parsed["fortran_order"]
    if type(fortran_order) is not bool:
        raise NpyFormatError("CORRUPT_NPY_HEADER", "NPY header fortran_order must be strict bool")
    if fortran_order:
        raise NpyFormatError(
            "FORTRAN_ORDER_REJECTED",
            f"Fortran-order array rejected for C-order row slicing in {member.meta.name!r}",
        )

    raw_shape = parsed["shape"]
    if not isinstance(raw_shape, tuple) or len(raw_shape) < 1:
        raise NpyFormatError(
            "INVALID_NPY_SHAPE",
            f"Member {member.meta.name!r} shape must be a non-empty tuple for row slicing, got {raw_shape!r}",
        )
    for dim in raw_shape:
        if type(dim) is not int or dim < 0:
            raise NpyFormatError(
                "INVALID_NPY_SHAPE",
                f"Member {member.meta.name!r} has invalid shape dimension {dim!r}",
            )

    descr = parsed["descr"]
    dt = _validate_npy_descr(descr, member_name=member.meta.name)

    row_elems = math.prod(raw_shape[1:]) if len(raw_shape) > 1 else 1
    row_stride_bytes = row_elems * dt.itemsize
    expected_payload_bytes = raw_shape[0] * row_stride_bytes
    data_offset = member.data_offset + prefix_len + header_len
    if data_offset + expected_payload_bytes != member.data_end:
        raise NpyFormatError(
            "CORRUPT_NPY_SIZE_MISMATCH",
            f"Member {member.meta.name!r} payload size mismatch: "
            f"expected {expected_payload_bytes}, member has {member.data_end - data_offset}",
        )

    return NpyMemberLayout(
        member_name=member.meta.name,
        version=version,
        shape=raw_shape,
        descr=descr,
        dtype=dt,
        fortran_order=False,
        header_offset=member.data_offset,
        data_offset=data_offset,
        data_end=member.data_end,
        row_stride_bytes=row_stride_bytes,
    )


def read_npy_row_slice(
    reader: TrackedArchiveReader,
    layout: NpyMemberLayout,
    row_start: int,
    row_end: int,
    *,
    mode: SliceReadMode = "seek_read",
    file_obj: Any = None,
) -> np.ndarray:
    """Read C-order rows ``[row_start, row_end)`` into a read-only ``np.ndarray``."""
    if type(row_start) is not int or type(row_end) is not int:
        raise NpyFormatError("INVALID_NPY_SHAPE", "Row slice bounds must be strict integers")
    if row_start < 0 or row_end < row_start or row_end > layout.num_rows:
        raise NpyFormatError(
            "INVALID_NPY_SHAPE",
            f"Row slice [{row_start}, {row_end}) out of bounds for num_rows={layout.num_rows}",
        )

    out_shape = (row_end - row_start, *layout.shape[1:])
    if row_start == row_end:
        arr = np.empty(out_shape, dtype=layout.dtype)
        arr.setflags(write=False)
        return arr

    byte_start = layout.data_offset + row_start * layout.row_stride_bytes
    byte_end = layout.data_offset + row_end * layout.row_stride_bytes

    if mode == "seek_read":
        raw = reader.read_range(
            byte_start,
            byte_end,
            category="row",
            label=f"npy_rows:{layout.member_name}[{row_start}:{row_end}]",
        )
    elif mode == "mmap_limited":
        if file_obj is None or not hasattr(file_obj, "fileno"):
            raise BlockedStorageAccessError(
                "BLOCKED_UNPROVEN_BACKEND",
                "mmap_limited mode requires an OS file handle with fileno()",
            )
        granularity = mmap.ALLOCATIONGRANULARITY
        aligned_start = (byte_start // granularity) * granularity
        delta = byte_start - aligned_start
        map_len = byte_end - aligned_start
        mapped_range = ByteRange(aligned_start, byte_end, label=f"os_mmap:{layout.member_name}")
        logical_range = ByteRange(
            byte_start,
            byte_end,
            label=f"npy_rows:{layout.member_name}[{row_start}:{row_end}]",
        )
        reader.record_mmap_view(mapped_range, logical_range)
        with mmap.mmap(file_obj.fileno(), map_len, access=mmap.ACCESS_READ, offset=aligned_start) as mm:
            raw = bytes(mm[delta : delta + logical_range.length])
    else:
        raise ValueError(f"Unsupported slice read mode: {mode!r}")

    arr = np.frombuffer(raw, dtype=layout.dtype).reshape(out_shape)
    arr.setflags(write=False)
    return arr
