"""R09 Bounded Synthetic NPZ Storage Investigation & Reader Package."""

from v3.rton.empirical.storage.backend import (
    OWNED_STORAGE_DIR,
    SYNTHETIC_NPZ_INDEX_SCHEMA_VERSION,
    SyntheticNpzArchiveReader,
    SyntheticNpzIndexedBackend,
)
from v3.rton.empirical.storage.errors import (
    BlockedStorageAccessError,
    NpyFormatError,
    StorageBudgetExceededError,
    StorageError,
    StorageIndexError,
    StorageLeakageError,
    ZipFormatError,
)
from v3.rton.empirical.storage.io_tracker import (
    OS_PAGING_CLARIFICATION,
    ByteRange,
    StorageIOStats,
    TrackedArchiveReader,
)
from v3.rton.empirical.storage.npy_slice import (
    ALLOWED_NPY_DESCRS,
    NpyMemberLayout,
    parse_npy_member_header,
    read_npy_row_slice,
)
from v3.rton.empirical.storage.sidecar_spec import (
    B_INTEGRATION_CONTRACT,
    OFFLINE_SIDECAR_SPEC,
    SIDECAR_SPEC_VERSION,
)
from v3.rton.empirical.storage.zip_stored import (
    ZipArchiveDirectory,
    ZipMemberMeta,
    ZipStoredMember,
    open_stored_member,
    parse_zip_directory,
    refuse_full_archive_load,
    validate_member_name,
)

__all__ = [
    "ALLOWED_NPY_DESCRS",
    "B_INTEGRATION_CONTRACT",
    "BlockedStorageAccessError",
    "ByteRange",
    "NpyFormatError",
    "NpyMemberLayout",
    "OFFLINE_SIDECAR_SPEC",
    "OS_PAGING_CLARIFICATION",
    "OWNED_STORAGE_DIR",
    "SIDECAR_SPEC_VERSION",
    "SYNTHETIC_NPZ_INDEX_SCHEMA_VERSION",
    "StorageBudgetExceededError",
    "StorageError",
    "StorageIOStats",
    "StorageIndexError",
    "StorageLeakageError",
    "SyntheticNpzArchiveReader",
    "SyntheticNpzIndexedBackend",
    "TrackedArchiveReader",
    "ZipArchiveDirectory",
    "ZipFormatError",
    "ZipMemberMeta",
    "ZipStoredMember",
    "open_stored_member",
    "parse_npy_member_header",
    "parse_zip_directory",
    "read_npy_row_slice",
    "refuse_full_archive_load",
    "validate_member_name",
]
