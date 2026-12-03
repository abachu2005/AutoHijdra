# AutoHijdra Azure research environment

This environment keeps public CT archives, model weights, extracted datasets,
inference caches, and Linux benchmarks off the development laptop. It is
separate from every other research project.

## Cost and resource envelope

- Initial authorized ceiling: **US$25**
- Region: East US
- CPU VM: `Standard_D4as_v7` (4 vCPU, 16 GiB), approximately US$0.182/hour when
  allocated at the price checked on 2026-09-28
- GPU: not provisioned; subscription GPU-family quota was zero at preflight
- Work disk: 128 GiB Standard SSD
- Blob storage: Standard LRS, private containers
- Nightly VM deallocation: 05:00 UTC

Azure budgets and tags are accounting aids, not hard spending caps. The worker
must be deallocated after each run. Disks, storage, and networking can remain
billable while the VM is deallocated.

## Isolation

The resources in `p3b-idr-study` are explicitly out of scope. AutoHijdra uses:

- Resource group: `autohijdra-research`
- Storage account: `autohijdra51cac1f2`
- VM: `autohijdra-worker`
- Work disk: `autohijdra-workdisk`
- VNet/NSG/NIC names prefixed with `autohijdra-`

The Bicep template creates fresh resources and does not clone disks, snapshots,
data, identities, or secrets from P3B.

## Storage layout

- `raw`: immutable source archives and checksums
- `artifacts`: manifests, extracted metadata, masks, benchmarks, and durable
  checkpoints
- Attached work disk: disposable extraction, virtual environments, model
  weights, caches, registration intermediates, and scratch space

The only durable copy of a result must never live solely on temporary VM
storage. Upload checksummed results to `artifacts` before deallocation.

## Deployment

The deployment is intentionally explicit and requires an existing SSH public
key. It creates billable resources and must only be run within the authorized
ceiling.

```bash
AUTOHIJDRA_SSH_PUBLIC_KEY_FILE="$HOME/.ssh/id_ed25519.pub" \
  bash infra/azure/deploy.sh
```

Validate infrastructure without creating it:

```bash
az bicep build --file infra/azure/main.bicep
az deployment group what-if \
  --resource-group autohijdra-research \
  --template-file infra/azure/main.bicep \
  --parameters storageAccountName=autohijdra51cac1f2 \
               sshPublicKey="$(cat "$HOME/.ssh/id_ed25519.pub")"
```

## Operations

Start only for a bounded job:

```bash
az vm start -g autohijdra-research -n autohijdra-worker
```

Run bootstrap or jobs through Azure Run Command because no inbound network rule
is opened by default:

```bash
az vm run-command invoke \
  -g autohijdra-research -n autohijdra-worker \
  --command-id RunShellScript --scripts @infra/azure/worker-bootstrap.sh
```

Always upload durable artifacts and deallocate:

```bash
az vm deallocate -g autohijdra-research -n autohijdra-worker
az vm get-instance-view -g autohijdra-research -n autohijdra-worker \
  --query instanceView.statuses[?starts_with(code,'PowerState/')].displayStatus
```

## Data policy

Only permitted public research data may be downloaded by default. Restricted,
institutional, or identifiable data requires separate data-use, privacy,
security, and institutional authorization. Containers are non-public and shared
key access is disabled. The VM managed identity has project-scoped Blob access.

The distributed AutoHijdra desktop application does not depend on Azure and must
not upload patient data automatically.
