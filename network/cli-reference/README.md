# CLI reference trees

Per-vendor command trees the simulator's console completion (`backend/engine/netstack/cli/refdata.py`,
`completion.py`) loads as data. `?` shows our one-line help for each next token and lists real-NOS commands the
simulator does not implement, marked `(not simulated)`. Tab never offers unsimulated commands.

## Files

`src/<dialect>.txt` (indented outline) is the source; `python3 build.py` compiles it to `<dialect>.json`.
Edit the outline, rebuild, commit both.

## Schema (version 1)

```
{ "schema": 1, "dialect": "iosxe",
  "modes": { "<mode>": { "extends": "<other mode>"?, "children": [node, ...] } } }
node = { "name": str, "kind": "keyword" | "arg", "type": str?, "enum": [str]?,
         "help": str?, "children": [node]?, "source_url": str? }
```

- `keyword`: literal token (RouterOS menu or verb included). Abbreviations match by unique prefix.
- `arg`: a value slot. `type` names the value (`ipv4-prefix`, `interface`, `string`, `int:1-4094`,
  `enum` with `enum` values, `line` = free text to end of line). RouterOS `key=value` arguments are `arg` nodes
  whose `name` is the key; they are children of the `add`/`set` verb.
- `extends`: the mode inherits the children of another mode (recursive merge by name).
- `source_url` is set on top-level nodes only; it names the documentation family the subtree was written from.
- Mode names follow the simulator session: IOS/FRR `exec`, `priv`, `config`, `config-if` (FRR also
  `config-router-ospf`, `config-router-bgp`, not yet tracked by the session); Junos `oper`, `config`;
  RouterOS `root` (menus as nested keywords, `/ip/address` equals `/ip address`).

## Coverage

| Dialect | File | Modes | Status |
|---|---|---|---|
| MikroTik RouterOS v7 | `routeros.json` | root | ip, ipv6, interface, routing (ospf/bgp), system, queue, tool, user with verbs and argument names |
| Cisco IOS / IOS-XE | `iosxe.json` | exec, priv, config, config-if | common show/clear/config trees; no router sub-modes yet |
| Juniper Junos | `junos.json` | oper, config | operational show/ping/request, configuration `set` tree (also under delete/activate/deactivate) |
| FRRouting | `frr.json` | exec, config, config-if, config-router-ospf, config-router-bgp | vtysh basics, OSPF and BGP daemons |
| Arista EOS, NX-OS, IOS-XR, Huawei VRP, Nokia SR OS / SR Linux | not yet | | no reference; completion falls back to the simulator only |

## Sources and licences

Only facts were taken: command names, hierarchy, argument names, value ranges. Help strings are our own wording.
No vendor prose, logos, images or datasheets are included and no NOS image was run. The trees were authored from
the public documentation families below as structural reference; they are not machine-extracted and have not been
checked against a live device, so treat a missing or extra node as a bug to fix, not as ground truth.

| Source | Used for | Terms |
|---|---|---|
| MikroTik RouterOS documentation, https://help.mikrotik.com/docs/ | menus, verbs, argument names | vendor documentation, facts only |
| Cisco IOS XE command references, https://www.cisco.com/c/en/us/support/ios-nx-os-software/ios-xe-17/products-command-reference-list.html | command hierarchy | vendor documentation, facts only |
| Juniper documentation, https://www.juniper.net/documentation/ (CLI Explorer) | hierarchy under `set` | vendor documentation, facts only |
| FRRouting user guide, https://docs.frrouting.org/en/latest/ (basic, ospfd, bgp) | vtysh commands | GPL-2.0-or-later project, docs referenced for facts |
