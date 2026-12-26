"""Multi-gear ingest: pick the SMB puller or the local folder watcher."""

from host.ingest.select import (
    apply_host_ecosystem,
    current_ecosystem_id,
    select_adapter,
    select_source,
)

__all__ = [
    "apply_host_ecosystem",
    "current_ecosystem_id",
    "select_adapter",
    "select_source",
]
