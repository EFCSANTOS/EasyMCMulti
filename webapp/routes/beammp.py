"""BeamMP server (BeamNG.drive multiplayer): settings, install, lifecycle, console and PlayIt tunnel."""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any

from fastapi import Depends, FastAPI, HTTPException

from core import beammp, netinfo, playit
from core.server_process import ServerProcess
from webapp.services import Services, require_auth

STOP_TIMEOUT_SEC = 20
CONSOLE_LINES = 400


class BeamState:
    """BeamMP's own runtime state, separate from the Minecraft server's."""

    def __init__(self) -> None:
        self.state = "stopped"  # stopped | installing | starting | running | stopping | crashed
        self.error = ""
        self.message = ""
        self.process: Any = None
        self.stop_requested = False
        self.players: set[str] = set()
        self.lines: deque[str] = deque(maxlen=CONSOLE_LINES)
        self.tunnel_error = ""
        self.lock = threading.Lock()  # one start/stop at a time


def register(app: FastAPI, s: Services) -> None:
    bs = BeamState()
    app.state.beammp = bs

    def log(line: str) -> None:
        bs.lines.append(line)

    def status(message: str = "") -> dict[str, Any]:
        settings = beammp.load_settings()
        try:
            key = beammp.platform_key()
            supported, unsupported = True, ""
        except RuntimeError as exc:
            key, supported, unsupported = "", False, str(exc)
        return {
            "supported": supported,
            "unsupported_reason": unsupported,
            "installed": beammp.server_installed(key) if supported else False,
            "version": beammp.installed_version(),
            "target_version": beammp.SERVER_VERSION,
            "state": bs.state,
            "error": bs.error,
            "message": message or bs.message,
            "players": sorted(bs.players),
            "settings": beammp.public_settings(settings),
            "maps": list(beammp.MAPS),
            "lan_address": f"{netinfo.lan_ip()}:{settings['port']}",
            "address": str(playit.load_config().get("beammp_address") or "") if settings["tunnel"] else "",
            "tunnel_error": bs.tunnel_error,
            "playit_running": bool(s.runtime.playit_agent and s.runtime.playit_agent.is_running()),
        }

    def running() -> bool:
        return bs.process is not None and bs.process.is_running()

    def on_output(line: str) -> None:
        log(line)
        event = beammp.player_event(line)
        if event:
            kind, name = event
            (bs.players.add if kind == "joined" else bs.players.discard)(name)
        if bs.state == "starting" and beammp.is_started_line(line):
            bs.state = "running"
        if beammp.is_auth_problem(line):
            bs.error = ("The BeamMP backend refused the AuthKey. Make a new key at keymaster.beammp.com "
                        "and paste it in the settings.")

    def on_exit(code: int) -> None:
        bs.players.clear()
        if bs.stop_requested:
            bs.state = "stopped"
            log(f"[dashboard] BeamMP server stopped (exit code {code}).")
            return
        bs.state = "crashed"
        bs.error = bs.error or f"The BeamMP server stopped unexpectedly (exit code {code}). See the console."
        log(f"[dashboard] BeamMP server exited with code {code}.")
        s.notify("server", "BeamMP server stopped", bs.error)

    def start_job() -> None:
        """Install if needed, write ServerConfig.toml and start the server (holds bs.lock)."""
        try:
            settings = beammp.load_settings()
            if not settings["auth_key"]:
                raise RuntimeError("Paste your BeamMP AuthKey first (from keymaster.beammp.com).")
            bs.state = "installing"
            key = beammp.install(log=log)
            beammp.write_server_config(settings)
            bs.state = "starting"
            bs.stop_requested = False
            bs.players.clear()
            proc = ServerProcess(beammp.launch_command(key), beammp.base_dir(), on_output, on_exit,
                                        stop_command=beammp.STOP_COMMAND, env=beammp.launch_env())
            bs.process = proc
            proc.start()
            log(f"[dashboard] BeamMP server starting on port {settings['port']}.")
            bs.message = "BeamMP server starting."
        except Exception as exc:
            if not running():
                bs.state = "stopped"
            bs.error = str(exc)
            log(f"[dashboard] {exc}")
        finally:
            bs.lock.release()

    def stop_server(wait: bool = True) -> None:
        proc = bs.process
        if proc is None or not proc.is_running():
            bs.state = "stopped" if bs.state != "crashed" else bs.state
            return
        bs.stop_requested = True
        bs.state = "stopping"
        proc.stop()
        if not wait:
            return
        deadline = time.monotonic() + STOP_TIMEOUT_SEC
        while proc.is_running() and time.monotonic() < deadline:
            time.sleep(0.2)
        if proc.is_running():
            log("[dashboard] BeamMP did not stop in time; killing it.")
            proc.kill()

    def begin(action) -> None:
        if not bs.lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="BeamMP is busy; try again in a moment.")
        bs.error = ""
        bs.message = ""
        threading.Thread(target=action, name="beammp", daemon=True).start()

    def ensure_beammp_tunnel(secret: str, should_abort: Any = None) -> None:
        """PlayIt tunnel (TCP+UDP) for BeamMP. A failure is shown on the BeamMP page; Minecraft keeps going."""
        settings = beammp.load_settings()
        if not settings["tunnel"]:
            return
        try:
            address = playit.ensure_custom_tunnel(secret, int(settings["port"]), playit.BEAMMP_TUNNEL_NAME,
                                                  lambda line: s.append_console_line(f"[playit] {line}"),
                                                  port_type="both", should_abort=should_abort)
        except Exception as exc:
            bs.tunnel_error = (f"PlayIt tunnel for BeamMP: {exc}. You can also add a TCP+UDP tunnel to "
                               f"127.0.0.1:{settings['port']} on playit.gg yourself.")
            log(f"[playit] {bs.tunnel_error}")
            return
        bs.tunnel_error = ""
        current = playit.load_config()
        playit.save_config(secret, current.get("address", ""), beammp_address=address)
        log(f"[playit] BeamMP players join at {address}")

    s.ensure_beammp_tunnel = ensure_beammp_tunnel

    def autostart() -> None:
        settings = beammp.load_settings()
        if settings["autostart"] and settings["auth_key"] and bs.lock.acquire(blocking=False):
            log("[autostart] starting the BeamMP server")
            threading.Thread(target=start_job, name="beammp-autostart", daemon=True).start()

    def shutdown() -> None:
        stop_server(wait=True)

    s.beammp_autostart = autostart
    s.beammp_shutdown = shutdown

    # ---------- Routes ----------
    @app.get("/api/beammp")
    def beammp_status(_: str = Depends(require_auth)) -> dict[str, Any]:
        return status()

    @app.put("/api/beammp/settings")
    def beammp_settings(payload: dict[str, Any], _: str = Depends(require_auth)) -> dict[str, Any]:
        current = beammp.load_settings()
        try:
            updated = beammp.validate_settings(payload, current)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        beammp.save_settings(updated)
        note = " Restart the BeamMP server to apply them." if running() else ""
        secret = playit.load_config().get("secret")
        if updated["tunnel"] and not current["tunnel"] and secret and s.runtime.playit_agent \
                and s.runtime.playit_agent.is_running():
            threading.Thread(target=ensure_beammp_tunnel, args=(secret,), name="beammp-tunnel", daemon=True).start()
            note += " Creating the PlayIt tunnel…"
        return status(f"BeamMP settings saved.{note}")

    @app.post("/api/beammp/start")
    def beammp_start(_: str = Depends(require_auth)) -> dict[str, Any]:
        if running():
            raise HTTPException(status_code=409, detail="The BeamMP server is already running.")
        if not beammp.load_settings()["auth_key"]:
            raise HTTPException(status_code=400, detail="Paste your BeamMP AuthKey first (from keymaster.beammp.com).")
        try:
            beammp.platform_key()
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        begin(start_job)
        return status("Starting the BeamMP server — the first start downloads it.")

    @app.post("/api/beammp/stop")
    def beammp_stop(_: str = Depends(require_auth)) -> dict[str, Any]:
        if not running():
            raise HTTPException(status_code=409, detail="The BeamMP server is not running.")

        def job() -> None:
            try:
                stop_server(wait=True)
            finally:
                bs.lock.release()

        begin(job)
        return status("Stopping the BeamMP server…")

    @app.post("/api/beammp/restart")
    def beammp_restart(_: str = Depends(require_auth)) -> dict[str, Any]:
        def job() -> None:
            stop_server(wait=True)
            start_job()  # releases the lock

        begin(job)
        return status("Restarting the BeamMP server…")

    @app.get("/api/beammp/console")
    def beammp_console(_: str = Depends(require_auth)) -> dict[str, Any]:
        return {"lines": list(bs.lines)}

    @app.post("/api/beammp/command")
    def beammp_command(payload: dict[str, Any], _: str = Depends(require_auth)) -> dict[str, Any]:
        command = str(payload.get("command") or "").strip()
        if not command or len(command) > 256 or "\n" in command or "\r" in command:
            raise HTTPException(status_code=400, detail="Type one command (up to 256 characters).")
        if not running():
            raise HTTPException(status_code=409, detail="Start the BeamMP server to send commands.")
        log(f"> {command}")
        bs.process.send(command)
        return {"message": f"Sent: {command}"}
