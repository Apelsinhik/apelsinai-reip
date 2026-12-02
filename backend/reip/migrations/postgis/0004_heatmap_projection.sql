ALTER TABLE reip.gis_listing
    ADD COLUMN observation_date date,
    ADD COLUMN source_listing_id text,
    ADD COLUMN is_duplicate boolean NOT NULL DEFAULT false;
