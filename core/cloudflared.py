"""Cloudflare quick tunnel: an https:// link to the web dashboard, no account needed.

`cloudflared tunnel --url http://127.0.0.1:<port>` prints a random https://<words>.trycloudflare.com
address; traffic is encrypted between the browser and Cloudflare. The address changes every time
cloudflared restarts. Quick tunnels are meant for testing/personal use and have no uptime guarantee.

Binary: Termux -> `pkg install cloudflared` (patched for Android; installed automatically); Windows/Linux -> downloaded from
the official GitHub releases into EZ_Server_Data/ if not already on PATH.
"""
import os
import platform
import re
import shutil
import subprocess
import threading

from . import fsutil, hostenv, paths

RELEASE_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/{}"
# Named-tunnel tokens are base64 JSON ("eyJ...") from the Cloudflare dashboard.
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_\-=.+/]{50,4096}$")
HOSTNAME_PATTERN = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
URL_PATTERN = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def _asset_name():
    """Release asset for this host, e.g. cloudflared-windows-amd64.exe."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = {
        "amd64": "amd64", "x86_64": "amd64", "x64": "amd64",
        "arm64": "arm64", "aarch64": "arm64",
        "armv7l": "arm", "armv7": "arm", "armhf": "arm",
        "x86": "386", "i386": "386", "i686": "386",
    }.get(machine)
    if arch is None:
        raise RuntimeError(f"cloudflared is not available for this CPU: {machine!r}")
    if system.startswith("win"):
        return f"cloudflared-windows-{arch}.exe"
    if system == "linux":
        return f"cloudflared-linux-{arch}"
    raise RuntimeError(f"cloudflared is not available for platform {system!r}")


def ensure_binary(log=print):
    """Return a cloudflared executable: on PATH, else `pkg install` on Termux, else downloaded."""
    on_path = shutil.which("cloudflared")
    if on_path:
        return on_path
    if hostenv.is_termux():
        hostenv.termux_install("cloudflared", log)  # Termux ships a build patched for Android
        on_path = shutil.which("cloudflared")
        if not on_path:
            raise RuntimeError("cloudflared was installed but is not on PATH. Restart Termux and try again.")
        return on_path
    path = os.path.join(paths.BIN_DIR, _asset_name())
    if not os.path.exists(path):
        paths.ensure_dirs()
        os.makedirs(paths.BIN_DIR, exist_ok=True)
        log("Downloading cloudflared (one time, about 50 MB)...")
        from .downloaders import download
        download(RELEASE_URL.format(_asset_name()), path, log=log)
    if os.name != "nt":
        os.chmod(path, 0o755)
    return path


def find_url(line):
    """The trycloudflare.com address in a cloudflared log line, or None."""
    match = URL_PATTERN.search(line)
    return match.group(0) if match else None


# ---------- Named tunnel (FEAT-17): the owner's own domain, same address after every restart ----------
def _token_path():
    return os.path.join(paths.DATA_DIR, "cloudflare_tunnel.json")


def load_token():
    data = fsutil.read_json(_token_path(), {})
    return str(data.get("token") or "") if isinstance(data, dict) else ""


def save_token(token):
    """Store the named-tunnel token (secret: never returned by the API). Raises ValueError if malformed."""
    token = token.strip()
    if not TOKEN_PATTERN.match(token):
        raise ValueError("That doesn't look like a Cloudflare tunnel token (it starts with eyJ and is long).")
    paths.ensure_dirs()
    fsutil.write_json_atomic(_token_path(), {"token": token})


def forget_token():
    try:
        os.remove(_token_path())
    except FileNotFoundError:
        pass


class NamedTunnel:
    """Runs `cloudflared tunnel run` for a tunnel created in the Cloudflare dashboard.

    The public hostname is configured there; this only reports https://<hostname> once the first
    connection to Cloudflare is registered. The token goes through the TUNNEL_TOKEN environment
    variable, so it doesn't show up in the process list.
    """

    def __init__(self, hostname, on_url, on_output, on_exit):
        self.hostname = hostname
        self.on_url = on_url
        self.on_output = on_output
        self.on_exit = on_exit
        self.proc = None
        self.url = None

    def is_running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, binary, token):
        self.proc = subprocess.Popen(
            [binary, "tunnel", "--no-autoupdate", "run"],
            env={**os.environ, "TUNNEL_TOKEN": token},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            creationflags=CREATE_NO_WINDOW)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        for line in self.proc.stdout:
            line = line.rstrip("\n")
            if self.url is None and "Registered tunnel connection" in line:
                self.url = f"https://{self.hostname}"
                self.on_url(self.url)
            self.on_output(line)
        self.on_exit(self.proc.wait())

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()


class QuickTunnel:
    """Runs `cloudflared tunnel --url` and reports the public address once it is assigned."""

    def __init__(self, on_url, on_output, on_exit):
        self.on_url = on_url
        self.on_output = on_output
        self.on_exit = on_exit
        self.proc = None
        self.url = None

    def is_running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, binary, local_port):
        self.proc = subprocess.Popen(
            [binary, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{local_port}"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            creationflags=CREATE_NO_WINDOW)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        # The address is printed a few seconds before the tunnel can serve it. Announcing it early
        # makes browsers look it up too soon and cache "name not found" for minutes, so on_url is
        # only called once the first connection to Cloudflare is registered.
        pending_url = None
        registered = False
        for line in self.proc.stdout:
            line = line.rstrip("\n")
            if pending_url is None:
                pending_url = find_url(line)
            if "Registered tunnel connection" in line:
                registered = True
            if self.url is None and pending_url and registered:
                self.url = pending_url
                self.on_url(pending_url)
            self.on_output(line)
        self.on_exit(self.proc.wait())

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()
