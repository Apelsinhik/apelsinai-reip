"""Explainable cadastral candidates and append-only operator decisions."""

from datetime import date
from time import perf_counter
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from .gis import _admitted, _project
from .property_model import document_ids
from .research import _metadata, _problem

PORTAL = "https://nspd.gov.ru/map?thematic=PKK"
router = APIRouter(prefix="/api/v1/research/gis/v1", tags=["GIS v1"])
PATH = "/datasets/{version_id}/cadastral/{source_row}"


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    checked_on: date
    source_reference: str = Field(min_length=5, max_length=400)
    evidence: str = Field(min_length=10, max_length=1200)


class Review(Evidence):
    layer_id: UUID
    ordinal: int = Field(ge=1, le=250)
    status: Literal[
        "externally_checked",
        "operator_confirmed",
        "rejected",
        "conflict",
        "not_verified",
    ]


class BuildingLand(Evidence):
    building_layer_id: UUID
    building_ordinal: int = Field(ge=1, le=250)
    parcel_layer_id: UUID
    parcel_ordinal: int = Field(ge=1, le=250)
    status: Literal["candidate", "operator_confirmed", "rejected"]


def _listing(conn, request, version_id, source_row):
    version = _admitted(conn, version_id)
    _project(conn, request, version)
    _, identifier = document_ids(version_id, source_row)
    listing = conn.execute(
        """
        SELECT g.*,l.attributes AS listing_attributes FROM reip.gis_listing g
        JOIN reip.listing_version l ON l.id=%s
        WHERE g.dataset_version_id=%s AND g.source_row=%s
        """,
        (identifier, version_id, source_row),
    ).fetchone()
    if not listing:
        raise _problem(
            404, "gis_listing_not_found", "The listing is unavailable in this version."
        )
    return listing, identifier


def _references(conn, identifier):
    return conn.execute(
        """
        SELECT cadastral_number,object_type,raw_value,source_reference,status,checked_on,evidence
        FROM reip.cadastral_reference WHERE listing_version_id=%s ORDER BY status,id
        """,
        (identifier,),
    ).fetchall()


def _score(row, listing):
    data = row["attributes"]
    kind = data["object_type"]
    offer_area = {
        "apartment": listing["area_m2"],
        "residential_house": listing["building_area_m2"],
        "land_parcel": listing["land_area_m2"],
    }[kind]
    relative_area = None
    if offer_area and data["area_m2"]:
        relative_area = round(abs(data["area_m2"] - offer_area) / offer_area, 4)
    address_match = bool(
        data["address"]
        and listing["address"]
        and " ".join(data["address"].casefold().split())
        == " ".join(listing["address"].casefold().split())
    )
    matches_type = kind == listing["property_type"]
    distance = row["boundary_distance_m"]
    signals = {
        "number_match": row["number_match"],
        "point_covered": row["point_covered"],
        "boundary_distance_m": round(distance, 2) if distance is not None else None,
        "address_match": address_match,
        "listing_area_m2": offer_area,
        "area_relative_difference": relative_area,
        "type_match": matches_type,
    }
    points = (
        60 * row["number_match"]
        + 18 * row["point_covered"]
        + 7 * (distance is not None and distance <= 50)
        + 12 * address_match
        + 10 * (relative_area is not None and relative_area <= 0.1)
        + 15 * matches_type
    )
    return {
        **row,
        "status": "candidate_match",
        "signals": signals,
        "heuristic_score": points,
    }


def _candidates(conn, version_id, listing, numbers):
    rows = conn.execute(
        """
        WITH offer AS (
          SELECT geom FROM reip.gis_listing WHERE dataset_version_id=%(version)s AND source_row=%(row)s
        )
        SELECT l.id AS layer_id,f.ordinal,l.source_reference,l.observed_on,l.synthetic,
               f.cadastral_attributes AS attributes,
               (f.cadastral_attributes->>'number'=ANY(%(numbers)s::text[])) AS number_match,
               coalesce(public.ST_Covers(f.geom,o.geom),false) AS point_covered,
               public.ST_Distance(public.ST_Boundary(f.geom)::public.geography,o.geom::public.geography) AS boundary_distance_m
        FROM reip.gis_layer l JOIN reip.gis_feature f ON l.id=f.layer_id CROSS JOIN offer o
        WHERE l.dataset_version_id=%(version)s AND l.allow_local AND l.revoked_at IS NULL
          AND l.category='cadastral' AND f.cadastral_attributes IS NOT NULL AND (
            f.cadastral_attributes->>'number'=ANY(%(numbers)s::text[]) OR
            (o.geom IS NOT NULL AND public.ST_DWithin(f.geom::public.geography,o.geom::public.geography,500))
            OR (f.cadastral_attributes->>'address' IS NOT NULL
                AND lower(trim(f.cadastral_attributes->>'address'))=lower(trim(%(address)s))))
        """,
        {
            "version": version_id,
            "row": listing["source_row"],
            "numbers": numbers,
            "address": listing["address"],
        },
    ).fetchall()
    candidates = [_score(row, listing) for row in rows]
    return sorted(
        candidates,
        key=lambda item: (
            -item["heuristic_score"],
            str(item["layer_id"]),
            item["ordinal"],
        ),
    )


