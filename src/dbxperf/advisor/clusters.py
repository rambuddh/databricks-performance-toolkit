"""Compute recommendations: right-sizing, Photon, runtime, auto-termination."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from ..models import ClusterStats, Recommendation, Severity


@dataclass
class PriceBook:
    """USD per DBU by workload. Illustrative defaults only: load your contract
    rates from `system.billing.list_prices` for real numbers."""
    usd_per_dbu: dict[str, float] = field(default_factory=lambda: {
        "jobs": 0.15, "all_purpose": 0.55, "sql": 0.70})

    def monthly_cost(self, c: ClusterStats, nodes: float | None = None) -> float:
        n = (c.avg_workers if nodes is None else nodes) + 1  # + driver
        return n * c.hours_per_month * c.dbu_per_node_hour * self.usd_per_dbu.get(c.workload, 0.55)


class ClusterAdvisor:
    def __init__(self, prices: PriceBook | None = None, target_p95_cpu: float = 70.0,
                 low_mem_pct: float = 50.0, min_lts: tuple[int, int] = (14, 3),
                 max_idle_minutes: int = 30):
        self.prices = prices or PriceBook()
        self.target_p95_cpu = target_p95_cpu
        self.low_mem_pct = low_mem_pct
        self.min_lts = min_lts
        self.max_idle_minutes = max_idle_minutes

    def analyze(self, clusters: list[ClusterStats]) -> list[Recommendation]:
        recs: list[Recommendation] = []
        for c in clusters:
            recs += self._sizing(c)
            recs += self._photon(c)
            recs += self._runtime(c)
            recs += self._autotermination(c)
        return recs

    def _sizing(self, c: ClusterStats) -> list[Recommendation]:
        target = f"{c.name} ({c.cluster_id})"
        if c.p95_cpu_pct >= 90:
            return [Recommendation(target, "compute", Severity.MEDIUM, "Cluster is saturated",
                                   f"p95 CPU {c.p95_cpu_pct:.0f}%. Raise max workers or use a larger node "
                                   "type; check for skew first (one hot task can pin the p95).")]
        if c.p95_cpu_pct >= self.target_p95_cpu * 0.6 or c.avg_mem_pct >= self.low_mem_pct:
            return []
        # Scale the fleet so p95 CPU lands on target; never below min_workers or 1.
        factor = c.p95_cpu_pct / self.target_p95_cpu
        new_max = max(c.min_workers, 1, math.ceil(c.max_workers * factor))
        if new_max >= c.max_workers:
            return []
        new_avg = max(c.min_workers, c.avg_workers * factor)
        saving = self.prices.monthly_cost(c) - self.prices.monthly_cost(c, new_avg)
        return [Recommendation(
            target, "compute", Severity.HIGH if saving >= 1000 else Severity.MEDIUM,
            f"Right-size: max workers {c.max_workers} -> {new_max}",
            f"p95 CPU {c.p95_cpu_pct:.0f}% and avg memory {c.avg_mem_pct:.0f}% over the window: the cluster "
            f"is sized for ~{1 / factor:.1f}x its peak load.",
            est_monthly_savings_usd=round(saving, 0),
        )]

    def _photon(self, c: ClusterStats) -> list[Recommendation]:
        if c.photon or c.workload == "sql":  # SQL warehouses always run Photon
            return []
        return [Recommendation(f"{c.name} ({c.cluster_id})", "compute", Severity.MEDIUM,
                               "Benchmark with Photon enabled",
                               "Photon charges more DBUs per hour but often finishes SQL/DataFrame-heavy "
                               "jobs fast enough to cost less overall. A/B one representative run before "
                               "switching; UDF-heavy jobs see little benefit.")]

    def _runtime(self, c: ClusterStats) -> list[Recommendation]:
        m = re.match(r"(\d+)\.(\d+)", c.runtime or "")
        if not m or (int(m.group(1)), int(m.group(2))) >= self.min_lts:
            return []
        lts = f"{self.min_lts[0]}.{self.min_lts[1]}"
        return [Recommendation(f"{c.name} ({c.cluster_id})", "compute", Severity.LOW,
                               f"Upgrade runtime {m.group(0)} -> {lts} LTS or newer",
                               "Newer runtimes ship optimizer, Photon and Delta improvements "
                               "(e.g. Liquid Clustering, deletion vectors) that older ones lack.")]

    def _autotermination(self, c: ClusterStats) -> list[Recommendation]:
        if c.workload != "all_purpose":
            return []
        if c.autotermination_minutes and c.autotermination_minutes <= self.max_idle_minutes:
            return []
        now = "disabled" if not c.autotermination_minutes else f"{c.autotermination_minutes} min"
        return [Recommendation(f"{c.name} ({c.cluster_id})", "compute", Severity.MEDIUM,
                               f"Set auto-termination to {self.max_idle_minutes} min (now {now})",
                               "Interactive clusters left idle are the most common source of waste.")]
