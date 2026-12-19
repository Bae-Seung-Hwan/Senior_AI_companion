BEGIN;
ALTER TABLE meetups ADD COLUMN IF NOT EXISTS request_id uuid;
CREATE UNIQUE INDEX IF NOT EXISTS meetups_host_request ON meetups (host_id, request_id);
COMMIT;
