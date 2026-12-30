# hermes-antigravity-acp

> **Language:** **English** · [Bahasa Indonesia](README.id.md)

[![Release](https://img.shields.io/github/v/release/PannProjects/hermes-antigravity-acp)](https://github.com/PannProjects/hermes-antigravity-acp/releases/latest)
[![CI](https://img.shields.io/github/actions/workflow/status/PannProjects/hermes-antigravity-acp/ci.yml?label=CI)](https://github.com/PannProjects/hermes-antigravity-acp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Use Google's **official Antigravity ACP server** as a model provider for
[Hermes Agent](https://github.com/NousResearch/hermes-agent) over standard ACP v1
JSON-RPC (stdio) — no Hermes Core patch, TUI scraping, or custom OAuth required.

[Quick Start](#5-minute-quick-start) · [Sign In](#2-sign-in) · [Changelog](#changelog) · [Configuration](#configuration) · [Docs](#documentation)

- **Hermes-owned tools (Parked-MCP default):** native execution is not auto-approved; MCP tool calls park until Hermes executes and returns them.
- **Live model & effort discovery:** reads available models and thinking-effort levels straight from the official server (no hardcoded fallback list).
- **Next-prompt suggestions:** powers Hermes follow-up prompt suggestions directly over Antigravity ACP.
- **Isolated home by default:** keeps vendor `.gemini` state separate from your regular user home directory.
- **Cross-platform standalone installer:** SHA-256 verified downloads from `dl.google.com`, explicit lifecycle (`install`/`update`/`status`/`verify`/`delete`), no self-update.

![How Hermes connects to the official Antigravity ACP server](docs/images/how-it-works.svg)

---

## 5-minute Quick Start

**Requirements:** Hermes Agent `>=0.21.6` (stable baseline `v1.0.0`), Python 3, Git, and Linux (`x86_64`/`aarch64`), macOS (`arm64`), or Windows (`x64`/`arm64`). No Docker, `sudo`, account mux, or Hermes fork needed.

### 1. Clone and install

**Linux / macOS:**

```bash
git clone https://github.com/PannProjects/hermes-antigravity-acp.git
# Or pin the v0.13.6 release tag:
# git clone --branch v0.13.6 https://github.com/PannProjects/hermes-antigravity-acp.git
cd hermes-antigravity-acp

python3 scripts/install_acp.py install
python3 scripts/install_acp.py status
python3 scripts/install_acp.py verify
```

**Windows:** clone the repo and run [`install-windows.cmd`](install-windows.cmd) (double-click or Command Prompt).

Useful install flags: `--hermes-home /path/to/.hermes` · `--all-profiles` · `--runtime standalone` (opt out of unified CLI `1.5.32` and use standalone server `1.5.2`).

### 2. Sign in

Read [Terms & Authentication Boundary](#important-personal-antigravity-oauth-and-third-party-harnesses) before signing in.

**Linux / macOS:**

```bash
python3 ~/.hermes/plugins/model-providers/antigravity-acp/login.py
```

**Windows:**

```cmd
py -3 "%LOCALAPPDATA%\hermes\plugins\model-providers\antigravity-acp\login.py"
```

The login driver runs the official CLI paste-code sign-in inside the isolated home, then fetches your account's live models and thinking-effort levels (`--no-fetch-models` to skip). Re-run `login.py` anytime to switch accounts.

### 3. Select in Hermes

Start or reload Hermes, open `hermes model`, and choose **Antigravity ACP** (`antigravity-acp`).

### 4. Update or uninstall later

```bash
python3 scripts/install_acp.py update
python3 scripts/install_acp.py delete
```

<details>
<summary>Verification scope, plugin validation & boundary notes</summary>

Optional Hermes plugin admission validation from the checkout:

```bash
hermes plugins validate hermes-plugin/antigravity-acp --install-deps
```

- **What is verified:** the hosted clean-room runs the install and handshake route (see [historical evidence](docs/official-server-1.4.4-clean-room-e2e-2026-11-07.md)). There is no published end-to-end authentication or inference result for v0.13.6.
- **Harness behavior (observable, ours):** `verify` requires no credentials, its own code reads no credential stores, and the probe sends one unauthenticated `initialize` with no auth method, no prompt, and no credential material.
- **Vendor behavior (not observed, no claim):** `verify` starts Google's proprietary server with the caller's environment and no filesystem sandbox, so what that binary reads or writes under your account is not observable from this repository — it is neither claimed nor excluded here (see [docs/data-and-permissions.md](docs/data-and-permissions.md)).

</details>

---

## Changelog

Full release notes: [CHANGELOG.md](CHANGELOG.md).

### Unreleased (Fork)

- **2026-12-30 — Hermes next-prompt suggestions:** Enabled Hermes follow-up prompt predictions over Antigravity ACP (`parked/_plugin_entry.py`, `parked/client.py`).
- **2026-12-21 — Account switching & live discovery:** Added `login.py` account switch flow with post-login live model/thinking-effort discovery (`--no-fetch-models`), auth-epoch cache invalidation, and default `antigravity-acp-cli` preference.
- **2026-12-21 — Bilingual README & CLI `1.5.32` doc sync:** Added [README.id.md](README.id.md), simplified README layout with changelog, and synced stale `1.5.29` CLI references to `1.5.32`.

### Recent Tagged Releases

| Version | Date | Highlights |
|---|---|---|
| `v0.13.6` | 2026-12-20 | Active-profile-bound `usage --json` reads; hidden TTY `getpass` paste-code input (`#264`). |
| `v0.13.5` | 2026-12-20 | Rebased Parked usage fallback from occupancy anchors (`#259`); held-call prefix-drift replay (`#260`). |
| `v0.13.4` | 2026-12-19 | Stopped teardown races masking auth/quota errors (`#255`); Parked inline audio (`#249`); Replay video cleanup (`#251`). |
| `v0.13.3` | 2026-12-18 | Multimodal media contract docs (`#245`); versionless launcher resolution in mux (`#246`); zero-tool routing note (`#244`). |
| `v0.13.2` | 2026-12-17 | Classified unified-CLI in-band `"Individual quota reached."` digests for cooldown/failover (`#242`). |
| `v0.13.1` | 2026-12-17 | Bumped pinned unified CLI to `1.5.32` (`#236`); synced Hermes namespace snapshot (`#239`). |
| `v0.13.0` | 2026-12-16 | Unified Antigravity CLI became default runtime (standalone `1.5.2` opt-out); live thought streaming, occupancy anchor (`#219`), `/usage` hooks (`#220`). |

---

## Status at a glance

| Topic | Status |
|---|---|
| Current release | [v0.13.6](https://github.com/rhgo1749/hermes-antigravity-acp/releases/tag/v0.13.6) — default unified CLI `1.5.32`; opt-out standalone ACP server `1.5.2` |
| Hermes | `>=0.21.6` CI-proven floor (stable baseline `v1.0.0`) |
| OS evidence | Ubuntu 24.04 x86_64 dedicated-UID clean room; Linux aarch64, macOS arm64, Windows x64/arm64 native hosted-CI lifecycle evidence |
| Catalog | Listed for Linux, macOS, and Windows at `0.12.3` ([official entry](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/antigravity-acp-provider.yaml)) |
| Download | Explicit install only, HTTPS from `dl.google.com`, publisher SHA-256 verified before extraction; no self-update or redistribution |
| Validation & usage | Credential-free CI does not validate authentication or real inference (an earlier supervised canary returned a response; no published end-to-end authentication or inference result for this release). Both engines return only an adapter-local estimate in `completion.usage`; `/quota` is unavailable (active-profile `usage --json` hook only). |

---

## Configuration

### Engines

| Provider ID | Engine | Registration |
|---|---|---|
| `antigravity-acp` | Parked-MCP | Default since `0.9.0` (`antigravity-acp-mcp` and `agy-mcp` are aliases; MIT, authored by [Nanako0129](https://github.com/Nanako0129)) |
| `antigravity-acp-replay` | Replay | Opt-in via `{"extra_providers": ["antigravity-acp-replay"]}` in `launch_config.json` |

### Key Plugin Settings

Configure via `hermes plugins config antigravity-acp-provider`, `${HERMES_HOME}/config.yaml`, or `HERMES_ANTIGRAVITY_ACP_*` env vars (highest precedence). Complete schema: [`plugin.yaml`](hermes-plugin/antigravity-acp/plugin.yaml).

| Setting | Default | Environment override |
|---|---|---|
| `thinking_level` (`auto`/`low`/`medium`/`high`/`xhigh`) | `"auto"` | `HERMES_ANTIGRAVITY_ACP_MCP_THINKING_LEVEL` |
| `collapse_effort_models` (Parked-MCP) | `true` | `HERMES_ANTIGRAVITY_ACP_MCP_COLLAPSE_EFFORT_MODELS` |
| `parked_disk_resume` (Parked-MCP) | `true` | `HERMES_ANTIGRAVITY_ACP_PARKED_DISK_RESUME` |
| `max_idle_warm` / `idle_ttl_seconds` | `4` / `1800.0` | `HERMES_ANTIGRAVITY_ACP_MCP_MAX_IDLE_WARM` / `..._IDLE_TTL_SECONDS` |
| `step_deadline_seconds` / `max_failovers` (`0..2`) | `300.0` / `1` | `HERMES_ANTIGRAVITY_ACP_MCP_STEP_DEADLINE_SECONDS` / `..._MAX_FAILOVERS` |
| `trace` | `false` | `HERMES_ANTIGRAVITY_ACP_TRACE` |

> **Isolated home (default on):** Subprocesses use `<HERMES_HOME>/plugin-data/antigravity-acp/isolated-home` (`0700`) so vendor `.gemini` state stays out of your user home. Override with `HERMES_ANTIGRAVITY_ACP_ISOLATED_HOME` (`0`/`false`/`off`/`disabled` to opt out, or `/absolute/path` for an existing directory; mux launches bypass automatically).

---

## Important: personal Antigravity OAuth and third-party harnesses

> Google's [Antigravity Terms](https://antigravity.google/terms) restrict third-party use of personal Antigravity OAuth and describe account suspension or termination for breaches. The [FAQ](https://www.antigravity.google/docs/faq/) recommends Gemini Enterprise or Google AI Studio API keys for third-party coding agents; organizational access requires administrator approval.
>
> An advertised auth method does **not** prove third-party permission. Do not treat a personal subscription as a third-party API substitute or use account rotation to evade quotas. This project does not automate personal OAuth or hold Google credentials. See [docs/terms-and-licensing.md](docs/terms-and-licensing.md).

---

## Installation paths

- **Standalone (default above):** `python3 scripts/install_acp.py install` installs and manages both the official runtime and provider together (`update`, `status`, `verify`, `delete`).
- **Catalog path (Linux, macOS, Windows)** — provider and server are installed separately:
  1. Run `hermes plugins install antigravity-acp-provider`. This step installs no Google binary.
  2. Read the [official catalog entry](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/antigravity-acp-provider.yaml), check out this repository at that entry's exact `sha` (not `main`), and run `python3 scripts/install_official.py`.
  - Do not use `scripts/install_acp.py install` for this step; use `install_official.py` (`--status`, `--verify`, `--uninstall`) for the server and `hermes plugins` for the provider. See the [ACP Registry entry](https://github.com/agentclientprotocol/registry/tree/main/antigravity-acp) and [docs/quick-start.md](docs/quick-start.md).

---

## OS support and verification tiers

| Platform | Evidence |
|---|---|
| Linux x86_64 (Ubuntu 24.04) | Dedicated OS UID, real-binary clean-room lifecycle |
| Linux aarch64 | Native hosted CI |
| macOS arm64 | Native hosted CI |
| Windows x64 / arm64 | Native hosted CI |

<details>
<summary>CI tiers, evidence classes & historical clean-room note</summary>

- Historical [clean-room evidence](docs/official-server-1.4.4-clean-room-e2e-2026-11-07.md): the earlier shared-UID container lifecycle was NOT EXECUTED as clean-room acceptance evidence; an environment scrub does not establish a separate OS UID.
- The credential-free `fake-acp` registry/regression job performs no live feed fetch, no authentication, and no real-binary execution. Real-binary execution in CI belongs to the dedicated-UID `acp-clean-room` job and to the platform install lanes.
- Authentication, ACP initialize, model discovery, and real model inference are four distinct evidence classes; see [docs/release-verification-matrix.md](docs/release-verification-matrix.md), [docs/ci-main-push-scope.md](docs/ci-main-push-scope.md), [docs/clean-env-e2e-smoke.md](docs/clean-env-e2e-smoke.md), and [docs/live-canary.md](docs/live-canary.md).

</details>

---

## Documentation

- **Guides:** [Quick Start & Lifecycle](docs/quick-start.md) · [Troubleshooting](docs/troubleshooting.md) · [CLI vs Standalone Runtime](docs/opt-in-cli-runtime.md)
- **Data & Usage:** [Data & Permissions](docs/data-and-permissions.md) · [Usage Telemetry](docs/acp-usage-telemetry.md) · [Terms & Licensing](docs/terms-and-licensing.md)
- **Architecture:** [Provider Runtime](docs/provider-runtime.md) · [Parked-MCP Contracts](docs/design-c-opt-in.md) · [Multimodal Media Contract](docs/multimodal-media-contract.md) · [Hermes Compatibility](docs/hermes-compatibility.md)
- **Optional Preview:** [MUX Packaging](docs/mux-packaging.md) (excluded from default install; not for quota evasion)

<details>
<summary>Data, permissions, processes & usage summary</summary>

- **Network:** Runtime model/protocol traffic to Google originates from the Google-distributed proprietary binary over stdio; the plugin does not connect directly to Google's model service. Separately, the standalone installer fetches the pinned archive over HTTPS from `dl.google.com` during an explicit install command.
- **Environment:** The ACP child receives a minimal allowlist carrying no ambient provider API keys, gateway tokens, or ambient session identity variables, plus a deliberately synthesized bounded set of `ACP_MUX_*` routing/session metadata (not Google credentials). It runs under the invoking account with no filesystem sandbox.
- **Processes:** Default topology launches one official server child per ACP session or attempt (not daemonized services), so concurrency or retries can run more than one child over a Hermes lifetime. Healthy children are parked and reused when affinity matches.
- **Usage:** Both engines return only an adapter-local token estimate in `completion.usage`; `usage_update` observations never populate request usage buckets (Replay exposes non-billing `context_occupancy`). `/quota` is unavailable.

</details>

## License

Project code is MIT licensed. Google's official binaries and services remain
subject to Google's licenses and terms. See [LICENSE](LICENSE),
[NOTICE.md](NOTICE.md), and [docs/terms-and-licensing.md](docs/terms-and-licensing.md).
