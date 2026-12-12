"""Structured fail-closed error hierarchy for bounded synthetic storage."""

from __future__ import annotations


class StorageError(RuntimeError):
    """Base error for bounded storage readers with a stable machine reason code."""

    def __init__(self, reason_code: str, message: str) -> None:
        self.reason_code = reason_code
        super().__init__(f"{reason_code}: {message}")


class BlockedStorageAccessError(StorageError):
    """Raised when real data, outside paths, unindexed archives, or full loads are blocked."""


class ZipFormatError(StorageError):
    """Raised on invalid, compressed, encrypted, overlapping, or inconsistent ZIP structures."""


class NpyFormatError(StorageError):
    """Raised on unsafe, oversized, non-C-order, unsupported-endian, or malformed NPY headers."""


class StorageBudgetExceededError(StorageError):
    """Raised when logical byte, metadata byte, read-range, or frame caps are exceeded."""


class StorageLeakageError(StorageError):
    """Raised when future rows, future sentinel bytes, or event payloads are touched."""


class StorageIndexError(StorageError):
    """Raised when synthetic event-free index metadata or provenance fails validation."""
