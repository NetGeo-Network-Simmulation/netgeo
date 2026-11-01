-- =============================================================================
-- Migration 0005 - node_uid_led (UP)
-- Node.uid_led (front-panel UID/locator LED, default off). Additive and idempotent.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

ALTER TABLE nodes
    ADD COLUMN IF NOT EXISTS uid_led BOOLEAN NOT NULL DEFAULT FALSE;

COMMIT;
