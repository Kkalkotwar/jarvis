# Vendored libraries

The pages JARVIS builds (`skills/ui_builder.py`) inline these from disk
instead of loading them from a CDN. JARVIS's windows run in private mode, so
a CDN copy would be downloaded again for every page (three.js alone is
600 KB, ~0.7 s from cdnjs here). This way pages also work offline. Only the
libraries a page actually uses are inlined.

Each file was downloaded on 10 Dec 2026 from two independent CDNs, which
returned identical bytes.

| File | Version | Source | Licence | SHA-256 |
|---|---|---|---|---|
| `three.min.js` | three.js r128 | cdnjs `three.js/r128/three.min.js` = jsdelivr `three@0.128.0/build/three.min.js` | MIT | `9274bbcec8d96168626c732b5d31c775aa8cfb7eaa0599bec0c175908a2c1ce2` |
| `OrbitControls.js` | three.js r128 | jsdelivr = unpkg `three@0.128.0/examples/js/controls/OrbitControls.js` | MIT | `02bb4ade710f3e607329e37a21f098bc3ac70eb6e33daf8a65e79f4db785e7b2` |
| `leaflet.js` | Leaflet 1.9.4 | jsdelivr = unpkg `leaflet@1.9.4/dist/leaflet.js` | BSD-2-Clause | `db49d009c841f5ca34a888c96511ae936fd9f5533e90d8b2c4d57596f4e5641a` |
| `leaflet.css` | Leaflet 1.9.4 | jsdelivr = unpkg `leaflet@1.9.4/dist/leaflet.css` | BSD-2-Clause | `a7837102824184820dfa198d1ebcd109ff6d0ff9a2672a074b9a1b4d147d04c6` |
| `chart.umd.js` | Chart.js 4.4.1 | jsdelivr = unpkg `chart.js@4.4.1/dist/chart.umd.js` | MIT | `74401d738dd3e03ee5dfb3b6841210fe2c4ead8a960c4011ca4ba0b78a9fd8f3` |

three.js r128 is the last line whose classic (non-module) builds include
`examples/js` (OrbitControls as `THREE.OrbitControls`), and it's the
version models know best. cdnjs re-minifies Leaflet and Chart.js, so those
come from the npm packages as published.
