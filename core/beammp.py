"""BeamMP (BeamNG.drive multiplayer) server: pinned download, glibc runtime, settings and launch.

The official Linux builds are glibc programs. Homedroid's Alpine (musl) and Termux (bionic) can't
load them directly, so on Linux and Android the server runs through a small glibc runtime taken
from Debian 12's packages (ld-linux + libc, libm, libstdc++, libgcc_s), started as
`ld-linux --library-path <runtime> BeamMP-Server`. Everything is pinned and checked against its
SHA-256 before it is used, and installed beside the old copy before it replaces it.

Layout: DATA_DIR/beammp holds settings.json (ours), ServerConfig.toml (written before each start)
and Resources/ (server/client mods); BIN_DIR/beammp holds bin/ (server binary + version stamp) and
glibc/ (runtime).
"""
from __future__ import annotations

import hashlib
import io
import os
import platform
import re
import shutil
import sys
import tarfile

from . import fsutil, hostenv, paths

SERVER_VERSION = "v3.9.3"
SERVER_DOWNLOAD = "https://github.com/BeamMP/BeamMP-Server/releases/download/{version}/{name}"
# asset name -> SHA-256, from the release's asset digests.
SERVER_ASSETS = {
    "windows-x86_64": ("BeamMP-Server.exe", "d090f7b0c55b86127766fd9ce15d9c66d37fbaef0f797d6a4cb237bde09eb87e"),
    "linux-aarch64": ("BeamMP-Server.debian.12.arm64", "c78292f6266a59e825c171d55955205ad25efec874cef2c029e75d83633ae401"),
    "linux-x86_64": ("BeamMP-Server.debian.12.x86_64", "8d24d463542be2e1d0e38c5eb58a1c168aa8c1a1309170a8bbdcdbdc27e2d6f1"),
}

# Debian 12 packages for the glibc runtime: (name, sha1 for snapshot.debian.org, pool path, sha256).
# snapshot.debian.org keeps every file forever (by SHA-1); the pool is a faster fallback while the
# version is current.
GLIBC_RUNTIME_ID = "debian12-glibc-2.36-9+deb12u14"
GLIBC_PACKAGES = {
    "aarch64": [
        ("libc6", "85af57bf1f9fa075163e51c99d9536154c21ab7e",
         "pool/main/g/glibc/libc6_2.36-9+deb12u14_arm64.deb",
         "01f4330719fd4f65580e16ea5a0527f372fca750e8f588d26deaf09f2d3b1cf4"),
        ("libstdc++6", "d0ab5371c1259b637436b4e61381e47385386650",
         "pool/main/g/gcc-12/libstdc++6_12.2.0-14+deb12u1_arm64.deb",
         "26e138c677a985775331373828a6c286c551ff397cb735d00e2383cb273d1cb2"),
        ("libgcc-s1", "6534755fbb89e7bd0ef86c53fce6f34b4f7bfbd4",
         "pool/main/g/gcc-12/libgcc-s1_12.2.0-14+deb12u1_arm64.deb",
         "576926b283613db80168ddf76380a3bd877602778cf0d226caa7bfbfa71eacf3"),
    ],
    "x86_64": [
        ("libc6", "c534c6c7f912b61ca26b7cf4082235a0343b8751",
         "pool/main/g/glibc/libc6_2.36-9+deb12u14_amd64.deb",
         "ba4f88f73dbc3ae9055f3c20f4523bfdbaf1ad13ff95e258924f77d20b4fbedf"),
        ("libstdc++6", "b1d2dc0cd7bcd57fa4b1ea6dd27a40384d45b937",
         "pool/main/g/gcc-12/libstdc++6_12.2.0-14+deb12u1_amd64.deb",
         "5cd3171216d4ab0fc911cfe9c35509bf2dd8f47761c43b7f6a4296701551a24d"),
        ("libgcc-s1", "c72798568b9086ecacf3d46e420c6d90b78ce50d",
         "pool/main/g/gcc-12/libgcc-s1_12.2.0-14+deb12u1_amd64.deb",
         "3016e62cb4b7cd8038822870601f5ed131befe942774d0f745622cc77d8a88f7"),
    ],
}
GLIBC_LOADER = {"aarch64": "ld-linux-aarch64.so.1", "x86_64": "ld-linux-x86-64.so.2"}
SNAPSHOT_URL = "https://snapshot.debian.org/file/{sha1}"
POOL_URL = "https://deb.debian.org/debian/{path}"

