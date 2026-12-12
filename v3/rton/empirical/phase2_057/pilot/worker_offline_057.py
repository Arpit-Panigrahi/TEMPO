"""Purpose-specific bridge from the 057 IDSSE session to the 051 worker."""
from dataclasses import asdict
from pathlib import Path

from ...phase2_050.pilot.protocol_050 import Blocked
from ...phase2_051.pilot.adapter_051 import Adapter as PriorAdapter
from ...phase2_051.pilot.admission_051 import verify_model
from ...phase2_051.pilot.worker_051 import main
from ...phase2_052.pilot.admission_052 import stage_access
from .admission_offline_057 import verify_admission


class Adapter(PriorAdapter):
    def __init__(self, request, checkpoint):
        admission = verify_admission(request)
        verify_model()
        access = stage_access(request, admission)
        checkpoint()

        from ...phase2_052.source.index_052 import load_index
        from ...phase2_050.model import model_050

        index = load_index(Path(request["index"]), trusted_manifest_sha256=admission["manifest_sha256"],
                           trusted_access_sha256=request["access_sha256"])
        if (asdict(index.binding) != admission["source_binding"]
                or index.manifest["source_bytes"] != admission["index_source_bytes"]
                or index.manifest["events_read"] != 0):
            raise Blocked("INDEX_ADMISSION_MISMATCH")
        self.index, self.access, self.model = index, access, model_050
        self.binding = index.binding


if __name__ == "__main__":
    raise SystemExit(main(Adapter))





