"""Silkscreen is derived from port anchors: group bboxes enclose exactly their ports, number labels sit in their jack's column."""
import importlib.util
import pathlib
import re

import pytest

_p = pathlib.Path(__file__).resolve().parents[2] / 'tools' / 'blender' / 'fidelity_spec.py'
_s = importlib.util.spec_from_file_location('fidelity_spec_t', _p)
spec = importlib.util.module_from_spec(_s)
_s.loader.exec_module(spec)

KEYS = sorted(spec.SKUS)  # every fidelity device, not only the 7 verified
LABEL = re.compile(r'^[A-Z]{0,2}\d{1,2}$')


def _anchors(sku):
    pts = [p for v in sku.get('ports', {}).values() for p in v] + list(sku.get('eth', [])) + list(sku.get('sfp', []))
    pts += [(b[1], b[2]) for b in sku.get('bays', [])]
    pts += [(e[1], e[2]) for e in sku.get('extras', [])]
    pts += [(h['x'], h['z']) for h in sku.get('hooks', []) if h['t'] == 'port' and h['plane'] == 'front']
    return pts


@pytest.mark.parametrize('key', KEYS)
def test_number_labels_centred_on_a_port_column(key):
    sku = spec.SKUS[key]()
    xs = [x for x, _ in _anchors(sku)]
    if not xs:  # modular chassis: ports live on line-card modules, no front anchors here
        return
    for it in sku['front']:
        if it[0] == 'text' and LABEL.match(str(it[3])):
            assert min(abs(it[1] - x) for x in xs) <= 1.0, (key, it[3], it[1])


@pytest.mark.parametrize('key', KEYS)
def test_silk_group_encloses_exactly_its_ports(key):
    sku = spec.SKUS[key]()
    allp = _anchors(sku)
    for g in sku.get('silk', []):
        x0, z0, x1, z1 = g['bbox']
        inside = {p for p in allp if x0 < p[0] < x1 and z0 < p[1] < z1}
        assert inside == set(g['ports']), (key, g['name'], inside ^ set(g['ports']))
        assert all(x0 < x < x1 and z0 < z < z1 for x, z in g['ports']), (key, g['name'])


def test_ccr2116_has_groups_and_single_ethernet_row():
    sku = spec.SKUS['ccr2116']()
    assert {g['name'] for g in sku['silk']} == {'gigabit-ethernet', 'sfp+'}
    assert len({z for _, z in sku['eth']}) == 1 and len(sku['eth']) == 12
    eth_g = next(g for g in sku['silk'] if g['name'] == 'gigabit-ethernet')
    sfp_g = next(g for g in sku['silk'] if g['name'] == 'sfp+')
    assert eth_g['bbox'][0] > sfp_g['bbox'][2]  # the groups do not overlap


def test_ccr2116_roof_has_no_chevron_cutouts_or_cross_atlas_bleed():
    sku = spec.SKUS['ccr2116']()
    assert not sku.get('vent_geo')
    assert all(item[0] != 'zigzag' for item in sku['front'])
    atlas = spec.atlas(sku)
    front, rear, top = atlas['front'], atlas['rear'], atlas['top']
    assert rear[1] >= front[1] + front[3] + spec.ATLAS_PAD
    assert top[1] >= rear[1] + rear[3] + spec.ATLAS_PAD


def test_dense_faceplates_use_padded_high_resolution_atlases_and_9px_keeps_its_screen():
    for key in ('ccr2116', 'ccr2004'):
        sku = spec.SKUS[key]()
        atlas = spec.atlas(sku)
        assert sku['atlas_w'] >= 4096
        for upper, lower in (('front', 'rear'), ('rear', 'top')):
            _x, y, _w, h = atlas[upper]
            assert atlas[lower][1] >= y + h + spec.ATLAS_PAD

    ups = spec.SKUS['eaton-9px3000irt2u']()
    assert ups['atlas_w'] >= 4096
    screen = next(item for item in ups['hooks'] if item['name'] == 'scr_main')
    assert screen['extras']['px'] == [128, 64]
    assert screen['extras']['w_mm'] >= 50 and screen['extras']['h_mm'] >= 30


def test_batch4_faceplates_use_high_resolution_atlases():
    for key in ('c8235', 'c9500', 'asr9006', 'c9166', 'cisco-n93180yc-fx3',
                'huawei-s5735', 'huawei-ma5800-x7', 'huawei-ma5800-x2'):
        assert spec.SKUS[key]()['atlas_w'] >= 4096
