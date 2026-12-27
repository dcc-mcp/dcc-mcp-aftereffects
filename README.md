# DCC Buddy for After Effects

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/dcc-buddy-aftereffects-dark.svg">
    <img src="docs/assets/dcc-mcp-aftereffects.svg" alt="DCC Buddy for After Effects" width="600">
  </picture>
</p>

<!-- dcc-mcp-coverage-pointer:start -->
<!-- Generated from dcc-mcp-catalog.yml by scripts/generate_adapter_pointer.py in dcc-mcp/dcc-mcp-core. Do not edit by hand. -->
## Part of the DCC Buddy host matrix

**dcc-mcp-aftereffects** — Adobe After Effects adapter with typed project, layer, render
queue, and official DOM workflows.

It is one of **51 host adapters** in the DCC Buddy catalog. Every adapter speaks the
same MCP protocol and builds on the same core runtime contract; each one exposes the
tools its own host needs on top of that.

- [All host adapters and install metadata](https://dcc-mcp.github.io/ecosystem)
- [Host matrix on the core README](https://github.com/dcc-mcp/dcc-mcp-core#readme)
- [Showcase](https://dcc-mcp.github.io/showcase)

This block is generated from the catalog entry in
[`dcc-mcp-catalog.yml`](https://github.com/dcc-mcp/dcc-mcp-core/blob/main/dcc-mcp-catalog.yml).
Re-run the generator after changing the catalog.
<!-- dcc-mcp-coverage-pointer:end -->

## Agent workflow

AI agents can use `dccmcp` for discovery and calls; the default local
profile may call an instance directly, while gateway routing is available.
IDE users may use the MCP endpoint. Prefer typed skills and tools over raw scripts.

### Install or update the CLI

`dccmcp` is the preferred control path for shell-capable agents.
The `dcc-mcp-cli` executable remains a compatibility alias. Install the
official standalone release from the
[CLI repository](https://github.com/dcc-mcp/dcc-mcp-cli#install). If `dccmcp`
is missing, even when an older `dcc-mcp-cli` exists, ask the user before
running one of the official installers:

```bash
# Linux/macOS
curl -fL https://raw.githubusercontent.com/dcc-mcp/dcc-mcp-cli/main/scripts/install-cli.sh -o install-cli.sh && sh ./install-cli.sh

# Windows PowerShell
Invoke-WebRequest https://raw.githubusercontent.com/dcc-mcp/dcc-mcp-cli/main/scripts/install-cli.ps1 -OutFile .\install-cli.ps1 -ErrorAction Stop; if ($?) { powershell -NoProfile -ExecutionPolicy Bypass -File .\install-cli.ps1 }
```

The Windows command uses a process-scoped `-ExecutionPolicy Bypass` so it can
run when the effective policy is `Restricted`, where permitted; higher-precedence
policies may still block it.

Keep an official build current through the release manifest:

```bash
dccmcp update check
dccmcp update
```

`update` checks, downloads, and stages the latest CLI for the next launch. It
does not update a running `dcc-mcp-server`; update that server in its own
environment.

```bash
dccmcp dcc-types
dccmcp list
dccmcp search --query "<task>" --dcc-type aftereffects
# Follow the returned next_step before calling the selected tool.
dccmcp call <tool-slug> --json '{"key":"value"}'
```

`dcc-types` reports release-catalog support; `list` reports live sessions. If a
search returns a `next_step`, follow it to load a skill, describe the tool, or call it as directed. For post-task improvement,
route task calls with `--require-gateway --agent-session-id <task-id>`, then
query `dccmcp stats --range 24h --session-id <task-id>`. Direct local MCP
calls are not included in gateway statistics. Pass the bounded evidence to
the `review_skill_improvement` prompt from `dcc-mcp-skills-creator`.


## Install the adapter

MCP adapter for Adobe After Effects, built on the shared `adobepy` broker, CEP
bridge, and typed facade. Install the `dccmcp` CLI first as described under
[Install or update the CLI](#install-or-update-the-cli); the adapter wheel does
not provide it. Then install the adapter lifecycle in the Python environment
that will run the sidecar:

```bash
python -m pip install dcc-mcp-aftereffects
```

Use the standard adapter-owned lifecycle; it stages the official adobepy CEP
bridge without putting `ADOBEPY_TOKEN` in process arguments:

```bash
dcc-mcp-aftereffects install --json --dry-run --dcc-path "<host>" --python "<python>"
dcc-mcp-aftereffects install --json --yes --dcc-path "<host>" --python "<python>"
# After launching After Effects manually, bind the running process identity:
dcc-mcp-aftereffects attach --json --dry-run --dcc-path "<host>" --python "<python>"
dcc-mcp-aftereffects attach --json --yes --dcc-path "<host>" --python "<python>"
# Open or reload Window > Extensions > DCC-MCP / AdobePy Bridge, then verify:
dcc-mcp-aftereffects verify --json --dcc-path "<host>" --python "<python>"
```

Those lifecycle commands do not start the adapter server. Start the sidecar in
a separate terminal, then confirm the running instance is registered through
the CLI:

```bash
# Terminal 1: start and register the adapter server
dcc-mcp-aftereffects

# Terminal 2: verify registration
dccmcp list
```

If the lifecycle preconditions must be prepared by hand, see
[manual precondition setup](install.md#manual-precondition-setup). It still uses
the same adapter-owned, receipt-backed `install` and `verify` lifecycle and is
not an alternative installation route.

On Windows, `--dcc-path` may select a relocated `AfterFX.exe` outside the default
Adobe folder layout. It still requires a valid Adobe signature, After Effects
product metadata and the supported version; exact file and process identity
checks remain in place. Automatic discovery keeps the standard Adobe paths.
See [explicit Windows paths](install.md#explicit-windows-host-paths).

For an Internal deployment with an approved prebuilt CEP bridge, the shared
CLI can link the bridge directly into the Adobe CEP extension root:

```powershell
dccmcp install --dcc-type aftereffects `
  --plugin-source "<approved-cep-bridge-root>" `
  --adobe-debug-root "$env:APPDATA\Adobe\CEP\extensions" `
  --execute
```

The source directory must contain the bridge manifest and is selected by an
approved catalog or Internal descriptor. This path does not copy files or
require a Developer Tool, but it is only valid for a bridge that has already
been built and approved. The adapter-owned installer remains canonical for
adobepy provisioning, generated CEP bridges, receipts, upgrades, and
uninstall. Restart After Effects if it has already cached the extension, then
use `dccmcp wait-ready --dcc-type aftereffects` to verify the live bridge.

See [install.md](install.md) for supported Windows/macOS paths, the Linux
boundary, adobepy CLI provisioning, receipt-driven upgrade/uninstall, stable
exit codes, and troubleshooting. Each adapter instance uses an OS-assigned
port and registers it for CLI discovery. Connect through the stable gateway at
`http://127.0.0.1:9765/mcp`; set `DCC_MCP_AFTEREFFECTS_PORT` only when a fixed
direct endpoint is required.

Set `ADOBEPY_TOKEN` to the same non-default token used when installing the bridge.

The adapter reports ready only after the target After Effects bridge advertises
the complete typed/official-DOM contract, a real host version RPC succeeds, and
trusted runtime identity is available. adobepy 0.19.0 attests After Effects CEP
identity through the shared runtime-identity contract; the adapter still binds
that claim to the observed host process and its own receipt and fails closed on
mismatch. A packaging/SDK update alone does not claim live-host acceptance.
A broker process is stopped only when it was started by this adapter.

Find the CEP panel under **Window > Extensions**. The pinned adobepy 0.19.0
template calls it **DCC-MCP / AdobePy Bridge**; older templates may use
**adobepy Bridge**. The installed manifest determines the label.
A source change does not update this adapter's audited CLI pin or an existing
extension. Opening the panel does not establish readiness. See
[finding the panel](install.md#find-the-bridge-panel) before treating a missing
entry as a missing product feature.

When a connection or session is refused, the panel, `verify` output, and
readiness logs show the broker's public-safe rejection reason (numeric `code`,
`message`, and `data.missingFields` when present). With `adobepy 0.19.0`, a
manually launched After Effects session without `__ADOBEPY_HOST_IDENTITY`
returns `-32010` with `missingFields: host.pid, host.processStartIdentity,
host.executablePath, host.profileId` (replacing the pre-0.14.2
`adapterOwnedLaunchReceipt` wording). Run `dcc-mcp-aftereffects attach --json
--yes` (pass `--pid <pid>` if multiple matching After Effects processes are
running) to bind the live process and update the receipt atomically without
weakening fail-closed checks. This rejection output itself is observability
only: readiness stays fail-closed until the bound CEP panel loads and passes
`verify`.

## Skill groups

- `aftereffects-project`: inspect/open/save projects, list and import project
  items, create compositions, and run the motion-intro workflow.
- `aftereffects-layers`: inspect compositions, layers, effects, masks, and text;
  create text, solid, footage, null, camera, light and empty shape layers.
  Discover available and missing fonts; edit text or style without replacing words,
  transforms, keyframes, stacking order, 3D switches and parenting.
  Use `get_transform_keyframes` and `set_transform_keyframes` with exact
  composition and layer IDs for per-side interpolation, temporal ease and
  keyframe readback.
- `aftereffects-render`: inspect and control the render queue, queue
  compositions, configure render settings and output modules, and save one
  verified preview frame as PNG without using the queue. Frame export keeps the
  original pixels by default; 32 bpc SDR preview compensation is explicit and
  lossy.
- `aftereffects-advanced`: structured access to the complete official object
  model. Raw ExtendScript is an explicit destructive fallback, not the primary
  API.

Load a group before first use when progressive loading is enabled:

```bash
dccmcp load-skill aftereffects-layers --dcc-type aftereffects
dccmcp search --query "create text layer" --dcc-type aftereffects
```
