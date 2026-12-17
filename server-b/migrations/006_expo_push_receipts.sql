BEGIN;

CREATE TABLE IF NOT EXISTS expo_push_receipts (
    ticket_id      text PRIMARY KEY,
    delivery_id    bigint NOT NULL REFERENCES notification_deliveries(id) ON DELETE CASCADE,
    push_token_id  bigint NOT NULL REFERENCES push_tokens(id) ON DELETE CASCADE,
    sent_at        timestamptz NOT NULL,
    next_check_at  timestamptz NOT NULL,
    checked_at     timestamptz,
    error_code     text
);
CREATE INDEX IF NOT EXISTS expo_push_receipts_due ON expo_push_receipts (next_check_at) WHERE checked_at IS NULL;

COMMIT;
