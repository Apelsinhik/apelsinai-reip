CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE reip.gis_projection (
    dataset_version_id uuid PRIMARY KEY REFERENCES reip.dataset_version(id) ON DELETE CASCADE,
    source_sha256 text NOT NULL,
    geometry_version integer NOT NULL CHECK (geometry_version > 0),
    indexed_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE reip.gis_listing (
    dataset_version_id uuid NOT NULL REFERENCES reip.gis_projection(dataset_version_id) ON DELETE CASCADE,
    source_row bigint NOT NULL CHECK (source_row > 0),
    property_type text NOT NULL CHECK (property_type IN ('apartment','residential_house','land_parcel','unknown')),
    quality text NOT NULL CHECK (quality IN ('accepted','quarantined','excluded')),
    price double precision,
    currency text,
    area_m2 double precision,
    building_area_m2 double precision,
    land_area_m2 double precision,
    region text,
    address text,
    observed_at text,
    accuracy text NOT NULL,
    spatial_status text NOT NULL CHECK (spatial_status IN ('listing_reported','missing','invalid','suspected_swap','unknown_crs','unsupported_order')),
    source_reference text NOT NULL,
    geometry_version integer NOT NULL CHECK (geometry_version > 0),
    geom public.geometry(Point, 4326),
    PRIMARY KEY (dataset_version_id, source_row),
    CHECK ((spatial_status='listing_reported') = (geom IS NOT NULL))
);
CREATE INDEX gis_listing_geometry_gist ON reip.gis_listing USING gist(geom) WHERE geom IS NOT NULL;

CREATE TABLE reip.gis_layer (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_version_id uuid NOT NULL REFERENCES reip.dataset_version(id) ON DELETE CASCADE,
    name text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    source_reference text NOT NULL,
    source_sha256 text NOT NULL,
    observed_on date,
    accuracy text NOT NULL,
    license_note text NOT NULL,
    allow_local boolean NOT NULL CHECK (allow_local),
    synthetic boolean NOT NULL CHECK (synthetic),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(dataset_version_id, name, version),
    UNIQUE(dataset_version_id, name, source_sha256)
);

CREATE TABLE reip.gis_feature (
    layer_id uuid NOT NULL REFERENCES reip.gis_layer(id) ON DELETE CASCADE,
    ordinal integer NOT NULL CHECK (ordinal > 0),
    label text,
    source_row bigint,
    geometry_kind text NOT NULL CHECK (geometry_kind IN ('Point','Polygon','MultiPolygon')),
    geometry_role text NOT NULL CHECK (geometry_role IN ('reference','approximate_location','building','parcel','cadastral')),
    spatial_status text NOT NULL CHECK (spatial_status IN ('source_supplied','requires_verification')),
    geometry_version integer NOT NULL CHECK (geometry_version > 0),
    geom public.geometry(Geometry, 4326) NOT NULL,
    PRIMARY KEY(layer_id, ordinal),
    CHECK (NOT public.ST_IsEmpty(geom) AND public.ST_IsValid(geom, 0))
);
CREATE INDEX gis_feature_geometry_gist ON reip.gis_feature USING gist(geom);
