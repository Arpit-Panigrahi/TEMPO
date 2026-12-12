"""Comprehensive synthetic-only tests for R09 bounded ZIP_STORED NPZ storage."""

from __future__ import annotations

import copy
import io
import json
import mmap
import pickle
import struct
import tracemalloc
import zipfile
import zlib
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import pytest

from v3.rton.empirical.eligibility.ledger import (
    ContextDeclaration,
    evaluate_prefix_window_eligibility,
    unfreeze_to_json_dict,
)
from v3.rton.empirical.eligibility.reader import (
    BOUNDED_WINDOW_SCHEMA_VERSION,
    BoundedWindowSlice,
    IOBounds,
    PlayerDescriptor,
    PrefixCutoff,
    _build_provenance,
    _parse_frame,
)
from v3.rton.empirical.eligibility.schemas import validate_prefix_handoff_payload
from v3.rton.empirical.storage import (
    OWNED_STORAGE_DIR,
    BlockedStorageAccessError,
    ByteRange,
    NpyFormatError,
    StorageBudgetExceededError,
    StorageIndexError,
    StorageLeakageError,
    SyntheticNpzArchiveReader,
    SyntheticNpzIndexedBackend,
    TrackedArchiveReader,
    ZipFormatError,
    open_stored_member,
    parse_zip_directory,
)
from v3.rton.empirical.storage.fixtures import write_synthetic_npz_fixture


def _npy_bytes(
    arr: np.ndarray,
    *,
    version: Tuple[int, int] = (1, 0),
    allow_pickle: bool = False,
) -> bytes:
    buf = io.BytesIO()
    np.lib.format.write_array(buf, arr, version=version, allow_pickle=allow_pickle)
    return buf.getvalue()


def _make_manual_zip(
    entries: Sequence[Dict[str, Any]],
    *,
    force_zip64_eocd: bool = False,
    zip64_cd_fields: bool = False,
) -> bytes:
    """Build custom binary ZIP archive for targeted header/flag/overlap tests."""
    out = bytearray()
    cd_records = bytearray()

    for ent in entries:
        name_bytes: bytes = ent["name_bytes"]
        data: bytes = ent["data"]
        flags_cd: int = ent.get("flags_cd", 0)
        flags_lfh: int = ent.get("flags_lfh", flags_cd)
        method_cd: int = ent.get("method_cd", 0)
        method_lfh: int = ent.get("method_lfh", method_cd)
        crc_cd: int = ent.get("crc_cd", zlib.crc32(data) & 0xFFFFFFFF)
        crc_lfh: int = ent.get("crc_lfh", crc_cd)
        comp_cd: int = ent.get("comp_cd", len(data))
        uncomp_cd: int = ent.get("uncomp_cd", len(data))
        comp_lfh: int = ent.get("comp_lfh", comp_cd)
        uncomp_lfh: int = ent.get("uncomp_lfh", uncomp_cd)
        lfh_name_bytes: bytes = ent.get("lfh_name_bytes", name_bytes)
        lfh_extra: bytes = ent.get("lfh_extra", b"")
        cd_extra: bytes = ent.get("cd_extra", b"")
        lfh_offset: int = ent.get("lfh_offset_override", len(out))

        if zip64_cd_fields:
            z64_cd = struct.pack("<HHQQQ", 0x0001, 24, uncomp_cd, comp_cd, lfh_offset)
            cd_extra = z64_cd + cd_extra
            uncomp_cd_32 = 0xFFFFFFFF
            comp_cd_32 = 0xFFFFFFFF
            lfh_off_32 = 0xFFFFFFFF
        else:
            uncomp_cd_32 = uncomp_cd
            comp_cd_32 = comp_cd
            lfh_off_32 = lfh_offset

        if ent.get("lfh_offset_override") is None:
            lfh_hdr = struct.pack(
                "<4sHHHHHIIIHH",
                b"PK\x03\x04",
                45 if (zip64_cd_fields or force_zip64_eocd) else 20,
                flags_lfh,
                method_lfh,
                0,
                0,
                crc_lfh,
                comp_lfh,
                uncomp_lfh,
                len(lfh_name_bytes),
                len(lfh_extra),
            )
            out.extend(lfh_hdr)
            out.extend(lfh_name_bytes)
            out.extend(lfh_extra)
            out.extend(data)

        cd_hdr = struct.pack(
            "<4sHHHHHHIIIHHHHHII",
            b"PK\x01\x02",
            45,
            45 if (zip64_cd_fields or force_zip64_eocd) else 20,
            flags_cd,
            method_cd,
            0,
            0,
            crc_cd,
            comp_cd_32,
            uncomp_cd_32,
            len(name_bytes),
            len(cd_extra),
            0,
            0,
            0,
            0,
            lfh_off_32,
        )
        cd_records.extend(cd_hdr)
        cd_records.extend(name_bytes)
        cd_records.extend(cd_extra)

    cd_offset = len(out)
    cd_size = len(cd_records)
    out.extend(cd_records)

    n_entries = len(entries)
    if force_zip64_eocd:
        z64_eocd_off = len(out)
        out.extend(
            struct.pack(
                "<4sQHHIIQQQQ",
                b"PK\x06\x06",
                44,
                45,
                45,
                0,
                0,
                n_entries,
                n_entries,
                cd_size,
                cd_offset,
            )
        )
        out.extend(struct.pack("<4sIQI", b"PK\x06\x07", 0, z64_eocd_off, 1))
        out.extend(
            struct.pack(
                "<4sHHHHIIH",
                b"PK\x05\x06",
                0,
                0,
                0xFFFF,
                0xFFFF,
                0xFFFFFFFF,
                0xFFFFFFFF,
                0,
            )
        )
    else:
        out.extend(
            struct.pack(
                "<4sHHHHIIH",
                b"PK\x05\x06",
                0,
                0,
                n_entries,
                n_entries,
                cd_size,
                cd_offset,
                0,
            )
        )
    return bytes(out)


