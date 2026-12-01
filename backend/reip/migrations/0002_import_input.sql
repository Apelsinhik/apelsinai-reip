ALTER TABLE reip.import_job ADD COLUMN input_id uuid;

CREATE INDEX import_job_managed_queue_idx ON reip.import_job (created_at, id)
WHERE input_id IS NOT NULL AND status = 'queued';
