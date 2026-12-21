from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Severity(IntEnum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


@dataclass
class TableStats:
    """What `DESCRIBE DETAIL` + `DESCRIBE HISTORY` tell us about a Delta table."""
    fqn: str
    size_bytes: int
    num_files: int
    partition_columns: list[str] = field(default_factory=list)
    clustering_columns: list[str] = field(default_factory=list)
    days_since_optimize: int | None = None
    days_since_vacuum: int | None = None
    predictive_optimization: bool = False

    @property
    def schema_fqn(self) -> str:
        return self.fqn.rsplit(".", 1)[0]


@dataclass
class QueryRecord:
    """One row of `system.query.history` (or an aggregate of identical statements)."""
    statement_text: str
    read_bytes: int = 0
    total_duration_ms: int = 0
    executions: int = 1


@dataclass
class ClusterStats:
    """Utilisation over the analysis window, e.g. from `system.compute.node_timeline`."""
    cluster_id: str
    name: str
    workload: str  # "jobs" | "all_purpose" | "sql"
    node_type: str
    min_workers: int
    max_workers: int
    avg_workers: float
    avg_cpu_pct: float
    p95_cpu_pct: float
    avg_mem_pct: float
    hours_per_month: float
    dbu_per_node_hour: float
    photon: bool = False
    runtime: str = ""
    autotermination_minutes: int | None = None


@dataclass
class Recommendation:
    target: str
    category: str
    severity: Severity
    title: str
    rationale: str
    action_sql: str | None = None
    est_monthly_savings_usd: float | None = None
