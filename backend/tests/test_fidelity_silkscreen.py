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
