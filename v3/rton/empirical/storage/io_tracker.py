"""Logical byte-range accounting, cap enforcement, and forbidden-region isolation."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, List, Literal, Optional, Sequence, Tuple

from v3.rton.empirical.storage.errors import (
    StorageBudgetExceededError,
    StorageLeakageError,
    ZipFormatError,
)

ReadCategory = Literal["index", "metadata", "header", "row"]

OS_PAGING_CLARIFICATION = (
    "Logical byte counts track exact user-space seek/read requests issued by "
    "TrackedArchiveReader (separated into index, ZIP metadata, NPY header, and "
    "row payload bytes). OS kernel page cache, disk read-ahead, filesystem "
    "metadata, and mmap page-fault granularity (e.g., 4 KiB pages / 64 KiB "
    "Windows allocation granularity) are outside user-space logical byte accounting."
)


@dataclass(frozen=True)
class ByteRange:
    """Half-open byte range ``[start, end)`` inside a seekable binary stream."""

    start: int
    end: int
    label: str = ""

    def __post_init__(self) -> None:
        if type(self.start) is not int or type(self.end) is not int:
            raise ZipFormatError("CORRUPT_ARCHIVE", "ByteRange bounds must be strict integers")
        if self.start < 0 or self.end < self.start:
            raise ZipFormatError(
                "CORRUPT_ARCHIVE",
                f"Invalid ByteRange [{self.start}, {self.end})",
            )

    @property
    def length(self) -> int:
        return self.end - self.start

    def overlaps(self, other: "ByteRange") -> bool:
        return self.start < other.end and other.start < self.end

    def to_list(self) -> List[int]:
        return [self.start, self.end]


@dataclass(frozen=True)
class StorageIOStats:
    """Immutable logical I/O accounting snapshot for a bounded storage operation."""

    archive_size_bytes: int
    index_bytes_read: int
    metadata_bytes_read: int
    header_bytes_read: int
    row_bytes_read: int
    total_logical_bytes_read: int
    seek_calls: int
    read_calls: int
    requested_ranges: Tuple[Tuple[int, int], ...]
    read_ranges: Tuple[Tuple[int, int], ...]
    os_mapped_ranges: Tuple[Tuple[int, int], ...]
    crc_verified: bool
    whole_archive_hashed: bool
    os_paging_note: str = OS_PAGING_CLARIFICATION

    def to_dict(self) -> dict[str, Any]:
        return {
            "archive_size_bytes": self.archive_size_bytes,
            "index_bytes_read": self.index_bytes_read,
            "metadata_bytes_read": self.metadata_bytes_read,
            "header_bytes_read": self.header_bytes_read,
            "row_bytes_read": self.row_bytes_read,
            "total_logical_bytes_read": self.total_logical_bytes_read,
            "seek_calls": self.seek_calls,
            "read_calls": self.read_calls,
            "requested_ranges": [list(r) for r in self.requested_ranges],
            "read_ranges": [list(r) for r in self.read_ranges],
            "os_mapped_ranges": [list(r) for r in self.os_mapped_ranges],
            "crc_verified": self.crc_verified,
            "whole_archive_hashed": self.whole_archive_hashed,
            "os_paging_note": self.os_paging_note,
        }


class TrackedArchiveReader:
    """Seek-only binary reader enforcing byte budgets, range caps, and forbidden regions."""

    def __init__(
        self,
        file_obj: Any,
        *,
        archive_size: int,
        initial_index_bytes: int = 0,
        forbidden_ranges: Sequence[ByteRange] = (),
        max_bytes_cap: Optional[int] = None,
        max_metadata_bytes_cap: Optional[int] = None,
        max_read_ranges_cap: Optional[int] = None,
    ) -> None:
        if type(archive_size) is not int or archive_size < 0:
            raise ZipFormatError("CORRUPT_ARCHIVE", f"Invalid archive_size={archive_size!r}")
        if type(initial_index_bytes) is not int or initial_index_bytes < 0:
            raise StorageBudgetExceededError("IO_BUDGET_EXCEEDED", "Invalid initial_index_bytes")
        self._file = file_obj
        self.archive_size = archive_size
        self._forbidden: List[ByteRange] = list(forbidden_ranges)
        self._max_bytes_cap = max_bytes_cap
        self._max_metadata_bytes_cap = max_metadata_bytes_cap
        self._max_read_ranges_cap = max_read_ranges_cap

        self.index_bytes_read: int = initial_index_bytes
        self.metadata_bytes_read: int = 0
        self.header_bytes_read: int = 0
        self.row_bytes_read: int = 0
        self.seek_calls: int = 0
        self.read_calls: int = 0
        self.requested_ranges: List[ByteRange] = []
        self.read_ranges: List[ByteRange] = []
        self.os_mapped_ranges: List[ByteRange] = []

        if self._max_bytes_cap is not None and self.total_logical_bytes_read > self._max_bytes_cap:
            raise StorageBudgetExceededError(
                "IO_BUDGET_EXCEEDED",
                f"Initial index bytes {self.total_logical_bytes_read} exceeds cap {self._max_bytes_cap}",
            )
        if self._max_metadata_bytes_cap is not None and self.metadata_family_bytes_read > self._max_metadata_bytes_cap:
            raise StorageBudgetExceededError(
                "METADATA_BUDGET_EXCEEDED",
                f"Initial index bytes {self.metadata_family_bytes_read} exceeds metadata cap {self._max_metadata_bytes_cap}",
            )

    @property
    def metadata_family_bytes_read(self) -> int:
        return self.index_bytes_read + self.metadata_bytes_read + self.header_bytes_read

    @property
    def total_logical_bytes_read(self) -> int:
        return self.metadata_family_bytes_read + self.row_bytes_read

    def add_forbidden_ranges(self, ranges: Sequence[ByteRange]) -> None:
        self._forbidden.extend(ranges)

    def check_range_allowed(self, byte_range: ByteRange) -> None:
        """Fail closed if ``byte_range`` is out of archive bounds or overlaps a forbidden region."""
        if byte_range.end > self.archive_size:
            raise ZipFormatError(
                "TRUNCATED_ARCHIVE",
                f"Requested range [{byte_range.start}, {byte_range.end}) exceeds archive size {self.archive_size}",
            )
        for forb in self._forbidden:
            if byte_range.overlaps(forb):
                code = "EVENT_LEAKAGE_FORBIDDEN" if "event" in forb.label.lower() else "FUTURE_INPUT_DETECTED"
                raise StorageLeakageError(
                    code,
                    f"Attempted access [{byte_range.start}, {byte_range.end}) overlaps forbidden "
                    f"region {forb.label or 'forbidden'} [{forb.start}, {forb.end})",
                )

    def _check_budget_for_length(self, length: int, *, category: ReadCategory) -> None:
        if self._max_read_ranges_cap is not None and len(self.read_ranges) + 1 > self._max_read_ranges_cap:
            raise StorageBudgetExceededError(
                "IO_BUDGET_EXCEEDED",
                f"Read ranges count {len(self.read_ranges) + 1} exceeds cap {self._max_read_ranges_cap}",
            )
        if self._max_bytes_cap is not None and self.total_logical_bytes_read + length > self._max_bytes_cap:
            raise StorageBudgetExceededError(
                "IO_BUDGET_EXCEEDED",
                f"Logical bytes {self.total_logical_bytes_read + length} exceeds max_bytes_cap {self._max_bytes_cap}",
            )
        if (
            category in ("index", "metadata", "header")
            and self._max_metadata_bytes_cap is not None
            and self.metadata_family_bytes_read + length > self._max_metadata_bytes_cap
        ):
            raise StorageBudgetExceededError(
                "METADATA_BUDGET_EXCEEDED",
                f"Metadata+header bytes {self.metadata_family_bytes_read + length} exceeds "
                f"max_metadata_bytes_cap {self._max_metadata_bytes_cap}",
            )

    def read_range(self, start: int, end: int, *, category: ReadCategory, label: str = "") -> bytes:
        """Seek to ``start`` and read ``end - start`` bytes with exact category accounting."""
        byte_range = ByteRange(start, end, label=label)
        self.requested_ranges.append(byte_range)
        self.check_range_allowed(byte_range)
        self._check_budget_for_length(byte_range.length, category=category)

        if byte_range.length == 0:
            self.read_ranges.append(byte_range)
            return b""

        self._file.seek(byte_range.start, os.SEEK_SET)
        self.seek_calls += 1
        data = self._file.read(byte_range.length)
        self.read_calls += 1
        if len(data) != byte_range.length:
            raise ZipFormatError(
                "TRUNCATED_ARCHIVE",
                f"Short read at [{byte_range.start}, {byte_range.end}): expected {byte_range.length}, got {len(data)}",
            )

        self.read_ranges.append(byte_range)
        if category == "metadata":
            self.metadata_bytes_read += len(data)
        elif category == "header":
            self.header_bytes_read += len(data)
        elif category == "row":
            self.row_bytes_read += len(data)
        elif category == "index":
            self.index_bytes_read += len(data)
        else:
            raise ValueError(f"Unsupported read category: {category!r}")
        return data

    def record_mmap_view(self, mapped_range: ByteRange, logical_row_range: ByteRange) -> None:
        """Validate and account an ``mmap`` limited-view read.

        Ensures BOTH the OS-aligned mapped window and the logical row slice
        do not overlap any forbidden range, and charges logical ``row_bytes``
        plus budget caps identically to ``read_range``.
        """
        self.requested_ranges.append(logical_row_range)
        self.check_range_allowed(mapped_range)
        self.check_range_allowed(logical_row_range)
        self._check_budget_for_length(logical_row_range.length, category="row")
        self.read_ranges.append(logical_row_range)
        self.os_mapped_ranges.append(mapped_range)
        self.row_bytes_read += logical_row_range.length
        self.read_calls += 1

    def snapshot(self) -> StorageIOStats:
        return StorageIOStats(
            archive_size_bytes=self.archive_size,
            index_bytes_read=self.index_bytes_read,
            metadata_bytes_read=self.metadata_bytes_read,
            header_bytes_read=self.header_bytes_read,
            row_bytes_read=self.row_bytes_read,
            total_logical_bytes_read=self.total_logical_bytes_read,
            seek_calls=self.seek_calls,
            read_calls=self.read_calls,
            requested_ranges=tuple((r.start, r.end) for r in self.requested_ranges),
            read_ranges=tuple((r.start, r.end) for r in self.read_ranges),
            os_mapped_ranges=tuple((r.start, r.end) for r in self.os_mapped_ranges),
            crc_verified=False,
            whole_archive_hashed=False,
        )
