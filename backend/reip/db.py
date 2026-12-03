"""PostgreSQL metadata and transactional publication of analytical datasets."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .property_catalogue import definitions
from .property_model import document_ids

if TYPE_CHECKING:
    from .storage import Artifact

Row = dict[str, Any]
Connection = psycopg.Connection[Row]

_MIGRATION_DIR = Path(__file__).with_name("migrations")
_MIGRATION_LOCK = 82450400
GIS_TABLES = (
    "gis_migration",
    "gis_projection",
    "gis_listing",
    "gis_layer",
    "gis_feature",
    "gis_spatial_run",
    "gis_cadastral_review",
    "gis_cadastral_relationship",
)
_TABLES = (
    "data_source",
    "source_permission",
    "dataset",
    "dataset_version",
    "import_job",
    "dataset_artifact",
    "data_quality_result",
    "audit_event",
    "ai_run",
    "ai_target",
    "ai_candidate",
    "ai_evidence",
    "ai_review",
    "semantic_index",
    "semantic_vector",
    "source_admission",
    "property",
    "listing",
    "listing_version",
    "property_relationship",
    "spatial_reference",
    "cadastral_reference",
    "attribute_definition",
    "attribute_value",
    "attribute_evidence",
    "feature_formula",
    "feature_dataset",
    "ml_experiment",
    "math_definition",
    "math_event",
    "math_scenario",
    "math_execution",
    "market_snapshot",
    "report_definition",
    "report_version",
)
COUNT_FIELDS = ("processed", "accepted", "quarantined", "excluded")


class ImportStateError(RuntimeError):
    """The operation is incompatible with the current import state."""


def connect(url: str) -> Connection:
    if not url:
        raise ValueError("REIP_DATABASE_URL is required")
    return psycopg.connect(url, connect_timeout=2, row_factory=dict_row)


def _migrations() -> dict[str, tuple[str, str]]:
    migrations = {}
    for path in sorted(_MIGRATION_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")):
        content = path.read_text(encoding="utf-8")
        migrations[path.name] = (hashlib.sha256(content.encode()).hexdigest(), content)
    if not migrations:
        raise RuntimeError("REIP migration files are missing")
    return migrations


def _migration_history(conn: Connection) -> dict[str, str]:
    return {
        row["name"]: row["sha256"]
        for row in conn.execute("SELECT name, sha256 FROM reip.schema_migration")
    }


def migrate(url: str) -> list[str]:
    migrations = _migrations()
    applied = []
    with connect(url) as conn:
        conn.execute("SET LOCAL lock_timeout = '5s'")
        conn.execute("SET LOCAL statement_timeout = '30s'")
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_MIGRATION_LOCK,))
        conn.execute("CREATE SCHEMA IF NOT EXISTS reip")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reip.schema_migration (
                name text PRIMARY KEY,
                sha256 text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """)
        history = _migration_history(conn)
        if any(
            name not in migrations or migrations[name][0] != digest
            for name, digest in history.items()
        ):
            raise RuntimeError(
                "REIP migration history differs from the migration files"
            )
        for name, (digest, content) in migrations.items():
            if name in history:
                continue
            conn.execute(content)
            conn.execute(
                "INSERT INTO reip.schema_migration (name, sha256) VALUES (%s, %s)",
                (name, digest),
            )
            applied.append(name)
        if conn.execute(
            "SELECT 1 FROM pg_extension WHERE extname='postgis'"
        ).fetchone():
            applied.extend(_migrate_gis(conn))
    return applied


