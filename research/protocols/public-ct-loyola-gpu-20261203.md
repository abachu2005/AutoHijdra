# Isolated Loyola H200 public-CT evaluation

This is a new technical-transfer run, not a replacement for the frozen Azure
CPU runs and not clinical Hijdra validation. No Azure units, environments,
frozen configs, prior attempts, or cohort inputs may be changed by this run.
The separate clean-wheel verification directory is outside this run's scope.

## Frozen contracts

Use the corrected Azure BHSD manifest (109 SAH-positive cases selected from
192 scans) and corrected Seg-CQ500 manifest (all 51 pairs), preserving order,
case identifiers, image/reference SHA-256 hashes, label maps, eligibility,
geometry/harmonization declarations, and downstream settings.

BHSD evaluates the documented SAH/IVH subtype union. Seg-CQ500 evaluates
partial-coverage transfer overlap against binary full-ICH truth: the model
covers SAH, IVH, IPH, and SDH but has no EDH output class. It is not complete
all-ICH accuracy and cannot establish SAH/IVH subtype truth or Hijdra validity.
Do not reselection-filter cases based on results.

Copy each corrected config's own pinned source tree (BHSD and Seg may use
different frozen trees). Preserve checkpoint and companion hashes, including
checkpoint SHA-256
`8ae5593ec4cca45a5797fa8c8bb6d2af09e8ee7b1b38c3dbe08a79cdbbf54c9b`.
The preparation script checks all transferred bytes and dependencies.
Only paths, run IDs/output directories, CPU-to-CUDA device, GPU visibility,
and CPU thread allocation change. Disabled TTA and one preprocessing/export
worker remain unchanged. Prior failed attempts are copied as historical
snapshots, retained separately, and never silently retried or relabeled.

## Execution

Everything is under `$HOME/autohijdra-public-freeze-20261203` with GPU-specific
subdirectories: `gpu-env`, `gpu-inputs`, `gpu-configs`, `gpu-runs`, `gpu-scratch`.
Request one H200 GPU, 8 CPUs, 64 GB RAM, four hours, account
`agermanwala_01`, QoS `tier1`, partition `gpu`; load `anaconda/25.1.1` and
`cuda/12.8.0`. Run Seg-CQ500 then BHSD sequentially in the allocation.
The frozen runner records all terminal failures and refuses automatic retries.

Before submission, verify transfer SHA-256, cohort equality, all model/source/
atlas hashes, package dependency consistency, frozen runner preflight, and
runtime file hashes. Inside Slurm, verify the same installed runtime hashes,
distribution versions, CUDA availability, and exactly one H200 before starting
any cohort. Never override Slurm's `CUDA_VISIBLE_DEVICES`.

The Azure export uses VM managed identity and block-blob streaming with bounded
memory. A distinct blob prefix is used; frozen Azure inputs are read only.
Because login-node outbound HTTPS is reset, an ephemeral domain-allowlisted
loopback CONNECT relay over SSH can stream TLS traffic without local data or
model files. Transfer authorization is read-only, time limited, never printed,
and deleted on successful download. No secrets belong in reports or logs.

## Reporting and recovery

Record exact Slurm ID/state, installed dependency versions and lock hash,
hardware evidence, transferred archive hash, run-spec hashes, denominators,
completed/failed case counts, and resource failures. Pending/running is not a
completed evaluation. Preserve every failed run; corrections require a
separate identifier/output. Never cancel or modify another user's job or any
existing environment. No public GitHub writes or commits are part of this task.

## Observed staging state, 2026-12-03 UTC

The original immutable transfer archive is 7,089,315,840 bytes. All model,
manifest, reference/image, source, and atlas hashes were checked on Azure before
publication. A second bounded gzip export is being produced under the isolated
prefix to reduce transport volume; it does not modify the frozen files.

Python 3.11 bootstrap failed dependency resolution because nnU-Net 2.8.1's
`blosc2>=3.3.2` dependency has no compatible distribution in that interpreter.
It is retained as `gpu-env-py311-failed`. The corrected `gpu-env` uses Python
3.12. CUDA PyTorch 2.7.1/cu128 is a distinct GPU runtime from frozen Azure
PyTorch 2.14.0+cpu and must be reported as such, not CPU/GPU numerical equivalence.

GPU network diagnostic Slurm job `11537` was accepted but remained pending
with `MaxGRESPerAccount`; the site Lua submission plugin changed requested
partition `gpu` to `compute`. Account tier1 has `gres/gpu=1` maximum per account.
Existing job `11536` already holds `gres/gpu:1`; it was left untouched.
Only our diagnostic job `11537` was cancelled after recording that blocker.
No cohort inference job has been submitted or reported as completed.

