-- =============================================================================
-- Migration 0007 - node_os (UP)
-- Node.os ('linux' | 'windows'): operating system of a host/server node. Additive and idempotent;
-- every existing node becomes 'linux'.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

ALTER TABLE nodes
    ADD COLUMN IF NOT EXISTS os VARCHAR(16) NOT NULL DEFAULT 'linux';

COMMIT;
