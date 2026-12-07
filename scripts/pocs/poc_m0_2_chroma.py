"""Memory Phase M0-2 (P1-M0-02): Chroma 1.5.x PersistentClient, Filters & NTFS Handle Release."""

from __future__ import annotations

import gc
import json
import shutil
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class ChromaPocResult:
    passed: bool
    chroma_version: str
    telemetry_disabled: bool
    filtered_hit_ids: list[str]
    retired_collection_dropped: bool
    ntfs_dir_deleted_cleanly: bool


def run_m0_2() -> ChromaPocResult:
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    tmpdir = Path(tempfile.mkdtemp(prefix="alberto-m0-2-"))
    chroma_dir = tmpdir / "chroma"
    chroma_dir.mkdir(parents=True, exist_ok=True)

    settings = ChromaSettings(anonymized_telemetry=False, allow_reset=True)
    client = chromadb.PersistentClient(path=str(chroma_dir), settings=settings)

    gen1 = client.get_or_create_collection("mem_gen_1")
    gen1.upsert(
        ids=["vec_fct_active", "vec_fct_expired", "vec_fct_other_scope"],
        embeddings=[[0.9, 0.1, 0.0, 0.0], [0.9, 0.1, 0.0, 0.0], [0.9, 0.1, 0.0, 0.0]],
        documents=[
            "Alberto v2 uses LadybugDB",
            "Alberto v1 used Neo4j (superseded)",
            "Secret private agent note",
        ],
        metadatas=[
            {"scope_key": "project:alberto-v2", "valid_to_epoch": 9999999999, "status": "active"},
            {"scope_key": "project:alberto-v2", "valid_to_epoch": 1700000000, "status": "historical"},
            {"scope_key": "agent_private:bot-x", "valid_to_epoch": 9999999999, "status": "active"},
        ],
    )

    # Scalar $and / $in + integer epoch $gt where filter
    query_res = gen1.query(
        query_embeddings=[[0.9, 0.1, 0.0, 0.0]],
        n_results=5,
        where={
            "$and": [
                {"scope_key": {"$in": ["global:system", "project:alberto-v2"]}},
                {"valid_to_epoch": {"$gt": 1750000000}},
                {"status": "active"},
            ]
        },
    )
    hit_ids = list((query_res.get("ids") or [[]])[0])

    # Blue/green swap: create gen_2, drop retired gen_1
    gen2 = client.get_or_create_collection("mem_gen_2")
    gen2.upsert(
        ids=["vec_fct_active"],
        embeddings=[[0.9, 0.1, 0.0, 0.0]],
        documents=["Alberto v2 uses LadybugDB"],
        metadatas=[{"scope_key": "project:alberto-v2", "valid_to_epoch": 9999999999}],
    )
    client.delete_collection("mem_gen_1")
    remaining = {c.name for c in client.list_collections()}
    dropped_ok = "mem_gen_1" not in remaining and "mem_gen_2" in remaining

    # Release client & verify NTFS file handles release cleanly on Windows
    try:
        client.clear_system_cache()
    except Exception:  # noqa: BLE001
        pass
    del gen1, gen2, client
    gc.collect()

    ntfs_ok = False
    try:
        shutil.rmtree(tmpdir)
        ntfs_ok = not tmpdir.exists()
    except OSError:
        ntfs_ok = False

    passed = (
        settings.anonymized_telemetry is False
        and hit_ids == ["vec_fct_active"]
        and dropped_ok
        and ntfs_ok
    )
    return ChromaPocResult(
        passed=passed,
        chroma_version=str(getattr(chromadb, "__version__", "installed")),
        telemetry_disabled=not bool(settings.anonymized_telemetry),
        filtered_hit_ids=hit_ids,
        retired_collection_dropped=dropped_ok,
        ntfs_dir_deleted_cleanly=ntfs_ok,
    )


def main() -> int:
    res = run_m0_2()
    print(json.dumps(asdict(res), indent=2))
    return 0 if res.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