At 06:00 UTC, account GPU use rolled over to another existing job, `11538`
(`p4c-rg-b063ee25a77a477f`, compute/cn1). It too was left untouched.
Corrected isolated interpreter creation succeeded: Python 3.12.16.
The 937-member immutable archive SHA-256 is
`154e70c1de767918a61b21602f03eacc3fb53eb27335aaa57a5027d8deb5c5de`.
Valkyrie transfer and CUDA package installation are still incomplete; runtime
lock, full frozen-runner preflight, and case metrics have not yet been produced.

## Recovery at 06:05 UTC

The compressed immutable export is complete: 3,715,843,117 bytes. Recovery
streams it into `gpu-inputs.tar.gz`, checking each range across SSH and then
the complete receipt SHA-256 before writing `gpu-transfer-completed.json`.
The old sparse partial is preserved as `gpu-inputs-raw-partial-20261203.tar`,
not used as input, with SHA-256
`086aad10ed5ba2d28530509e514956cdfa59fcceddfe9c2e7a77afe0e2b838a0`
(7,089,315,840 logical bytes, 570,429,440 allocated bytes).

The CPU agent's existing loopback relay on port 18084 is reused read only.
GPU installation uses its own SSH reverse port 18089, explicit public indices,
`PIP_CONFIG_FILE=/dev/null`, and exact `torch==2.7.1+cu128` /
`torchvision==0.22.1+cu128` constraints so subsequent dependency installation
cannot silently replace the CUDA build. Pip temporary data lives only under
the remote `gpu-scratch/pip-tmp` directory.

Recovery transfer PID 44647 and installer/tunnel PID 47800 were launched in
detached sessions and verified with parent PID 1. Their local logs are
`[local-path]` and
`[local-path]`; remote bootstrap progress is in
`gpu-bootstrap-20261203.log`. The bootstrap waits for transfer verification,
then prepares contracts, runs the frozen preflight, locks the runtime, and
submits the four-hour one-GPU job. Existing GPU use is not a reason to cancel
other jobs: submit legitimately and report the resulting pending state.

## Verified recovery at 21:36 UTC

The earlier detached transfer and installer processes did not survive. Only
the bootstrap wait loop was alive; its repeated messages were not evidence
of progress. The compressed archive had three sparse ranges missing. Recovery
streamed 91,964,461 bytes directly to Valkyrie and verified the full archive
SHA-256 `2e3ecc05c4e22278c0d0882ff818101642ad0281598f6f3f2b216e0332d855a5`.
Preparation then passed all 937 file hashes and both frozen cohorts without
reselection or modification of Azure inputs.

The missing local pip report was regenerated using metadata only. Cross-platform
pip resolution on macOS omits PyTorch's Linux-only CUDA dependencies; the
recovery report explicitly includes the fourteen NVIDIA distributions and
Triton 3.3.1 required by torch 2.7.1's own metadata. Existing remote wheels
are hash-verified before being skipped; missing wheels stream over multiplexed
SSH without local wheel, pixel, or checkpoint files. Offline pip installation,
preflight, runtime locking, and Slurm submission remain required before any
claim of an executing or completed evaluation.

## Submitted at 22:41 UTC

All 101 recovery-report wheels passed their published full-file SHA-256 checks.
Offline installation passed, both frozen runner/backend preflights passed, and
`pip check` reported no broken requirements. The runtime lock contains 26,419
files; its SHA-256 is
`39c5e709a33a18f227525c20bbad1a2cfc79fb50dd985ab0f7a235f7d534d495`.
Seg-CQ500 run-spec SHA-256 is
`b24a8bc4d74f02b56b90e330f25dd5c8360c4b2f5189e31c3e50f115ed025298`;
BHSD run-spec SHA-256 is
`410ed9cfc00b01054fec28716d0fe47303631cddf19be02d568d3d9901af6702`.

Slurm job `11625` was submitted once with the specified resources. Its observed
state is `PENDING (MaxGRESPerAccount)` on remapped partition `compute`.
Existing job `11544` holds the account's single GPU; it and every other job
remain untouched. Slurm supplies no estimated start time. No inference metrics
or H200 execution verification exist while this job is pending.
`monitor-public-gpu.py` records queue/accounting changes and eventual summary
JSONs under the isolated root; it never submits, cancels, or retries a case.
