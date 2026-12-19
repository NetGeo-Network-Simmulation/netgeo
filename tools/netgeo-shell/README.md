# netgeo-shell

NetGeo's window on Windows: a small WebView2 host (tao + wry). `packaging/launcher.py` starts it in place of the old
QtWebEngine child, with the same contract (URL on stdin, `--control-file`, exit code 0 on close), and `src/shim.js`
gives the page the same `window.pywebview.api` names. Linux keeps Qt, macOS its WKWebView.

    cargo test --locked && cargo build --locked --release   # needs the MSVC build tools; netgeo.spec bundles the exe

`PYWEBVIEW_GUI=qt` forces the old Qt window on a source run that has PySide6 installed.

## Crates linked into the Windows binary

Regenerate with `cargo tree --locked --target x86_64-pc-windows-msvc -e normal --prefix none --format "{p} | {l}"`.

| Crate | Licence |
|---|---|
| bitflags v2.13.2 | MIT OR Apache-2.0 |
| bytes v1.12.2 | MIT |
| cfg-if v1.0.5 | MIT OR Apache-2.0 |
| cookie v0.18.4 | MIT OR Apache-2.0 |
| crossbeam-channel v0.5.17 | MIT OR Apache-2.0 |
| crossbeam-utils v0.8.23 | MIT OR Apache-2.0 |
| deranged v0.5.9 | MIT OR Apache-2.0 |
| displaydoc v0.2.7 | MIT OR Apache-2.0 |
| dpi v0.1.2 | Apache-2.0 AND MIT |
| dunce v1.0.5 | CC0-1.0 OR MIT-0 OR Apache-2.0 |
| form_urlencoded v1.2.3 | MIT OR Apache-2.0 |
| http v1.6.0 | MIT OR Apache-2.0 |
| icu_collections v2.4.0 | Unicode-3.0 |
| icu_locale_core v2.4.0 | Unicode-3.0 |
| icu_normalizer v2.4.0 | Unicode-3.0 |
| icu_normalizer_data v2.4.0 | Unicode-3.0 |
| icu_properties v2.4.0 | Unicode-3.0 |
| icu_properties_data v2.4.0 | Unicode-3.0 |
| icu_provider v2.4.0 | Unicode-3.0 |
| idna v1.1.0 | MIT OR Apache-2.0 |
| idna_adapter v1.2.2 | Apache-2.0 OR MIT |
| itoa v1.0.19 | MIT OR Apache-2.0 |
| libc v0.2.191 | MIT OR Apache-2.0 |
| litemap v0.8.3 | Unicode-3.0 |
| lock_api v0.4.14 | MIT OR Apache-2.0 |
| log v0.4.35 | MIT OR Apache-2.0 |
| memchr v2.8.4 | Unlicense OR MIT |
| num-conv v0.2.2 | MIT OR Apache-2.0 |
| parking_lot v0.12.5 | MIT OR Apache-2.0 |
| parking_lot_core v0.9.12 | MIT OR Apache-2.0 |
| percent-encoding v2.3.2 | MIT OR Apache-2.0 |
| potential_utf v0.1.6 | Unicode-3.0 |
| powerfmt v0.2.1 | MIT OR Apache-2.0 |
| proc-macro2 v1.0.107 | MIT OR Apache-2.0 |
| quote v1.0.47 | MIT OR Apache-2.0 |
| raw-window-handle v0.6.2 | MIT OR Apache-2.0 OR Zlib |
| scopeguard v1.2.0 | MIT OR Apache-2.0 |
| serde_core v1.0.230 | MIT OR Apache-2.0 |
| serde_json v1.0.157 | MIT OR Apache-2.0 |
| smallvec v1.16.7 | MIT OR Apache-2.0 |
| stable_deref_trait v1.2.1 | MIT OR Apache-2.0 |
| syn v2.0.119 | MIT OR Apache-2.0 |
| syn v3.0.10 | MIT OR Apache-2.0 |
| synstructure v0.14.0 | MIT |
| tao v0.38.0 | Apache-2.0 |
| thiserror v2.0.21 | MIT OR Apache-2.0 |
| thiserror-impl v2.0.21 | MIT OR Apache-2.0 |
| time v0.3.55 | MIT OR Apache-2.0 |
| time-core v0.1.9 | MIT OR Apache-2.0 |
| time-macros v0.2.32 | MIT OR Apache-2.0 |
| tinystr v0.8.5 | Unicode-3.0 |
| unicode-ident v1.0.27 | (MIT OR Apache-2.0) AND Unicode-3.0 |
| unicode-segmentation v1.14.0 | MIT OR Apache-2.0 |
| url v2.5.9 | MIT OR Apache-2.0 |
| utf8_iter v1.1.0 | Apache-2.0 OR MIT |
| utf_types v1.0.0 | Apache-2.0 OR MIT |
| webview2-com v0.39.1 | MIT |
| webview2-com-macros v0.8.1 | MIT |
| webview2-com-sys v0.39.1 | MIT |
| windows v0.62.2 | MIT OR Apache-2.0 |
| windows-collections v0.3.2 | MIT OR Apache-2.0 |
| windows-core v0.62.2 | MIT OR Apache-2.0 |
| windows-future v0.3.2 | MIT OR Apache-2.0 |
| windows-implement v0.60.2 | MIT OR Apache-2.0 |
| windows-interface v0.59.3 | MIT OR Apache-2.0 |
| windows-link v0.2.1 | MIT OR Apache-2.0 |
| windows-numerics v0.3.1 | MIT OR Apache-2.0 |
| windows-result v0.4.1 | MIT OR Apache-2.0 |
| windows-strings v0.5.1 | MIT OR Apache-2.0 |
| windows-threading v0.2.1 | MIT OR Apache-2.0 |
| windows-version v0.1.7 | MIT OR Apache-2.0 |
| writeable v0.6.4 | Unicode-3.0 |
| wry v0.58.2 | Apache-2.0 OR MIT |
| yoke v0.8.4 | Unicode-3.0 |
| yoke-derive v0.8.4 | Unicode-3.0 |
| zerofrom v0.1.8 | Unicode-3.0 |
| zerofrom-derive v0.1.8 | Unicode-3.0 |
| zerotrie v0.2.5 | Unicode-3.0 |
| zerovec v0.11.9 | Unicode-3.0 |
| zerovec-derive v0.11.7 | Unicode-3.0 |
| zmij v1.0.23 | MIT |
