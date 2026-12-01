"""Generate docs/02-SCHEMA.md from the live (migrated) database, so the doc cannot drift."""

from pathlib import Path

from sqlalchemy import create_engine, text

from paycare.config import REPO_ROOT, get_settings

COLS = """
SELECT c.table_name, c.column_name, c.data_type, c.character_maximum_length,
       c.numeric_precision, c.numeric_scale, c.is_nullable
FROM information_schema.columns c
JOIN information_schema.tables t USING (table_schema, table_name)
WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE' AND c.table_name <> 'alembic_version'
ORDER BY c.table_name, c.ordinal_position
"""
CONSTRAINTS = """
SELECT conrelid::regclass::text AS tbl, conname, pg_get_constraintdef(oid) AS def, contype
FROM pg_constraint WHERE connamespace = 'public'::regnamespace AND contype IN ('u','c','f')
ORDER BY 1, contype, 2
"""
INDEXES = """
SELECT tablename, indexname, indexdef FROM pg_indexes
WHERE schemaname = 'public' AND indexname NOT LIKE '%_pkey' ORDER BY 1, 2
"""
TRIGGERS = """
SELECT event_object_table AS tbl, trigger_name, string_agg(event_manipulation, '/' ORDER BY event_manipulation) ev
FROM information_schema.triggers WHERE trigger_schema = 'public' GROUP BY 1, 2 ORDER BY 1
"""


def fmt_type(r) -> str:
    t = r.data_type
    if t == "character varying":
        return f"varchar({r.character_maximum_length})"
    if t == "numeric":
        return f"numeric({r.numeric_precision},{r.numeric_scale})"
    if t == "timestamp with time zone":
        return "timestamptz"
    return t


def main() -> None:
    eng = create_engine(get_settings().database_url)
    with eng.connect() as c:
        cols = c.execute(text(COLS)).all()
        cons = c.execute(text(CONSTRAINTS)).all()
        idx = c.execute(text(INDEXES)).all()
        trg = c.execute(text(TRIGGERS)).all()
        rev = c.execute(text("SELECT version_num FROM alembic_version")).scalar_one()

    tables: dict[str, list] = {}
    for r in cols:
        tables.setdefault(r.table_name, []).append(r)

    out = [
        "# PayCare — Database schema (generated)",
        "",
        f"Generated from the migrated database by `backend/scripts/gen_schema_doc.py` (revision `{rev}`).",
        "Do not edit by hand. Design rationale lives in `01-ARCHITECTURE.md`.",
        "",
        f"**{len(tables)} tables + view `po_line_position`.**",
        "",
    ]
    for name, rows in tables.items():
        out += [f"## `{name}`", "", "| column | type | null |", "|---|---|---|"]
        out += [f"| {r.column_name} | {fmt_type(r)} | {'yes' if r.is_nullable == 'YES' else ''} |" for r in rows]
        tc = [x for x in cons if x.tbl == name]
        ti = [x for x in idx if x.tablename == name]
        tt = [x for x in trg if x.tbl == name]
        if tc or ti or tt:
            out.append("")
        for x in tc:
            kind = {"u": "UNIQUE", "c": "CHECK", "f": "FK"}[x.contype]
            out.append(f"- {kind} `{x.conname}`: `{x[2]}`")  # x[2] = pg_get_constraintdef
        for x in ti:
            if not any(x.indexname == k.conname for k in tc):
                out.append(f"- INDEX `{x.indexname}`: `{x.indexdef.split(' USING ')[1]}`"
                           + (" (unique)" if "UNIQUE" in x.indexdef else ""))
        for x in tt:
            out.append(f"- TRIGGER `{x.trigger_name}` on {x.ev}")
        out.append("")

    path = Path(REPO_ROOT) / "docs" / "02-SCHEMA.md"
    path.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {path} ({len(tables)} tables)")


if __name__ == "__main__":
    main()
