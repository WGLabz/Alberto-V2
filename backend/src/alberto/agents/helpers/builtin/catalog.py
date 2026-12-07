"""Built-in deterministic JS helpers seeded into registry.db on startup (P4-01)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from alberto.core.config import Settings
from alberto.stores.registry import upsert_helper


@dataclass(frozen=True)
class BuiltinHelperSpec:
    id: str
    name: str
    summary: str
    input_schema: dict[str, Any]
    code_source: str


BUILTIN_HELPERS: tuple[BuiltinHelperSpec, ...] = (
    BuiltinHelperSpec(
        id="json_to_md_table",
        name="JSON to Markdown Table",
        summary="Convert an array of JSON objects into a GitHub-Flavored Markdown table.",
        input_schema={
            "type": "object",
            "required": ["rows"],
            "properties": {
                "rows": {
                    "type": "array",
                    "description": "Array of flat JSON objects to format as table rows.",
                },
                "columns": {
                    "type": "array",
                    "description": "Optional explicit column order.",
                },
            },
        },
        code_source=(
            "function run(input) {\n"
            "  const rows = Array.isArray(input.rows) ? input.rows : [];\n"
            "  if (rows.length === 0) return '';\n"
            "  const cols = Array.isArray(input.columns) && input.columns.length > 0\n"
            "    ? input.columns\n"
            "    : Array.from(new Set(rows.flatMap((r) => Object.keys(r || {}))));\n"
            "  const esc = (v) => String(v ?? '').replace(/\\|/g, '\\\\|').replace(/\\n/g, ' ');\n"
            "  const header = '| ' + cols.map(esc).join(' | ') + ' |';\n"
            "  const sep = '| ' + cols.map(() => '---').join(' | ') + ' |';\n"
            "  const body = rows.map((r) => '| ' + cols.map(\n"
            "    (c) => esc(r ? r[c] : '')\n"
            "  ).join(' | ') + ' |');\n"
            "  return [header, sep, ...body].join('\\n');\n"
            "}\n"
        ),
    ),
    BuiltinHelperSpec(
        id="unit_convert",
        name="Unit Converter",
        summary=(
            "Deterministic unit conversion for temperature (C/F/K), "
            "length (m/km/mi/ft), and mass (g/kg/lb)."
        ),
        input_schema={
            "type": "object",
            "required": ["value", "from", "to"],
            "properties": {
                "value": {"type": "number", "description": "Numeric value to convert."},
                "from": {
                    "type": "string",
                    "description": "Source unit (c, f, k, m, km, mi, ft, g, kg, lb).",
                },
                "to": {"type": "string", "description": "Target unit."},
            },
        },
        code_source=(
            "function run(input) {\n"
            "  const v = Number(input.value);\n"
            "  if (!Number.isFinite(v)) throw new Error('value must be a finite number');\n"
            "  const f = String(input.from || '').trim().toLowerCase();\n"
            "  const t = String(input.to || '').trim().toLowerCase();\n"
            "  if (f === t) return { value: v, unit: t };\n"
            "  const len = { m: 1, km: 1000, mi: 1609.344, ft: 0.3048 };\n"
            "  if (f in len && t in len) {\n"
            "    return { value: Number(((v * len[f]) / len[t]).toFixed(6)), unit: t };\n"
            "  }\n"
            "  const mass = { g: 1, kg: 1000, lb: 453.59237 };\n"
            "  if (f in mass && t in mass) {\n"
            "    return { value: Number(((v * mass[f]) / mass[t]).toFixed(6)), unit: t };\n"
            "  }\n"
            "  const toC = (x, u) => (\n"
            "    u === 'c' ? x : u === 'f' ? (x - 32) * (5 / 9) : u === 'k' ? x - 273.15 : null\n"
            "  );\n"
            "  const fromC = (c, u) => (\n"
            "    u === 'c' ? c : u === 'f' ? c * (9 / 5) + 32 : u === 'k' ? c + 273.15 : null\n"
            "  );\n"
            "  const c = toC(v, f);\n"
            "  if (c !== null) {\n"
            "    const res = fromC(c, t);\n"
            "    if (res !== null) return { value: Number(res.toFixed(4)), unit: t };\n"
            "  }\n"
            "  throw new Error(`Unsupported unit conversion: ${f} -> ${t}`);\n"
            "}\n"
        ),
    ),
    BuiltinHelperSpec(
        id="cron_describe",
        name="Cron Expression Describer",
        summary="Parse a 5-field cron expression into structured fields and readable text.",
        input_schema={
            "type": "object",
            "required": ["expr"],
            "properties": {
                "expr": {
                    "type": "string",
                    "description": "5-field cron string (min hour dom month dow).",
                },
            },
        },
        code_source=(
            "function run(input) {\n"
            "  const expr = String(input.expr || '').trim();\n"
            "  const parts = expr.split(/\\s+/);\n"
            "  if (parts.length !== 5) throw new Error('Expected 5-field cron expression');\n"
            "  const [minute, hour, dom, month, dow] = parts;\n"
            "  const summary = "
            "`At min ${minute}, hr ${hour}, dom ${dom}, mon ${month}, dow ${dow}`;\n"
            "  return { expr, fields: { minute, hour, dom, month, dow }, summary };\n"
            "}\n"
        ),
    ),
)


async def seed_builtin_helpers(settings: Settings | None = None) -> list[str]:
    """Idempotently register built-in deterministic JS helpers in registry.db."""
    seeded: list[str] = []
    for spec in BUILTIN_HELPERS:
        await upsert_helper(
            helper_id=spec.id,
            name=spec.name,
            summary=spec.summary,
            code_source=spec.code_source,
            input_schema=spec.input_schema,
            builtin=True,
            ignore_existing=True,
            settings=settings,
        )
        seeded.append(spec.id)
    return seeded
