ALTER TABLE reip.gis_feature ADD COLUMN cadastral_attributes jsonb;
CREATE UNIQUE INDEX gis_cadastral_number_by_layer ON reip.gis_feature
    (layer_id,(cadastral_attributes->>'number')) WHERE cadastral_attributes IS NOT NULL;
CREATE INDEX gis_cadastral_geography_gist ON reip.gis_feature
    USING gist((geom::public.geography)) WHERE cadastral_attributes IS NOT NULL;

CREATE TABLE reip.gis_cadastral_review (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_version_id uuid NOT NULL REFERENCES reip.listing_version(id) ON DELETE CASCADE,
    layer_id uuid NOT NULL,
    ordinal integer NOT NULL,
    status text NOT NULL CHECK (status IN ('externally_checked','operator_confirmed','rejected','conflict','not_verified')),
    checked_on date NOT NULL,
    source_reference text NOT NULL,
    evidence text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(layer_id,ordinal) REFERENCES reip.gis_feature(layer_id,ordinal)
);
CREATE INDEX gis_cadastral_review_listing ON reip.gis_cadastral_review(listing_version_id,created_at,id);

CREATE TABLE reip.gis_cadastral_relationship (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_version_id uuid NOT NULL REFERENCES reip.listing_version(id) ON DELETE CASCADE,
    building_layer_id uuid NOT NULL,
    building_ordinal integer NOT NULL,
    parcel_layer_id uuid NOT NULL,
    parcel_ordinal integer NOT NULL,
    status text NOT NULL CHECK (status IN ('candidate','operator_confirmed','rejected')),
    checked_on date NOT NULL,
    source_reference text NOT NULL,
    evidence text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(building_layer_id,building_ordinal) REFERENCES reip.gis_feature(layer_id,ordinal),
    FOREIGN KEY(parcel_layer_id,parcel_ordinal) REFERENCES reip.gis_feature(layer_id,ordinal)
);
CREATE INDEX gis_cadastral_relationship_listing ON reip.gis_cadastral_relationship(listing_version_id,created_at,id);
