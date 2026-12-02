"""Read run directories written by `Simulation(out_dir=...)` or `mscl-sim --out` (needs pyarrow).

A run directory holds:
* `manifest.json`: configuration and its SHA-256, code (commit, dirty flag, source hash), environment, outputs
  with SHA-256, statistics;
* the event log as Arrow IPC files: `arrivals`, `events`, `batches`, `deliveries`, `actions`, `reports`
  (columns: `crates/mscl-io/src/write.rs`);
* `strategy_logs.jsonl`: the records strategies wrote with `ctx.log(**fields)` (Python runs).

Enum columns are dictionary-encoded strings (pandas categoricals). Prices are integers in 1e-4 currency units.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

TABLES = ("arrivals", "events", "batches", "deliveries", "actions", "reports")


def read_manifest(path) -> dict:
    return json.loads((Path(path) / "manifest.json").read_text())


def read_table(path, name: str):
    """One table as a pyarrow.Table."""
    import pyarrow.ipc as ipc

    with ipc.open_file(Path(path) / f"{name}.arrow") as r:
        return r.read_all()


def read_strategy_logs(path) -> list[dict]:
    p = Path(path) / "strategy_logs.jsonl"
    return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []


def check_outputs(path) -> int:
    """Re-hash every output listed in the manifest; raises ValueError on a mismatch. Returns the number checked."""
    m = read_manifest(path)
    bad = []
    for o in m["outputs"]:
        h = hashlib.sha256((Path(path) / o["path"]).read_bytes()).hexdigest()
        if h != o["sha256"]:
            bad.append(o["path"])
    if bad:
        raise ValueError(f"outputs differ from the manifest: {bad}")
    return len(m["outputs"])


def config_sha256(config: dict) -> str:
    """The manifest's configuration hash: SHA-256 of the canonical JSON (sorted keys, no spaces, UTF-8)."""
    s = json.dumps(config, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(s.encode()).hexdigest()


@dataclass
class Run:
    """A run directory; tables are read on first access."""

    path: Path
    manifest: dict
    _tables: dict = field(default_factory=dict, repr=False)

    def table(self, name: str):
        if name not in self._tables:
            self._tables[name] = read_table(self.path, name)
        return self._tables[name]

    def __getattr__(self, name):
        if name in TABLES:
            return self.table(name)
        raise AttributeError(name)

    @property
    def strategy_logs(self) -> list[dict]:
        return read_strategy_logs(self.path)


def load_run(path) -> Run:
    p = Path(path)
    return Run(p, read_manifest(p))
