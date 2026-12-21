# hermes-antigravity-acp

> **Bahasa / Language:** [English (README.md)](README.md) | **Bahasa Indonesia**

[![Release](https://img.shields.io/github/v/release/PannProjects/hermes-antigravity-acp)](https://github.com/PannProjects/hermes-antigravity-acp/releases/latest)
[![CI](https://img.shields.io/github/actions/workflow/status/PannProjects/hermes-antigravity-acp/ci.yml?label=CI)](https://github.com/PannProjects/hermes-antigravity-acp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Gunakan **server ACP Antigravity resmi milik Google** sebagai model provider
untuk [Hermes Agent](https://github.com/NousResearch/hermes-agent) melalui
protokol standar ACP v1 JSON-RPC (stdio). Tidak perlu patch Hermes Core,
scraping TUI, atau reimplementasi OAuth.

- **Tool dikelola penuh oleh Hermes (default Parked-MCP):** eksekusi native tidak pernah auto-approve; pemanggilan tool diparkir sampai Hermes mengeksekusi dan mengembalikan hasilnya.
- **Deteksi model & thinking effort secara live:** mengambil daftar model dan level thinking effort langsung dari server resmi (tanpa daftar fallback statis).
- **Isolated home aktif secara default:** memisahkan state `.gemini` milik vendor dari folder home utama Anda.
- **Installer lintas platform:** unduhan resmi dari `dl.google.com` diverifikasi SHA-256 sebelum diekstrak, tanpa self-update otomatis.
- **Satu paket provider:** `antigravity-acp` (Parked-MCP, default) dan `antigravity-acp-replay` (Replay, opsional).

![Cara Hermes terhubung ke server ACP Antigravity resmi](docs/images/how-it-works.svg)

---

## Panduan Fresh Install (Langkah demi Langkah dari Awal)

Ikuti panduan ini jika Anda menginstal **hermes-antigravity-acp** dari awal
pada mesin baru yang belum pernah terpasang Antigravity ACP.

### Prasyarat

Pastikan sistem Anda sudah memiliki:
- **Hermes Agent `>=0.21.6`** terpasang dan berjalan normal (baseline stabil `v1.0.0`).
- **Python 3** dan **Git**.
- **OS yang didukung:** Linux (`x86_64`, `aarch64`), macOS (`arm64`), atau Windows (`x64`, `arm64`).
- **Akses HTTPS keluar** ke `dl.google.com` (hanya dibutuhkan saat menjalankan perintah install).
- Tidak membutuhkan Docker, `sudo`, account mux, atau fork Hermes.

### Langkah 1 — Clone Repositori

**Linux / macOS:**

```bash
# Branch main terbaru (disarankan untuk fork ini)
git clone https://github.com/PannProjects/hermes-antigravity-acp.git
cd hermes-antigravity-acp

# Atau pin ke tag rilis v0.13.6
git clone --branch v0.13.6 https://github.com/PannProjects/hermes-antigravity-acp.git
cd hermes-antigravity-acp
```

**Windows (Command Prompt / PowerShell):**

```cmd
git clone https://github.com/PannProjects/hermes-antigravity-acp.git
cd hermes-antigravity-acp
```

### Langkah 2 — Jalankan Fresh Installer

Perintah ini akan mengunduh **unified CLI runtime resmi Google (`1.5.32`)**,
memverifikasi checksum SHA-256 sebelum mengekstrak arsip, memasang launcher
terkelola, dan mendaftarkan plugin provider `antigravity-acp` ke folder Hermes
Anda (`~/.hermes` secara default).

**Linux / macOS:**

```bash
python3 scripts/install_acp.py install
```

**Windows:**

Klik dua kali [`install-windows.cmd`](install-windows.cmd) atau jalankan lewat Command Prompt:

```cmd
install-windows.cmd
```

*(Opsi tambahan untuk `scripts/install_acp.py install`)*:
- `--hermes-home /path/ke/.hermes` — pasang ke direktori `HERMES_HOME` kustom.
- `--all-profiles` — pasang provider ke seluruh profil bernama di bawah `HERMES_HOME`.
- `--runtime standalone` — gunakan server ACP standalone (`1.5.2`) alih-alih unified CLI default (`1.5.32`) (lihat [docs/opt-in-cli-runtime.md](docs/opt-in-cli-runtime.md)).

### Langkah 3 — Cek Status dan Verifikasi (Tanpa Login)

Pastikan binary, launcher, dan manifest plugin terpasang benar serta lolos
handshake `initialize` ACP tanpa kredensial:

```bash
python3 scripts/install_acp.py status
python3 scripts/install_acp.py verify
```

Opsional — jalankan validasi plugin resmi Hermes dari direktori repo:

```bash
hermes plugins validate hermes-plugin/antigravity-acp --install-deps
```

> **Cakupan verifikasi:** `verify` hanya mengirim satu permintaan `initialize` tanpa autentikasi dan tanpa prompt. Ini hanya memastikan binary dan handshake protokol berjalan — bukan bukti login atau inferensi model.

### Langkah 4 — Login ke Akun (Attended Official Login)

Sebelum login, baca [Ketentuan Penggunaan & Batas Autentikasi](#penting-oauth-personal-antigravity-dan-harness-pihak-ketiga).

Jalankan driver login dari terminal interaktif (atau biarkan `hermes model` memicunya otomatis):

**Linux / macOS:**

```bash
python3 ~/.hermes/plugins/model-providers/antigravity-acp/login.py
```

**Windows:**

```cmd
py -3 "%LOCALAPPDATA%\hermes\plugins\model-providers\antigravity-acp\login.py"
```

Yang terjadi saat login:
1. Unified CLI resmi menjalankan alur login paste-code di dalam isolated home milik plugin (`<HERMES_HOME>/plugin-data/antigravity-acp/isolated-home`).
2. Setelah login berhasil, daftar model yang tersedia dan opsi thinking-effort akun Anda akan otomatis diambil dan ditampilkan (gunakan `--no-fetch-models` untuk melewati langkah ini).
3. Untuk ganti akun di kemudian hari, cukup jalankan ulang `login.py`.

### Langkah 5 — Pilih Antigravity ACP di Hermes

1. Jalankan atau muat ulang **Hermes**.
2. Buka pemilih provider/model (misal `hermes model`) lalu pilih **Antigravity ACP** (`antigravity-acp`).
3. Pilih salah satu model yang dilaporkan server dan mulai gunakan.

### Update atau Uninstall di Kemudian Hari

```bash
# Update server & provider dari checkout terbaru
python3 scripts/install_acp.py update

# Uninstall bersih (menghapus server, launcher, dan provider milik standalone installer)
python3 scripts/install_acp.py delete
```

Panduan siklus hidup lengkap: [docs/quick-start.md](docs/quick-start.md).

---

## Ringkasan Status

| Topik | Status |
|---|---|
| Rilis saat ini | [v0.13.6](https://github.com/rhgo1749/hermes-antigravity-acp/releases/tag/v0.13.6), default unified CLI `1.5.32`; opsi standalone ACP server `1.5.2` |
| Hermes | Minimal `>=0.21.6` teruji CI; baseline stabil `v1.0.0` |
| Dukungan OS | Ubuntu 24.04 x86_64 (clean room dedicated-UID); Linux aarch64, macOS arm64, Windows x64/arm64 (hosted CI native) |
| Unduhan | Hanya saat perintah install dijalankan, HTTPS dari `dl.google.com`, diverifikasi SHA-256 sebelum ekstraksi. Tanpa self-update. |
| Penggunaan token | Kedua engine hanya mengembalikan estimasi lokal adapter pada `completion.usage`; `/quota` tidak tersedia. |

---

## Jalur Alternatif: Instalasi via Katalog Plugin Hermes

Jika Anda ingin memasang provider lewat katalog bawaan Hermes (bukan installer standalone gabungan):

1. Pasang plugin provider lewat Hermes (tidak mengunduh binary Google):
   ```bash
   hermes plugins install antigravity-acp-provider
   ```
2. Periksa [entri katalog resmi](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/antigravity-acp-provider.yaml), checkout repo ini di `sha` yang sama persis, lalu jalankan installer **server-only**:
   ```bash
   python3 scripts/install_official.py
   ```

> Jangan menjalankan `scripts/install_acp.py install` di atas instalasi katalog; gunakan `install_official.py` (`--status`, `--verify`, `--uninstall`) untuk server dan `hermes plugins` untuk provider.

---

## Penting: OAuth Personal Antigravity dan Harness Pihak Ketiga

[Ketentuan Antigravity Google](https://antigravity.google/terms) membatasi
penggunaan OAuth akun personal Antigravity pada klien pihak ketiga dan dapat
mengakibatkan penangguhan/penghentian akun. [FAQ resmi](https://www.antigravity.google/docs/faq/)
menyarankan Gemini Enterprise atau API key Google AI Studio untuk agen coding
pihak ketiga. Akses organisasi memerlukan izin administrator terkait.

Proyek ini tidak mengotomatiskan OAuth personal maupun menyimpan kredensial
Google Anda. Detail lengkap: [docs/terms-and-licensing.md](docs/terms-and-licensing.md).

---

## Engine Provider & Konfigurasi

| Provider ID | Engine | Registrasi |
|---|---|---|
| `antigravity-acp` | Parked-MCP | Default sejak `0.9.0` (`antigravity-acp-mcp` & `agy-mcp` sebagai alias) |
| `antigravity-acp-replay` | Replay | Opt-in manual via `launch_config.json` |

Untuk mengaktifkan Replay, tambahkan entri berikut ke
`<HERMES_HOME>/plugins/model-providers/antigravity-acp/launch_config.json`
(pertahankan kunci lain yang sudah ada) lalu restart Hermes:

```json
{"extra_providers": ["antigravity-acp-replay"]}
```

### Pengaturan Plugin

Pengaturan di [`plugin.yaml`](hermes-plugin/antigravity-acp/plugin.yaml) dapat
diubah lewat `hermes plugins config antigravity-acp-provider`,
`${HERMES_HOME}/config.yaml`, atau environment variable
`HERMES_ANTIGRAVITY_ACP_*` (prioritas tertinggi).

### Isolated Home (Aktif Default)

Subprocess secara default diarahkan ke
`<HERMES_HOME>/plugin-data/antigravity-acp/isolated-home` (`0700`, mulai
kosong) agar state `.gemini` vendor tidak tercampur dengan folder home Anda.
Ubah lewat `HERMES_ANTIGRAVITY_ACP_ISOLATED_HOME`:
- Kosong / tidak diset: pakai isolated home default (MUX otomatis bypass).
- `0` / `false` / `off` / `disabled`: nonaktifkan isolasi dan pakai home biasa.
- `/path/absolut`: gunakan direktori yang sudah ada.

---

## Troubleshooting & Dokumentasi Lanjutan

Jalankan `python3 scripts/install_acp.py status` terlebih dahulu jika ada kendala, lalu cek:
- [Panduan Quick Start lengkap](docs/quick-start.md) · [Troubleshooting](docs/troubleshooting.md)
- [Data & izin akses](docs/data-and-permissions.md) · [Telemetri penggunaan](docs/acp-usage-telemetry.md)
- [Kompatibilitas Hermes](docs/hermes-compatibility.md) · [MUX opsional (preview)](docs/mux-packaging.md)

## Lisensi

Kode proyek ini berlisensi MIT. Binary resmi dan layanan Google tunduk pada
lisensi dan ketentuan Google. Lihat [LICENSE](LICENSE), [NOTICE.md](NOTICE.md),
dan [docs/terms-and-licensing.md](docs/terms-and-licensing.md).