@router.get(PATH)
def resolution(request: Request, version_id: UUID, source_row: int) -> dict:
    started = perf_counter()
    with _metadata(request) as conn:
        listing, identifier = _listing(conn, request, version_id, source_row)
        references = _references(conn, identifier)
        candidates = _candidates(
            conn,
            version_id,
            listing,
            sorted(
                {r["cadastral_number"] for r in references if r["cadastral_number"]}
            ),
        )
        reviews = conn.execute(
            """
            SELECT r.*,f.cadastral_attributes->>'number' AS number,l.revoked_at IS NOT NULL AS source_revoked
            FROM reip.gis_cadastral_review r JOIN reip.gis_layer l ON l.id=r.layer_id
            JOIN reip.gis_feature f ON f.layer_id=r.layer_id AND f.ordinal=r.ordinal
            WHERE r.listing_version_id=%s ORDER BY r.created_at DESC,r.id DESC
            """,
            (identifier,),
        ).fetchall()
        relationships = conn.execute(
            """
            SELECT r.*,b.cadastral_attributes->>'number' AS building_number,p.cadastral_attributes->>'number' AS parcel_number,
               bl.revoked_at IS NOT NULL OR pl.revoked_at IS NOT NULL AS source_revoked
            FROM reip.gis_cadastral_relationship r
            JOIN reip.gis_feature b ON b.layer_id=r.building_layer_id AND b.ordinal=r.building_ordinal
            JOIN reip.gis_feature p ON p.layer_id=r.parcel_layer_id AND p.ordinal=r.parcel_ordinal
            JOIN reip.gis_layer bl ON bl.id=b.layer_id JOIN reip.gis_layer pl ON pl.id=p.layer_id
            WHERE r.listing_version_id=%s ORDER BY r.created_at DESC,r.id DESC
            """,
            (identifier,),
        ).fetchall()
    return {
        "portal": PORTAL,
        "listing": {
            "type": listing["property_type"],
            "address": listing["address"],
            "accuracy": listing["accuracy"],
            "area_m2": listing["area_m2"],
            "land_area_m2": listing["land_area_m2"],
        },
        "references": references,
        "candidate_count": len(candidates),
        "candidates": candidates[:30],
        "reviews": reviews,
        "relationships": relationships,
        "elapsed_ms": round((perf_counter() - started) * 1000, 2),
    }


def _check_evidence(body: Evidence) -> None:
    if body.checked_on > date.today() or any(
        "\0" in text for text in (body.source_reference, body.evidence)
    ):
        raise _problem(
            422,
            "cadastral_invalid_evidence",
            "Provide a valid source, statement and date.",
        )


def _active_feature(conn, version_id, layer_id, ordinal):
    feature = conn.execute(
        """
        SELECT f.cadastral_attributes AS attributes FROM reip.gis_layer l
        JOIN reip.gis_feature f ON f.layer_id=l.id
        WHERE l.dataset_version_id=%s AND l.id=%s AND f.ordinal=%s AND l.allow_local
          AND l.revoked_at IS NULL AND f.cadastral_attributes IS NOT NULL FOR SHARE OF l
        """,
        (version_id, layer_id, ordinal),
    ).fetchone()
    if not feature:
        raise _problem(
            404,
            "cadastral_candidate_unavailable",
            "An admitted cadastral feature is required.",
        )
    return feature["attributes"]


