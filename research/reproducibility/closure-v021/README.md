# Historical closure provenance (v0.2.1)
These are pixel-free derivatives of historical v2/v0.1.1 worker records,
not new inference runs. Frozen v2 files are not changed.

From the public source root:

    python -m research.tools.rebuild_public_evidence rebuild --output rebuilt-closure

To compare the frozen processing source against a separately extracted v0.2.0
public source release:

    python -m research.tools.rebuild_public_evidence verify-source --release-source V020_SOURCE

The frozen registry is retained in its original serialization; its parsed JSON
is compared with the public v0.2.0 registry without claiming byte equality.
The numerical summary, per-case transitions and acceptance decisions rebuild
from inputs.json, not the stored rebuilt outputs. Registration tables rebuild
from registration_inputs.json and the recovered, original-byte summarizer.
Only fourteen atlas centroid coordinates are supplied, not atlas pixels.
NumPy is required for registration percentile/landmark calculations.
Registration reconstruction is deterministic within one runtime. Across
NumPy versions and platforms, floating-point values are compared with
`1e-12` absolute/relative tolerance; structural fields, case IDs, counts,
hashes and acceptance decisions must match exactly. Original stored bytes
and their digests remain unchanged.
Hashes of original archives, records, gzip registration inputs and summarizer
are retained in provenance.json. normalized_members_sha256 separately hashes
published derivatives. Those bytes are not claimed identical to worker bytes.
The three upstream Rio cohort/prediction inputs are recorded separately in
frozen_source_maps.json: their hash linkage is retained, but their original
inputs and model predictions are not published. This is a summary/decision
rebuild, not independent reconstruction of the historical Swin inference.
Cohorts are never pooled; no clinical grading accuracy is established.
