-- =============================================================================
-- Migration 0008 - node_vm (DOWN / rollback)
-- Drops nodes.vm; VM settings are lost, VM disks on the host are untouched.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

ALTER TABLE IF EXISTS nodes DROP COLUMN IF EXISTS vm;

COMMIT;