def _migrate_gis(conn: Connection) -> list[str]:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS reip.gis_migration (
            name text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    recorded = {
        row["name"]: row["sha256"]
        for row in conn.execute("SELECT name,sha256 FROM reip.gis_migration")
    }
    pending = []
    for path in sorted((_MIGRATION_DIR / "postgis").glob("[0-9][0-9][0-9][0-9]_*.sql")):
        source = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(source.encode()).hexdigest()
        if path.name in recorded:
            if recorded.pop(path.name) != digest:
                raise RuntimeError("GIS migration checksum mismatch")
            continue
        conn.execute(source)
        conn.execute(
            "INSERT INTO reip.gis_migration(name,sha256) VALUES (%s,%s)",
            (path.name, digest),
        )
        pending.append("postgis/" + path.name)
    if recorded:
        raise RuntimeError("Unknown GIS migration")
    return pending


def spatial_ready(conn: Connection) -> bool:
    return conn.execute("""
        SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname='postgis')
            AND to_regclass('reip.gis_feature') IS NOT NULL AS ready
    """).fetchone()["ready"]


def check_database(url: str) -> bool:
    """Check access to the current managed schema without applying migrations."""
    try:
        with connect(url) as conn:
            conn.execute("SET LOCAL statement_timeout = '1500ms'")
            expected = {name: migration[0] for name, migration in _migrations().items()}
            if _migration_history(conn) != expected:
                return False
            missing = conn.execute(
                "SELECT 1 FROM unnest(%s::text[]) AS names(name)"
                " WHERE to_regclass('reip.' || name) IS NULL",
                (list(_TABLES),),
            ).fetchone()
            return missing is None
    except (OSError, psycopg.Error, ValueError, RuntimeError):
        return False


def _audit(conn: Connection, job: Row, event_type: str) -> None:
    conn.execute(
        """
        INSERT INTO reip.audit_event (dataset_version_id, import_job_id, event_type)
        VALUES (%s, %s, %s)
        """,
        (job["dataset_version_id"], job["id"], event_type),
    )


def create_import(
    conn: Connection,
    *,
    name: str,
    source_name: str,
    sha256: str,
    profile: dict[str, Any],
    dataset_class: str = "synthetic",
    input_id: UUID | None = None,
    admission: dict | None = None,
) -> Row:
    """Create or resolve an exact import identity in the caller's transaction."""
    if dataset_class not in ("synthetic", "historical", "user_local"):
        raise ValueError("Invalid dataset class")
    profile_json = json.dumps(
        profile, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    profile_sha256 = hashlib.sha256(profile_json.encode()).hexdigest()
    source = conn.execute(
        """
        INSERT INTO reip.data_source (source_type, name)
        VALUES (%s, %s)
        ON CONFLICT DO NOTHING
        RETURNING id
        """,
        (f"local_csv_{dataset_class}", source_name),
    ).fetchone()
    if source is not None and dataset_class == "synthetic":
        conn.execute(
            """
            INSERT INTO reip.source_permission (source_id, allow_import, allow_analytics)
            VALUES (%s, true, true)
            """,
            (source["id"],),
        )
    admission_id = None
    if dataset_class == "user_local":
        if not admission or admission.get("attest_local") is not True:
            raise ImportStateError("A local source admission is required")
        source = conn.execute(
            "SELECT id FROM reip.data_source WHERE source_type='local_csv_user_local' AND name=%s FOR UPDATE",
            (source_name,),
        ).fetchone()
        key = hashlib.sha256(
            json.dumps([source_name, sha256, admission], sort_keys=True).encode()
        ).hexdigest()
        matching = conn.execute(
            "SELECT id FROM reip.source_admission WHERE admission_key=%s", (key,)
        ).fetchone()
        if matching:
            admission_id = matching["id"]
        else:
            admission_id = conn.execute(
                "INSERT INTO reip.source_permission (source_id,allow_import,allow_analytics) VALUES (%s,true,true) RETURNING id",
                (source["id"],),
            ).fetchone()["id"]
            conn.execute(
                """INSERT INTO reip.source_admission (id,admission_key,input_sha256,source_name,acquired_on,
                    provenance,usage_basis,attest_local,external_ai,public_distribution)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,true,%s,%s)""",
                (
                    admission_id,
                    key,
                    sha256,
                    admission["source_name"],
                    admission["acquired_on"],
                    admission["provenance"],
                    admission["usage_basis"],
                    admission["external_ai"],
                    admission["public_distribution"],
                ),
            )
    permission = conn.execute(
        """
        SELECT s.id AS source_id, p.id AS permission_id
        FROM reip.data_source s JOIN reip.source_permission p ON p.source_id = s.id
        WHERE s.source_type = %s AND s.name = %s AND p.allow_import
          AND (%s <> 'user_local' OR p.id = %s)
          AND (%s <> 'historical' OR (p.allow_analytics AND NOT p.allow_export))
          AND p.granted_at <= now() AND p.revoked_at IS NULL
          AND (p.expires_at IS NULL OR p.expires_at > now())
        ORDER BY p.granted_at DESC, p.id
        LIMIT 1 FOR SHARE OF p
        """,
        (
            f"local_csv_{dataset_class}",
            source_name,
            dataset_class,
            admission_id,
            dataset_class,
        ),
    ).fetchone()
    if permission is None:
        raise ImportStateError("Source does not have permission to import")
    source_id = permission["source_id"]
    dataset = conn.execute(
        """
        INSERT INTO reip.dataset (name, source_id, dataset_class)
        VALUES (%s, %s, %s)
        ON CONFLICT (source_id, dataset_class, name) DO UPDATE SET name = excluded.name
        RETURNING id
        """,
        (name, source_id, dataset_class),
    ).fetchone()
    assert dataset is not None
    dataset_id = dataset["id"]
    existing = conn.execute(
        """
        SELECT j.id AS job_id, v.dataset_id, j.dataset_version_id, j.status, j.attempt
        FROM reip.dataset_version v JOIN reip.import_job j ON j.dataset_version_id = v.id
        WHERE v.dataset_id = %s AND v.source_sha256 = %s AND v.profile_sha256 = %s
        """,
        (dataset_id, sha256, profile_sha256),
    ).fetchone()
    if existing is not None:
        return {**existing, "reused": True}
    version = conn.execute(
        """
        INSERT INTO reip.dataset_version (
            dataset_id, source_id, permission_id, version_number,
            source_sha256, profile_sha256, profile
        )
        SELECT %s, %s, %s, coalesce(max(version_number), 0) + 1, %s, %s, %s
        FROM reip.dataset_version WHERE dataset_id = %s
        RETURNING id
        """,
        (
            dataset_id,
            source_id,
            permission["permission_id"],
            sha256,
            profile_sha256,
            Jsonb(profile),
            dataset_id,
        ),
    ).fetchone()
    assert version is not None
    job = conn.execute(
        """
        INSERT INTO reip.import_job (dataset_version_id, input_id) VALUES (%s, %s)
        RETURNING id, dataset_version_id, status, attempt
        """,
        (version["id"], input_id),
    ).fetchone()
    assert job is not None
    _audit(conn, job, "import_queued")
    return {
        "job_id": job["id"],
        "dataset_id": dataset_id,
        "dataset_version_id": job["dataset_version_id"],
        "status": job["status"],
        "attempt": job["attempt"],
        "reused": False,
    }


def get_job(conn: Connection, job_id: UUID | str) -> Row | None:
    return conn.execute(
        """
        SELECT j.*, v.dataset_id, v.source_sha256, v.profile
        FROM reip.import_job j JOIN reip.dataset_version v ON v.id = j.dataset_version_id
        WHERE j.id = %s
        """,
        (job_id,),
    ).fetchone()


def next_queued_import(conn: Connection) -> Row | None:
    return conn.execute(
        """
        SELECT id, dataset_version_id FROM reip.import_job
        WHERE status = 'queued' AND input_id IS NOT NULL
        ORDER BY created_at, id
        LIMIT 1
        """
    ).fetchone()


def import_allowed(conn: Connection, version_id: UUID | str) -> bool:
    return (
        conn.execute(
            """
        SELECT 1 FROM reip.dataset_version v
        JOIN reip.source_permission p ON p.id = v.permission_id
        WHERE v.id = %s AND v.status = 'staging' AND p.allow_import
          AND p.granted_at <= now() AND p.revoked_at IS NULL
          AND (p.expires_at IS NULL OR p.expires_at > now())
        FOR SHARE OF p
        """,
            (version_id,),
        ).fetchone()
        is not None
    )


def claim_import(conn: Connection, job_id: UUID | str) -> Row | None:
    job = conn.execute(
        """
        UPDATE reip.import_job SET status = 'running', updated_at = now()
        WHERE id = %s AND status = 'queued'
        RETURNING *
        """,
        (job_id,),
    ).fetchone()
    if job is not None:
        _audit(conn, job, "import_started")
    return job


def update_import_progress(
    conn: Connection,
    job_id: UUID | str,
    *,
    processed: int,
    accepted: int,
    quarantined: int,
    excluded: int,
) -> Row | None:
    return conn.execute(
        """
        UPDATE reip.import_job
        SET processed = %s, accepted = %s, quarantined = %s, excluded = %s, updated_at = now()
        WHERE id = %s AND status IN ('running', 'stop_requested')
          AND processed <= %s AND accepted <= %s AND quarantined <= %s AND excluded <= %s
        RETURNING *
        """,
        (
            processed,
            accepted,
            quarantined,
            excluded,
            job_id,
            processed,
            accepted,
            quarantined,
            excluded,
        ),
    ).fetchone()


def request_stop(conn: Connection, job_id: UUID | str) -> Row | None:
    job = conn.execute(
        """
        UPDATE reip.import_job
        SET status = CASE WHEN status = 'running' THEN 'stop_requested' ELSE 'stopped' END,
            updated_at = now()
        WHERE id = %s AND status IN ('queued', 'running', 'waiting_limit')
        RETURNING *
        """,
        (job_id,),
    ).fetchone()
    if job is None:
        return get_job(conn, job_id)
    if job["status"] == "stopped":
        conn.execute(
            "UPDATE reip.dataset_version SET status = 'stopped' WHERE id = %s",
            (job["dataset_version_id"],),
        )
    _audit(conn, job, "import_" + job["status"])
    return job


def fail_import(conn: Connection, job_id: UUID | str, code: str) -> Row | None:
    """Record a safe error code or acknowledge a pending stop."""
    job = conn.execute(
        """
        UPDATE reip.import_job
        SET status = CASE WHEN status = 'stop_requested' THEN 'stopped' ELSE 'failed' END,
            error_code = CASE WHEN status = 'stop_requested' THEN NULL ELSE %s END,
            updated_at = now()
        WHERE id = %s AND status IN ('queued', 'running', 'waiting_limit', 'stop_requested')
        RETURNING *
        """,
        (code, job_id),
    ).fetchone()
    if job is not None:
        conn.execute(
            "UPDATE reip.dataset_version SET status = %s WHERE id = %s",
            (job["status"], job["dataset_version_id"]),
        )
        _audit(conn, job, "import_" + job["status"])
    return job


def restart_import(conn: Connection, job_id: UUID | str) -> Row | None:
    """Requeue a failed or stopped job for full reread from its first record."""
    job = conn.execute(
        """
        UPDATE reip.import_job
        SET status = 'queued', attempt = attempt + 1, error_code = NULL, updated_at = now(),
            processed = 0, accepted = 0, quarantined = 0, excluded = 0
        WHERE id = %s AND status IN ('failed', 'stopped')
        RETURNING *
        """,
        (job_id,),
    ).fetchone()
    if job is not None:
        conn.execute(
            "UPDATE reip.dataset_version SET status = 'staging' WHERE id = %s",
            (job["dataset_version_id"],),
        )
        _audit(conn, job, "import_restarted")
    return job


def finish_import(
    conn: Connection,
    job_id: UUID | str,
    *,
    artifacts: Sequence[Artifact],
    quality: dict[str, Any],
    observations: list[dict] | None = None,
) -> Row:
    """Publish the promoted files, version, counts and audit event together."""
    counts = tuple(quality[field] for field in COUNT_FIELDS)
    if (
        any(type(value) is not int or value < 0 for value in counts)
        or counts[0] != sum(counts[1:])
        or not artifacts
        or sum(item.row_count for item in artifacts) != counts[0]
    ):
        raise ValueError("Import counts and parquet manifest do not balance")
    job = conn.execute(
        """
        SELECT * FROM reip.import_job WHERE id = %s FOR UPDATE
        """,
        (job_id,),
    ).fetchone()
    if job is None or job["status"] != "running":
        raise ImportStateError("Only a running job can commit an import")
    if any(
        job[field] > value for field, value in zip(COUNT_FIELDS, counts, strict=True)
    ):
        raise ValueError("Final counts must include all recorded progress")
    version_id = job["dataset_version_id"]
    if not import_allowed(conn, version_id):
        raise ImportStateError("Version is not eligible for publication")
    if observations is not None:
        if len(observations) != counts[0]:
            raise ValueError("Observations and counts do not balance")
        _store_observations(conn, version_id, observations)
    for item in artifacts:
        expected_path = f"versions/{version_id}/part-{item.ordinal:06d}.parquet"
        if item.relative_path != expected_path:
            raise ValueError("Parquet manifest path does not belong to this version")
        conn.execute(
            """
            INSERT INTO reip.dataset_artifact (
                dataset_version_id, ordinal, relative_path, sha256, size_bytes, row_count
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                version_id,
                item.ordinal,
                item.relative_path,
                item.sha256,
                item.size_bytes,
                item.row_count,
            ),
        )
    conn.execute(
        """
        INSERT INTO reip.data_quality_result (
            dataset_version_id, processed, accepted, quarantined, excluded, metrics
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (version_id, *counts, Jsonb(quality)),
    )
    conn.execute(
        """
        UPDATE reip.dataset_version SET status = 'committed', committed_at = now() WHERE id = %s
        """,
        (version_id,),
    )
    updated = conn.execute(
        """
        UPDATE reip.import_job SET status = 'completed', updated_at = now(),
            processed = %s, accepted = %s, quarantined = %s, excluded = %s
        WHERE id = %s RETURNING *
        """,
        (*counts, job_id),
    ).fetchone()
    assert updated is not None
    _audit(conn, updated, "import_completed")
    return updated


def _store_observations(
    conn: Connection, version_id: UUID, observations: list[dict]
) -> None:
    from scripts.benchmark_local_llm import SLOT_ORDER

    rows = []
    for observation in observations:
        row = observation["source_row"]
        listing_id, observation_id = document_ids(version_id, row)
        rows.append(
            {**observation, "listing_id": str(listing_id), "id": str(observation_id)}
        )
    if not rows:
        return
    payload = Jsonb(rows)
    conn.execute(
        """
        INSERT INTO reip.listing(id,source_id,source_listing_id)
        SELECT r.listing_id,v.source_id,r.source_listing_id
        FROM jsonb_to_recordset(%s) AS r(listing_id uuid,source_listing_id text)
        CROSS JOIN reip.dataset_version v WHERE v.id=%s
    """,
        (payload, version_id),
    )
    conn.execute(
        """
        INSERT INTO reip.listing_version(id,listing_id,dataset_version_id,source_row,property_type,classification_source,attributes)
        SELECT r.id,r.listing_id,%s,r.source_row,r.attributes->>'type',r.attributes#>>'{classification,method}',r.attributes
        FROM jsonb_to_recordset(%s) AS r(id uuid,listing_id uuid,source_row bigint,attributes jsonb)
    """,
        (version_id, payload),
    )
    conn.execute(
        """
        INSERT INTO reip.cadastral_reference(listing_version_id,cadastral_number,object_type,raw_value,source_reference,evidence,status)
        SELECT l.id,c->>'number',c->>'object_type',c->>'raw',c->>'source',c,c->>'status'
        FROM reip.listing_version l CROSS JOIN LATERAL jsonb_array_elements(l.attributes->'cadastral') c
        WHERE l.dataset_version_id=%s
    """,
        (version_id,),
    )
    conn.execute(
        """
        INSERT INTO reip.spatial_reference(listing_version_id,geometry_type,geometry_version,geometry,source_reference,accuracy)
        SELECT id,'Point',1,attributes#>'{spatial,geometry}',attributes#>>'{spatial,source}',attributes#>>'{spatial,accuracy}'
        FROM reip.listing_version WHERE dataset_version_id=%s AND attributes#>'{spatial,geometry}' IS NOT NULL
    """,
        (version_id,),
    )
    conn.execute(
        """
        INSERT INTO reip.attribute_definition(id,catalogue_version,definition)
        SELECT (entry->>'id')||'@'||(entry->>'catalogue_version'),entry->>'catalogue_version',entry
        FROM jsonb_array_elements(%s) entry ON CONFLICT DO NOTHING
    """,
        (Jsonb(definitions(tuple(SLOT_ORDER))),),
    )
    conn.execute(
        """
        WITH extracted AS (
            SELECT l.id,e.key,e.value,(l.property_type||'.'||e.key||'@property-v1') AS definition_id
            FROM reip.listing_version l CROSS JOIN LATERAL jsonb_each(l.attributes->'attributes') e
            WHERE l.dataset_version_id=%s
        ), written AS (
            INSERT INTO reip.attribute_value(listing_version_id,attribute_definition_id,value,raw_value,source_reference)
            SELECT e.id,e.definition_id,e.value->'value',e.value->>'raw',e.value->>'column'
            FROM extracted e JOIN reip.attribute_definition d ON d.id=e.definition_id
            RETURNING id,raw_value,source_reference
        )
        INSERT INTO reip.attribute_evidence(attribute_value_id,source_kind,evidence)
        SELECT id,'structured',jsonb_build_object('column',source_reference,'raw',raw_value) FROM written
    """,
        (version_id,),
    )


_VERSION_SELECT = """
    SELECT v.id, v.dataset_id, v.version_number, v.source_sha256, v.profile_sha256,
           v.profile, v.status, v.created_at, v.committed_at, d.name, d.dataset_class,
           s.id AS source_id, s.name AS source_name, s.source_type,
           j.id AS job_id, j.status AS job_status, j.processed, j.accepted,
           j.quarantined, j.excluded, q.metrics AS quality
    FROM reip.dataset_version v
    JOIN reip.dataset d ON d.id = v.dataset_id
    JOIN reip.data_source s ON s.id = v.source_id
    JOIN reip.import_job j ON j.dataset_version_id = v.id
    JOIN reip.source_permission p ON p.id = v.permission_id
    LEFT JOIN reip.data_quality_result q ON q.dataset_version_id = v.id
        AND p.allow_analytics AND p.granted_at <= now() AND p.revoked_at IS NULL
        AND (p.expires_at IS NULL OR p.expires_at > now())
"""


def list_datasets(conn: Connection) -> list[Row]:
    return conn.execute(
        _VERSION_SELECT + " ORDER BY v.created_at DESC, v.id"
    ).fetchall()


def get_dataset_version(conn: Connection, version_id: UUID | str) -> Row | None:
    return conn.execute(_VERSION_SELECT + " WHERE v.id = %s", (version_id,)).fetchone()


def committed_artifacts(conn: Connection, version_id: UUID | str) -> list[Row]:
    return conn.execute(
        """
        SELECT a.ordinal, a.relative_path, a.sha256, a.size_bytes, a.row_count
        FROM reip.dataset_version v
        JOIN reip.source_permission p ON p.id = v.permission_id
        JOIN reip.dataset_artifact a ON a.dataset_version_id = v.id
        WHERE v.id = %s AND v.status = 'committed' AND p.allow_analytics
          AND p.granted_at <= now() AND p.revoked_at IS NULL
          AND (p.expires_at IS NULL OR p.expires_at > now())
        ORDER BY a.ordinal
        """,
        (version_id,),
    ).fetchall()
