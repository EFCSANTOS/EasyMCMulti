"""BeamMP page: status, settings, remote play and console for the BeamNG.drive multiplayer server."""
from __future__ import annotations

from webapp.pages.widgets import _copy_button, _icon, _switch

# Top bar on the BeamMP page: its own state pill and controls (the Minecraft ones live on the other pages).
_BEAMMP_TOPBAR = f"""
          <div class="topbar-actions">
            <span id="beammp-state" class="state-pill" data-state="unknown" role="status">
              <span class="state-dot" aria-hidden="true"></span><span id="beammp-state-label">Loading…</span>
            </span>
            <div class="btn-group" role="group" aria-label="BeamMP server controls">
              <button id="beammp-start-button" class="btn btn-primary btn-sm" type="button" title="Start BeamMP server" disabled>{_icon("play")} Start</button>
              <button id="beammp-restart-button" class="btn btn-ghost btn-sm" type="button" title="Restart BeamMP server" disabled>{_icon("restart")} Restart</button>
              <button id="beammp-stop-button" class="btn btn-ghost btn-sm" type="button" title="Stop BeamMP server" disabled>{_icon("stop")} Stop</button>
            </div>
          </div>
"""

_SECTION_BEAMMP_STATUS = f"""
        <section id="beammp-status" class="card">
          <div class="card-header">
            <div>
              <h2>BeamMP server</h2>
              <p class="card-sub">Multiplayer for BeamNG.drive. Players need BeamNG.drive and the BeamMP launcher.</p>
            </div>
          </div>
          <p id="beammp-unsupported" class="callout callout-error" hidden></p>
          <p id="beammp-error" class="callout callout-error" hidden></p>
          <p id="beammp-key-missing" class="callout" hidden>Paste your AuthKey below before the first start. Get one
            for free at <a class="link" href="https://keymaster.beammp.com" target="_blank" rel="noopener noreferrer">keymaster.beammp.com</a>
            (sign in with Discord, then <em>Keys → New key</em>).</p>
          <div class="address-row">
            <span class="address-kind">Your network</span>
            <code data-field="beammp_lan_address">—</code>{_copy_button("beammp_lan_address", "BeamMP network address")}
          </div>
          <div id="beammp-public-row" class="address-row" hidden>
            <span class="address-kind">Internet</span>
            <code data-field="beammp_address">—</code>{_copy_button("beammp_address", "BeamMP internet address")}
          </div>
          <p class="hint">Server <span data-field="beammp_version">—</span> · Players online:
            <span data-field="beammp_players">—</span></p>
        </section>
"""

_SECTION_BEAMMP_SETTINGS = """
        <section id="beammp-settings" class="card">
          <div class="card-header">
            <div>
              <h2>Server settings</h2>
              <p class="card-sub">Written to ServerConfig.toml before each start. Restart the server to apply changes.</p>
            </div>
          </div>
          <form id="beammp-settings-form">
            <div class="form-grid">
              <div class="field">
                <label for="beammp-name">Server name</label>
                <input id="beammp-name" type="text" maxlength="64" required />
              </div>
              <div class="field">
                <label for="beammp-description">Description</label>
                <input id="beammp-description" type="text" maxlength="256" />
              </div>
              <div class="field">
                <label for="beammp-map">Map</label>
                <input id="beammp-map" type="text" list="beammp-maps" maxlength="96" required />
                <datalist id="beammp-maps"></datalist>
                <p class="hint">A map name such as gridmap_v2, or a path like /levels/italy/info.json for a mod map.</p>
              </div>
              <div class="field">
                <label for="beammp-port">Port (TCP and UDP)</label>
                <input id="beammp-port" type="number" min="1024" max="65535" required />
                <p class="hint">Default BeamMP port is 30814.</p>
              </div>
              <div class="field">
                <label for="beammp-max-players">Max players</label>
                <input id="beammp-max-players" type="number" min="1" max="64" required />
              </div>
              <div class="field">
                <label for="beammp-max-cars">Cars per player</label>
                <input id="beammp-max-cars" type="number" min="1" max="20" required />
              </div>
              <div class="field">
                <label for="beammp-tags">Tags</label>
                <input id="beammp-tags" type="text" maxlength="64" />
              </div>
              <div class="field">
                <label for="beammp-auth-key">AuthKey</label>
                <input id="beammp-auth-key" type="password" autocomplete="off" maxlength="64"
                       placeholder="Paste a new key to replace the saved one" />
                <p id="beammp-auth-key-state" class="hint"></p>
              </div>
            </div>
          </form>
          <div class="stack-sm">
            <label class="switch-row" for="beammp-private">
              <span><span class="switch-label">Private server</span><span class="hint">Hidden from the public BeamMP
                server list; friends join with the address.</span></span>
              <input id="beammp-private" type="checkbox" class="switch" /></label>
            <label class="switch-row" for="beammp-allow-guests">
              <span><span class="switch-label">Allow guests</span><span class="hint">Players without a BeamMP
                account can join.</span></span>
              <input id="beammp-allow-guests" type="checkbox" class="switch" /></label>
            <label class="switch-row" for="beammp-autostart">
              <span><span class="switch-label">Start with the dashboard</span><span class="hint">Starts the BeamMP
                server whenever the dashboard starts.</span></span>
              <input id="beammp-autostart" type="checkbox" class="switch" /></label>
          </div>
          <div class="card-tools">
            <button id="beammp-save-button" class="btn btn-primary btn-sm" type="button">Save settings</button>
            <button id="beammp-clear-key-button" class="btn btn-ghost btn-sm" type="button">Forget AuthKey</button>
          </div>
        </section>
"""

_SECTION_BEAMMP_REMOTE = f"""
        <section id="beammp-remote" class="card">
          <div class="card-header">
            <div>
              <h2>Friends outside your network</h2>
              <p class="card-sub">Uses the same PlayIt link as Minecraft (Remote access page): one agent, a TCP+UDP
                tunnel for BeamMP. Friends on your Tailscale network can use this device's Tailscale address instead.</p>
            </div>
          </div>
          {_switch("beammp-tunnel", "PlayIt tunnel for BeamMP", "Creates the tunnel when PlayIt is running.", False)}
          <p id="beammp-tunnel-hint" class="hint"></p>
          <p id="beammp-tunnel-error" class="callout callout-error" hidden></p>
        </section>
"""

_SECTION_BEAMMP_CONSOLE = """
        <section id="beammp-console" class="card">
          <div class="card-header">
            <div>
              <h2>Console</h2>
              <p class="card-sub">BeamMP server output. Commands: help, kick &lt;name&gt;, say &lt;text&gt;, list, status.</p>
            </div>
          </div>
          <pre id="beammp-console-output" class="console console-tall">Waiting for logs...</pre>
          <form id="beammp-command-form" class="command-form">
            <span class="prompt" aria-hidden="true">&gt;</span>
            <input id="beammp-command-input" name="command" maxlength="256" autocomplete="off"
                   placeholder="Start the server to send commands" aria-label="BeamMP command" disabled />
            <button id="beammp-command-button" type="submit" class="btn btn-primary btn-sm" disabled>Send</button>
          </form>
        </section>
"""
