import { describe, expect, it } from 'vitest';
import { emptyModuleFor, moduleAnchor, MODULE_ASSET_URLS } from './moduleAssets';

describe('OLT board assets', () => {
  it('maps default boards, empty slots and slot anchors', () => {
    expect(MODULE_ASSET_URLS.H901GPHF).toBe('/3d/modules/h901gphf.glb');
    expect(MODULE_ASSET_URLS['ZTE-C620-GPON16']).toBe('/3d/modules/zte-c620-gpon16.glb');
    expect(MODULE_ASSET_URLS['FWLT-C']).toBe('/3d/modules/fwlt-c.glb');
    expect(MODULE_ASSET_URLS.XG801).toBe('/3d/modules/xg801.glb');
    expect(moduleAnchor('svc1')).toBe('slot_svc1');
    expect(moduleAnchor('psu2')).toBe('psu_bay_2');
    expect(emptyModuleFor('chassis-huawei-ma5800-x7', 'svc3')).toBe('MA5800-X7-BLANK');
    expect(emptyModuleFor('chassis-zte-zxa10-c620', 'ctl2')).toBe('C620-BLANK');
    expect(emptyModuleFor('chassis-nokia-lightspan-fx16', 'lt16')).toBe('LIGHTSPAN-FX16-BLANK');
  });
});
