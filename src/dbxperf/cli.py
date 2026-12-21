"""dbxperf analyze --tables T.json [--queries Q.json] [--clusters C.json] [--sql actions.sql]"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import report
from .advisor import ClusterAdvisor, TableAdvisor
from .models import ClusterStats, QueryRecord, TableStats
from .query_usage import predicate_scores


def _load(path: str | None, cls):
    if not path:
        return []
    return [cls(**row) for row in json.loads(Path(path).read_text(encoding="utf-8"))]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="dbxperf")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="analyze table, query and cluster statistics")
    a.add_argument("--tables")
    a.add_argument("--queries")
    a.add_argument("--clusters")
    a.add_argument("--sql", help="write the recommended SQL actions to this file")
    a.add_argument("--min-table-gb", type=float, default=1.0)
    args = p.parse_args(argv)

    tables = _load(args.tables, TableStats)
    usage = predicate_scores(_load(args.queries, QueryRecord))
    recs = TableAdvisor(min_table_bytes=int(args.min_table_gb * 1024 ** 3)).analyze(tables, usage)
    recs += ClusterAdvisor().analyze(_load(args.clusters, ClusterStats))
    print(report.render(recs))
    if args.sql:
        Path(args.sql).write_text(report.action_script(recs), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
