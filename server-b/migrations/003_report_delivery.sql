BEGIN;

ALTER TABLE user_preferences ADD COLUMN IF NOT EXISTS guardian_report_receive_time time;
ALTER TABLE notification_deliveries
    ADD COLUMN IF NOT EXISTS report_week date,
    ADD COLUMN IF NOT EXISTS report_shared_sections text[],
    ADD COLUMN IF NOT EXISTS report_preparation_failures smallint NOT NULL DEFAULT 0;
ALTER TABLE notification_deliveries DROP CONSTRAINT IF EXISTS notification_deliveries_report_fields;
ALTER TABLE notification_deliveries ADD CONSTRAINT notification_deliveries_report_fields CHECK (
    (report_week IS NULL AND report_shared_sections IS NULL) OR subject_type = 'daily_report');

COMMIT;