@router.post(PATH + "/reviews", status_code=201)
def decide(request: Request, version_id: UUID, source_row: int, body: Review) -> dict:
    _check_evidence(body)
    with _metadata(request) as conn:
        listing, identifier = _listing(conn, request, version_id, source_row)
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 82450703))",
            (str(identifier),),
        )
        attrs = _active_feature(conn, version_id, body.layer_id, body.ordinal)
        references = _references(conn, identifier)
        numbers = sorted(
            {r["cadastral_number"] for r in references if r["cadastral_number"]}
        )
        if not any(
            row["layer_id"] == body.layer_id and row["ordinal"] == body.ordinal
            for row in _candidates(conn, version_id, listing, numbers)
        ):
            raise _problem(
                409,
                "cadastral_not_a_candidate",
                "The selection is outside the explained candidates.",
            )
        if body.status == "operator_confirmed":
            if attrs["object_type"] != listing["property_type"]:
                raise _problem(
                    409,
                    "cadastral_type_conflict",
                    "A building and a parcel have separate identities.",
                )
            current = conn.execute(
                """
                SELECT DISTINCT ON (r.layer_id,r.ordinal) r.layer_id,r.ordinal,r.status,r.checked_on
                FROM reip.gis_cadastral_review r JOIN reip.gis_layer l ON l.id=r.layer_id
                WHERE r.listing_version_id=%s AND l.revoked_at IS NULL
                ORDER BY r.layer_id,r.ordinal,r.created_at DESC,r.id DESC
                """,
                (identifier,),
            ).fetchall()
            key = (body.layer_id, body.ordinal)
            target = next(
                (r for r in current if (r["layer_id"], r["ordinal"]) == key), None
            )
            if (
                not target
                or target["status"] not in {"externally_checked", "operator_confirmed"}
                or target["checked_on"] > body.checked_on
            ):
                raise _problem(
                    409,
                    "cadastral_external_check_required",
                    "Record dated external evidence before operator confirmation.",
                )
            if any(
                (r["layer_id"], r["ordinal"]) != key
                and r["status"] == "operator_confirmed"
                for r in current
            ):
                raise _problem(
                    409,
                    "cadastral_confirmed_conflict",
                    "Resolve the previous confirmed candidate first.",
                )
        return conn.execute(
            """
            INSERT INTO reip.gis_cadastral_review(listing_version_id,layer_id,ordinal,status,checked_on,source_reference,evidence)
            VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *
            """,
            (
                identifier,
                body.layer_id,
                body.ordinal,
                body.status,
                body.checked_on,
                body.source_reference,
                body.evidence,
            ),
        ).fetchone()


@router.post(PATH + "/relationships", status_code=201)
def relationship(
    request: Request, version_id: UUID, source_row: int, body: BuildingLand
) -> dict:
    _check_evidence(body)
    with _metadata(request) as conn:
        listing, identifier = _listing(conn, request, version_id, source_row)
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 82450703))",
            (str(identifier),),
        )
        building = _active_feature(
            conn, version_id, body.building_layer_id, body.building_ordinal
        )
        parcel = _active_feature(
            conn, version_id, body.parcel_layer_id, body.parcel_ordinal
        )
        if (
            listing["property_type"],
            building["object_type"],
            parcel["object_type"],
        ) != ("residential_house", "residential_house", "land_parcel"):
            raise _problem(
                409,
                "cadastral_invalid_relationship",
                "Select distinct building and land parcel entities for a house listing.",
            )
        if body.status == "operator_confirmed":
            latest = conn.execute(
                """
                SELECT status,checked_on FROM reip.gis_cadastral_review
                WHERE listing_version_id=%s AND layer_id=%s AND ordinal=%s
                ORDER BY created_at DESC,id DESC LIMIT 1
                """,
                (identifier, body.building_layer_id, body.building_ordinal),
            ).fetchone()
            if (
                not latest
                or latest["status"] != "operator_confirmed"
                or latest["checked_on"] > body.checked_on
            ):
                raise _problem(
                    409,
                    "cadastral_building_confirmation_required",
                    "First confirm the building identity, then supply independent evidence for the relation.",
                )
        return conn.execute(
            """
            INSERT INTO reip.gis_cadastral_relationship(listing_version_id,building_layer_id,building_ordinal,
               parcel_layer_id,parcel_ordinal,status,checked_on,source_reference,evidence)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *
            """,
            (
                identifier,
                body.building_layer_id,
                body.building_ordinal,
                body.parcel_layer_id,
                body.parcel_ordinal,
                body.status,
                body.checked_on,
                body.source_reference,
                body.evidence,
            ),
        ).fetchone()