DEFAULT_PORT = 30814
STOP_COMMAND = "exit"
# Maps that ship with BeamNG.drive (suggestions; any /levels/<name>/info.json is accepted).
MAPS = (
    "gridmap_v2", "west_coast_usa", "east_coast_usa", "italy", "utah", "jungle_rock_island", "industrial",
    "hirochi_raceway", "automation_test_track", "johnson_valley", "small_island", "driver_training", "derby",
    "smallgrid",
)
DEFAULT_SETTINGS = {
    "name": "EZ BeamMP Server",
    "description": "Hosted with EZ Server Dashboard",
    "port": DEFAULT_PORT,
    "max_players": 8,
    "max_cars": 1,
    "map": "/levels/gridmap_v2/info.json",
    "private": True,
    "allow_guests": True,
    "tags": "Freeroam",
    "auth_key": "",
    "autostart": False,
    "tunnel": False,
}
_MAP_PATTERN = re.compile(r"^/levels/[A-Za-z0-9_\-]{1,64}/info\.json$")
_AUTH_KEY_PATTERN = re.compile(r"^[A-Za-z0-9\-]{8,64}$")
# CA bundles to point OpenSSL at (the server's static OpenSSL looks in Debian's paths otherwise).
_CA_BUNDLES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem", "/etc/pki/tls/certs/ca-bundle.crt")


# ---------- Paths ----------
def base_dir() -> str:
    return os.path.join(paths.DATA_DIR, "beammp")


def bin_dir() -> str:
    """Programs live under paths.BIN_DIR (internal storage on Android), not with the server's data."""
    return os.path.join(paths.BIN_DIR, "beammp", "bin")


def runtime_dir() -> str:
    return os.path.join(paths.BIN_DIR, "beammp", "glibc")


def _settings_path() -> str:
    return os.path.join(base_dir(), "settings.json")


# ---------- Platform ----------
def platform_key() -> str:
    """Which server build this host needs, e.g. "linux-aarch64". Raises RuntimeError if none."""
    machine = platform.machine().lower()
    arch = {"arm64": "aarch64", "aarch64": "aarch64", "amd64": "x86_64", "x86_64": "x86_64", "x64": "x86_64"}.get(machine)
    system = "windows" if hostenv.is_windows() else "linux" if sys.platform.startswith("linux") else sys.platform
    key = f"{system}-{arch}"
    if arch is None or key not in SERVER_ASSETS:
        raise RuntimeError(f"BeamMP has no server build for this device ({system}, {machine}). "
                           f"It runs on 64-bit ARM or x86 Linux/Android and on 64-bit Windows.")
    return key


def needs_glibc_runtime(key: str) -> bool:
    return key.startswith("linux-")


def _arch(key: str) -> str:
    return key.split("-", 1)[1]


def server_path(key: str) -> str:
    return os.path.join(bin_dir(), "BeamMP-Server.exe" if key.startswith("windows") else "BeamMP-Server")


# ---------- Settings ----------
def load_settings() -> dict:
    stored = fsutil.read_json(_settings_path(), {})
    settings = dict(DEFAULT_SETTINGS)
    if isinstance(stored, dict):
        settings.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
    return settings


def public_settings(settings: dict) -> dict:
    """Settings safe to show: the AuthKey is replaced by whether one is set."""
    shown = {k: v for k, v in settings.items() if k != "auth_key"}
    shown["auth_key_set"] = bool(settings.get("auth_key"))
    return shown


