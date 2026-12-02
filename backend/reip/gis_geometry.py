"""Bounded RFC 7946 geometry parsing and listing coordinate diagnostics."""

from __future__ import annotations

from math import isfinite

GEOMETRY_KINDS = (
    "Point",
    "MultiPoint",
    "LineString",
    "MultiLineString",
    "Polygon",
    "MultiPolygon",
)
GEOMETRY_ROLES = (
    "reference",
    "approximate_location",
    "building",
    "parcel",
    "cadastral",
)
INFRASTRUCTURE_TYPES = (
    "metro",
    "rail",
    "stop",
    "school",
    "kindergarten",
    "healthcare",
    "shop",
    "road",
    "park",
    "water",
)
MAX_FEATURES = 250
MAX_POSITIONS = 24_000
CRS = {"epsg:4326", "urn:ogc:def:crs:ogc::crs84", "ogc:crs84", "wgs84"}


class GeometryError(ValueError):
    def __init__(self, code: str, ordinal: int | None = None):
        super().__init__(code)
        self.code = code
        self.ordinal = ordinal


def _number(value: object) -> bool:
    return type(value) in (int, float) and -180 <= value <= 180 and isfinite(value)


def validate_position(point: object) -> None:
    if not isinstance(point, list) or len(point) != 2 or not all(map(_number, point)):
        raise GeometryError("coordinate_out_of_range")
    if abs(point[1]) > 90:
        raise GeometryError(
            "coordinate_swap_suspected"
            if abs(point[0]) <= 90
            else "coordinate_out_of_range"
        )


def _polygon(rings: object) -> int:
    if not isinstance(rings, list) or not rings:
        raise GeometryError("empty_geometry")
    count = 0
    for ring in rings:
        if not isinstance(ring, list) or len(ring) < 4:
            raise GeometryError("invalid_ring")
        count += len(ring)
        if count > MAX_POSITIONS:
            raise GeometryError("geometry_budget")
        for position in ring:
            validate_position(position)
        if ring[0] != ring[-1] or len({tuple(position) for position in ring}) < 3:
            raise GeometryError("invalid_ring")
    return count


def _positions(coordinates: object, minimum: int) -> int:
    if not isinstance(coordinates, list) or len(coordinates) < minimum:
        raise GeometryError("empty_geometry")
    if len(coordinates) > MAX_POSITIONS:
        raise GeometryError("geometry_budget")
    for position in coordinates:
        validate_position(position)
    if minimum == 2 and len({tuple(point) for point in coordinates}) < 2:
        raise GeometryError("invalid_line")
    return len(coordinates)


def _geometry_positions(kind: str, coordinates: object) -> int:
    if kind == "Point":
        validate_position(coordinates)
        return 1
    if kind == "MultiPoint":
        return _positions(coordinates, 1)
    if kind == "LineString":
        return _positions(coordinates, 2)
    if kind == "Polygon":
        return _polygon(coordinates)
    if not isinstance(coordinates, list) or not coordinates:
        raise GeometryError("empty_geometry")
    count = 0
    for part in coordinates:
        count += _polygon(part) if kind == "MultiPolygon" else _positions(part, 2)
        if count > MAX_POSITIONS:
            raise GeometryError("geometry_budget")
    return count


def validate_feature_collection(document: dict, *, cadastral=False) -> list[dict]:
    if document.get("type") != "FeatureCollection" or not isinstance(
        document.get("features"), list
    ):
        raise GeometryError("invalid_feature_collection")
    if "crs" in document:
        raise GeometryError("unknown_crs")
    raw_features = document["features"]
    if not 1 <= len(raw_features) <= MAX_FEATURES:
        raise GeometryError("feature_limit")
    saved = []
    positions = 0
    for ordinal, feature in enumerate(raw_features, 1):
        try:
            if (
                not isinstance(feature, dict)
                or feature.get("type") != "Feature"
                or "crs" in feature
            ):
                raise GeometryError("invalid_feature")
            geometry = feature.get("geometry")
            if not isinstance(geometry, dict) or "crs" in geometry:
                raise GeometryError(
                    "empty_geometry" if geometry is None else "unknown_crs"
                )
            kind, coordinates = geometry.get("type"), geometry.get("coordinates")
            if kind not in GEOMETRY_KINDS:
                raise GeometryError("unsupported_geometry_type")
            positions += _geometry_positions(kind, coordinates)
            if positions > MAX_POSITIONS:
                raise GeometryError("geometry_budget")
            properties = feature.get("properties")
            if properties is None:
                properties = {}
            if not isinstance(properties, dict) or not set(properties) <= {
                "label",
                "source_row",
                "role",
                "cadastral",
                "infrastructure_type",
            }:
                raise GeometryError("unsupported_feature_properties")
            label, row = properties.get("label"), properties.get("source_row")
            role = properties.get("role", "cadastral" if cadastral else "reference")
            attributes = properties.get("cadastral")
            infrastructure_type = properties.get("infrastructure_type")
            if (
                infrastructure_type is not None
                and infrastructure_type not in INFRASTRUCTURE_TYPES
            ):
                raise GeometryError("invalid_infrastructure_type")
            if cadastral and (
                not isinstance(attributes, dict)
                or role != "cadastral"
                or row is not None
            ):
                raise GeometryError("invalid_cadastral_metadata")
            if not cadastral and "cadastral" in properties:
                raise GeometryError("cadastral_layer_required")
            if (
                label is not None
                and (not isinstance(label, str) or len(label) > 160 or "\0" in label)
                or row is not None
                and (type(row) is not int or not 1 <= row <= 10_000)
                or role not in GEOMETRY_ROLES
                or role == "approximate_location"
                and kind != "Point"
                or role in {"building", "parcel", "cadastral"}
                and kind not in {"Polygon", "MultiPolygon"}
            ):
                raise GeometryError("invalid_feature_metadata")
            saved.append(
                {
                    "ordinal": ordinal,
                    "kind": kind,
                    "role": role,
                    "label": label,
                    "source_row": row,
                    "cadastral": attributes,
                    "infrastructure_type": infrastructure_type,
                    "geometry": {"type": kind, "coordinates": coordinates},
                }
            )
        except GeometryError as error:
            raise GeometryError(error.code, ordinal) from None
    return saved


def coordinate_status(
    latitude, longitude, raw_latitude, raw_longitude, crs=None, order=None
) -> str:
    if crs and crs.strip().casefold() not in CRS:
        return "unknown_crs"
    if order and order.strip().casefold() not in {
        "named_columns",
        "lat_lon",
        "latitude_longitude",
    }:
        return (
            "suspected_swap"
            if order.strip().casefold() in {"lon_lat", "longitude_latitude"}
            else "unsupported_order"
        )
    missing = {None, "", "null", "none", "-", "n/a", "na", "нет данных"}
    if any(
        raw is None or raw.strip().casefold() in missing
        for raw in (raw_latitude, raw_longitude)
    ):
        return "missing"
    try:
        lat, lon = (
            float(raw.replace(" ", "").replace("\u00a0", "").replace(",", "."))
            for raw in (raw_latitude, raw_longitude)
        )
    except (ValueError, AttributeError):
        return "invalid"
    if not isfinite(lat) or not isfinite(lon) or abs(lat) > 180 or abs(lon) > 180:
        return "invalid"
    if abs(lat) > 90 and abs(lon) <= 90:
        return "suspected_swap"
    if latitude is None or longitude is None:
        return "invalid"
    return "listing_reported"
