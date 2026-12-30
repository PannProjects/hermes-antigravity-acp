# hermes-antigravity-acp

> **Bahasa:** [English](README.md) · **Bahasa Indonesia**

[![Release](https://img.shields.io/github/v/release/PannProjects/hermes-antigravity-acp)](https://github.com/PannProjects/hermes-antigravity-acp/releases/latest)
[![CI](https://img.shields.io/github/actions/workflow/status/PannProjects/hermes-antigravity-acp/ci.yml?label=CI)](https://github.com/PannProjects/hermes-antigravity-acp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Gunakan **server ACP Antigravity resmi Google** sebagai model provider di
[Hermes Agent](https://github.com/NousResearch/hermes-agent) lewat protokol
standar ACP v1 JSON-RPC (stdio) — tanpa patch Hermes Core, scraping TUI, atau
reimplementasi OAuth.

[Mulai Cepat](#mulai-cepat-5-menit) · [Login](#2-login) · [Changelog](#changelog) · [Konfigurasi](#konfigurasi) · [Dokumentasi](#dokumentasi)

- **Tool dikelola penuh oleh Hermes (default Parked-MCP):** eksekusi native tidak pernah auto-approve; tool call diparkir sampai Hermes mengeksekusi dan mengembalikan hasilnya.
- **Deteksi model & thinking effort secara live:** mengambil daftar model dan level thinking effort langsung dari server resmi (tanpa katalog fallback statis).
- **Next-prompt suggestions:** mendukung saran prompt lanjutan Hermes langsung melalui Antigravity ACP.
- **Isolated home aktif default:** memisahkan state `.gemini` vendor dari folder home utama Anda.
- **Installer lintas platform:** unduhan dari `dl.google.com` diverifikasi SHA-256 sebelum ekstraksi, dengan perintah `install`/`update`/`status`/`verify`/`delete` yang eksplisit tanpa self-update.

![Cara Hermes terhubung ke server ACP Antigravity resmi](docs/images/how-it-works.svg)

---

## Mulai Cepat (5 Menit)

**Prasyarat:** Hermes Agent `>=0.21.6` (baseline stabil `v1.0.0`), Python 3, Git, dan Linux (`x86_64`/`aarch64`), macOS (`arm64`), atau Windows (`x64`/`arm64`). Tidak perlu Docker, `sudo`, account mux, atau fork Hermes.

### 1. Clone dan install

**Linux / macOS:**

```bash
git clone https://github.com/PannProjects/hermes-antigravity-acp.git
# Atau pin ke tag rilis v0.13.6:
# git clone --branch v0.13.6 https://github.com/PannProjects/hermes-antigravity-acp.git
cd hermes-antigravity-acp

python3 scripts/install_acp.py install
python3 scripts/install_acp.py status
python3 scripts/install_acp.py verify
```

**Windows:** clone repo lalu jalankan [`install-windows.cmd`](install-windows.cmd) (klik dua kali atau lewat Command Prompt).

Opsi tambahan: `--hermes-home /path/ke/.hermes` · `--all-profiles` · `--runtime standalone` (pakai server standalone `1.5.2` alih-alih unified CLI default `1.5.32`).

### 2. Login

Baca [Ketentuan OAuth Personal](#penting-oauth-personal-antigravity-dan-harness-pihak-ketiga) terlebih dahulu.

**Linux / macOS:**

```bash
python3 ~/.hermes/plugins/model-providers/antigravity-acp/login.py
```

**Windows:**

```cmd
py -3 "%LOCALAPPDATA%\hermes\plugins\model-providers\antigravity-acp\login.py"
```

Script `login.py` menjalankan alur login paste-code resmi di dalam isolated home, lalu otomatis mengambil daftar model dan thinking-effort yang tersedia di akun Anda (`--no-fetch-models` untuk melewati). Jalankan ulang `login.py` kapan saja untuk ganti akun.

### 3. Pilih di Hermes

Jalankan atau muat ulang Hermes, buka `hermes model`, lalu pilih **Antigravity ACP** (`antigravity-acp`).

### 4. Update atau uninstall

```bash
python3 scripts/install_acp.py update
python3 scripts/install_acp.py delete
```

---

## Changelog

Catatan rilis lengkap: [CHANGELOG.md](CHANGELOG.md).

### Belum Dirilis (Fork)

- **2026-12-30 — Next-prompt suggestions Hermes:** Mengaktifkan prediksi saran prompt berikutnya di Hermes melalui Antigravity ACP (`parked/_plugin_entry.py`, `parked/client.py`).
- **2026-12-21 — Ganti akun & live discovery setelah login:** Menambahkan dukungan switch akun di `login.py`, otomatis menampilkan daftar model dan thinking effort (`--no-fetch-models`), invalidasi cache berbasis auth-epoch, dan preferensi default launcher `antigravity-acp-cli`.
- **2026-12-21 — README dwibahasa & sinkronisasi versi CLI `1.5.32`:** Menambahkan `README.id.md`, menyederhanakan tampilan README + changelog, dan memperbarui referensi CLI `1.5.29` ke `1.5.32`.

### Rilis Bertag Terbaru

| Versi | Tanggal | Ringkasan |
|---|---|---|
| `v0.13.6` | 2026-12-20 | Pembacaan `usage --json` terikat ketat ke profil Hermes aktif; input paste-code disembunyikan via `getpass` (`#264`). |
| `v0.13.5` | 2026-12-20 | Rebase fallback counter Parked dari occupancy anchor (`#259`); replay aman saat terjadi prefix drift pada tool call tertahan (`#260`). |
| `v0.13.4` | 2026-12-19 | Perbaikan race teardown agar error auth/quota tidak tertutup (`#255`); dukungan inline audio Parked (`#249`); pembersihan video Replay (`#251`). |
| `v0.13.3` | 2026-12-18 | Dokumentasi kontrak media multimodal (`#245`); resolusi launcher tanpa versi di mux (`#246`); panduan routing zero-tool (`#244`). |
| `v0.13.2` | 2026-12-17 | Klasifikasi pesan `"Individual quota reached."` dari unified CLI untuk cooldown & failover (`#242`). |
| `v0.13.1` | 2026-12-17 | Upgrade pin unified CLI ke `1.5.32` (`#236`); sinkronisasi snapshot namespace Hermes (`#239`). |
| `v0.13.0` | 2026-12-16 | Unified Antigravity CLI menjadi runtime default (standalone `1.5.2` tetap tersedia via `--runtime standalone`); live thought streaming, occupancy anchor (`#219`), dan hook `/usage` (`#220`). |

---

## Ringkasan Status

| Topik | Status |
|---|---|
| Rilis saat ini | [v0.13.6](https://github.com/rhgo1749/hermes-antigravity-acp/releases/tag/v0.13.6) — default unified CLI `1.5.32`; opsi standalone ACP server `1.5.2` |
| Hermes | Minimal `>=0.21.6` teruji CI (baseline stabil `v1.0.0`) |
| Dukungan OS | Ubuntu 24.04 x86_64 (clean room dedicated-UID); Linux aarch64, macOS arm64, Windows x64/arm64 (hosted CI native) |
| Unduhan | Hanya saat perintah install dijalankan, HTTPS dari `dl.google.com`, diverifikasi SHA-256 sebelum ekstraksi; tanpa self-update |
| Penggunaan token | Kedua engine hanya mengembalikan estimasi lokal adapter pada `completion.usage`; `/quota` tidak tersedia |

---

## Konfigurasi

### Engine Provider

| Provider ID | Engine | Registrasi |
|---|---|---|
| `antigravity-acp` | Parked-MCP | Default sejak `0.9.0` (alias: `antigravity-acp-mcp`, `agy-mcp`; MIT oleh [Nanako0129](https://github.com/Nanako0129)) |
| `antigravity-acp-replay` | Replay | Opt-in manual dengan menambahkan `{"extra_providers": ["antigravity-acp-replay"]}` ke `launch_config.json` |

### Pengaturan Utama

Ubah lewat `hermes plugins config antigravity-acp-provider`, `${HERMES_HOME}/config.yaml`, atau environment variable `HERMES_ANTIGRAVITY_ACP_*` (prioritas tertinggi). Skema lengkap: [`plugin.yaml`](hermes-plugin/antigravity-acp/plugin.yaml).

| Pengaturan | Default | Environment override |
|---|---|---|
| `thinking_level` (`auto`/`low`/`medium`/`high`/`xhigh`) | `"auto"` | `HERMES_ANTIGRAVITY_ACP_MCP_THINKING_LEVEL` |
| `collapse_effort_models` (Parked-MCP) | `true` | `HERMES_ANTIGRAVITY_ACP_MCP_COLLAPSE_EFFORT_MODELS` |
| `parked_disk_resume` (Parked-MCP) | `true` | `HERMES_ANTIGRAVITY_ACP_PARKED_DISK_RESUME` |
| `max_idle_warm` / `idle_ttl_seconds` | `4` / `1800.0` | `HERMES_ANTIGRAVITY_ACP_MCP_MAX_IDLE_WARM` / `..._IDLE_TTL_SECONDS` |
| `step_deadline_seconds` / `max_failovers` (`0..2`) | `300.0` / `1` | `HERMES_ANTIGRAVITY_ACP_MCP_STEP_DEADLINE_SECONDS` / `..._MAX_FAILOVERS` |
| `trace` | `false` | `HERMES_ANTIGRAVITY_ACP_TRACE` |

> **Isolated home (aktif default):** Subprocess diarahkan ke `<HERMES_HOME>/plugin-data/antigravity-acp/isolated-home` (`0700`) agar state `.gemini` vendor terpisah dari home utama. Ubah lewat `HERMES_ANTIGRAVITY_ACP_ISOLATED_HOME` (`0`/`false`/`off`/`disabled` untuk nonaktifkan, atau `/path/absolut` ke folder yang sudah ada; MUX otomatis bypass).

---

## Penting: OAuth Personal Antigravity dan Harness Pihak Ketiga

> [Ketentuan Antigravity Google](https://antigravity.google/terms) membatasi penggunaan OAuth akun personal Antigravity pada klien pihak ketiga dan dapat mengakibatkan penangguhan akun. [FAQ resmi](https://www.antigravity.google/docs/faq/) menyarankan Gemini Enterprise atau API key Google AI Studio untuk agen coding pihak ketiga.
>
> Proyek ini tidak mengotomatiskan OAuth personal maupun menyimpan kredensial Google Anda. Detail: [docs/terms-and-licensing.md](docs/terms-and-licensing.md).

---

## Jalur Alternatif: Katalog Plugin Hermes

Jika ingin memasang provider via katalog bawaan Hermes:
1. Pasang plugin provider: `hermes plugins install antigravity-acp-provider` (tidak mengunduh binary Google).
2. Cek [entri katalog resmi](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/antigravity-acp-provider.yaml), checkout repo pada `sha` yang sama persis, lalu jalankan `python3 scripts/install_official.py`.
- Jangan jalankan `scripts/install_acp.py install` di atas instalasi katalog; gunakan `install_official.py` (`--status`, `--verify`, `--uninstall`) untuk server dan `hermes plugins` untuk provider.

---

## Dokumentasi

- **Panduan:** [Quick Start Lengkap](docs/quick-start.md) · [Troubleshooting](docs/troubleshooting.md) · [CLI vs Standalone Runtime](docs/opt-in-cli-runtime.md)
- **Data & Penggunaan:** [Data & Izin Akses](docs/data-and-permissions.md) · [Telemetri Penggunaan](docs/acp-usage-telemetry.md) · [Ketentuan & Lisensi](docs/terms-and-licensing.md)
- **Arsitektur:** [Provider Runtime](docs/provider-runtime.md) · [Kontrak Parked-MCP](docs/design-c-opt-in.md) · [Kontrak Media Multimodal](docs/multimodal-media-contract.md) · [Kompatibilitas Hermes](docs/hermes-compatibility.md)
- **Opsional (Preview):** [MUX Packaging](docs/mux-packaging.md) (tidak termasuk install default; bukan untuk mengakali kuota)

## Lisensi

Kode proyek ini berlisensi MIT. Binary resmi dan layanan Google tunduk pada
lisensi dan ketentuan Google. Lihat [LICENSE](LICENSE), [NOTICE.md](NOTICE.md),
dan [docs/terms-and-licensing.md](docs/terms-and-licensing.md).