def validate_settings(update: dict, current: dict) -> dict:
    """Merge `update` into `current`; raise ValueError with a readable message on bad input.

    auth_key: a new key replaces the old one; "" keeps it; None or clear_auth_key=True removes it.
    """
    if not isinstance(update, dict):
        raise ValueError("Settings must be a JSON object.")
    unknown = set(update) - set(DEFAULT_SETTINGS) - {"clear_auth_key"}
    if unknown:
        raise ValueError(f"Unknown setting(s): {', '.join(sorted(unknown))}.")
    merged = dict(current)

    def text(key, limit, allow_empty=False):
        value = update[key]
        if not isinstance(value, str):
            raise ValueError(f"{key} must be text.")
        value = value.strip()
        if (not value and not allow_empty) or len(value) > limit or any(ch in value for ch in '"\\\n\r'):
            raise ValueError(f"{key} must be 1-{limit} characters, without quotes, backslashes or line breaks.")
        return value

    def number(key, low, high):
        value = update[key]
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise ValueError(f"{key} must be a whole number.")
        try:
            value = int(value)
        except ValueError:
            raise ValueError(f"{key} must be a whole number.") from None
        if not low <= value <= high:
            raise ValueError(f"{key} must be between {low} and {high}.")
        return value

    if "name" in update:
        merged["name"] = text("name", 64)
    if "description" in update:
        merged["description"] = text("description", 256, allow_empty=True)
    if "tags" in update:
        merged["tags"] = text("tags", 64, allow_empty=True)
    if "port" in update:
        merged["port"] = number("port", 1024, 65535)
    if "max_players" in update:
        merged["max_players"] = number("max_players", 1, 64)
    if "max_cars" in update:
        merged["max_cars"] = number("max_cars", 1, 20)
    if "map" in update:
        value = update["map"]
        if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", value.strip()):
            value = f"/levels/{value.strip()}/info.json"  # a bare map name
        if not isinstance(value, str) or not _MAP_PATTERN.fullmatch(value.strip()):
            raise ValueError("map must be a map name or a path like /levels/gridmap_v2/info.json.")
        merged["map"] = value.strip()
    for key in ("private", "allow_guests", "autostart", "tunnel"):
        if key in update:
            if not isinstance(update[key], bool):
                raise ValueError(f"{key} must be true or false.")
            merged[key] = update[key]
    if update.get("clear_auth_key") is True or ("auth_key" in update and update["auth_key"] is None):
        merged["auth_key"] = ""
    elif "auth_key" in update and update["auth_key"] != "":
        key = update["auth_key"]
        if not isinstance(key, str) or not _AUTH_KEY_PATTERN.fullmatch(key.strip()):
            raise ValueError("The AuthKey looks wrong: copy it from keymaster.beammp.com (letters, digits and dashes).")
        merged["auth_key"] = key.strip()
    return merged


def save_settings(settings: dict) -> None:
    os.makedirs(base_dir(), exist_ok=True)
    fsutil.write_json_atomic(_settings_path(), {k: settings[k] for k in DEFAULT_SETTINGS if k in settings})


def _toml_string(value: str) -> str:
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def server_config_toml(settings: dict) -> str:
    """ServerConfig.toml for these settings (BeamMP adds any key it misses on start)."""
    general = [
        ("Name", _toml_string(settings["name"])),
        ("Description", _toml_string(settings["description"])),
        ("Tags", _toml_string(settings["tags"])),
        ("Port", str(int(settings["port"]))),
        ("IP", _toml_string("0.0.0.0")),
        ("AuthKey", _toml_string(settings["auth_key"])),
        ("Private", "true" if settings["private"] else "false"),
        ("AllowGuests", "true" if settings["allow_guests"] else "false"),
        ("MaxPlayers", str(int(settings["max_players"]))),
        ("MaxCars", str(int(settings["max_cars"]))),
        ("Map", _toml_string(settings["map"])),
        ("ResourceFolder", _toml_string("Resources")),
        ("LogChat", "true"),
        ("Debug", "false"),
    ]
    lines = ["# Written by EZ Server Dashboard before each start; change settings on its BeamMP page.",
             "[General]"]
    lines += [f"{key} = {value}" for key, value in general]
    lines += ["", "[Misc]", "ImScaredOfUpdates = true", "UpdateReminderTime = \"30s\"", ""]
    return "\n".join(lines)


