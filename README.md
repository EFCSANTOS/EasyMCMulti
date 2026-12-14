# EZ Game Servers (EasyMCMulti)

> Formerly **EZ Minecraft Server Launcher**: Minecraft Java plus a BeamMP (BeamNG.drive) server, from one dashboard.

> Web-first LAN server manager for Minecraft, built on the existing launcher core. It installs the correct Java runtime and server files, configures the server, and lets you administer it from a browser on the local network.

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows&logoColor=white)
![Web](https://img.shields.io/badge/UI-Web%20Dashboard-4F46E5)
![License](https://img.shields.io/badge/License-MIT-green)

---

## Overview

This project started as a desktop launcher and has evolved into a browser-based management panel for a self-hosted Minecraft server.

The current version is built around a FastAPI web app in `webapp/` and keeps the real runtime logic in `core/` so the server lifecycle, Java management, downloads, and process control come from the same verified code path.

The browser UI is designed for local network use. It is not intended to be exposed to the public internet without additional security hardening.

---

## Current status

The new version is functional and includes:

- a web dashboard at `/` with separate pages per section
- auth-protected API routes
- config persistence for loader, version, RAM, port and all `server.properties` settings
- server creation, start, stop, restart, and command routes
- live console output (polled by the dashboard; websocket available for scripted clients)
- status reporting for LAN/public addresses and PlayIt metadata
- real install flow before launch instead of demo fallback

The browser dashboard is the active and supported workflow.

---

## What you need to run it

Requirements:

- Windows 10/11 (primary), Linux, or Android with Termux (see below)
- Python 3.13+
- Access to the local LAN or localhost
- Environment variables for the web app auth

Install dependencies:

```bat
python -m pip install -r requirements.txt
```

For development (tests): `python -m pip install -r requirements-dev.txt`.

---

## Android (Termux) quick install

1. Install **Termux** from [F-Droid](https://f-droid.org/packages/com.termux/) or
   [GitHub releases](https://github.com/termux/termux-app/releases). Avoid the old Google Play
   build: its package repositories may not work.
2. Open Termux and run these three lines (works on a brand-new Termux with nothing else installed):

   ```bash
   pkg install -y curl
   curl -fsSL https://raw.githubusercontent.com/EFCSANTOS/EasyMCMulti/main/termux-setup.sh -o termux-setup.sh
   bash termux-setup.sh
   ```

   To install the `development` branch instead, use `.../EasyMCMulti/development/termux-setup.sh` in
   the second line and run the third as `EZ_BRANCH=development bash termux-setup.sh`.

The script installs Python, Java 21 and build tools, downloads the app, compiles the Python
packages (10–20 minutes the first time), asks for a dashboard username and password, and adds an
`ezmc` command. Afterwards start the dashboard any time with:

```bash
ezmc
```

### Run 24/7

During setup, answer **yes** to "Install 24/7 mode?". The dashboard then runs as a background
service (`termux-services`) that restarts itself if it stops. Control it with:

| Command | Does |
|---|---|
| `ezmc` / `ezmc start` | start in the background and print the dashboard address |
| `ezmc stop` | stop the dashboard, Minecraft and the PlayIt tunnel |
| `ezmc restart` / `ezmc status` | restart / check the background dashboard |
| `ezmc logs` | follow the log (Ctrl+C to leave) |
| `ezmc run` | run in the current terminal instead |

To start after a reboot, install **Termux:Boot** from the same place as Termux, open it once, and
close it. In the dashboard, open **Server setup → Always-on** and turn on:

- **Start Minecraft with the dashboard**
- **Restart after a crash** (on by default: waits 10 s, pauses after 3 crashes in 10 minutes)
- **Start the PlayIt tunnel with the dashboard**

The dashboard's https link (**Remote access** page) is **on by default** and comes back by itself
after every boot; each restart gives a new link.

### Alerts (free)

Open **Server setup → Alerts**:

- **Email me** — sends alerts from your Gmail using an *app password*
  ([myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords), needs 2-step
  verification). Alerts: server crashed / back online / down (auto-restart paused), **new dashboard
  link** (with the link), PlayIt or dashboard link stopped unexpectedly. Each alert is sent at most
  once every 10 minutes. Other providers: open "Other email provider" and set the SMTP server/port.
- **Heartbeat URL** — for when the whole phone goes down (powered off, no internet, app killed) and
  can't send anything. Create a free check at [healthchecks.io](https://healthchecks.io), paste its
  ping URL; the dashboard checks in every minute and healthchecks.io emails you when it stops.
- **Send test** checks both.

### Updates from the app

**Server setup → Updates** shows the installed version and any new commits on the branch you
installed from (`main` by default; Termux: `EZ_BRANCH`). **Update & restart** pulls them
(fast-forward only), reinstalls Python packages if `requirements.txt` changed, and restarts the
dashboard. Minecraft and PlayIt stop briefly and come back if they were running. Optional switches:
check every 6 hours (with an email if alerts are on) and install automatically when no one is online.
The app refuses to update a copy with local edits or unpushed commits instead of overwriting them.

On Windows, the same Always-on switches work; to start the dashboard at logon, add `run.bat` to
Task Scheduler with `EZ_WEBAPP_USERNAME`/`EZ_WEBAPP_PASSWORD` set as user environment variables.

Notes for phones:

- Minecraft 1.17 – 1.21.x is supported (Java 17/21 from Termux). 1.16 and older need Java 8, which Termux does not provide.
- Give the server 1536–2048 MB in **Server setup**; a phone needs about 3 GB free RAM.
- **Stop Android's deep sleep from pausing the server.** `ezmc` holds Termux's wake lock (and the
  dashboard takes it again every 5 minutes), but Android ignores it while Termux is battery-optimized:
  with the screen off the phone sleeps and nobody can connect until the screen comes on. Run
  `ezmc battery` and allow Termux to run in the background (Settings → Apps → Termux → Battery →
  Unrestricted). Xiaomi, Samsung, Huawei, OnePlus: also allow Autostart and take Termux out of
  "Sleeping apps". If the phone still sleeps, the Overview shows a warning and you get an alert.
- Android 12+ may kill the server with `[Process completed (signal 9)]` (the "phantom process
  killer"). On Android 14+ turn on **Developer options → Disable child process restrictions**; on
  Android 12–13 run once from a PC: `adb shell settings put global settings_enable_monitor_phantom_procs false`.
- CPU usage shows 0% on Android (the system blocks that counter); memory usage works.

---

## Android (Homedroid module)

[Homedroid](https://github.com/EFCSANTOS/homedroid_ez) can install this dashboard as a module. It
runs in Homedroid's Alpine Linux userland, so there is no Termux setup and no Python packages to
compile. Homedroid starts it with:

- `EZ_HOST=homedroid`: Java is installed on demand with `apk` (Java 8 to 25, so every Minecraft
  version works), and the git self-updater is off because Homedroid installs and updates the app.
- `EZ_DATA_DIR`: the data folder (`EZ_Server_Data`) moves to the module's storage folder.
- `EZ_WEBAPP_USERNAME` / `EZ_WEBAPP_PASSWORD`: a password generated once on the phone and shown
  under **Connection details** on the module card.

The playit.gg agent runs directly: Alpine has `/etc/resolv.conf`, so `termux-chroot` is not needed.

---

## BeamMP (BeamNG.drive multiplayer)

The **BeamMP** page runs a [BeamMP](https://beammp.com) server next to Minecraft, with its own
start/stop controls, settings, console and player list. Players need BeamNG.drive and the BeamMP
launcher.

1. Get a free AuthKey at [keymaster.beammp.com](https://keymaster.beammp.com) (sign in with
   Discord, then **Keys → New key**) and paste it in the settings. It is stored on this device
   and never shown again.
2. Pick the map, name, player and car limits, then **Start**. The first start downloads the
   pinned server (v3.9.3, checked against its SHA-256).
3. Players join on TCP and UDP port 30814. For friends outside your network, switch on the
   **PlayIt tunnel for BeamMP**: it uses the same PlayIt link as Minecraft and adds a TCP+UDP
   tunnel. Friends on your Tailscale network can join this device's Tailscale address instead.

On Linux and Android the official server is a glibc program, so the dashboard runs it through a
small glibc runtime from Debian 12's packages (pinned and checked the same way). Windows uses the
official `.exe`. ServerConfig.toml is rewritten from the dashboard's settings before each start.

---

## Run the web app

Set credentials before starting the app:

PowerShell:

```powershell
$env:EZ_WEBAPP_USERNAME = "admin"
$env:EZ_WEBAPP_PASSWORD = "your_secure_password"
```

Command Prompt:

```bat
set EZ_WEBAPP_USERNAME=admin
set EZ_WEBAPP_PASSWORD=your_secure_password
```

Then start the web server:

```bat
.venv\Scripts\python.exe -m uvicorn webapp.app:app --host 0.0.0.0 --port 8000
```

Or, if using the current environment directly:

```bat
python -m uvicorn webapp.app:app --host 0.0.0.0 --port 8000
```

Open in a browser:

```text
http://localhost:8000
```

For LAN access, use the machine IP instead of `localhost`, for example:

```text
http://192.168.1.15:8000
```

Login with the credentials you set in `EZ_WEBAPP_USERNAME` and `EZ_WEBAPP_PASSWORD`.

---

## Web dashboard capabilities

The app exposes a browser interface with:

- loader selection: vanilla, paper, fabric, forge, neoforge
- version list for the selected loader
- RAM and port configuration
- advanced server settings (MOTD, game mode, difficulty, world type, seed, PvP, whitelist, …)
- save config and create server
- start, stop, and restart server
- console command sending and admin shortcuts (op, kick, ban, time, weather, save)
- live console output
- world backups and restore
- worlds: upload a zipped world, keep several worlds side by side, switch, rename, download, delete
- mods/plugins: browse Modrinth by popularity, category or search (server-compatible only), details
  view, one-click install including required dependencies, remove, `.jar` upload (not for vanilla)
- PlayIt tunnel setup, start, and stop (lets friends join without port forwarding)
- optional https link to manage the dashboard from anywhere (Cloudflare quick tunnel)
- LAN/public address display, online player list, and live CPU/RAM charts

---

## Real server lifecycle flow

The browser app uses the same core runtime logic as the launcher:

1. load config from the saved profile
2. resolve the chosen loader and version
3. ensure Java is available for the selected Minecraft version
4. install the server when missing
5. accept the EULA if needed
6. launch the server process with the configured RAM
7. stream server output to the browser console
8. stop, restart, or send commands while running

This is handled in `webapp/routes/server.py` and the lower-level logic in `core/`.

---

## Project structure

```text
core/
  config_store.py
  downloaders.py
  java_manager.py
  modrinth.py
  netinfo.py
  paths.py
  playit.py
  server_process.py

webapp/
  app.py           create_app(): wires services and routers
  services.py      console, alerts, login state, auth dependency
  common.py        shared constants and helpers
  routes/          one module per area (server, worlds, mods, remote, ...)
  pages/           dashboard HTML sections and layout
  auth.py, validation.py, state.py, websocket_manager.py, background.py
  static/          dashboard.css, js/ (api, server, content, settings, console, main)
  templates/       login.html

tests/
  support.py, conftest.py   shared setup (no network, fresh state per test)
  test_*.py                 one file per area

docs/knowledge/  maintainer knowledge base

requirements.txt
README.md
run.bat
```

---

## Security note

This app is intended for local or LAN use.

- sign-in uses a server-side session cookie; after 5 wrong passwords that address is locked out
  for 15 minutes (scripts can still use HTTP Basic auth, with the same lockout)
- credentials must be set through environment variables (`run.bat` prompts for them when unset)
- the PlayIt secret key never leaves the host (`/api/playit/config` returns only the address)
- **Dashboard over the internet (Remote access page)** uses a free Cloudflare quick tunnel: an
  `https://…trycloudflare.com` link, so the password is encrypted in transit. The link changes when
  the tunnel restarts. Anyone with the link can try to sign in, so use a long unique password
  (12+ characters; the Remote page warns about shorter ones) and keep sharing off when you don't
  need it. (PlayIt is used only for the Minecraft connection: its API no longer
  allows creating the plain TCP tunnel a dashboard would need.)
- backup restore only accepts the current server's own backups and only extracts `world/`
- the dashboard pages themselves are public shells; all data and actions require auth
- avoid exposing the port to the public internet without a proper firewall and reverse-proxy setup

### A stable address instead of the random link

- **Your own domain (Cloudflare named tunnel):** Remote access → "Use your own domain". Create a
  tunnel in the Cloudflare dashboard (free plan, needs a domain on Cloudflare), add a public
  hostname such as `mc.example.com` pointing to `http://localhost:8000`, and paste the tunnel token
  and hostname. The address then stays the same after every restart, so bookmarks, the installed
  app and the status page link keep working. Optionally put Cloudflare Access (email one-time
  codes) in front for a second login.
- **Nothing public at all (Tailscale or ZeroTier):** install Tailscale (or ZeroTier) on the host
  and on each friend's device and join them to one private network. The dashboard is then at
  `http://<host's tailnet IP>:8000` and Minecraft at `<host's tailnet IP>:25565` for everyone on
  the network, without PlayIt or Cloudflare. The app already listens on all interfaces
  (`--host 0.0.0.0`), so nothing changes in it; turn "Share this dashboard" off if you use this.

---

## Development and testing

Run the tests (install `requirements-dev.txt` first):

```bat
.venv\Scripts\python.exe -m pytest -q
```

They cover the dashboard and every API area, `core/` helpers, and that every API call made by the dashboard scripts maps to a real route. Tests run in random order, against a temporary data folder (never `EZ_Server_Data/`) and with the network blocked. GitHub Actions runs them on Windows and Ubuntu for every push and pull request.

---

## Example launch in one shell

```powershell
$env:EZ_WEBAPP_USERNAME = "admin"
$env:EZ_WEBAPP_PASSWORD = "very_secure_password"
.venv\Scripts\python.exe -m uvicorn webapp.app:app --host 0.0.0.0 --port 8000
```

Then open:

```text
http://localhost:8000
```

---

## License

MIT. See [LICENSE](LICENSE).
