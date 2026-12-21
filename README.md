# hermes-antigravity-acp

> **Language / Bahasa:** **English** | [Bahasa Indonesia (README.id.md)](README.id.md)

[![Release](https://img.shields.io/github/v/release/PannProjects/hermes-antigravity-acp)](https://github.com/PannProjects/hermes-antigravity-acp/releases/latest)
[![CI](https://img.shields.io/github/actions/workflow/status/PannProjects/hermes-antigravity-acp/ci.yml?label=CI)](https://github.com/PannProjects/hermes-antigravity-acp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Use Google's **official Antigravity ACP server** as a model provider for
[Hermes Agent](https://github.com/NousResearch/hermes-agent) over standard
ACP v1 JSON-RPC (stdio). No Hermes Core patch, TUI scraping, or custom OAuth
reimplementation is required.

- **Hermes-owned tools (Parked-MCP default):** native execution is never auto-approved; tool calls park until Hermes executes and returns them.
- **Live model & effort discovery:** discovers models and thinking-effort levels directly from the official server (no hardcoded fallback catalog).
- **Isolated home by default:** keeps vendor `.gemini` state separate from your regular home directory.
- **Cross-platform standalone installer:** SHA-256 verified downloads from `dl.google.com`, explicit install/update/verify/delete lifecycle, no self-update.
- **One provider package:** `antigravity-acp` (Parked-MCP, default) and `antigravity-acp-replay` (Replay, opt-in).

![How Hermes connects to the official Antigravity ACP server](docs/images/how-it-works.svg)

---

## Fresh Install Guide (Step-by-Step from Zero)

Follow this section if you are installing **hermes-antigravity-acp** on a fresh
machine with no prior Antigravity ACP setup.

### Prerequisites

Make sure you have:
- **Hermes Agent `>=0.21.6`** installed and working (stable baseline `v1.0.0`).
- **Python 3** and **Git**.
- **Supported OS:** Linux (`x86_64`, `aarch64`), macOS (`arm64`), or Windows (`x64`, `arm64`).
- **Outbound HTTPS** to `dl.google.com` (needed only during the explicit install step).
- No Docker, `sudo`, account mux, or Hermes fork is required.

### Step 1 — Clone the Repository

**Linux / macOS:**

```bash
# Latest main (recommended for this fork)
git clone https://github.com/PannProjects/hermes-antigravity-acp.git
cd hermes-antigravity-acp

# Or pin to the v0.13.6 release tag
git clone --branch v0.13.6 https://github.com/PannProjects/hermes-antigravity-acp.git
cd hermes-antigravity-acp
```

**Windows (Command Prompt / PowerShell):**

```cmd
git clone https://github.com/PannProjects/hermes-antigravity-acp.git
cd hermes-antigravity-acp
```

### Step 2 — Run the Fresh Installer

This downloads Google's official **unified CLI runtime (`1.5.32`)**, verifies
its SHA-256 checksum before extraction, installs the managed launcher, and
registers the `antigravity-acp` provider into your Hermes home (`~/.hermes` by
default).

**Linux / macOS:**

```bash
python3 scripts/install_acp.py install
```

**Windows:**

Double-click [`install-windows.cmd`](install-windows.cmd) or run it from Command Prompt:

```cmd
install-windows.cmd
```

*(Optional flags for `scripts/install_acp.py install`)*:
- `--hermes-home /path/to/.hermes` — install into a non-default Hermes home.
- `--all-profiles` — also install the provider into every named profile under your Hermes home.
- `--runtime standalone` — opt out of the default unified CLI (`1.5.32`) and install the pinned standalone ACP server (`1.5.2`) instead (see [docs/opt-in-cli-runtime.md](docs/opt-in-cli-runtime.md)).

### Step 3 — Check Status and Verify (Credential-Free)

Confirm the binary, launcher, and plugin manifest are healthy and pass an
unauthenticated ACP `initialize` handshake:

```bash
python3 scripts/install_acp.py status
python3 scripts/install_acp.py verify
```

Optional Hermes plugin admission check from the checkout:

```bash
hermes plugins validate hermes-plugin/antigravity-acp --install-deps
```

> **Verification scope:** `verify` sends one unauthenticated `initialize` request with no credentials or prompts. It confirms binary & protocol handshake only — it does not prove authentication or model inference. There is no published end-to-end authentication or inference result for v0.13.6. Because `verify` spawns Google's proprietary binary without a filesystem sandbox, vendor-side file behavior is outside this repo's guarantees (see [docs/data-and-permissions.md](docs/data-and-permissions.md)).

### Step 4 — Sign In (Attended Official Login)

Before signing in, read [Terms and Authentication Boundary](#important-personal-antigravity-oauth-and-third-party-harnesses).

Run the attended login driver from an interactive terminal (or let `hermes model` prompt you inline):

**Linux / macOS:**

```bash
python3 ~/.hermes/plugins/model-providers/antigravity-acp/login.py
```

**Windows:**

```cmd
py -3 "%LOCALAPPDATA%\hermes\plugins\model-providers\antigravity-acp\login.py"
```

What happens during login:
1. The official unified CLI runs its TTY-free paste-code sign-in flow inside the plugin's isolated home (`<HERMES_HOME>/plugin-data/antigravity-acp/isolated-home`).
2. After login succeeds, it automatically fetches and prints your account's available models and thinking-effort levels (`--no-fetch-models` to skip).
3. To switch accounts later, simply re-run `login.py`.

### Step 5 — Select Antigravity ACP in Hermes

1. Start or reload **Hermes**.
2. Open the provider/model selector (e.g., `hermes model`) and choose **Antigravity ACP** (`antigravity-acp`).
3. Pick one of the server-advertised models and start chatting.

### Updating or Uninstalling Later

```bash
# Update server & provider from a newer checkout
python3 scripts/install_acp.py update

# Clean uninstall (removes standalone-installed server, launcher, and provider)
python3 scripts/install_acp.py delete
```

Full lifecycle reference: [docs/quick-start.md](docs/quick-start.md).

---

## Status at a Glance

| Topic | Status |
|---|---|
| Current release | [v0.13.6](https://github.com/rhgo1749/hermes-antigravity-acp/releases/tag/v0.13.6), default unified CLI `1.5.32`; standalone opt-out ACP server `1.5.2` |
| Hermes | `>=0.21.6` CI-proven floor; stable baseline `v1.0.0` |
| OS evidence | Ubuntu 24.04 x86_64 dedicated-UID clean room; Linux aarch64, macOS arm64, Windows x64/arm64 native hosted-CI lifecycle evidence |
| Catalog (checked 2026-12-18) | Listed for Linux, macOS, and Windows at `0.12.3`; see [official entry](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/antigravity-acp-provider.yaml) |
| Download | Explicit install only, HTTPS from `dl.google.com`, publisher SHA-256 verified before extraction. No self-update; no redistribution. |
| Live validation | Credential-free CI does not validate authentication or real inference. An earlier supervised canary returned a response; no published end-to-end authentication or inference result for this release. |
| Usage | Both engines return only an adapter-local token estimate in `completion.usage` (never server-reported figures); `/quota` is unavailable. An on-demand profile hook queries only the active profile's managed CLI with `usage --json`. |

---

## Alternative Path: Hermes Plugin Catalog Install

If you prefer installing the provider via Hermes' built-in catalog instead of the standalone combined installer:

1. Install the provider plugin via Hermes (installs no Google binary):
   ```bash
   hermes plugins install antigravity-acp-provider
   ```
2. Check the [official catalog entry](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/antigravity-acp-provider.yaml), check out this repository at that entry's exact `sha` (not `main`), and run the **server-only** installer:
   ```bash
   python3 scripts/install_official.py
   ```

> Do **not** run `scripts/install_acp.py install` on top of a catalog install; use `install_official.py` (`--status`, `--verify`, `--uninstall`) for the server and `hermes plugins` for the provider.

---

## Important: Personal Antigravity OAuth and Third-Party Harnesses

Google's [Antigravity Terms](https://antigravity.google/terms) restrict
third-party use of personal Antigravity OAuth and describe account suspension
or termination for breaches. The [FAQ](https://www.antigravity.google/docs/faq/)
recommends Gemini Enterprise or Google AI Studio API keys for third-party
coding agents. Organizational access requires the applicable administrator grant.

The official ACP server advertising an auth method does **not** prove that the
method is permitted in a third-party client. Do not treat a personal
subscription as a third-party API substitute or use account rotation to evade
quotas. This project does not automate personal OAuth or hold Google
credentials. See [terms and licensing](docs/terms-and-licensing.md).

---

## Provider Engines & Configuration

### Engines: Parked-MCP (Default) and Replay (Opt-In)

| Provider ID | Engine | Registration |
|---|---|---|
| `antigravity-acp` | Parked-MCP | Default since `0.9.0` (`antigravity-acp-mcp` and `agy-mcp` are aliases) |
| `antigravity-acp-replay` | Replay | Explicit opt-in via `launch_config.json` |

Parked-MCP (authored by [Nanako0129](https://github.com/Nanako0129), MIT
licensed) exposes a per-session loopback Streamable-HTTP MCP endpoint that
parks tool calls for Hermes to execute.

To opt in to the Replay engine, add the following to
`<HERMES_HOME>/plugins/model-providers/antigravity-acp/launch_config.json`
(retaining existing keys) and restart Hermes:

```json
{"extra_providers": ["antigravity-acp-replay"]}
```

### Plugin Settings

Settings declared in [`plugin.yaml`](hermes-plugin/antigravity-acp/plugin.yaml)
can be configured in Hermes (`Settings > Plugins` or
`hermes plugins config antigravity-acp-provider`), in `${HERMES_HOME}/config.yaml`,
or via `HERMES_ANTIGRAVITY_ACP_*` environment variables (highest precedence).

Key settings (see [`plugin.yaml`](hermes-plugin/antigravity-acp/plugin.yaml) for the complete schema):

| Setting key | Default | Environment override |
|---|---|---|
| `thinking_level` (`auto`/`low`/`medium`/`high`/`xhigh`) | `"auto"` | `HERMES_ANTIGRAVITY_ACP_MCP_THINKING_LEVEL` / `HERMES_ANTIGRAVITY_ACP_THINKING_LEVEL` |
| `collapse_effort_models` (Parked-MCP) | `true` | `HERMES_ANTIGRAVITY_ACP_MCP_COLLAPSE_EFFORT_MODELS` |
| `parked_disk_resume` (Parked-MCP) | `true` | `HERMES_ANTIGRAVITY_ACP_PARKED_DISK_RESUME` |
| `max_idle_warm` | `4` | `HERMES_ANTIGRAVITY_ACP_MCP_MAX_IDLE_WARM` |
| `idle_ttl_seconds` | `1800.0` | `HERMES_ANTIGRAVITY_ACP_MCP_IDLE_TTL_SECONDS` |
| `step_deadline_seconds` | `300.0` | `HERMES_ANTIGRAVITY_ACP_MCP_STEP_DEADLINE_SECONDS` |
| `max_failovers` (`0..2`) | `1` | `HERMES_ANTIGRAVITY_ACP_MCP_MAX_FAILOVERS` |
| `trace` | `false` | `HERMES_ANTIGRAVITY_ACP_TRACE` |

> **Manual `plugins/model-providers/` installs:** Hermes Desktop may hide `plugins/model-providers/` entries from `Settings > Plugins`; configure them via `hermes plugins config`, `${HERMES_HOME}/config.yaml` (`plugins.entries.model-providers/antigravity-acp.settings`), or `HERMES_ANTIGRAVITY_ACP_*` env vars.

### Isolated Home (Default On)

Subprocesses default to `<HERMES_HOME>/plugin-data/antigravity-acp/isolated-home`
(`0700`, starts empty) so vendor `.gemini` state stays out of your user home.
Override with `HERMES_ANTIGRAVITY_ACP_ISOLATED_HOME`:
- Unset/empty: default isolated home (MUX launches bypass automatically).
- `0` / `false` / `off` / `disabled`: opt out and use your regular home.
- `/absolute/path`: use an existing directory (fail-closed if missing).

---

## Architecture, Privacy, and Verification Docs

- **Data, permissions & usage telemetry:** [docs/data-and-permissions.md](docs/data-and-permissions.md) · [docs/acp-usage-telemetry.md](docs/acp-usage-telemetry.md)
- **Runtime & contracts:** [docs/provider-runtime.md](docs/provider-runtime.md) · [docs/design-c-opt-in.md](docs/design-c-opt-in.md) · [docs/multimodal-media-contract.md](docs/multimodal-media-contract.md)
- **Optional MUX (preview):** [docs/mux-packaging.md](docs/mux-packaging.md) (excluded from default install; not for quota evasion)
- **Verification & CI:** [docs/release-verification-matrix.md](docs/release-verification-matrix.md) · [docs/ci-main-push-scope.md](docs/ci-main-push-scope.md) · [docs/live-canary.md](docs/live-canary.md)
- **Troubleshooting:** Run `python3 scripts/install_acp.py status` first, then see [docs/troubleshooting.md](docs/troubleshooting.md) · [docs/hermes-compatibility.md](docs/hermes-compatibility.md)

## License

Project code is MIT licensed. Google's official binaries and services remain
subject to Google's licenses and terms. See [LICENSE](LICENSE),
[NOTICE.md](NOTICE.md), and [docs/terms-and-licensing.md](docs/terms-and-licensing.md).
