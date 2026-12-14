"""Running as a Homedroid module: host detection, data folder, Alpine Java, pinned PlayIt agent."""
import hashlib
import subprocess
import sys

from support import *  # noqa: F401,F403


def test_homedroid_is_detected_from_ez_host(monkeypatch):
    from core import hostenv

    monkeypatch.delenv("TERMUX_VERSION", raising=False)
    monkeypatch.setenv("PREFIX", "/usr")
    monkeypatch.delenv("EZ_HOST", raising=False)
    assert not hostenv.is_homedroid()
    assert not hostenv.is_phone()
    monkeypatch.setenv("EZ_HOST", "Homedroid ")
    assert hostenv.is_homedroid()
    assert hostenv.is_phone()
    monkeypatch.setattr(hostenv, "is_windows", lambda: False)
    assert hostenv.describe() == "homedroid"


def _data_dir_in_fresh_interpreter(env):
    code = "from core import paths; print(paths.DATA_DIR)"
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    result = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True,
                            check=True)
    return result.stdout.strip()


def test_ez_data_dir_overrides_the_data_folder(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "EZ_DATA_DIR"}
    assert _data_dir_in_fresh_interpreter(env).endswith("EZ_Server_Data")
    env["EZ_DATA_DIR"] = str(tmp_path)
    assert _data_dir_in_fresh_interpreter(env) == str(tmp_path)
    env["EZ_DATA_DIR"] = "   "  # blank falls back to the default
    assert _data_dir_in_fresh_interpreter(env).endswith("EZ_Server_Data")


def test_ez_bin_dir_keeps_programs_out_of_the_data_folder(tmp_path):
    code = "from core import paths; print(paths.BIN_DIR == paths.DATA_DIR, paths.BIN_DIR)"
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {k: v for k, v in os.environ.items() if k not in ("EZ_BIN_DIR", "EZ_DATA_DIR")}
    out = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, check=True)
    assert out.stdout.startswith("True")
    env["EZ_BIN_DIR"] = str(tmp_path)
    out = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == f"False {tmp_path}"


def test_alpine_java_package_picks_exact_or_closest_newer():
    assert java_manager.alpine_java_package(8) == "openjdk8-jre"
    assert java_manager.alpine_java_package(16) == "openjdk17-jre-headless"
    assert java_manager.alpine_java_package(21) == "openjdk21-jre-headless"
    assert java_manager.alpine_java_package(25) == "openjdk25-jre-headless"
    assert java_manager.alpine_java_package(26) is None


def test_missing_java_on_homedroid_is_installed_with_apk(monkeypatch):
    from core import hostenv

    installed = {}
    monkeypatch.setattr(hostenv, "is_windows", lambda: False)
    monkeypatch.setattr(hostenv, "is_termux", lambda: False)
    monkeypatch.setattr(hostenv, "is_homedroid", lambda: True)
    monkeypatch.setattr(java_manager, "_system_java_candidates", lambda: list(installed))
    monkeypatch.setattr(java_manager, "java_major", lambda exe: installed[exe])
    packages = []

    def fake_install(package, log=print, timeout_sec=1800):
        packages.append(package)
        major = 8 if package == "openjdk8-jre" else int(package[len("openjdk"):].split("-")[0])
        installed[f"/usr/lib/jvm/{package}/bin/java"] = major

    monkeypatch.setattr(hostenv, "alpine_install", fake_install)
    assert java_manager.ensure_java(8, log=lambda message: None) == "/usr/lib/jvm/openjdk8-jre/bin/java"
    assert java_manager.ensure_java(21, log=lambda message: None) == "/usr/lib/jvm/openjdk21-jre-headless/bin/java"
    assert packages == ["openjdk8-jre", "openjdk21-jre-headless"]
    with pytest.raises(RuntimeError, match="no Alpine package"):
        java_manager.ensure_java(99, log=lambda message: None)


def test_failed_apk_install_raises_with_details(monkeypatch):
    from core import hostenv

    monkeypatch.setattr(hostenv.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="apk was not found"):
        hostenv.alpine_install("openjdk21-jre-headless", log=lambda message: None)


def test_self_update_is_off_under_homedroid(monkeypatch):
    from core import hostenv, updater

    monkeypatch.setattr(hostenv, "is_homedroid", lambda: True)
    state = updater.status(fetch=False)
    assert state["available"] is False
    assert "Homedroid" in state["reason"]
    with pytest.raises(RuntimeError, match="Homedroid"):
        updater.apply(lambda message: None)


def test_host_reports_phone_under_homedroid(monkeypatch):
    from core import hostenv

    monkeypatch.setattr(hostenv, "is_termux", lambda: False)
    monkeypatch.setattr(hostenv, "is_homedroid", lambda: True)
    response = client.get("/api/system/host", auth=("admin", "s3cret-pass"))
    assert response.status_code == 200
    assert response.json()["phone"] is True


def _pin_agent(monkeypatch, payload):
    name = "playit-linux-aarch64"
    monkeypatch.setattr(playit, "_agent_binary_name", lambda: name)
    monkeypatch.setattr(playit, "AGENT_SHA256", {name: hashlib.sha256(payload).hexdigest()})
    monkeypatch.setattr(playit, "_ensure_termux_chroot", lambda log: None)
    return name


def test_playit_agent_download_is_pinned_and_verified(monkeypatch):
    payload = b"agent-binary"
    name = _pin_agent(monkeypatch, payload)
    urls = []

    def fake_download(url, dest, log=print, progress=None):
        urls.append(url)
        with open(dest, "wb") as f:
            f.write(payload)
        return dest

    monkeypatch.setattr(downloaders, "download", fake_download)
    path = playit.ensure_agent(log=lambda message: None)
    assert open(path, "rb").read() == payload
    assert urls == [f"https://github.com/playit-cloud/playit-agent/releases/download/{playit.AGENT_VERSION}/{name}"]
    playit.ensure_agent(log=lambda message: None)  # verified copy on disk: no second download
    assert len(urls) == 1


def test_playit_agent_with_wrong_checksum_is_rejected(monkeypatch):
    _pin_agent(monkeypatch, b"expected")

    def fake_download(url, dest, log=print, progress=None):
        with open(dest, "wb") as f:
            f.write(b"tampered")
        return dest

    monkeypatch.setattr(downloaders, "download", fake_download)
    with pytest.raises(RuntimeError, match="checksum"):
        playit.ensure_agent(log=lambda message: None)
    assert not os.path.exists(playit._agent_path())
    assert not os.path.exists(playit._agent_path() + ".new")


def test_outdated_playit_agent_on_disk_is_replaced(monkeypatch):
    payload = b"pinned"
    _pin_agent(monkeypatch, payload)
    os.makedirs(paths.DATA_DIR, exist_ok=True)
    with open(playit._agent_path(), "wb") as f:
        f.write(b"older agent")

    def fake_download(url, dest, log=print, progress=None):
        with open(dest, "wb") as f:
            f.write(payload)
        return dest

    monkeypatch.setattr(downloaders, "download", fake_download)
    playit.ensure_agent(log=lambda message: None)
    assert open(playit._agent_path(), "rb").read() == payload


def test_every_pinned_agent_hash_is_sha256():
    assert playit.AGENT_VERSION.startswith("v")
    for name, digest in playit.AGENT_SHA256.items():
        assert re.fullmatch(r"[0-9a-f]{64}", digest), name
