"""Find which columns each table is actually filtered and joined on.

Parses SQL (Databricks dialect) with sqlglot, resolves aliases per query scope,
and weights every predicate column by the bytes that query read: the columns
behind the most expensive scans are the best Liquid Clustering candidates.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from .models import QueryRecord


@dataclass(frozen=True)
class ColumnUsage:
    table: str
    column: str
    kind: str  # "filter" | "join"


def _table_name(t: exp.Table) -> str:
    return ".".join(p for p in (t.catalog, t.db, t.name) if p).lower()


def _resolve_source(src) -> str | None:
    """A base table, or a CTE/derived table that reads from exactly one base table.

    Column names are assumed to pass through the CTE unchanged, which holds for
    the common `WITH x AS (SELECT ... FROM t WHERE ...)` pattern.
    """
    if isinstance(src, exp.Table):
        return _table_name(src)
    inner = getattr(src, "sources", None)
    if inner:
        bases = {_resolve_source(s) for s in inner.values()} - {None}
        if len(bases) == 1:
            return bases.pop()
    return None


def extract_usage(sql: str, dialect: str = "databricks") -> set[ColumnUsage]:
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except sqlglot.errors.ParseError:
        return set()
    usage: set[ColumnUsage] = set()
    for scope in traverse_scope(tree):
        tables = {}
        for alias, src in scope.sources.items():
            resolved = _resolve_source(src)
            if resolved:
                tables[alias.lower()] = resolved
        if not tables:
            continue
        for col in scope.columns:
            ctx = col.find_ancestor(exp.Where, exp.Join, exp.Select)
            if isinstance(ctx, exp.Where):
                kind = "filter"
            elif isinstance(ctx, exp.Join):
                kind = "join"
            else:
                continue
            qualifier = col.table.lower()
            if qualifier:
                table = tables.get(qualifier)
            elif len(tables) == 1:
                table = next(iter(tables.values()))
            else:
                table = None  # unqualified column in a multi-table query: ambiguous, skip
            if table:
                usage.add(ColumnUsage(table, col.name.lower(), kind))
    return usage


def predicate_scores(history: list[QueryRecord], dialect: str = "databricks"
                     ) -> dict[str, dict[str, float]]:
    """table -> column -> score, where score = bytes read by queries using that column.

    Filters count fully; join keys count half (they help data skipping only on
    the probe side and when the join key is also selective).
    """
    scores: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for q in history:
        weight = max(q.read_bytes, 1) * max(q.executions, 1)
        for u in extract_usage(q.statement_text, dialect):
            scores[u.table][u.column] += weight * (1.0 if u.kind == "filter" else 0.5)
    return {t: dict(cols) for t, cols in scores.items()}
