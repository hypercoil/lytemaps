# `tools/deposit/vendor` — vendored authoritative metadata

Dev-only inputs to the provenance generator (`corpus.gen_annotation_provenance`).
**Not shipped in the wheel.** Bibliographic metadata only — no corpus bytes.

| File | Source | Purpose |
| --- | --- | --- |
| `neuromaps_meta.json` | [`netneurolab/neuromaps`](https://github.com/netneurolab/neuromaps) `neuromaps/datasets/data/meta.json` @ `main` | per-annotation-source citations, demographics, licence, full description |
| `neuromaps.bib` | same repo, `neuromaps/datasets/data/neuromaps.bib` @ `main` | structured author lists keyed by bibkey |

These are the canonical citation records neuromaps publishes for exactly this
attribution purpose. The generator *derives* each `provenance/<source>.json`
from them (Authors from the bib, References/Demographics/Licence from the
meta) — nothing is hand-authored or invented. Refresh by re-fetching the two
files from the URLs above and re-running the generator.

neuromaps is distributed under the BSD-3-Clause licence; its bibliographic
metadata is reproduced here to credit the original dataset authors.
