"""Independent D-side responder helper reusing proposal_051.approve_request."""

from collections import Counter
import logging
import os
from pathlib import Path
import re
import threading
from time import monotonic, sleep, time

from v3.rton.empirical.phase2_050.model.model_050 import SourceBinding
from v3.rton.empirical.phase2_050.pilot.protocol_050 import Blocked, digest, encode, strict_json
from v3.rton.empirical.phase2_051.acceptance.proposal_051 import approve_request

REQUEST_FILENAMES = ("2_5_request.json", "1_1_request.json", "2_1_request.json")
MAX_REQUEST_BYTES = 5 * 2**20
_SAFE_CODE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_LOGGER = logging.getLogger(__name__)


def atomic_write_json(target_path, payload, *, transient_retry_s=2.0, poll_s=0.015, deadline_monotonic=None):
    """Write canonical JSON atomically via <target>.pending.<pid>.<tid> and replace."""
    target = Path(target_path)
    raw = encode(payload)
    pending = target.with_name(f"{target.name}.pending.{os.getpid()}.{threading.get_ident()}")
    try:
        with pending.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        first_perm = None
        while True:
            try:
                pending.replace(target)
                break
            except PermissionError:
                now = monotonic()
                if first_perm is None:
                    first_perm = now
                if now - first_perm > transient_retry_s or (
                    deadline_monotonic is not None and now >= deadline_monotonic
                ):
                    raise
                sleep(poll_s)
    except BaseException:
        pending.unlink(missing_ok=True)
        raise
    return digest(raw)


def read_request_bytes(path, *, transient_retry_s=2.0, poll_s=0.015, max_bytes=MAX_REQUEST_BYTES + 1):
    """Read request bytes safely while retrying transient Windows PermissionError."""
    target = Path(path)
    first_perm = None
    while True:
        try:
            with target.open("rb") as stream:
                return stream.read(max_bytes) if max_bytes is not None else stream.read()
        except PermissionError:
            now = monotonic()
            if first_perm is None:
                first_perm = now
            if now - first_perm > transient_retry_s:
                raise
            sleep(poll_s)


def load_prefix_receipts(path):
    """Load frozen prefix receipts keyed by (period, cutoff_us, source_frame_id)."""
    receipts = {}
    with Path(path).open("rb") as stream:
        for line in stream:
            stripped = line.strip()
            if not stripped:
                continue
            row = strict_json(stripped)
            if not isinstance(row, dict) or set(row) != {"anchor", "receipt"}:
                raise Blocked("PREFIX_RECEIPTS_SCHEMA")
            anchor = tuple(row["anchor"])
            if len(anchor) != 3 or anchor in receipts:
                raise Blocked("PREFIX_RECEIPTS_ANCHOR")
            receipts[anchor] = row["receipt"]
    return receipts


def _normalize_selection_rows(selection_rows):
    if isinstance(selection_rows, dict) and "rank_sha256" in selection_rows:
        return {selection_rows["rank_sha256"]: selection_rows}
    if isinstance(selection_rows, dict):
        return dict(selection_rows)
    return {row["rank_sha256"]: row for row in selection_rows}


def _normalize_receipts(frozen_receipts):
    if isinstance(frozen_receipts, (str, Path)):
        return load_prefix_receipts(frozen_receipts), None
    if isinstance(frozen_receipts, dict) and "rows" in frozen_receipts:
        return None, frozen_receipts
    return dict(frozen_receipts), None


def _safe_reason(exc):
    detail = str(exc).splitlines()[0].strip() if str(exc) else ""
    if _SAFE_CODE.fullmatch(detail):
        return detail
    return type(exc).__name__


