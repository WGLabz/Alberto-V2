"""Memory Phase M0-1 (P1-M0-01): LadybugDB Wheel, 4-Node/7-Rel DDL, Threading & Parquet Export."""

from __future__ import annotations

import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

GRAPH_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE NODE TABLE Entity (
        id STRING, entity_type STRING, canonical_name STRING, normalized_key STRING,
        aliases STRING[], summary STRING, properties_json STRING,
        scope STRING, owner_id STRING, sensitivity STRING, status STRING,
        merged_into_id STRING, type_version INT64,
        created_at TIMESTAMP, updated_at TIMESTAMP,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE NODE TABLE Fact (
        id STRING, predicate STRING, subject_id STRING, object_id STRING,
        value_json STRING, statement STRING, fact_fingerprint STRING,
        valid_from TIMESTAMP, valid_to TIMESTAMP, recorded_at TIMESTAMP, superseded_at TIMESTAMP,
        status STRING, confidence DOUBLE, source_tier INT64, source_type STRING, source_ref STRING,
        cardinality_mode STRING, scope STRING, owner_id STRING, sensitivity STRING,
        type_version INT64,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE NODE TABLE Document (
        id STRING, rel_path STRING, doc_type STRING, title STRING,
        scope STRING, owner_id STRING, sensitivity STRING, content_hash STRING,
        version INT64, sync_status STRING, updated_at TIMESTAMP,
        PRIMARY KEY (id)
    )
    """,
    """
    CREATE NODE TABLE Episode (
        id STRING, source_kind STRING, origin_agent_id STRING, request_id STRING,
        external_ref STRING, scope STRING, owner_id STRING, captured_at TIMESTAMP,
        summary STRING,
        PRIMARY KEY (id)
    )
    """,
    "CREATE REL TABLE ABOUT_SUBJECT (FROM Fact TO Entity, role STRING)",
    "CREATE REL TABLE ABOUT_OBJECT (FROM Fact TO Entity, role STRING)",
    """
    CREATE REL TABLE RELATED (
        FROM Entity TO Entity,
        predicate STRING, scope STRING, owner_id STRING,
        active_fact_count INT64, latest_fact_id STRING, updated_at TIMESTAMP
    )
    """,
    "CREATE REL TABLE SUPERSEDES (FROM Fact TO Fact, reason STRING, created_at TIMESTAMP)",
    """
    CREATE REL TABLE CONFLICTS_WITH (
        FROM Fact TO Fact,
        conflict_type STRING, resolution_status STRING, detected_at TIMESTAMP
    )
    """,
    "CREATE REL TABLE DOCUMENTED_IN (FROM Fact TO Document, section_anchor STRING)",
    "CREATE REL TABLE EXTRACTED_FROM (FROM Fact TO Episode, extraction_method STRING)",
)


@dataclass(frozen=True)
class LadybugPocResult:
    passed: bool
    ladybug_version: str
    concurrent_reads_ok: int
    checkpoint_ok: bool
    export_parquet_files: int
    reimported_entities: int
    reimported_facts: int


def run_m0_1() -> LadybugPocResult:
    import ladybug  # type: ignore[import-untyped]

    version = str(getattr(ladybug, "__version__", "installed"))
    with tempfile.TemporaryDirectory(prefix="alberto-m0-1-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        db1_path = root / "graph1.lbug"
        export_dir = root / "export_parquet"
        db2_path = root / "graph2.lbug"

        db1 = ladybug.Database(str(db1_path))
        conn1 = ladybug.Connection(db1)

        for ddl in GRAPH_DDL_STATEMENTS:
            conn1.execute(ddl)

        conn1.execute(
            """
            CREATE (e:Entity {
                id: 'ent_01', entity_type: 'Project', canonical_name: 'Alberto v2',
                normalized_key: 'project:alberto-v2', aliases: ['Butler v2'],
                summary: 'Local-first personal AI butler', properties_json: '{}',
                scope: 'project', owner_id: 'alberto-v2', sensitivity: 'standard',
                status: 'active', merged_into_id: '', type_version: 1,
                created_at: timestamp('2026-12-07T00:00:00Z'),
                updated_at: timestamp('2026-12-07T00:00:00Z')
            })
            """
        )
        conn1.execute(
            """
            CREATE (f:Fact {
                id: 'fct_01', predicate: 'USES_TECHNOLOGY', subject_id: 'ent_01', object_id: '',
                value_json: '"LadybugDB"', statement: 'Alberto v2 uses LadybugDB',
                fact_fingerprint: 'fp_01',
                valid_from: timestamp('2026-12-07T00:00:00Z'), valid_to: NULL,
                recorded_at: timestamp('2026-12-07T00:00:00Z'), superseded_at: NULL,
                status: 'active', confidence: 0.98, source_tier: 1, source_type: 'user',
                source_ref: 'req_1', cardinality_mode: 'multi_active',
                scope: 'project', owner_id: 'alberto-v2', sensitivity: 'standard', type_version: 1
            })
            """
        )
        conn1.execute(
            """
            MATCH (f:Fact {id: 'fct_01'}), (e:Entity {id: 'ent_01'})
            CREATE (f)-[:ABOUT_SUBJECT {role: 'subject'}]->(e)
            """
        )

        # Concurrent thread-safe read test
        def _read_worker(_idx: int) -> int:
            c = ladybug.Connection(db1)
            res = c.execute(
                "MATCH (f:Fact)-[:ABOUT_SUBJECT]->(e:Entity {id: 'ent_01'}) RETURN count(f)"
            )
            row = res.get_next()
            return int(row[0])

        with ThreadPoolExecutor(max_workers=4) as pool:
            counts = list(pool.map(_read_worker, range(8)))
        reads_ok = sum(1 for c in counts if c == 1)

        # CHECKPOINT + Parquet EXPORT DATABASE -> IMPORT DATABASE into fresh DB
        conn1.execute("CHECKPOINT;")
        export_str = str(export_dir).replace("\\", "/")
        conn1.execute(f"EXPORT DATABASE '{export_str}' (format='parquet');")
        parquet_files = len(list(export_dir.glob("*.parquet")))

        db2 = ladybug.Database(str(db2_path))
        conn2 = ladybug.Connection(db2)
        conn2.execute(f"IMPORT DATABASE '{export_str}';")
        ent_count = int(conn2.execute("MATCH (e:Entity) RETURN count(e)").get_next()[0])
        fct_count = int(conn2.execute("MATCH (f:Fact) RETURN count(f)").get_next()[0])

        del conn1, db1, conn2, db2

    passed = reads_ok == 8 and parquet_files >= 1 and ent_count == 1 and fct_count == 1
    return LadybugPocResult(
        passed=passed,
        ladybug_version=version,
        concurrent_reads_ok=reads_ok,
        checkpoint_ok=True,
        export_parquet_files=parquet_files,
        reimported_entities=ent_count,
        reimported_facts=fct_count,
    )


def main() -> int:
    res = run_m0_1()
    print(json.dumps(asdict(res), indent=2))
    return 0 if res.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
