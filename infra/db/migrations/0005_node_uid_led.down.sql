-- =============================================================================
-- Migration 0005 - node_uid_led (DOWN / rollback)
-- Drops nodes.uid_led; every UID LED goes back to off.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

ALTER TABLE IF EXISTS nodes DROP COLUMN IF EXISTS uid_led;

COMMIT;
