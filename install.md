# Install dcc-mcp-aftereffects

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/dcc-buddy-aftereffects-icon-dark.svg">
  <img align="right" src="docs/assets/dcc-buddy-aftereffects-icon.svg" width="32" height="32" alt="">
</picture>

This runbook installs, verifies, upgrades, and removes the DCC Buddy adapter for
Adobe After Effects. Agents should read the
[raw file](https://raw.githubusercontent.com/dcc-mcp/dcc-mcp-aftereffects/main/install.md)
before changing an installation.

The Core catalog `instructions_url` and pinned install block are tracked outside
this repository. Until that catalog change lands, use this adapter-owned entry
point and do not claim catalog installation is complete.

## Requirements

- **After Effects:** 2024 / 24.0 or newer on Windows or macOS.
  Preflight verifies Adobe product metadata and the platform code signature;
  a renamed executable or copied unsigned bundle is rejected.
- **Python:** 3.9 or newer for the adapter sidecar; this is not After Effects'
  embedded ExtendScript runtime.
- **dcc-mcp-core:** `>=0.22.2,<1.0.0` in the selected Python environment.
- **adobepy:** Python SDK 0.23.0 plus the matching audited `adobepy` CLI binary.
- **Authentication:** one non-empty `ADOBEPY_TOKEN` shared by the broker and
  CEP bridge.
- **Permissions:** write access to the current user's CEP extension and
  DCC Buddy state directories.

The PyPI `adobepy` wheel contains the Python SDK, not the Rust CLI. On Windows,
use the official `adobepy-v0.23.0` release asset
`adobepy-0.23.0-windows-x64.zip`. The adapter pins its published archive SHA-256
`fd89d2e7dfd7290f07a29a3022f690f70ccd0f67a35a87dd1beb70b1f9f80004`
and the extracted `bin/adobepy.exe` SHA-256
`c6a34aa215a49d523b5e599b2747ced4466918bd923c4c8b470e41dfd463a8bb`.
Set `ADOBEPY_CLI` to that executable. An optional `ADOBEPY_CLI_SHA256` must equal
the pinned executable digest; it cannot introduce a new trust root. The
package-owned digest map binds the selected versioned asset, bounded manifest,
and CLI bytes to fixed SHA-256, byte size, and layout. Remediation verifies each
bound value and fails closed after download before installing mismatched bytes.
The installer runs from the verified CLI directory and checks the staged
CEP manifest against the Windows archive before committing. Only the generated
`adobepy.config.js` is excluded from that release digest. The install receipt
covers the entire extension, including that configuration. No macOS CLI release is currently
allowlisted, so install and upgrade there fail closed with exit `20`; the adapter
never copies an unverified bridge.

Keep the token in the process environment. The adapter passes it to the
supported CLI through `ADOBEPY_TOKEN`; it never places the token in command
arguments, reports, logs, receipts, or PR text.

## Internal prebuilt bridge link

An Internal workstation image may provide an already-built and approved CEP
bridge. In that case the shared Core CLI can create an idempotent directory
link without copying the bridge or using a Developer Tool:

Install `dccmcp` separately using the [CLI instructions](README.md#install-or-update-the-cli);
the adapter wheel does not provide it.

```powershell
dccmcp install --dcc-type aftereffects `
  --plugin-source <cep-bridge-root> `
  --adobe-debug-root "$env:APPDATA\Adobe\CEP\extensions" `
  --execute
```

The source must be the bridge root and contain its manifest. An approved
catalog or Internal descriptor supplies the product, extension type, plugin ID,
and source mapping; the public adapter package does not claim to contain a
static `aftereffects_cep` source tree. Use `DCC_MCP_PLUGIN_SOURCE` and
`DCC_MCP_ADOBE_DEBUG_ROOT` for stable workstation profiles. A filesystem link
does not prove that After Effects loaded the extension, so run the adapter
verification and `dccmcp wait-ready --dcc-type aftereffects` afterward.
The adapter-owned lifecycle below remains the production path for generated
bridges, trust checks, receipts, upgrades, and uninstall.

## Supported versions

Current adapter release: **0.13.0** <!-- x-release-please-version -->

| Adapter | dcc-mcp-core | After Effects | Python | Platform |
|---|---|---|---|---|
| Current release | >=0.22.2,<1.0.0 | >=24.0 | >=3.9 | Windows 10/11 x64 |
| Current release | >=0.22.2,<1.0.0 | >=24.0 | >=3.9 | macOS discovery only; no allowlisted CLI release yet |
| Current release | >=0.22.2,<1.0.0 | unavailable | >=3.9 | Linux package development only; no host install |

Default host and profile paths are:

- Windows host: `C:\Program Files\Adobe\Adobe After Effects 2024\Support Files\AfterFX.exe`
- Windows CEP root: `%APPDATA%\Adobe\CEP\extensions`
- macOS host: `/Applications/Adobe After Effects 2024/Adobe After Effects 2024.app`
- macOS CEP root: `~/Library/Application Support/Adobe/CEP/extensions`

### Explicit Windows host paths

`--dcc-path` can select an existing `AfterFX.exe` in a custom location such as
`C:\Studio\AppCache\AfterEffects\bin\AfterFX.exe`. With this explicit selection,
the parent directories need not be named `Support Files` and
`Adobe After Effects 20xx`. Automatic discovery still searches and validates
the standard Adobe layout; macOS application-bundle rules are unchanged.

The file must remain a physical native executable named `AfterFX.exe`, with no
link/reparse boundary, a valid Adobe signature, matching After Effects product
and original-filename metadata, and version 24.0+. The version comes from
verified product metadata rather than the folder name. A supplied path is a
selection, not a new trust root; there is no unsigned or skip-signature mode.

The preflight binds exact host and trusted OS signature-helper bytes and
physical identities, then immediately rechecks them. Verification still binds
the selected executable, PID/start identity, broker and receipted CEP module.
File replacement, redirection or a foreign process fails closed. Existing
receipt fields and schema are unchanged. Signature validation is product and
integrity evidence, not an Adobe activation or licensing check.

On Windows, the signature query uses the verified system PowerShell helper and
its own system-module directory in the child process. This avoids inherited
PowerShell Core module paths and shadow modules. Parent/system environment,
execution policy and signature requirements are not changed.

The adapter owns only the `dcc-mcp-aftereffects` child under that CEP root and
its receipt. Unsupported hosts, interpreters, and profiles fail preflight
before any directory is changed.

## Agent quick path

Install the official `dccmcp` CLI first using the
[CLI instructions](README.md#install-or-update-the-cli); the adapter wheel does
not provide it and `dcc-mcp-cli` remains a compatibility alias. Set the secret
and supported CLI in the operator environment without printing the secret.
Then inspect the non-mutating plan:

```text
dcc-mcp-aftereffects install --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json --dry-run
```

Review the host, interpreter, extension path, receipt path, current state
(`fresh`, `installed`, or `partial`), ordered steps, and every `next_steps`
entry. Execute only after the plan is correct:

```text
dcc-mcp-aftereffects install --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json --yes
dcc-mcp-aftereffects status --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json
dcc-mcp-aftereffects attach --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json --yes
dcc-mcp-aftereffects verify --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json
```

All lifecycle verbs accept the uniform flags `--json`, `--yes`, `--dry-run`,
`--dcc-path`, and `--python`. `attach` and `upgrade` also accept `--pid <pid>` to select one
running After Effects process explicitly when multiple matching instances exist. Stable exits are:

| Exit | Meaning |
|---:|---|
| 0 | plan or operation completed successfully |
| 10 | host, profile, interpreter, version, authentication, or receipt preflight failed |
| 20 | a supported external adobepy CLI is unavailable |
| 30 | staged install, receipt commit, rollback, or uninstall failed |
| 40 | import or typed verify-to-usable probe failed |
| 50 | After Effects must release/reload a locked or newly installed CEP extension |

## Manual precondition setup

The CLI-driven, receipt-backed lifecycle above is the standard path. This
section is for operators who need to prepare its preconditions by hand; it is
not an alternative installation route. Steps 4 and 5 still run the same
adapter-owned `install` lifecycle and keep its receipt, staging, rollback and
verification guarantees.

1. Install the adapter wheel in the Python environment that will run the
   sidecar: `python -m pip install --upgrade dcc-mcp-aftereffects`.
2. Obtain the official adobepy CLI for the intended platform from an approved,
   versioned release and verify its published checksum. Do not scrape a
   mutable “latest” page.
3. Verify the archive checksum above, extract it without changing its bundle
   layout, and set `ADOBEPY_CLI` to `bin/adobepy.exe`. Set `ADOBEPY_TOKEN` to the
   broker token and optionally set the loopback-only `ADOBEPY_BROKER_URL` /
   bounded `ADOBEPY_TARGET`.
4. Run the JSON dry-run from **Agent quick path** with the exact host and
   Python paths.
5. Execute with `--yes`. The adapter asks the official adobepy CLI to assemble
   the CEP extension in a sibling staging directory, validates its typed JSON
   result, atomically swaps the adapter-owned directory, and writes a receipt.
6. If exit `50` returns ordered `next_steps[].command` values, save work, launch
   the exact signed After Effects product, then run the exact context-preserving
   `verify` command. The installer never drives the UI, kills the host, or uses a
   broad scripting fallback.
7. Run the verification sequence below. If the official runtime cannot expose
   exact PID/start/executable/profile/CEP-module identity, verification fails
   closed instead of treating a broker socket or manual UI claim as readiness.

The official CEP layout is `CSXS/manifest.xml`. The adapter consumes adobepy
0.23.0's validated typed runtime identity and uses canonical OS process-start
tokens. AdobePy 0.19.0+ attests After Effects CEP sessions through the shared
typed runtime-identity contract (upstream fix #107); older 0.12.0 builds
rejected the same claim as `ERROR_IDENTITY_UNAVAILABLE`. This adapter binds the
attestation to the independently observed host process and its receipted CEP
module, and still fails closed on any mismatch. CI verifies SDK compatibility
with synthetic broker responses, not a licensed live host.

An existing target without a matching receipt is `partial`; install and upgrade
preserve it and fail closed instead of guessing ownership. Upgrade keeps the old
directory until the new staged payload, receipt, and live verification all pass.
A commit or verification failure restores the exact prior directory and receipt.
No delete-then-copy update is used.

## Verify

### Attach a manually launched After Effects session

`adobepy install-bridge` does not own a running host process, so the generated
`adobepy.config.js` omits `globalThis.__ADOBEPY_HOST_IDENTITY`. Launching After
Effects manually and opening the CEP panel therefore stays fail-closed
(`booting` / `ready: false`) with JSON-RPC `-32010` and `missingFields:
host.pid, host.processStartIdentity, host.executablePath, host.profileId`. Do
not edit `adobepy.config.js` by hand: the install receipt hashes it, so an
untracked edit breaks `receipt_files_match` and fails readiness checks.

Use the adapter-owned `attach` verb instead:

1. Launch the signed After Effects executable matching the receipt (for example
   the command reported by `launch_host_command`, which only launches the
   executable and does not itself inject host identity).
2. Preview the binding without modifying disk:
   `dcc-mcp-aftereffects attach --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json --dry-run`
   (add `--pid <pid>` if more than one matching After Effects process is
   running).
3. Apply the binding:
   `dcc-mcp-aftereffects attach --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json --yes`
   This double-observes the process PID, start token, and executable path,
   derives a privacy-safe `profileId`, idempotently writes the
   `__ADOBEPY_HOST_IDENTITY` block into the receipt-owned `adobepy.config.js`
   without altering or echoing `ADOBEPY_TOKEN`, and updates the receipt manifest
   digest atomically (rolling back `adobepy.config.js` if the receipt write
   fails). `ADOBEPY_TOKEN` is not required for `attach`; `ADOBEPY_CLI` is still
   required so receipt ownership can be verified.
4. Open or reload **Window > Extensions > DCC-MCP / AdobePy Bridge** inside
   that After Effects instance so CEP loads the updated `adobepy.config.js`.
5. Run `dcc-mcp-aftereffects verify --json` (and `dccmcp wait-ready`).

Restarting After Effects invalidates the previously bound PID and process-start
identity, so readiness intentionally fails closed until you re-run `attach
--yes` and reload the CEP panel.

### Find the bridge panel

After Effects exposes CEP panels through **Window > Extensions**. Look for
**DCC-MCP / AdobePy Bridge** with this adapter's pinned adobepy 0.23.0
template. An older template may label it **adobepy Bridge**; inspect the installed
`CSXS/manifest.xml` instead of assuming a version from its label. This is an
extension entry, not a custom top-level DCC Buddy menu.

For a missing entry, distinguish an unloaded/uninstalled extension, unsupported
host version, cached older payload or duplicate bundle ID, and a reported
load/signing error. A directory on disk or UI tool's `input_failed` alone does
not establish which state applies. Preserve the actual report. Do not enable
unsigned loading, alter receipted files or create another copy as a shortcut.
The approved lifecycle must restage and receipt any new payload; SDK source UI
work does not change this adapter's audited SDK/CLI pin.

Panel visibility is separate from typed identity/connection verification below.
See Adobe's [CEP panel menu contract](https://github.com/Adobe-CEP/CEP-Resources/blob/master/UXP-Migration-Guide/README.md#plugin-types).

```text
dcc-mcp-aftereffects verify --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json
dccmcp wait-ready --dcc-type aftereffects --require host_execution_bridge --require main_thread_executor
dccmcp search --query "After Effects project ping" --dcc-type aftereffects
```

Verification validates the complete typed file/directory/link receipt closure,
distribution-owned `adobe`, Core, and adapter modules, the canonical Core schema,
and the complete CEP capability contract. It then binds the typed RPC to the
selected signed AfterFX product, PID/start identity, instance/profile, broker,
target, and receipted CEP module origin. Only then is `verify.directly_usable`
true. A broker socket alone is not readiness.

Bootstrap/startup failures are captured as a bounded, redacted JSON diagnostic
under the adapter state directory. It records stage, error type, timestamp, and
message but never the token.

## Upgrade

Keep the same Python and host paths. Upgrade the wheel and point `ADOBEPY_CLI`
at the matching 0.23.0 bundle. Coordinate any shared broker restart with other
clients first. Verification requires that exact broker executable and version.
The 0.12.0, 0.14.2, 0.18.0, and 0.19.0 pins remain available to validate prior
receipts during migration. Preview the plan before applying it:

```text
python -m pip install --upgrade dcc-mcp-aftereffects
dcc-mcp-aftereffects upgrade --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json --dry-run
dcc-mcp-aftereffects upgrade --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json --yes
dcc-mcp-aftereffects verify --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json
```

For a live upgrade, close the old panel, keep the selected After Effects
process running and start the matching 0.23.0 broker. Add `--pid <pid>` to both
upgrade commands. Preview checks that process. Apply binds the staged config to
its observed identity and the final CEP profile. When prompted on stderr, open
AdobePy Bridge in that process. The transaction waits up to 15 minutes for a new
connection on the same broker before verifying the selected host. A stale page,
a mismatched identity or a timeout cannot finalize the upgrade. Without `--pid`
the existing immediate verification behavior is unchanged.

Upgrade requires the existing adapter receipt. It stages before swapping and
retains the previous extension and receipt until live verification succeeds.
Stage, commit, receipt, or live verify failure restores the exact prior install.
Exit `50` means After Effects owns a file lock or must reload the newly installed
extension; follow only the ordered returned commands.

## Uninstall

Inspect the receipt-driven plan, then remove only the adapter-owned extension:

```text
dcc-mcp-aftereffects uninstall --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json --dry-run
dcc-mcp-aftereffects uninstall --dcc-path "<absolute After Effects path>" --python "<adapter python>" --json --yes
python -m pip uninstall dcc-mcp-aftereffects
```

Uninstall consumes the receipt and refuses to delete an unreceipted or
mismatched directory. It keeps a validated recovery snapshot through receipt
removal and restores the install on failure. Repeating uninstall after success
is a schema-valid no-op. After Effects projects, Adobe preferences, other CEP
extensions, the broker, and adobepy remain operator-owned.

## Troubleshooting

| Result | Diagnosis | Action |
|---|---|---|
| Exit 10, `host` | host not found or wrong `--dcc-path` | Pass the exact `AfterFX.exe` or `.app` from the table. |
| Exit 10, `python` / `core` | wrong sidecar interpreter or old Core | Install the wheel/Core in that interpreter and pass it with `--python`. |
| Exit 10, `authentication` | `ADOBEPY_TOKEN` is missing | Set it in the installer/broker environment without echoing it. |
| Exit 10, `receipt` | partial or mismatched install | Run `status`, inspect ownership, and preserve unreceipted content; do not retry a destructive repair. |
| Exit 20, `acquire` | supported adobepy CLI not found | Download the exact Windows asset above, verify its published archive checksum, extract it, and set `ADOBEPY_CLI`. |
| Exit 30, `install` / `rollback` | staging, commit, or rollback failed | Preserve the redacted report and retry only after fixing permissions/disk space. |
| Exit 40, `import` | target environment cannot import both packages | Repair that exact Python environment. |
| Exit 40, `readiness` | CEP bridge is not loaded or typed RPC failed | Start the intended project, follow Adobe's CEP development workflow if required, and rerun verify. |
| Exit 50 | host reload or real file lock | Save work, close/restart only the reported After Effects instance, then repeat. |

On a refused connection or session, `verify` and the Bridge panel show the
broker's public-safe rejection reason (numeric `code`, `message`, and
`data.missingFields` when present). On `adobepy 0.23.0`, a missing
`__ADOBEPY_HOST_IDENTITY` launch context returns `-32010` with
`missingFields: host.pid, host.processStartIdentity, host.executablePath,
host.profileId` (replacing the older pre-0.14.2 `adapterOwnedLaunchReceipt`
wording). Use `attach --yes` and reload the CEP panel before running `verify`.
Showing the rejection is observability only; readiness remains fail-closed.

For shared runtime diagnosis, keep the redacted failure report and run
`dccmcp doctor` and `dccmcp list`.
