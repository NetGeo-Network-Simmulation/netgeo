-- =============================================================================
-- Migration 0007 - node_os (DOWN / rollback)
-- Drops nodes.os; every host goes back to the generic console.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

ALTER TABLE IF EXISTS nodes DROP COLUMN IF EXISTS os;

COMMIT;