def write_server_config(settings: dict) -> str:
    path = os.path.join(base_dir(), "ServerConfig.toml")
    os.makedirs(os.path.join(base_dir(), "Resources", "Server"), exist_ok=True)
    os.makedirs(os.path.join(base_dir(), "Resources", "Client"), exist_ok=True)
    fsutil.write_text_atomic(path, server_config_toml(settings))
    return path


# ---------- Install ----------
def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_verified(urls, dest: str, sha256: str, log) -> None:
    """Download the first URL that works to dest (via .part) and check its SHA-256."""
    from .downloaders import download
    errors = []
    for url in urls:
        tmp = dest + ".new"
        try:
            download(url, tmp, log=log)
            actual = _sha256_file(tmp)
            if actual != sha256:
                raise RuntimeError(f"checksum mismatch (got {actual})")
            os.replace(tmp, dest)
            return
        except Exception as exc:  # try the next mirror
            errors.append(f"{url}: {exc}")
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    raise RuntimeError("Download failed: " + " | ".join(errors))


def server_installed(key: str | None = None) -> bool:
    try:
        key = key or platform_key()
    except RuntimeError:
        return False
    stamp = os.path.join(bin_dir(), ".version")
    ok = os.path.isfile(server_path(key)) and _read(stamp) == SERVER_VERSION
    if ok and needs_glibc_runtime(key):
        ok = _read(os.path.join(runtime_dir(), ".runtime")) == GLIBC_RUNTIME_ID
    return ok


def installed_version() -> str:
    return _read(os.path.join(bin_dir(), ".version"))