def _roots(tmp_path: Path) -> Tuple[Path, ...]:
    return (OWNED_STORAGE_DIR, tmp_path)


def test_direct_savez_row_slices_and_forbidden_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Direct ZIP_STORED row slicing matches ground truth without np.load/zipfile.extract/pickle."""
    a1 = np.arange(50, dtype=np.int64)
    a2 = np.arange(100, dtype=np.int64).reshape(50, 2)
    a3 = (np.arange(50 * 4 * 2, dtype=np.float64) / 4.0).reshape(50, 4, 2)
    b1 = (np.arange(50) % 3) == 0

    npz_path = tmp_path / "direct.npz"
    with npz_path.open("wb") as f:
        np.savez(f, a1=a1, a2=a2, a3=a3, b1=b1)

    def _forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Forbidden full-archive/pickle tool invoked during bounded read")

    monkeypatch.setattr(np, "load", _forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "extract", _forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "extractall", _forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "read", _forbidden)
    monkeypatch.setattr(pickle, "load", _forbidden)
    monkeypatch.setattr(pickle, "loads", _forbidden)

    reader = SyntheticNpzArchiveReader(npz_path, allowed_roots=_roots(tmp_path))
    s_a1, lay1, st1 = reader.read_member_rows("a1.npy", 10, 17)
    s_a2, _, st2 = reader.read_member_rows("a2.npy", 20, 25)
    s_a3, _, st3 = reader.read_member_rows("a3.npy", 5, 12)
    s_b1, _, st4 = reader.read_member_rows("b1.npy", 0, 8)
    s_empty, _, st_empty = reader.read_member_rows("a2.npy", 5, 5)

    assert np.array_equal(s_a1, a1[10:17])
    assert np.array_equal(s_a2, a2[20:25])
    assert np.array_equal(s_a3, a3[5:12])
    assert np.array_equal(s_b1, b1[0:8])
    assert s_empty.shape == (0, 2)
    assert not s_a1.flags.writeable
    assert not s_a3.flags.writeable
    assert not s_empty.flags.writeable

    assert st1.row_bytes_read == 7 * lay1.row_stride_bytes
    assert st3.row_bytes_read == 7 * 4 * 2 * 8
    assert st4.row_bytes_read == 8
    assert st_empty.row_bytes_read == 0
    assert st3.metadata_bytes_read > 0 and st3.header_bytes_read > 0
    assert st3.total_logical_bytes_read == (
        st3.metadata_bytes_read + st3.header_bytes_read + st3.row_bytes_read
    )
    assert st3.crc_verified is False
    assert st3.whole_archive_hashed is False

    with pytest.raises(BlockedStorageAccessError) as exc_info:
        reader.load_full_archive()
    assert exc_info.value.reason_code == "BLOCKED_FULL_ARCHIVE_LOAD_FORBIDDEN"


def test_zip64_eocd_and_cd_extra_supported_and_corrupt_rejected(tmp_path: Path) -> None:
    """Explicit ZIP64 EOCD/Locator/CD extra fields parse cleanly; truncated ZIP64 fails closed."""
    arr = np.arange(20, dtype=np.int64).reshape(10, 2)
    payload = _npy_bytes(arr, version=(2, 0))

    lfh_extra = struct.pack("<HHQQ", 0x0001, 16, len(payload), len(payload))
    z64_bytes = _make_manual_zip(
        [
            {
                "name_bytes": b"keys.npy",
                "data": payload,
                "comp_lfh": 0xFFFFFFFF,
                "uncomp_lfh": 0xFFFFFFFF,
                "lfh_extra": lfh_extra,
            }
        ],
        force_zip64_eocd=True,
        zip64_cd_fields=True,
    )
    z64_path = tmp_path / "zip64_valid.npz"
    z64_path.write_bytes(z64_bytes)

    reader = SyntheticNpzArchiveReader(z64_path, allowed_roots=_roots(tmp_path))
    directory, _, _ = reader.inspect_directory_and_headers()
    assert directory.zip64_used is True
    sliced, layout, _ = reader.read_member_rows("keys.npy", 3, 7)
    assert layout.version == (2, 0)
    assert np.array_equal(sliced, arr[3:7])

    # Corrupt ZIP64: EOCD has 0xFFFFFFFF sentinels but locator signature is broken
    bad_bytes = bytearray(z64_bytes)
    loc_idx = bad_bytes.rfind(b"PK\x06\x07")
    assert loc_idx != -1
    bad_bytes[loc_idx : loc_idx + 4] = b"BAD!"
    bad_path = tmp_path / "zip64_corrupt.npz"
    bad_path.write_bytes(bytes(bad_bytes))
    with pytest.raises(ZipFormatError) as exc_info:
        SyntheticNpzArchiveReader(bad_path, allowed_roots=_roots(tmp_path)).inspect_directory_and_headers()
    assert exc_info.value.reason_code == "CORRUPT_ZIP64"


@pytest.mark.parametrize(
    "case_name,expected_code",
    [
        ("compressed", "COMPRESSED_MEMBER_REJECTED"),
        ("encrypted", "ENCRYPTED_MEMBER_REJECTED"),
        ("data_descriptor", "DATA_DESCRIPTOR_REJECTED"),
        ("unsupported_flags", "UNSUPPORTED_ZIP_FLAGS"),
        ("duplicate_name", "DUPLICATE_MEMBER_NAME"),
        ("traversal_dotdot", "UNSAFE_MEMBER_NAME"),
        ("traversal_abs", "UNSAFE_MEMBER_NAME"),
        ("traversal_backslash", "UNSAFE_MEMBER_NAME"),
        ("lfh_flag_mismatch", "HEADER_MISMATCH"),
        ("lfh_method_mismatch", "HEADER_MISMATCH"),
        ("lfh_crc_mismatch", "HEADER_MISMATCH"),
        ("lfh_size_mismatch", "HEADER_MISMATCH"),
        ("lfh_name_mismatch", "HEADER_MISMATCH"),
        ("member_overlap", "MEMBER_OVERLAP_REJECTED"),
        ("inconsistent_cd_size", "INCONSISTENT_STORED_SIZE"),
    ],
)
def test_zip_security_and_consistency_rejections(
    tmp_path: Path, case_name: str, expected_code: str
) -> None:
    arr = np.arange(8, dtype=np.int64)
    npy = _npy_bytes(arr)
    npz_path = tmp_path / f"{case_name}.npz"

    if case_name == "compressed":
        with npz_path.open("wb") as f:
            np.savez_compressed(f, a=arr)
    elif case_name == "encrypted":
        npz_path.write_bytes(_make_manual_zip([{"name_bytes": b"a.npy", "data": npy, "flags_cd": 0x0001}]))
    elif case_name == "data_descriptor":
        npz_path.write_bytes(_make_manual_zip([{"name_bytes": b"a.npy", "data": npy, "flags_cd": 0x0008}]))
    elif case_name == "unsupported_flags":
        npz_path.write_bytes(_make_manual_zip([{"name_bytes": b"a.npy", "data": npy, "flags_cd": 0x0010}]))
    elif case_name == "duplicate_name":
        npz_path.write_bytes(
            _make_manual_zip([{"name_bytes": b"a.npy", "data": npy}, {"name_bytes": b"a.npy", "data": npy}])
        )
    elif case_name == "traversal_dotdot":
        npz_path.write_bytes(_make_manual_zip([{"name_bytes": b"../a.npy", "data": npy}]))
    elif case_name == "traversal_abs":
        npz_path.write_bytes(_make_manual_zip([{"name_bytes": b"/a.npy", "data": npy}]))
    elif case_name == "traversal_backslash":
        npz_path.write_bytes(_make_manual_zip([{"name_bytes": b"sub\\a.npy", "data": npy}]))
    elif case_name == "lfh_flag_mismatch":
        npz_path.write_bytes(
            _make_manual_zip([{"name_bytes": b"a.npy", "data": npy, "flags_cd": 0x0800, "flags_lfh": 0x0000}])
        )
    elif case_name == "lfh_method_mismatch":
        npz_path.write_bytes(
            _make_manual_zip([{"name_bytes": b"a.npy", "data": npy, "method_cd": 0, "method_lfh": 8}])
        )
    elif case_name == "lfh_crc_mismatch":
        npz_path.write_bytes(
            _make_manual_zip([{"name_bytes": b"a.npy", "data": npy, "crc_lfh": 0xDEADBEEF}])
        )
    elif case_name == "lfh_size_mismatch":
        npz_path.write_bytes(
            _make_manual_zip([{"name_bytes": b"a.npy", "data": npy, "uncomp_lfh": len(npy) - 4}])
        )
    elif case_name == "lfh_name_mismatch":
        npz_path.write_bytes(
            _make_manual_zip([{"name_bytes": b"a.npy", "data": npy, "lfh_name_bytes": b"b.npy"}])
        )
    elif case_name == "member_overlap":
        npz_path.write_bytes(
            _make_manual_zip(
                [
                    {"name_bytes": b"a.npy", "data": npy},
                    {"name_bytes": b"b.npy", "data": npy, "lfh_offset_override": 10},
                ]
            )
        )
    elif case_name == "inconsistent_cd_size":
        npz_path.write_bytes(
            _make_manual_zip([{"name_bytes": b"a.npy", "data": npy, "comp_cd": len(npy) - 2}])
        )

    reader = SyntheticNpzArchiveReader(npz_path, allowed_roots=_roots(tmp_path))
    with pytest.raises(ZipFormatError) as exc_info:
        reader.read_member_rows("a.npy", 0, 2)
    assert exc_info.value.reason_code == expected_code


def test_truncated_archive_and_npy_safety_rejections(tmp_path: Path) -> None:
    # Truncated <22B archive
    trunc = tmp_path / "tiny.npz"
    trunc.write_bytes(b"PK\x05\x06short")
    with pytest.raises(ZipFormatError) as exc_info:
        SyntheticNpzArchiveReader(trunc, allowed_roots=_roots(tmp_path)).inspect_directory_and_headers()
    assert exc_info.value.reason_code == "TRUNCATED_ARCHIVE"

    def _write_single_npy_npz(name: str, raw_member: bytes) -> SyntheticNpzArchiveReader:
        p = tmp_path / f"{name}.npz"
        p.write_bytes(_make_manual_zip([{"name_bytes": b"x.npy", "data": raw_member}]))
        return SyntheticNpzArchiveReader(p, allowed_roots=_roots(tmp_path))

    # Object dtype (pickle risk)
    obj_raw = _npy_bytes(np.array([{"k": 1}, {"k": 2}], dtype=object), allow_pickle=True)
    with pytest.raises(NpyFormatError, match="UNSAFE_DTYPE_REJECTED"):
        _write_single_npy_npz("obj", obj_raw).read_member_rows("x.npy", 0, 1)

    # Structured dtype
    struct_raw = _npy_bytes(np.array([(1, 2.0)], dtype=[("a", "<i4"), ("b", "<f8")]))
    with pytest.raises(NpyFormatError, match="UNSAFE_DTYPE_REJECTED"):
        _write_single_npy_npz("structured", struct_raw).read_member_rows("x.npy", 0, 1)

    # Unsupported big-endian dtype
    be_raw = _npy_bytes(np.array([1.0, 2.0], dtype=">f8"))
    with pytest.raises(NpyFormatError, match="UNSUPPORTED_ENDIAN"):
        _write_single_npy_npz("bigendian", be_raw).read_member_rows("x.npy", 0, 1)

    # Fortran order
    f_arr = np.asfortranarray(np.arange(12, dtype=np.int64).reshape(3, 4))
    with pytest.raises(NpyFormatError, match="FORTRAN_ORDER_REJECTED"):
        _write_single_npy_npz("fortran", _npy_bytes(f_arr)).read_member_rows("x.npy", 0, 1)

    # 0-D scalar shape
    scalar_raw = _npy_bytes(np.array(42, dtype=np.int64))
    with pytest.raises(NpyFormatError, match="INVALID_NPY_SHAPE"):
        _write_single_npy_npz("scalar", scalar_raw).read_member_rows("x.npy", 0, 0)

    # Oversized NPY header rejected BEFORE reading dict bytes
    good_raw = _npy_bytes(np.arange(4, dtype=np.int64))
    hcap_path = tmp_path / "good_for_hcap.npz"
    hcap_path.write_bytes(_make_manual_zip([{"name_bytes": b"x.npy", "data": good_raw}]))
    oversized_reader = SyntheticNpzArchiveReader(
        hcap_path,
        allowed_roots=_roots(tmp_path),
        max_npy_header_bytes=32,
    )
    with pytest.raises(NpyFormatError, match="NPY_HEADER_TOO_LARGE"):
        oversized_reader.read_member_rows("x.npy", 0, 2)

    # Trailing garbage / payload size mismatch
    with pytest.raises(NpyFormatError, match="CORRUPT_NPY_SIZE_MISMATCH"):
        _write_single_npy_npz("trailing", good_raw + b"\x00\x00").read_member_rows("x.npy", 0, 2)

    # Non-dict / executable AST header
    bad_ast = b"\x93NUMPY\x01\x00" + struct.pack("<H", 32) + b"__import__('os').system('echo') ".ljust(32, b"\n")
    with pytest.raises(NpyFormatError, match="CORRUPT_NPY_HEADER"):
        _write_single_npy_npz("bad_ast", bad_ast).read_member_rows("x.npy", 0, 1)

    # NPY v3.0 supported cleanly when valid
    arr_v3 = np.arange(12, dtype=np.int64).reshape(6, 2)
    v3_raw = _npy_bytes(arr_v3, version=(3, 0))
    sliced_v3, lay_v3, _ = _write_single_npy_npz("v3_valid", v3_raw).read_member_rows("x.npy", 2, 5)
    assert lay_v3.version == (3, 0)
    assert np.array_equal(sliced_v3, arr_v3[2:5])


def test_caps_and_mmap_limited_mode(tmp_path: Path) -> None:
    arr = np.arange(40, dtype=np.int64).reshape(20, 2)
    npz_path = tmp_path / "caps.npz"
    with npz_path.open("wb") as f:
        np.savez(f, keys=arr)

    # Metadata cap exceeded
    r_meta_cap = SyntheticNpzArchiveReader(
        npz_path, allowed_roots=_roots(tmp_path), max_metadata_bytes_cap=20
    )
    with pytest.raises(StorageBudgetExceededError, match="METADATA_BUDGET_EXCEEDED"):
        r_meta_cap.read_member_rows("keys.npy", 0, 2)

    # Total bytes cap exceeded
    r_byte_cap = SyntheticNpzArchiveReader(
        npz_path, allowed_roots=_roots(tmp_path), max_bytes_cap=300
    )
    with pytest.raises(StorageBudgetExceededError, match="IO_BUDGET_EXCEEDED"):
        r_byte_cap.read_member_rows("keys.npy", 0, 20)

    # Read ranges cap exceeded
    r_range_cap = SyntheticNpzArchiveReader(
        npz_path, allowed_roots=_roots(tmp_path), max_read_ranges_cap=3
    )
    with pytest.raises(StorageBudgetExceededError, match="IO_BUDGET_EXCEEDED"):
        r_range_cap.read_member_rows("keys.npy", 0, 2)

    # mmap_limited mode succeeds when no forbidden range falls inside OS granularity window
    r_mmap = SyntheticNpzArchiveReader(npz_path, allowed_roots=_roots(tmp_path))
    sliced, _, st = r_mmap.read_member_rows(
        "keys.npy", 4, 9, mode="mmap_limited", isolate_unrequested_rows=False
    )
    assert np.array_equal(sliced, arr[4:9])
    assert len(st.os_mapped_ranges) == 1
    assert st.os_mapped_ranges[0][0] % mmap.ALLOCATIONGRANULARITY == 0

    # mmap_limited mode fails closed if OS-aligned mapped window overlaps forbidden future rows
    with pytest.raises(StorageLeakageError, match="FUTURE_INPUT_DETECTED"):
        r_mmap.read_member_rows(
            "keys.npy", 4, 9, mode="mmap_limited", isolate_unrequested_rows=True
        )


def test_indexed_npz_dual_cutoff_parity_r08b_handoff_and_posthoc(tmp_path: Path) -> None:
    """Dual cutoff, exact row parity, R08-B ledger/prefix validation, and sealed posthoc."""
    bundle = write_synthetic_npz_fixture(
        output_dir=tmp_path,
        fixture_name="multi_period",
        match_id="SYNTH_MATCH_DUAL",
        period_configs=(
            (1, 1000, 40, Fraction(99, 1), Fraction(1, 25)),  # rows 0..39, t=99..100.56
            (2, 5000, 20, Fraction(0, 1), Fraction(1, 25)),   # rows 40..59
        ),
        include_events_canary=True,
        allowed_roots=_roots(tmp_path),
    )

    backend = SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=_roots(tmp_path))

    # Dual cutoff: max_timestamp_s=100/1 (row 25 -> fid=1050), max_source_frame_id=1040 (row 20 -> t=499/5=99.8)
    res = backend.read_indexed_window(
        match_id="SYNTH_MATCH_DUAL",
        period=1,
        min_timestamp_s=Fraction(2480, 25),  # 99.20 -> row 5 (fid 1010)
        max_timestamp_s=Fraction(100, 1),
        max_source_frame_id=1040,
        expected_match_fingerprint_sha256=bundle.match_fingerprint_sha256,
    )
    assert len(res.frames) == 16  # rows 5..20 inclusive
    assert res.max_exposed_period == 1
    assert res.max_exposed_source_frame_id == 1040
    assert res.max_exposed_timestamp_s == Fraction(499, 5)

    # Exact row parity with separately known expected arrays
    exp_xy = bundle.expected_arrays["xy"]
    exp_ts = bundle.expected_arrays["timestamps"]
    for offset, fr in enumerate(res.frames):
        row_idx = 5 + offset
        assert fr["_storage_row_index"] == row_idx
        assert fr["source_frame_id"] == int(bundle.expected_arrays["keys"][row_idx, 1])
        assert abs(float(Fraction(fr["t_s"])) - float(exp_ts[row_idx])) <= 1e-12
        assert abs(float(Fraction(fr["ball"]["x_m"])) - float(exp_xy[row_idx, -1, 0])) <= 1e-12
        assert abs(float(Fraction(fr["players"]["home_01"]["x_m"])) - float(exp_xy[row_idx, 0, 0])) <= 1e-12

    # Verify compatibility with R08-B BoundedWindowSlice + evaluate_prefix_window_eligibility + prefix schema
    parsed_frames = tuple(_parse_frame(f) for f in res.frames)
    roster_desc = tuple(
        PlayerDescriptor(
            player_id=str(p["player_id"]),
            team_id=str(p["team_id"]),
            source_label=str(p["source_label"]),
            jersey_number=str(p.get("jersey_number", "")),
        )
        for p in res.roster
    )
    window_slice = BoundedWindowSlice(
        schema_version=BOUNDED_WINDOW_SCHEMA_VERSION,
        request_id="req-r09-storage-test",
        caller_role="online_eligibility",
        status="OK",
        provenance=_build_provenance(res.provenance),
        cutoff=PrefixCutoff(
            period=1,
            max_source_frame_id=1040,
            max_timestamp_s=Fraction(499, 5),
            inclusive=True,
        ),
        io_bounds=IOBounds(
            whole_match_loaded=False,
            future_frames_exposed=False,
            events_exposed=False,
            max_exposed_period=res.max_exposed_period,
            max_exposed_source_frame_id=res.max_exposed_source_frame_id,
            max_exposed_timestamp_s=res.max_exposed_timestamp_s,
            frames_returned=len(parsed_frames),
            bytes_read_window=res.bytes_read_window,
            peak_rss_bytes=0,
            read_elapsed_ms=0.0,
            requested_ranges=res.requested_ranges,
            read_ranges=res.read_ranges,
            index_bytes_read=res.index_bytes_read,
            seek_calls=res.seek_calls,
            read_calls=res.read_calls,
        ),
        roster=roster_desc,
        frames=parsed_frames,
    )
    elig = evaluate_prefix_window_eligibility(window_slice, context_decl=ContextDeclaration())
    handoff = unfreeze_to_json_dict(elig["prefix_handoff"])
    assert handoff["eligibility"] == "ELIGIBLE"
    validate_prefix_handoff_payload(handoff)

    # Posthoc unsealed rejected; sealed succeeds
    with pytest.raises(StorageLeakageError, match="FUTURE_INPUT_DETECTED"):
        backend.read_indexed_window(
            match_id="SYNTH_MATCH_DUAL",
            period=1,
            min_timestamp_s=Fraction(499, 5),
            max_timestamp_s=Fraction(1004, 10),
            max_source_frame_id=None,
            allow_future_posthoc=True,
            online_decision_sealed=False,
        )

    posthoc = backend.read_indexed_window(
        match_id="SYNTH_MATCH_DUAL",
        period=1,
        min_timestamp_s=Fraction(499, 5),
        max_timestamp_s=Fraction(1004, 10),
        max_source_frame_id=None,
        allow_future_posthoc=True,
        online_decision_sealed=True,
    )
    assert len(posthoc.frames) > 0
    assert posthoc.max_exposed_timestamp_s <= Fraction(1004, 10)


def test_future_sentinel_isolation_and_canary_mutation_invariance(tmp_path: Path) -> None:
    """Mutating future rows and events_canary bytes leaves online prefix bit-identical."""
    dir_a = tmp_path / "run_a"
    dir_b = tmp_path / "run_b"
    bundle_a = write_synthetic_npz_fixture(
        output_dir=dir_a,
        fixture_name="canary",
        match_id="SYNTH_CANARY",
        period_configs=((1, 100, 30, Fraction(10, 1), Fraction(1, 25)),),
        include_events_canary=True,
        allowed_roots=_roots(tmp_path),
    )

    # Direct read of events_canary.npy fails closed when events_byte_range is forbidden
    idx_obj = json.loads(bundle_a.index_path.read_text(encoding="utf-8"))
    ev_range = ByteRange(*idx_obj["events_byte_range"], label="events_byte_range")
    raw_reader = SyntheticNpzArchiveReader(bundle_a.npz_path, allowed_roots=_roots(tmp_path))
    with pytest.raises(StorageLeakageError, match="EVENT_LEAKAGE_FORBIDDEN"):
        raw_reader.read_member_rows("events_canary.npy", 0, 4, forbidden_ranges=(ev_range,))

    # Direct read of future rows fails closed when isolated
    with pytest.raises(StorageLeakageError, match="FUTURE_INPUT_DETECTED"):
        with bundle_a.npz_path.open("rb") as fh:
            tr = TrackedArchiveReader(fh, archive_size=bundle_a.npz_path.stat().st_size)
            zd = parse_zip_directory(tr)
            mem = open_stored_member(tr, zd, "xy.npy")
            # Forbid rows >= 10 by byte range
            from v3.rton.empirical.storage.npy_slice import parse_npy_member_header, read_npy_row_slice

            lay = parse_npy_member_header(tr, mem)
            tr.add_forbidden_ranges(
                [ByteRange(lay.data_offset + 10 * lay.row_stride_bytes, mem.data_end, label="future_rows")]
            )
            read_npy_row_slice(tr, lay, 9, 12)

    # Copy fixture to dir_b and poison future rows (rows 15..29) + events_canary payload bytes
    dir_b.mkdir(parents=True, exist_ok=True)
    npz_b = dir_b / bundle_a.npz_path.name
    idx_b = dir_b / bundle_a.index_path.name
    arch_bytes = bytearray(bundle_a.npz_path.read_bytes())

    with bundle_a.npz_path.open("rb") as fh:
        tr = TrackedArchiveReader(fh, archive_size=len(arch_bytes))
        zd = parse_zip_directory(tr)
        for mname in ("xy.npy", "timestamps.npy", "valid.npy", "events_canary.npy"):
            mem = open_stored_member(tr, zd, mname)
            if mname == "events_canary.npy":
                arch_bytes[mem.data_offset : mem.data_end] = b"\x55" * (mem.data_end - mem.data_offset)
            else:
                from v3.rton.empirical.storage.npy_slice import parse_npy_member_header

                lay = parse_npy_member_header(tr, mem)
                fut_start = lay.data_offset + 15 * lay.row_stride_bytes
                arch_bytes[fut_start : mem.data_end] = b"\xff" * (mem.data_end - fut_start)

    npz_b.write_bytes(bytes(arch_bytes))
    idx_b.write_text(json.dumps(copy.deepcopy(idx_obj), indent=2, sort_keys=True), encoding="utf-8")

    be_a = SyntheticNpzIndexedBackend(bundle_a.index_path, allowed_roots=_roots(tmp_path))
    be_b = SyntheticNpzIndexedBackend(idx_b, allowed_roots=_roots(tmp_path))

    res_a = be_a.read_indexed_window(
        match_id="SYNTH_CANARY",
        period=1,
        min_timestamp_s=Fraction(10, 1),
        max_timestamp_s=Fraction(10, 1) + Fraction(14, 25),
        max_source_frame_id=128,
    )
    res_b = be_b.read_indexed_window(
        match_id="SYNTH_CANARY",
        period=1,
        min_timestamp_s=Fraction(10, 1),
        max_timestamp_s=Fraction(10, 1) + Fraction(14, 25),
        max_source_frame_id=128,
    )
    assert res_a.frames == res_b.frames
    assert res_a.read_ranges == res_b.read_ranges
    assert res_a.bytes_read_window == res_b.bytes_read_window


def test_large_multi_thousand_frame_bounded_bytes_and_memory(tmp_path: Path) -> None:
    """10,000-frame synthetic NPZ (>5 MiB) reads 5s window in O(window) bytes & minimal heap."""
    bundle = write_synthetic_npz_fixture(
        output_dir=tmp_path,
        fixture_name="large_10k",
        match_id="SYNTH_LARGE_10K",
        period_configs=((1, 1000, 10000, Fraction(0, 1), Fraction(1, 25)),),
        allowed_roots=_roots(tmp_path),
    )
    archive_size = bundle.npz_path.stat().st_size
    assert archive_size > 5 * 1024 * 1024

    # 1) Direct archive row-slice memory bound on the 3.68 MB xy.npy member
    raw_reader = SyntheticNpzArchiveReader(bundle.npz_path, allowed_roots=_roots(tmp_path))
    tracemalloc.start()
    try:
        xy_slice, _, xy_stats = raw_reader.read_member_rows("xy.npy", 5000, 5126)
        _curr_xy, peak_xy_alloc = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert xy_slice.shape == (126, 23, 2)
    assert xy_stats.row_bytes_read == 126 * 23 * 2 * 8
    assert peak_xy_alloc < 256 * 1024

    # 2) Full indexed prefix window read (10,000-entry JSON index + 126-row NPZ slice)
    backend = SyntheticNpzIndexedBackend(
        bundle.index_path,
        allowed_roots=_roots(tmp_path),
        max_frames_cap=256,
        max_bytes_cap=2 * 1024 * 1024,
    )
    tracemalloc.start()
    try:
        res = backend.read_indexed_window(
            match_id="SYNTH_LARGE_10K",
            period=1,
            min_timestamp_s=Fraction(200, 1),
            max_timestamp_s=Fraction(205, 1),
            max_source_frame_id=None,
        )
        _curr, peak_alloc = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert len(res.frames) == 126
    stats = backend.last_io_stats
    assert stats is not None
    # NPZ logical bytes read (metadata + header + row) is a tiny fraction of the >5 MiB archive
    # 126 rows * 610 B/row (keys:16 + ts:8 + xy:368 + valid:23 + rp:1 + bc:1 + op:176 + bz:8 + bzv:1 + bip:8) = 76,860 B
    npz_logical = stats.metadata_bytes_read + stats.header_bytes_read + stats.row_bytes_read
    assert stats.row_bytes_read == 126 * 610
    assert npz_logical < 100 * 1024
    assert npz_logical < archive_size * 0.01
    assert peak_alloc < 16 * 1024 * 1024


def test_real_data_and_outside_path_blockers(tmp_path: Path) -> None:
    # Outside default owned storage dir (synthetic parent path, never created/read)
    outside_nonexistent = OWNED_STORAGE_DIR.parent / "outside_synthetic_check.npz"
    with pytest.raises(BlockedStorageAccessError, match="BLOCKED_OUTSIDE_OWNED_SYNTHETIC_DIR"):
        SyntheticNpzArchiveReader(outside_nonexistent)

    # Outside explicit sandbox allowed_roots
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    outside_npz = tmp_path / "outside.npz"
    with outside_npz.open("wb") as f:
        np.savez(f, a=np.arange(4, dtype=np.int64))
    with pytest.raises(BlockedStorageAccessError, match="BLOCKED_OUTSIDE_OWNED_SYNTHETIC_DIR"):
        SyntheticNpzArchiveReader(outside_npz, allowed_roots=(sandbox,))

    # Real cache path segment blocked even if allowed_roots is broad
    with pytest.raises(BlockedStorageAccessError, match="BLOCKED_REAL_DATA_NOT_AUTHORIZED"):
        SyntheticNpzArchiveReader(
            Path("v2/runtime/cache/DFL-MAT-J03WMX_523ebca75648eeb7916e67b7/arrays.npz"),
            allowed_roots=(Path("."),),
        )

    # Index claiming non-synthetic source_kind rejected
    bundle = write_synthetic_npz_fixture(
        output_dir=tmp_path,
        fixture_name="real_claim",
        allowed_roots=_roots(tmp_path),
    )
    obj = json.loads(bundle.index_path.read_text(encoding="utf-8"))
    obj["source_kind"] = "real_cache"
    bundle.index_path.write_text(json.dumps(obj), encoding="utf-8")
    be = SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=_roots(tmp_path))
    with pytest.raises(BlockedStorageAccessError, match="BLOCKED_REAL_DATA_NOT_AUTHORIZED"):
        be.read_indexed_window(
            match_id=bundle.match_id,
            period=1,
            min_timestamp_s=Fraction(99, 1),
            max_timestamp_s=Fraction(100, 1),
            max_source_frame_id=None,
        )

    # Index embedding events rejected
    obj["source_kind"] = "synthetic_fixture"
    obj["events"] = [{"event_id": "leak"}]
    bundle.index_path.write_text(json.dumps(obj), encoding="utf-8")
    with pytest.raises(StorageLeakageError, match="EVENT_LEAKAGE_FORBIDDEN"):
        be.read_indexed_window(
            match_id=bundle.match_id,
            period=1,
            min_timestamp_s=Fraction(99, 1),
            max_timestamp_s=Fraction(100, 1),
            max_source_frame_id=None,
        )
