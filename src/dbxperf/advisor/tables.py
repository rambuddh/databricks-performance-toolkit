"""Delta table layout recommendations: Liquid Clustering, compaction, vacuum,
predictive optimization."""
from __future__ import annotations

from collections import defaultdict

from ..models import Recommendation, Severity, TableStats

GB = 1024 ** 3
MB = 1024 ** 2


def _q(fqn: str) -> str:
    return ".".join(f"`{p}`" for p in fqn.split("."))


class TableAdvisor:
    def __init__(self, min_table_bytes: int = 1 * GB, target_file_mb: int = 128,
                 small_file_mb: int = 32, max_cluster_keys: int = 4, min_key_share: float = 0.10,
                 maintenance_days: int = 7):
        self.min_table_bytes = min_table_bytes
        self.target_file_mb = target_file_mb
        self.small_file_mb = small_file_mb
        self.max_cluster_keys = max_cluster_keys
        self.min_key_share = min_key_share
        self.maintenance_days = maintenance_days

    def clustering_keys(self, scores: dict[str, float]) -> list[str]:
        """Top predicate columns that each carry at least `min_key_share` of the scan weight."""
        total = sum(scores.values())
        if not total:
            return []
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        return [c for c, s in ranked if s / total >= self.min_key_share][: self.max_cluster_keys]

    def analyze(self, tables: list[TableStats], usage: dict[str, dict[str, float]] | None = None
                ) -> list[Recommendation]:
        usage = {k.lower(): v for k, v in (usage or {}).items()}
        recs: list[Recommendation] = []
        needs_maintenance: dict[str, list[str]] = defaultdict(list)
        for t in tables:
            recs += self._clustering(t, usage.get(t.fqn.lower(), {}))
            small = self._small_files(t)
            recs += small
            vac = self._vacuum(t)
            recs += vac
            if (small or vac) and not t.predictive_optimization:
                needs_maintenance[t.schema_fqn].append(t.fqn)
        for schema, fqns in sorted(needs_maintenance.items()):
            recs.append(Recommendation(
                schema, "maintenance", Severity.MEDIUM,
                "Enable predictive optimization",
                f"{len(fqns)} table(s) in this schema need manual OPTIMIZE/VACUUM. Predictive optimization "
                "runs both automatically on Unity Catalog managed tables.",
                f"ALTER SCHEMA {_q(schema)} ENABLE PREDICTIVE OPTIMIZATION;",
            ))
        return recs

    def _clustering(self, t: TableStats, scores: dict[str, float]) -> list[Recommendation]:
        if t.size_bytes < self.min_table_bytes:
            return []
        keys = self.clustering_keys(scores)
        current = [k.lower() for k in t.clustering_columns]
        if not keys or set(keys) <= set(current):
            return []  # existing keys already cover the hot predicates
        share = sum(scores[k] for k in keys) / sum(scores.values())
        why = (f"Query history: {', '.join(keys)} carry {share:.0%} of the bytes scanned through "
               f"predicates on this {t.size_bytes / GB:.0f} GB table.")
        cols = ", ".join(f"`{k}`" for k in keys)
        if t.partition_columns:
            return [Recommendation(
                t.fqn, "layout", Severity.HIGH, f"Replace partitioning by {', '.join(t.partition_columns)} "
                f"with Liquid Clustering on ({', '.join(keys)})",
                why + " Partitioned tables cannot be altered to clustering in place, so rewrite once.",
                f"CREATE OR REPLACE TABLE {_q(t.fqn)} CLUSTER BY ({cols}) AS SELECT * FROM {_q(t.fqn)};",
            )]
        if t.clustering_columns:
            title = f"Change clustering keys {t.clustering_columns} -> {keys}"
            sev = Severity.MEDIUM
        else:
            title = f"Enable Liquid Clustering on ({', '.join(keys)})"
            sev = Severity.HIGH
        return [Recommendation(t.fqn, "layout", sev, title, why,
                               f"ALTER TABLE {_q(t.fqn)} CLUSTER BY ({cols});\nOPTIMIZE {_q(t.fqn)} FULL;")]

    def _small_files(self, t: TableStats) -> list[Recommendation]:
        if t.num_files == 0 or t.size_bytes < self.min_table_bytes:
            return []
        avg_mb = t.size_bytes / t.num_files / MB
        if avg_mb >= self.small_file_mb:
            return []
        target = max(1, round(t.size_bytes / (self.target_file_mb * MB)))
        return [Recommendation(
            t.fqn, "compaction", Severity.HIGH if avg_mb < self.small_file_mb / 4 else Severity.MEDIUM,
            f"Compact {t.num_files:,} files (avg {avg_mb:.1f} MB)",
            f"Small files inflate listing and task overhead. ~{target:,} files of {self.target_file_mb} MB "
            "would hold the same data. Consider delta.autoOptimize.optimizeWrite for the writers.",
            f"OPTIMIZE {_q(t.fqn)};",
        )]

    def _vacuum(self, t: TableStats) -> list[Recommendation]:
        if t.predictive_optimization or t.size_bytes < self.min_table_bytes:
            return []
        if t.days_since_vacuum is not None and t.days_since_vacuum <= self.maintenance_days:
            return []
        when = "never" if t.days_since_vacuum is None else f"{t.days_since_vacuum} days ago"
        return [Recommendation(t.fqn, "maintenance", Severity.LOW, "Run VACUUM",
                               f"Last VACUUM: {when}. Unreferenced files keep costing storage.",
                               f"VACUUM {_q(t.fqn)};")]
