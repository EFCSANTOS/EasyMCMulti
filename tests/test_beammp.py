"""BeamMP server: platform builds, settings, glibc runtime install, routes and the PlayIt tunnel."""
import hashlib
import io
import lzma
import tarfile

from support import *  # noqa: F401,F403
from core import beammp, hostenv

OWNER = ("admin", "s3cret-pass")
GOOD_KEY = "0a1b2c3d-4e5f-6789-abcd-ef0123456789"


# ---------- helpers ----------
def _deb(files, links=()):
    """A minimal Debian package: ar archive with debian-binary, control and an xz data tarball."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for name, target in links:
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tar.addfile(info)
    members = [("debian-binary", b"2.0\n"), ("control.tar.xz", lzma.compress(b"")),
               ("data.tar.xz", lzma.compress(raw.getvalue()))]
    out = io.BytesIO()
    out.write(b"!<arch>\n")
    for name, data in members:
        header = f"{name + '/':<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n".encode()
        out.write(header + data + (b"\n" if len(data) % 2 else b""))
    return out.getvalue()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def linux_arm(monkeypatch):
    monkeypatch.setattr(beammp.platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(beammp.hostenv, "is_windows", lambda: False)
    monkeypatch.setattr(beammp.hostenv, "is_termux", lambda: False)
    monkeypatch.setattr(beammp.sys, "platform", "linux")


@pytest.fixture
def fake_release(monkeypatch, linux_arm):
    """Pinned server + glibc packages replaced by small fakes; returns the list of downloaded URLs."""
    server = b"\x7fELF fake beammp server"
    libc = _deb({"./lib/aarch64-linux-gnu/ld-linux-aarch64.so.1": b"loader",
                 "./lib/aarch64-linux-gnu/libc.so.6": b"libc"},
                links=[("./lib/ld-linux-aarch64.so.1", "aarch64-linux-gnu/ld-linux-aarch64.so.1")])
    stdcxx = _deb({"./usr/lib/aarch64-linux-gnu/libstdc++.so.6.0.30": b"stdc++",
                   "./usr/share/gdb/auto-load/usr/lib/aarch64-linux-gnu/libstdc++.so.6.0.30-gdb.py": b"gdb"},
                  links=[("./usr/lib/aarch64-linux-gnu/libstdc++.so.6", "libstdc++.so.6.0.30")])
    blobs = {"server": server, "libc6": libc, "libstdc++6": stdcxx}
    monkeypatch.setattr(beammp, "SERVER_ASSETS", {"linux-aarch64": ("BeamMP-Server.debian.12.arm64", _sha(server))})
    monkeypatch.setattr(beammp, "GLIBC_PACKAGES", {"aarch64": [
        ("libc6", "sha1-libc", "pool/libc6.deb", _sha(libc)),
        ("libstdc++6", "sha1-stdcxx", "pool/libstdcxx.deb", _sha(stdcxx)),
    ]})
    urls = []

    def fake_download(url, dest, log=print, progress=None):
        urls.append(url)
        if "BeamMP-Server" in url:
            data = blobs["server"]
        elif "libc6" in url or "sha1-libc" in url:
            data = blobs["libc6"]
        else:
            data = blobs["libstdc++6"]
        with open(dest, "wb") as f:
            f.write(data)
        return dest

    monkeypatch.setattr(downloaders, "download", fake_download)
    return urls, blobs


# ---------- platform ----------
@pytest.mark.parametrize("system,machine,expected", [
    ("linux", "aarch64", "linux-aarch64"), ("linux", "arm64", "linux-aarch64"),
    ("linux", "x86_64", "linux-x86_64"), ("win32", "AMD64", "windows-x86_64"),
])
def test_platform_key_picks_the_matching_build(monkeypatch, system, machine, expected):
    monkeypatch.setattr(beammp.platform, "machine", lambda: machine)
    monkeypatch.setattr(beammp.hostenv, "is_windows", lambda: system == "win32")
    monkeypatch.setattr(beammp.sys, "platform", system)
    assert beammp.platform_key() == expected
    assert beammp.needs_glibc_runtime(expected) is expected.startswith("linux")


def test_unsupported_device_is_explained(monkeypatch):
    monkeypatch.setattr(beammp.platform, "machine", lambda: "armv7l")
    monkeypatch.setattr(beammp.hostenv, "is_windows", lambda: False)
    monkeypatch.setattr(beammp.sys, "platform", "linux")
    with pytest.raises(RuntimeError, match="64-bit"):
        beammp.platform_key()


def test_every_pinned_hash_is_sha256():
    hashes = [sha for _name, sha in beammp.SERVER_ASSETS.values()]
    hashes += [pkg[3] for pkgs in beammp.GLIBC_PACKAGES.values() for pkg in pkgs]
    assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes)
    for pkgs in beammp.GLIBC_PACKAGES.values():
        assert [p[0] for p in pkgs] == ["libc6", "libstdc++6", "libgcc-s1"]
        assert all(re.fullmatch(r"[0-9a-f]{40}", p[1]) for p in pkgs)


# ---------- settings ----------
def test_settings_validation_and_auth_key_handling():
    current = dict(beammp.DEFAULT_SETTINGS)
    merged = beammp.validate_settings({"name": " Track day ", "port": "30815", "map": "italy",
                                       "auth_key": GOOD_KEY, "private": False}, current)
    assert merged["name"] == "Track day" and merged["port"] == 30815
    assert merged["map"] == "/levels/italy/info.json"
    assert merged["auth_key"] == GOOD_KEY and merged["private"] is False
    assert beammp.validate_settings({"auth_key": ""}, merged)["auth_key"] == GOOD_KEY, "empty keeps the key"
    assert beammp.validate_settings({"clear_auth_key": True}, merged)["auth_key"] == ""
    for bad in ({"port": 80}, {"port": True}, {"max_players": 0}, {"max_cars": 99}, {"map": "../../etc"},
                {"name": 'a "quoted" name'}, {"name": ""}, {"auth_key": "short"}, {"private": "yes"},
                {"surprise": 1}):
        with pytest.raises(ValueError):
            beammp.validate_settings(bad, merged)


def test_public_settings_never_include_the_key():
    shown = beammp.public_settings({**beammp.DEFAULT_SETTINGS, "auth_key": GOOD_KEY})
    assert "auth_key" not in shown and shown["auth_key_set"] is True
    assert GOOD_KEY not in json.dumps(shown)


def test_server_config_toml_has_the_settings():
    text = beammp.server_config_toml({**beammp.DEFAULT_SETTINGS, "auth_key": GOOD_KEY, "max_players": 4,
                                      "private": False, "name": "Fast cars"})
    assert "[General]" in text and "[Misc]" in text
    assert f'AuthKey = "{GOOD_KEY}"' in text
    assert "MaxPlayers = 4" in text and "Private = false" in text and 'Name = "Fast cars"' in text
    assert "Port = 30814" in text and 'Map = "/levels/gridmap_v2/info.json"' in text


def test_settings_round_trip_on_disk():
    settings = beammp.validate_settings({"name": "Saved", "auth_key": GOOD_KEY}, beammp.load_settings())
    beammp.save_settings(settings)
    assert beammp.load_settings()["name"] == "Saved"
    assert beammp.load_settings()["auth_key"] == GOOD_KEY


# ---------- install ----------
def test_debian_package_libraries_are_extracted_with_symlinks_resolved():
    deb = _deb({"./usr/lib/x/libstdc++.so.6.0.30": b"real", "./usr/share/doc/readme": b"doc"},
               links=[("./usr/lib/x/libstdc++.so.6", "libstdc++.so.6.0.30")])
    libs = beammp.extract_shared_libraries(deb)
    assert libs == {"libstdc++.so.6.0.30": b"real", "libstdc++.so.6": b"real"}
    with pytest.raises(RuntimeError):
        beammp.extract_shared_libraries(b"not a deb")


def test_install_fetches_server_and_runtime_once(fake_release):
    urls, blobs = fake_release
    key = beammp.install(log=lambda line: None)
    assert key == "linux-aarch64"
    assert beammp.server_installed(key)
    assert open(beammp.server_path(key), "rb").read() == blobs["server"]
    runtime = beammp.runtime_dir()
    for lib in ("ld-linux-aarch64.so.1", "libc.so.6", "libstdc++.so.6", "libstdc++.so.6.0.30"):
        assert os.path.isfile(os.path.join(runtime, lib)), lib
    assert not os.path.exists(os.path.join(runtime, "libstdc++.so.6.0.30-gdb.py"))
    assert any(u.startswith("https://snapshot.debian.org/file/") for u in urls), "snapshot is tried first"
    count = len(urls)
    beammp.install(log=lambda line: None)
    assert len(urls) == count, "an installed copy is not downloaded again"


def test_install_falls_back_to_the_debian_pool(fake_release, monkeypatch):
    urls, blobs = fake_release
    real = downloaders.download

    def snapshot_down(url, dest, log=print, progress=None):
        if "snapshot.debian.org" in url:
            raise OSError("snapshot unreachable")
        return real(url, dest, log=log, progress=progress)

    monkeypatch.setattr(downloaders, "download", snapshot_down)
    beammp.install(log=lambda line: None)
    assert beammp.server_installed()
    assert any(u.startswith("https://deb.debian.org/debian/pool/") for u in urls)


def test_bad_checksum_installs_nothing(fake_release, monkeypatch):
    monkeypatch.setattr(beammp, "SERVER_ASSETS", {"linux-aarch64": ("BeamMP-Server.debian.12.arm64", "0" * 64)})
    with pytest.raises(RuntimeError, match="checksum"):
        beammp.install(log=lambda line: None)
    assert not beammp.server_installed()
    assert not os.path.exists(beammp.server_path("linux-aarch64"))
    assert not os.path.exists(beammp.server_path("linux-aarch64") + ".new")


def test_launch_command_uses_the_glibc_loader(linux_arm, monkeypatch):
    command = beammp.launch_command("linux-aarch64")
    assert command[0].endswith("ld-linux-aarch64.so.1")
    assert command[1:3] == ["--library-path", beammp.runtime_dir()]
    assert command[3] == beammp.server_path("linux-aarch64")
    assert beammp.launch_command("windows-x86_64") == [beammp.server_path("windows-x86_64")]
    monkeypatch.setattr(beammp.hostenv, "is_termux", lambda: True)
    monkeypatch.setattr(beammp.shutil, "which", lambda name: "/usr/bin/termux-chroot")
    assert beammp.launch_command("linux-aarch64")[0] == "/usr/bin/termux-chroot"


def test_console_parsing():
    assert beammp.player_event("[INFO] Steve is now synced!") == ("joined", "Steve")
    assert beammp.player_event("[INFO] Steve Connection Terminated") == ("left", "Steve")
    assert beammp.player_event("[INFO] chat: hello") is None
    assert beammp.is_started_line("[INFO] ALL SYSTEMS STARTED SUCCESSFULLY, EVERYTHING IS OKAY")
    assert beammp.is_auth_problem("[ERROR] Backend REFUSED the auth key.")
    assert not beammp.is_auth_problem("[INFO] Authentication successful")


# ---------- routes ----------
class FakeBeamProcess:
    instances: list["FakeBeamProcess"] = []

    def __init__(self, args, cwd, on_output, on_exit, stop_command="stop", env=None):
        self.args, self.cwd, self.on_output, self.on_exit = args, cwd, on_output, on_exit
        self.stop_command = stop_command
        self.env = env or {}
        self.sent = []
        self.running = False
        FakeBeamProcess.instances.append(self)

    def start(self):
        self.running = True
        self.on_output("[INFO] ALL SYSTEMS STARTED SUCCESSFULLY, EVERYTHING IS OKAY")

    def is_running(self):
        return self.running

    def send(self, command):
        self.sent.append(command)
        if command == self.stop_command:
            self.exit(0)

    def stop(self):
        self.send(self.stop_command)

    def kill(self):
        self.exit(-9)

    def exit(self, code):
        if self.running:
            self.running = False
            self.on_exit(code)


@pytest.fixture
def beam(monkeypatch, linux_arm):
    from webapp.routes import beammp as beammp_routes  # noqa: F401
    FakeBeamProcess.instances = []
    monkeypatch.setattr(beammp, "install", lambda log=print: "linux-aarch64")
    monkeypatch.setattr(beammp, "server_installed", lambda key=None: True)
    monkeypatch.setattr("webapp.routes.beammp.ServerProcess", FakeBeamProcess)
    bs = app.state.beammp
    bs.__init__()
    yield bs
    if bs.process is not None and bs.process.is_running():
        bs.process.exit(0)
    bs.__init__()


def _wait_beam(bs):
    assert _wait_until(lambda: not bs.lock.locked(), 3.0)


def test_status_hides_the_key_and_reports_defaults(beam):
    beammp.save_settings({**beammp.DEFAULT_SETTINGS, "auth_key": GOOD_KEY})
    data = client.get("/api/beammp", auth=OWNER).json()
    assert data["supported"] is True and data["state"] == "stopped"
    assert data["settings"]["auth_key_set"] is True
    assert GOOD_KEY not in json.dumps(data)
    assert data["lan_address"].endswith(":30814")


def test_settings_route_validates(beam):
    response = client.put("/api/beammp/settings", auth=OWNER, json={"port": 80})
    assert response.status_code == 400 and "port" in response.json()["detail"]
    response = client.put("/api/beammp/settings", auth=OWNER, json={"name": "Club", "auth_key": GOOD_KEY})
    assert response.status_code == 200
    assert response.json()["settings"]["name"] == "Club"
    assert beammp.load_settings()["auth_key"] == GOOD_KEY


def test_start_needs_a_key(beam):
    response = client.post("/api/beammp/start", auth=OWNER)
    assert response.status_code == 400 and "AuthKey" in response.json()["detail"]


def test_start_command_and_stop(beam):
    beammp.save_settings({**beammp.DEFAULT_SETTINGS, "auth_key": GOOD_KEY, "max_players": 3})
    assert client.post("/api/beammp/start", auth=OWNER).status_code == 200
    _wait_beam(beam)
    proc = FakeBeamProcess.instances[-1]
    assert beam.state == "running"
    assert proc.stop_command == "exit"
    assert proc.cwd == beammp.base_dir()
    config = open(os.path.join(beammp.base_dir(), "ServerConfig.toml"), encoding="utf-8").read()
    assert f'AuthKey = "{GOOD_KEY}"' in config and "MaxPlayers = 3" in config
    assert client.post("/api/beammp/start", auth=OWNER).status_code == 409

    proc.on_output("[INFO] Ana is now synced!")
    assert client.get("/api/beammp", auth=OWNER).json()["players"] == ["Ana"]
    assert client.post("/api/beammp/command", auth=OWNER, json={"command": "say hi"}).status_code == 200
    assert "say hi" in proc.sent
    assert client.post("/api/beammp/command", auth=OWNER, json={"command": "a\nb"}).status_code == 400
    lines = client.get("/api/beammp/console", auth=OWNER).json()["lines"]
    assert any("ALL SYSTEMS STARTED" in line for line in lines)

    assert client.post("/api/beammp/stop", auth=OWNER).status_code == 200
    _wait_beam(beam)
    assert "exit" in proc.sent and beam.state == "stopped" and not beam.players
    assert client.post("/api/beammp/stop", auth=OWNER).status_code == 409


def test_unexpected_exit_is_a_crash_and_alerts(beam, monkeypatch):
    alerts = []
    monkeypatch.setattr(app.state.services, "notify", lambda *args, **kwargs: alerts.append(args))
    beammp.save_settings({**beammp.DEFAULT_SETTINGS, "auth_key": GOOD_KEY})
    client.post("/api/beammp/start", auth=OWNER)
    _wait_beam(beam)
    FakeBeamProcess.instances[-1].exit(1)
    status = client.get("/api/beammp", auth=OWNER).json()
    assert status["state"] == "crashed" and "exit code 1" in status["error"]
    assert alerts and alerts[0][1] == "BeamMP server stopped"


def test_refused_auth_key_is_explained(beam):
    beammp.save_settings({**beammp.DEFAULT_SETTINGS, "auth_key": GOOD_KEY})
    client.post("/api/beammp/start", auth=OWNER)
    _wait_beam(beam)
    FakeBeamProcess.instances[-1].on_output("[ERROR] Backend REFUSED the auth key.")
    assert "keymaster.beammp.com" in client.get("/api/beammp", auth=OWNER).json()["error"]


def test_failed_install_is_reported(beam, monkeypatch):
    def broken(log=print):
        raise RuntimeError("Download failed: offline")

    monkeypatch.setattr(beammp, "install", broken)
    beammp.save_settings({**beammp.DEFAULT_SETTINGS, "auth_key": GOOD_KEY})
    client.post("/api/beammp/start", auth=OWNER)
    _wait_beam(beam)
    status = client.get("/api/beammp", auth=OWNER).json()
    assert status["state"] == "stopped" and "offline" in status["error"]


def test_beammp_routes_are_owner_only(beam):
    response = client.get("/api/beammp")
    assert response.status_code == 401


# ---------- PlayIt ----------
def test_custom_tunnel_body_targets_the_local_port():
    body = playit.custom_tunnel_body("agent-1", "EZ BeamMP", 30814)
    assert body["ports"] == {"type": "custom-both", "details": 30814}
    fields = {f["name"]: f["value"] for f in body["origin"]["data"]["config"]["fields"]}
    assert fields == {"local_ip": "127.0.0.1", "local_port": "30814"}
    assert body["origin"]["data"]["agent_id"] == "agent-1"
    with pytest.raises(ValueError):
        playit.custom_tunnel_body("agent-1", "x", 1, port_type="sctp")


def test_custom_tunnel_is_created_with_the_v1_api_and_reused(monkeypatch):
    calls = []
    tunnels = []

    def fake_api(path, body, secret=None):
        calls.append(path)
        if path == "/agents/rundata":
            return {"data": {"agent_id": "agent-1"}}
        if path == "/v1/tunnels/create":
            tunnels.append({"id": "t1", "name": body["name"], "origin": {"data": {"local_port": 30814}},
                            "alloc": {"status": "allocated", "data": {"assigned_domain": "cars.playit.gg",
                                                                       "port_start": 4321}}})
            return {"data": {"id": "t1"}}
        if path == "/tunnels/list":
            return {"data": {"tunnels": list(tunnels)}}
        raise AssertionError(path)

    monkeypatch.setattr(playit, "_api", fake_api)
    address = playit.ensure_custom_tunnel("secret", 30814, "EZ BeamMP", lambda line: None)
    assert address == "cars.playit.gg:4321"
    assert calls.count("/v1/tunnels/create") == 1
    playit.ensure_custom_tunnel("secret", 30814, "EZ BeamMP", lambda line: None)
    assert calls.count("/v1/tunnels/create") == 1, "an existing tunnel is reused"


def test_playit_config_keeps_the_beammp_address():
    playit.save_config("abc123", "mc.example:1", beammp_address="cars.example:2")
    playit.save_config("abc123", "mc.example:3")
    assert playit.load_config()["beammp_address"] == "cars.example:2"
    playit.save_config("def456", "mc.example:4")
    assert "beammp_address" not in playit.load_config(), "a new key forgets the old addresses"


def test_beammp_tunnel_comes_up_with_playit(beam, fake_playit, monkeypatch):
    created = []
    monkeypatch.setattr(playit, "ensure_custom_tunnel",
                        lambda secret, port, name, log, port_type="both", timeout_sec=120, should_abort=None:
                        created.append((port, name, port_type)) or "cars.example:4321")
    beammp.save_settings({**beammp.DEFAULT_SETTINGS, "tunnel": True})
    playit.save_config("abc123", "")
    app.state.services.start_agent_and_tunnels("abc123")
    assert created == [(30814, "EZ BeamMP", "both")]
    assert client.get("/api/beammp", auth=OWNER).json()["address"] == "cars.example:4321"


def test_beammp_tunnel_failure_does_not_stop_minecraft(beam, fake_playit, monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError("playit API /v1/tunnels/create: RequiresPlayitPremium")

    monkeypatch.setattr(playit, "ensure_custom_tunnel", refuse)
    beammp.save_settings({**beammp.DEFAULT_SETTINGS, "tunnel": True})
    app.state.services.start_agent_and_tunnels("abc123")
    assert app.state.runtime.playit_state == "running"
    assert "RequiresPlayitPremium" in client.get("/api/beammp", auth=OWNER).json()["tunnel_error"]


# ---------- page ----------
def test_beammp_page_has_its_own_controls():
    text = client.get("/dashboard/beammp").text
    for element_id in ("beammp-start-button", "beammp-stop-button", "beammp-state", "beammp-settings-form",
                       "beammp-auth-key", "beammp-tunnel", "beammp-console-output"):
        assert f'id="{element_id}"' in text, element_id
    assert 'id="start-button"' not in text, "the Minecraft controls stay on the Minecraft pages"
    assert 'href="/dashboard/beammp"' in client.get("/dashboard/overview").text
