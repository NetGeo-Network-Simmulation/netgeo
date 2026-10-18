-- =============================================================================
-- Migration 0003 - node_power_state (DOWN / rollback)
-- Drops nodes.power_state; the power state of every node is lost.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

ALTER TABLE IF EXISTS nodes DROP COLUMN IF EXISTS power_state;

COMMIT;
