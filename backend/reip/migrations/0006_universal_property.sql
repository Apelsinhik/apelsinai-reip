ALTER TABLE reip.dataset DROP CONSTRAINT dataset_dataset_class_check;
ALTER TABLE reip.dataset ADD CHECK (dataset_class IN ('synthetic','historical','user_local'));

CREATE TABLE reip.source_admission (
    id uuid PRIMARY KEY REFERENCES reip.source_permission(id),
    admission_key text NOT NULL UNIQUE CHECK (admission_key ~ '^[a-f0-9]{64}$'),
    input_sha256 text NOT NULL CHECK (input_sha256 ~ '^[a-f0-9]{64}$'),
    source_name text NOT NULL,
    acquired_on date NOT NULL,
    provenance text NOT NULL,
    usage_basis text NOT NULL,
    attest_local boolean NOT NULL CHECK (attest_local),
    external_ai text NOT NULL CHECK (external_ai IN ('restricted','attested')),
    public_distribution text NOT NULL CHECK (public_distribution IN ('restricted','attested')),
    attested_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE reip.property (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    property_type text NOT NULL CHECK (property_type IN ('apartment','residential_house','land_parcel','unknown')),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE VIEW reip.apartment AS SELECT * FROM reip.property WHERE property_type='apartment' WITH CHECK OPTION;
CREATE VIEW reip.residential_building AS SELECT * FROM reip.property WHERE property_type='residential_house' WITH CHECK OPTION;
CREATE VIEW reip.land_parcel AS SELECT * FROM reip.property WHERE property_type='land_parcel' WITH CHECK OPTION;

CREATE TABLE reip.listing (
    id uuid PRIMARY KEY,
    source_id uuid NOT NULL REFERENCES reip.data_source(id),
    source_listing_id text,
    property_id uuid REFERENCES reip.property(id)
);
CREATE TABLE reip.listing_version (
    id uuid PRIMARY KEY,
    listing_id uuid NOT NULL REFERENCES reip.listing(id) ON DELETE CASCADE,
    dataset_version_id uuid NOT NULL REFERENCES reip.dataset_version(id) ON DELETE CASCADE,
    source_row bigint NOT NULL CHECK (source_row > 0),
    property_type text NOT NULL CHECK (property_type IN ('apartment','residential_house','land_parcel','unknown')),
    classification_source text NOT NULL CHECK (classification_source IN ('structured','profile','rule','unknown','ai_candidate','manual')),
    attributes jsonb NOT NULL CHECK (jsonb_typeof(attributes)='object'),
    UNIQUE (dataset_version_id, source_row)
);

CREATE TABLE reip.property_relationship (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    building_listing_version_id uuid NOT NULL REFERENCES reip.listing_version(id) ON DELETE CASCADE,
    parcel_listing_version_id uuid NOT NULL REFERENCES reip.listing_version(id) ON DELETE CASCADE,
    relationship_type text NOT NULL CHECK (relationship_type='located_on'),
    source_reference text NOT NULL CHECK (length(btrim(source_reference)) >= 3),
    evidence text NOT NULL CHECK (length(btrim(evidence)) >= 3),
    status text NOT NULL CHECK (status IN ('candidate','externally_verified','rejected')),
    checked_on date,
    CHECK (building_listing_version_id <> parcel_listing_version_id),
    CHECK (status <> 'externally_verified' OR checked_on IS NOT NULL)
);

CREATE TABLE reip.spatial_reference (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_version_id uuid NOT NULL REFERENCES reip.listing_version(id) ON DELETE CASCADE,
    geometry_type text NOT NULL CHECK (geometry_type IN ('Point','Polygon','MultiPolygon')),
    geometry_version integer NOT NULL CHECK (geometry_version > 0),
    geometry jsonb NOT NULL,
    source_reference text NOT NULL,
    accuracy text,
    srid integer NOT NULL DEFAULT 4326 CHECK (srid=4326),
    UNIQUE (listing_version_id, geometry_version),
    CHECK (geometry ? 'type' AND geometry ? 'coordinates' AND geometry->>'type'=geometry_type)
);

CREATE TABLE reip.cadastral_reference (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_version_id uuid NOT NULL REFERENCES reip.listing_version(id) ON DELETE CASCADE,
    cadastral_number text NOT NULL CHECK (cadastral_number ~ '^[0-9]{2}:[0-9]{2}:[0-9]{6,7}:[0-9]{1,12}$'),
    object_type text NOT NULL CHECK (object_type IN ('apartment','residential_house','land_parcel','unknown')),
    raw_value text NOT NULL,
    source_reference text NOT NULL,
    evidence jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('format_checked','review_required','externally_verified','object_matched')),
    checked_on date,
    CHECK (status NOT IN ('externally_verified','object_matched') OR checked_on IS NOT NULL)
);

CREATE TABLE reip.attribute_definition (
    id text PRIMARY KEY,
    catalogue_version text NOT NULL,
    definition jsonb NOT NULL CHECK (jsonb_typeof(definition)='object')
);
CREATE TABLE reip.attribute_value (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_version_id uuid NOT NULL REFERENCES reip.listing_version(id) ON DELETE CASCADE,
    attribute_definition_id text NOT NULL REFERENCES reip.attribute_definition(id),
    value jsonb NOT NULL,
    raw_value text,
    source_reference text NOT NULL,
    UNIQUE (listing_version_id, attribute_definition_id)
);
CREATE TABLE reip.attribute_evidence (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    attribute_value_id uuid NOT NULL REFERENCES reip.attribute_value(id) ON DELETE CASCADE,
    source_kind text NOT NULL CHECK (source_kind IN ('structured','text','manual','external')),
    evidence jsonb NOT NULL CHECK (jsonb_typeof(evidence)='object')
);