def _read(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def install(log=print) -> str:
    """Install (or update) the pinned server and, on Linux/Android, its glibc runtime. Returns the key."""
    key = platform_key()
    if needs_glibc_runtime(key) and _read(os.path.join(runtime_dir(), ".runtime")) != GLIBC_RUNTIME_ID:
        install_glibc_runtime(_arch(key), log)
    if _read(os.path.join(bin_dir(), ".version")) != SERVER_VERSION or not os.path.isfile(server_path(key)):
        name, sha256 = SERVER_ASSETS[key]
        os.makedirs(bin_dir(), exist_ok=True)
        log(f"Downloading the BeamMP server {SERVER_VERSION} ({name})...")
        _download_verified([SERVER_DOWNLOAD.format(version=SERVER_VERSION, name=name)], server_path(key), sha256, log)
        if not key.startswith("windows"):
            os.chmod(server_path(key), 0o755)
        fsutil.write_text_atomic(os.path.join(bin_dir(), ".version"), SERVER_VERSION)  # stamp last
        log(f"BeamMP server {SERVER_VERSION} installed.")
    return key


def _ar_members(data: bytes) -> dict:
    """Members of a Debian package (a Unix ar archive)."""
    if data[:8] != b"!<arch>\n":
        raise RuntimeError("not a Debian package")
    out, i = {}, 8
    while i + 60 <= len(data):
        header = data[i:i + 60]
        name = header[:16].decode("ascii", "replace").strip().rstrip("/")
        size = int(header[48:58].decode("ascii").strip())
        out[name] = data[i + 60:i + 60 + size]
        i += 60 + size + (size & 1)
    return out


def extract_shared_libraries(deb: bytes) -> dict:
    """{file name: bytes} for the loader and shared libraries in a Debian package, symlinks resolved."""
    members = _ar_members(deb)
    data_name = next((n for n in members if n.startswith("data.tar")), None)
    if data_name is None:
        raise RuntimeError("Debian package has no data archive")
    files, links = {}, {}
    with tarfile.open(fileobj=io.BytesIO(members[data_name])) as tar:
        for item in tar.getmembers():
            name = os.path.basename(item.name)
            # Only the loader and libraries: glibc's gconv charset modules (and gdb helpers) aren't needed.
            if ".so" not in name or "/gdb/" in item.name or "/gconv/" in item.name \
                    or not name.startswith(("ld-", "lib")):
                continue
            if item.isfile():
                files[item.name.lstrip("./")] = tar.extractfile(item).read()
            elif item.issym():
                links[item.name.lstrip("./")] = item.linkname
    libs = {os.path.basename(p): b for p, b in files.items()}
    for path, target in links.items():
        resolved = os.path.normpath(os.path.join(os.path.dirname(path), target)).replace("\\", "/")
        if resolved in files:
            libs.setdefault(os.path.basename(path), files[resolved])
    return libs


def install_glibc_runtime(arch: str, log=print) -> None:
    """Fetch the pinned Debian packages, check them, and swap in a fresh runtime folder."""
    packages = GLIBC_PACKAGES.get(arch)
    if not packages:
        raise RuntimeError(f"No glibc runtime for {arch}.")
    log("Downloading the glibc runtime for BeamMP (Debian 12 libraries)...")
    staging = runtime_dir() + ".new"
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    try:
        for name, sha1, pool_path, sha256 in packages:
            deb_path = os.path.join(staging, f"{name}.deb")
            _download_verified([SNAPSHOT_URL.format(sha1=sha1), POOL_URL.format(path=pool_path)], deb_path, sha256, log)
            with open(deb_path, "rb") as f:
                libs = extract_shared_libraries(f.read())
            os.remove(deb_path)
            for lib_name, data in libs.items():
                with open(os.path.join(staging, lib_name), "wb") as out:
                    out.write(data)
                os.chmod(os.path.join(staging, lib_name), 0o755)
        if not os.path.isfile(os.path.join(staging, GLIBC_LOADER[arch])):
            raise RuntimeError("The glibc runtime has no loader.")
        with open(os.path.join(staging, ".runtime"), "w", encoding="utf-8") as f:
            f.write(GLIBC_RUNTIME_ID)
        old = runtime_dir() + ".old"
        shutil.rmtree(old, ignore_errors=True)
        if os.path.isdir(runtime_dir()):
            os.replace(runtime_dir(), old)
        os.replace(staging, runtime_dir())
        shutil.rmtree(old, ignore_errors=True)
        log("glibc runtime ready.")
    finally:
        shutil.rmtree(staging, ignore_errors=True)


# ---------- Launch ----------
def launch_command(key: str) -> list[str]:
    """Command line for the server (run with cwd=base_dir())."""
    exe = server_path(key)
    if not needs_glibc_runtime(key):
        return [exe]
    runtime = runtime_dir()
    command = [os.path.join(runtime, GLIBC_LOADER[_arch(key)]), "--library-path", runtime, exe]
    # Termux has no /etc/resolv.conf for glibc's DNS; termux-chroot mounts Termux's etc/ over /etc.
    wrapper = shutil.which("termux-chroot") if hostenv.is_termux() else None
    return [wrapper, *command] if wrapper else command


def launch_env() -> dict:
    env = dict(os.environ)
    candidates = list(_CA_BUNDLES)
    if hostenv.is_termux():
        candidates.insert(0, os.path.join(hostenv.termux_prefix(), "etc", "tls", "cert.pem"))
    bundle = next((p for p in candidates if os.path.isfile(p)), None)
    if bundle:
        env.setdefault("SSL_CERT_FILE", bundle)
    return env


# ---------- Console ----------
_PLAYER_JOIN = re.compile(r"\b(?P<name>[A-Za-z0-9_\-]{1,32}) is now synced!")
_PLAYER_LEFT = re.compile(r"\b(?P<name>[A-Za-z0-9_\-]{1,32}) (?:Connection Terminated|disconnected|left the server)")
_STARTED = ("ALL SYSTEMS STARTED SUCCESSFULLY", "Vehicle data network online")


def player_event(line: str):
    """("joined"|"left", name) for a console line, or None."""
    match = _PLAYER_JOIN.search(line)
    if match:
        return "joined", match.group("name")
    match = _PLAYER_LEFT.search(line)
    if match:
        return "left", match.group("name")
    return None


def is_started_line(line: str) -> bool:
    return any(marker in line for marker in _STARTED)


def is_auth_problem(line: str) -> bool:
    """The backend refused the AuthKey (best-effort match on the server's log wording)."""
    lowered = line.lower()
    return ("refused" in lowered and "key" in lowered) or "invalid key" in lowered or "authkey is invalid" in lowered
