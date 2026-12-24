"""Work out what each part of an incident bundle is called, from the bundle itself."""
from dataclasses import dataclass, field
import json
import re

UNKNOWN = "unknown"
_STEP_WORDS = {
    "extract": r"extract|ingest|download|fetch|sync|pull|read",
    "validate": r"validat\w*|check|verify_schema|schema|parse",
    "enrich": r"enrich\w*|lookup|resolve|call|geocode",
    "load": r"load|write|insert|upsert|publish|sink",
    "summarize": r"summari[sz]e|aggregat\w*|transform|rollup|report",
}


def phase(step: str) -> str:
    """Map a pipeline's own step name to one of the five standard phases."""
    return next((name for name, words in _STEP_WORDS.items() if re.fullmatch(words, step, re.I)), step.lower())


@dataclass(frozen=True)
class Layout:
    """Component ids by role, plus the file and table names this bundle uses."""
    source: str = UNKNOWN
    step: str = UNKNOWN
    raw: str = UNKNOWN
    summary: str = UNKNOWN
    dashboard: str = UNKNOWN
    database: str = UNKNOWN
    api: str = UNKNOWN
    platform: str = ""
    names: frozenset = field(default_factory=frozenset)
    pipeline_log: str = "logs/pipeline.log"
    dashboard_log: str = "logs/dashboard.log"
    config: str = "config/pipeline.yaml"
    input_file: str | None = None
    tickets: tuple = ()
    metric_files: tuple | None = None
    has_changes: bool = False

    def component(self, role: str, step: str = "") -> str:
        if role == "auto":
            role = {"extract": "source", "enrich": "api", "load": "database"}.get(phase(step), "step")
        return getattr(self, role)

    def mentions(self, text: str) -> bool:
        return any(re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text, re.I) for name in self.names)


def _pick(paths, wanted, default):
    """Prefer the path whose name matches; otherwise use the only one there is."""
    return next((path for path in paths if re.search(wanted, path.rsplit("/", 1)[-1], re.I)),
                paths[0] if paths else default)


def resolve_layout(lineage: dict | None, listing: list[str]) -> Layout:
    lineage = lineage or {}
    items = [item for item in lineage.get("components") or [] if isinstance(item, dict) and isinstance(item.get("id"), str)]
    edges = [edge for edge in lineage.get("edges") or [] if isinstance(edge, dict)]
    kinds = {item["id"]: str(item.get("type", "")).lower() for item in items}

    def of_kind(words, among=None):
        return next((name for name in (kinds if among is None else among)
                     if re.search(words, kinds.get(name, ""))), UNKNOWN)

    step = of_kind(r"step|pipeline|job|task")
    inputs = [edge.get("from") for edge in edges if edge.get("to") == step]
    chain, queue = [], [step]
    while queue:
        here = queue.pop(0)
        for edge in edges:
            target = edge.get("to")
            if edge.get("from") == here and target in kinds and target not in chain:
                chain.append(target)
                queue.append(target)

    tables = [name for name in chain if re.search(r"table|view|dataset", kinds[name])]
    if not items:  # No dependency map: table snapshots still name the raw and summary tables.
        found = [path[7:-4] for path in listing if re.fullmatch(r"tables/\w+\.csv", path)]
        total = [name for name in found if re.search(r"summary|daily|agg|total|report", name, re.I)]
        tables = [name for name in found if name not in total] + total
    dashboard = of_kind(r"dashboard|report|\bbi\b", chain)

    names = set(kinds)
    for item in items:  # Descriptions often name the scheduled job behind a component.
        names.update(re.findall(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", str(item.get("description", ""))))

    logs = [path for path in listing if path.startswith("logs/") and path.endswith(".log")]
    screen = r"dash|board|report|\bbi\b" + (rf"|{re.escape(dashboard)}" if dashboard != UNKNOWN else "")
    screens = [path for path in logs if re.search(screen, path, re.I)]
    configs = [path for path in listing if re.fullmatch(r"config/.+\.ya?ml", path)]
    incoming = [path for path in listing if re.fullmatch(r"data/incoming/.*[^/]", path)]
    metrics = tuple(path[8:] for path in listing if re.fullmatch(r"metrics/[^/]+", path))
    database = of_kind(r"database|warehouse", inputs)
    platform = next((str(item.get("platform", "")) for item in items if item["id"] == database), "")
    return Layout(
        platform=platform,
        source=of_kind(r"file|bucket|object|feed|topic|source", inputs), step=step,
        raw=tables[0] if tables else UNKNOWN, summary=tables[1] if len(tables) > 1 else UNKNOWN,
        dashboard=dashboard, database=database, api=of_kind(r"api|service", inputs),
        names=frozenset(names),
        pipeline_log=_pick([path for path in logs if path not in screens], r"pipeline|ingest|etl|job|run", "logs/pipeline.log"),
        dashboard_log=screens[0] if screens else "logs/dashboard.log",
        config=_pick(configs, r"pipeline|job|etl", "config/pipeline.yaml"),
        input_file=_pick(incoming, r"\.csv$", None),
        tickets=tuple(path for path in listing if re.fullmatch(r"tickets/[A-Za-z0-9_-]+\.txt", path)),
        metric_files=metrics if listing else None,
        has_changes="changes/change_history.json" in listing,
    )


def _columns(schema: dict, table: str) -> list[tuple[str, str]]:
    found = (schema.get("tables") or {}).get(table) or {}
    return [(col["name"], str(col.get("type", "")).upper()) for col in found.get("columns", [])
            if isinstance(col, dict) and re.fullmatch(r"\w+", str(col.get("name", "")))]


def totals_query(layout: Layout, schema_text: str) -> str | None:
    """Build the one approved aggregate that compares the raw table with its summary."""
    try:
        schema = json.loads(schema_text)
    except ValueError:
        return None
    raw, summary = _columns(schema, layout.raw), _columns(schema, layout.summary)
    number, whole, moment = r"NUMERIC|DECIMAL|FLOAT|REAL|DOUBLE|MONEY", r"INT", r"TIMESTAMP|DATE"

    def first(columns, kind):
        return next((name for name, type_ in columns if re.search(kind, type_)), None)

    key, amount, when = (raw[0][0] if raw else None), first(raw, number), first(raw, moment)
    day, total, count = first(summary, moment), first(summary, number), first(summary, whole)
    if not all((key, amount, when, day, total, count)):
        return None
    return f"""
SELECT day, raw_count, raw_total, unique_trimmed_keys, zero_amount_rows,
       (SELECT CAST("{total}" AS REAL) FROM "{layout.summary}" s WHERE s."{day}" = latest.day) AS summary_total,
       (SELECT CAST("{count}" AS INTEGER) FROM "{layout.summary}" s WHERE s."{day}" = latest.day) AS summary_count
FROM (
    SELECT substr("{when}", 1, 10) AS day, COUNT(*) AS raw_count,
           COUNT(DISTINCT trim("{key}")) AS unique_trimmed_keys,
           SUM(CASE WHEN CAST("{amount}" AS REAL) = 0 THEN 1 ELSE 0 END) AS zero_amount_rows,
           ROUND(SUM(CAST("{amount}" AS REAL)), 2) AS raw_total
    FROM "{layout.raw}" GROUP BY substr("{when}", 1, 10) ORDER BY day DESC LIMIT 1
) AS latest
""".strip()