class ResponderLoop:
    """Watches anchor output directory(ies) and responds using proposal_051.approve_request."""

    def __init__(
        self,
        *,
        exchange_dir,
        anchor_dirs,
        source,
        selection_rows,
        frozen_receipts,
        admission_sha256,
        selection_sha256,
        poll_s=0.015,
        transient_retry_s=2.0,
        max_requests=None,
        logger=None,
    ):
        self.exchange_dir = Path(exchange_dir)
        if isinstance(anchor_dirs, (str, Path)):
            self.anchor_dirs = (Path(anchor_dirs),)
        else:
            self.anchor_dirs = tuple(Path(p) for p in anchor_dirs)
        self.source = source if isinstance(source, SourceBinding) else SourceBinding(**source)
        self.selection_rows = _normalize_selection_rows(selection_rows)
        self._receipt_map, self._single_receipt = _normalize_receipts(frozen_receipts)
        self.admission_sha256 = admission_sha256
        self.selection_sha256 = selection_sha256
        self.poll_s = poll_s
        self.transient_retry_s = transient_retry_s
        self.max_requests = max_requests
        self.logger = logger if logger is not None else _LOGGER
        self.approved_count = 0
        self.rejected_count = 0
        self.rejection_counts = Counter()
        self._seen = set()

    def _resolve_frozen(self, anchor_dir, raw):
        if anchor_dir.name in self.selection_rows:
            frozen = self.selection_rows[anchor_dir.name]
        elif len(self.selection_rows) == 1:
            frozen = next(iter(self.selection_rows.values()))
        else:
            parsed = strict_json(raw)
            rank = parsed.get("rank_sha256") if isinstance(parsed, dict) else None
            if rank not in self.selection_rows:
                raise Blocked("FROZEN_SELECTION_ROW_NOT_FOUND")
            frozen = self.selection_rows[rank]

        if self._single_receipt is not None:
            receipt = self._single_receipt
        else:
            key = tuple(frozen["anchor"])
            if key not in self._receipt_map:
                raise Blocked("FROZEN_RECEIPT_NOT_FOUND")
            receipt = self._receipt_map[key]
        return frozen, receipt

    def _process_file(self, anchor_dir, req_path):
        try:
            raw = read_request_bytes(
                req_path,
                transient_retry_s=self.transient_retry_s,
                poll_s=self.poll_s,
            )
        except FileNotFoundError:
            return False
        except OSError as exc:
            self._seen.add(req_path)
            reason = _safe_reason(exc)
            self.rejected_count += 1
            self.rejection_counts[reason] += 1
            self.logger.warning(
                "responder_058 rejected file=%s reason=%s approved=%d rejected=%d",
                req_path.name,
                reason,
                self.approved_count,
                self.rejected_count,
            )
            return True

        self._seen.add(req_path)
        try:
            parsed = strict_json(raw)
            req_deadline = parsed.get("deadline_monotonic") if isinstance(parsed, dict) else None
            deadline_bound = req_deadline if isinstance(req_deadline, (int, float)) else None
            frozen, receipt = self._resolve_frozen(anchor_dir, raw)
            response = approve_request(
                raw,
                self.source,
                frozen,
                receipt,
                admission_sha256=self.admission_sha256,
                selection_sha256=self.selection_sha256,
                now=int(time()),
                monotonic_now=monotonic(),
            )
            atomic_write_json(
                self.exchange_dir / f"{response['request_sha256']}.json",
                response,
                transient_retry_s=self.transient_retry_s,
                poll_s=self.poll_s,
                deadline_monotonic=deadline_bound,
            )
        except (ValueError, KeyError, TypeError, UnicodeDecodeError, OSError) as exc:
            reason = _safe_reason(exc)
            self.rejected_count += 1
            self.rejection_counts[reason] += 1
            self.logger.warning(
                "responder_058 rejected file=%s reason=%s approved=%d rejected=%d",
                req_path.name,
                reason,
                self.approved_count,
                self.rejected_count,
            )
            return True

        self.approved_count += 1
        self.logger.info(
            "responder_058 approved file=%s req=%s approved=%d rejected=%d",
            req_path.name,
            response["request_sha256"][:12],
            self.approved_count,
            self.rejected_count,
        )
        return True

    def poll_once(self):
        """Scan configured anchor directories once for new *_request.json files."""
        processed = 0
        for anchor_dir in self.anchor_dirs:
            if not anchor_dir.is_dir():
                continue
            for filename in REQUEST_FILENAMES:
                req_path = anchor_dir / filename
                if req_path in self._seen or not req_path.is_file():
                    continue
                if self._process_file(anchor_dir, req_path):
                    processed += 1
                    if self.max_requests is not None and (self.approved_count + self.rejected_count) >= self.max_requests:
                        return processed
        return processed

    def summary(self):
        return {
            "approved": self.approved_count,
            "rejected": self.rejected_count,
            "rejections": dict(self.rejection_counts),
        }

    def run(self, *, stop_event=None, timeout_s=None):
        """Poll until stop_event is set, max_requests reached, or timeout_s elapsed."""
        deadline = None if timeout_s is None else monotonic() + timeout_s
        while True:
            self.poll_once()
            if self.max_requests is not None and (self.approved_count + self.rejected_count) >= self.max_requests:
                break
            if stop_event is not None and stop_event.is_set():
                break
            if deadline is not None and monotonic() >= deadline:
                break
            if stop_event is not None:
                if stop_event.wait(self.poll_s):
                    self.poll_once()
                    break
            else:
                sleep(self.poll_s)
        return self.summary()


def run_responder(*, stop_event=None, timeout_s=None, **kwargs):
    """Instantiate and run a ResponderLoop, returning its summary counts."""
    return ResponderLoop(**kwargs).run(stop_event=stop_event, timeout_s=timeout_s)
