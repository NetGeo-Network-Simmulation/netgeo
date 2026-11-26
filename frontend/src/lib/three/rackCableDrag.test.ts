import { describe, expect, it } from 'vitest';
import type { Interface } from '@/api/types';
import {
  beginConnectorDrag,
  cancelConnectorDrag,
  connectorTargetVerdict,
  finishConnectorDrag,
  moveConnectorDrag,
  updateConnectorTarget,
  type CableEndSource,
} from './rackCableDrag';

const source: CableEndSource = {
  cableId: 'cable-1',
  linkId: 'link-1',
  end: 0,
  devId: 'sw-a',
  port: 0,
  fixedDevId: 'sw-b',
  fixedPort: 8,
  ifaceId: 'if-a',
  fixedIfaceId: 'if-b',
  media: 'cat6a',
};

function iface(id: string, type: Interface['type'], name = id): Interface {
  return {
    id, node_id: 'node', name, type, ip: [], mac: '', speed: 1000, mtu: 1500,
    peer_link_id: null, admin_enabled: true, poe_enabled: false,
  };
}

describe('cable connector drag state machine', () => {
  it('stays armed below the drag threshold, then exposes a loose end', () => {
    const armed = beginConnectorDrag(source, { x: 10, y: 20 });
    expect(moveConnectorDrag(armed, { x: 12, y: 21 }, null, null)).toBe(armed);
    const loose = moveConnectorDrag(armed, { x: 30, y: 30 }, null, null);
    expect(loose).toMatchObject({ phase: 'loose', source, target: null });
    expect(finishConnectorDrag(loose)).toEqual({ action: 'cancel' });
  });

  it('plugs only on a compatible target and cancels when released elsewhere', () => {
    const loose = moveConnectorDrag(
      beginConnectorDrag(source, { x: 10, y: 20 }),
      { x: 30, y: 30 },
      null,
      null,
    );
    const target = { devId: 'sw-c', port: 4, ifaceId: 'if-c' };
    const verdict = { status: 'compatible' as const, reason: 'cat6a', color: 'green' as const };
    const ready = updateConnectorTarget(loose, target, verdict);
    expect(finishConnectorDrag(ready)).toEqual({ action: 'plug', source, target });
    expect(finishConnectorDrag(updateConnectorTarget(ready, null, null))).toEqual({ action: 'cancel' });
    expect(cancelConnectorDrag()).toEqual({ phase: 'idle' });
  });

  it('rejects a medium the existing cable cannot satisfy', () => {
    const fixed = iface('if-b', 'eth');
    const verdict = connectorTargetVerdict({
      source,
      fixedPort: fixed,
      target: iface('if-sfp', 'sfp28'),
      occupiedByOtherLink: false,
    });
    expect(verdict).toMatchObject({ status: 'incompatible', color: 'red' });
    expect(verdict.reason).toContain('cat6a');
  });

  it('rejects an occupied target and explains the original connector', () => {
    expect(connectorTargetVerdict({
      source,
      fixedPort: iface('if-b', 'eth'),
      target: iface('if-used', 'eth', 'Ethernet9'),
      occupiedByOtherLink: true,
    })).toMatchObject({ status: 'incompatible', color: 'red' });
    expect(connectorTargetVerdict({
      source,
      fixedPort: iface('if-b', 'eth'),
      target: { ...iface('if-a', 'eth'), node_id: 'sw-a' },
      occupiedByOtherLink: false,
    })).toMatchObject({ status: 'original', color: 'neutral' });
    expect(connectorTargetVerdict({
      source,
      fixedPort: iface('if-b', 'eth'),
      target: iface('if-b', 'eth'),
      occupiedByOtherLink: false,
    })).toMatchObject({ status: 'incompatible', color: 'red' });
  });
});
