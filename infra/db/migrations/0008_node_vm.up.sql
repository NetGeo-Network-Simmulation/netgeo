-- =============================================================================
-- Migration 0008 - node_vm (UP)
-- Node.vm: virtual machine settings (QEMU or Dynamips) of an emulated node. Additive and idempotent;
-- every existing node stays without a VM.
-- =============================================================================
BEGIN;
SET search_path TO netgeo, public;

ALTER TABLE nodes
    ADD COLUMN IF NOT EXISTS vm JSONB;

COMMIT;
