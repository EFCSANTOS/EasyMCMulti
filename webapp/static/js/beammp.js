// EZ Game Servers dashboard, part 8 of 9: BeamMP page (BeamNG.drive multiplayer server).
// Plain scripts that share one global scope, loaded in order by webapp/pages/layout.py::SCRIPTS.

const BEAMMP_POLL_MS = 3000;
const BEAMMP_BUSY = new Set(['installing', 'starting', 'stopping']);
const BEAMMP_LABELS = {
  stopped: 'Stopped',
  installing: 'Installing…',
  starting: 'Starting…',
  running: 'Running',
  stopping: 'Stopping…',
  crashed: 'Crashed',
};
const beammpState = { info: null, timer: null, lastLine: '' };

function beammpShow(id, visible, text) {
  const element = document.getElementById(id);
  if (!element) return;
  element.hidden = !visible;
  if (text !== undefined) element.textContent = text;
}

function renderBeammp(info) {
  beammpState.info = info;
  const state = info.state || 'stopped';
  const pill = document.getElementById('beammp-state');
  if (pill) pill.dataset.state = state;
  const label = document.getElementById('beammp-state-label');
  if (label) label.textContent = BEAMMP_LABELS[state] || state;

  const settings = info.settings || {};
  const busy = BEAMMP_BUSY.has(state);
  const running = state === 'running' || state === 'starting';
  const canStart = info.supported && settings.auth_key_set && !busy && !running;
  const setDisabled = (id, disabled) => {
    const button = document.getElementById(id);
    if (button && button.getAttribute('aria-busy') !== 'true') button.disabled = disabled;
  };
  setDisabled('beammp-start-button', !canStart);
  setDisabled('beammp-stop-button', busy || !running);
  setDisabled('beammp-restart-button', busy || !running);
  setDisabled('beammp-command-input', state !== 'running');
  setDisabled('beammp-command-button', state !== 'running');
  const commandInput = document.getElementById('beammp-command-input');
  if (commandInput) commandInput.placeholder = state === 'running' ? 'Type a BeamMP command, e.g. list' : 'Start the server to send commands';

  beammpShow('beammp-unsupported', !info.supported, info.unsupported_reason || '');
  beammpShow('beammp-error', Boolean(info.error), info.error || '');
  beammpShow('beammp-key-missing', info.supported && !settings.auth_key_set);
  setField('beammp_lan_address', info.lan_address || '—');
  setField('beammp_address', info.address || '—');
  beammpShow('beammp-public-row', Boolean(info.address));
  setField('beammp_version', info.version || `${info.target_version} (downloaded on the first start)`);
  setField('beammp_players', (info.players || []).length ? info.players.join(', ') : 'none');

  const keyState = document.getElementById('beammp-auth-key-state');
  if (keyState) keyState.textContent = settings.auth_key_set ? 'A key is saved. It is never shown again.' : 'No key saved yet.';

  const tunnel = document.getElementById('beammp-tunnel');
  if (tunnel && document.activeElement !== tunnel) tunnel.checked = Boolean(settings.tunnel);
  const hint = settings.tunnel
    ? (info.playit_running ? 'PlayIt is running; the address appears above once the tunnel is ready.'
      : 'Start PlayIt on the Remote access page to open the tunnel.')
    : 'Off: only players on your network (or your Tailscale network) can join.';
  beammpShow('beammp-tunnel-hint', true, hint);
  beammpShow('beammp-tunnel-error', Boolean(info.tunnel_error), info.tunnel_error || '');
}

function fillBeammpForm(info) {
  const settings = info.settings || {};
  const value = (id, v) => {
    const element = document.getElementById(id);
    if (element) element.value = v ?? '';
  };
  const checked = (id, v) => {
    const element = document.getElementById(id);
    if (element) element.checked = Boolean(v);
  };
  value('beammp-name', settings.name);
  value('beammp-description', settings.description);
  value('beammp-map', (settings.map || '').replace(/^\/levels\/([^/]+)\/info\.json$/, '$1'));
  value('beammp-port', settings.port);
  value('beammp-max-players', settings.max_players);
  value('beammp-max-cars', settings.max_cars);
  value('beammp-tags', settings.tags);
  checked('beammp-private', settings.private);
  checked('beammp-allow-guests', settings.allow_guests);
  checked('beammp-autostart', settings.autostart);
  const list = document.getElementById('beammp-maps');
  if (list && !list.children.length) {
    (info.maps || []).forEach((map) => {
      const option = document.createElement('option');
      option.value = map;
      list.appendChild(option);
    });
  }
}

function collectBeammpSettings() {
  const read = (id) => (document.getElementById(id) || {}).value;
  const checked = (id) => Boolean((document.getElementById(id) || {}).checked);
  const body = {
    name: read('beammp-name') || '',
    description: read('beammp-description') || '',
    map: (read('beammp-map') || '').trim(),
    port: Number(read('beammp-port')),
    max_players: Number(read('beammp-max-players')),
    max_cars: Number(read('beammp-max-cars')),
    tags: read('beammp-tags') || '',
    private: checked('beammp-private'),
    allow_guests: checked('beammp-allow-guests'),
    autostart: checked('beammp-autostart'),
  };
  const key = (read('beammp-auth-key') || '').trim();
  if (key) body.auth_key = key;
  return body;
}

async function loadBeammp(fillForm = false) {
  if (document.body.dataset.page !== 'beammp') return;
  try {
    const info = await fetchJson('/api/beammp');
    if (fillForm) fillBeammpForm(info);
    renderBeammp(info);
  } catch (error) {
    renderBeammp({ state: 'unknown', supported: true, settings: {}, error: error.message });
  }
}

async function loadBeammpConsole() {
  const output = document.getElementById('beammp-console-output');
  if (!output) return;
  try {
    const data = await fetchJson('/api/beammp/console');
    const lines = data.lines || [];
    const last = lines.length ? `${lines.length}:${lines[lines.length - 1]}` : '';
    if (last === beammpState.lastLine) return;
    beammpState.lastLine = last;
    const atBottom = output.scrollHeight - output.scrollTop - output.clientHeight < 40;
    output.textContent = lines.length ? lines.join('\n') : 'Waiting for logs...';
    if (atBottom) output.scrollTop = output.scrollHeight;
  } catch (error) {
    // the next poll tries again
  }
}

function scheduleBeammpPoll() {
  clearTimeout(beammpState.timer);
  const busy = beammpState.info && BEAMMP_BUSY.has(beammpState.info.state);
  beammpState.timer = setTimeout(async () => {
    await Promise.all([loadBeammp(), loadBeammpConsole()]);
    scheduleBeammpPoll();
  }, busy ? 1000 : BEAMMP_POLL_MS);
}

function beammpAction(path, pendingMessage) {
  return (button) => runAction(button, pendingMessage, async () => {
    const info = await fetchJson(path, 'POST');
    renderBeammp(info);
    scheduleBeammpPoll();
    return info.message;
  });
}

async function saveBeammpSettings(button, extra = {}) {
  await runAction(button, 'Saving…', async () => {
    const info = await fetchJson('/api/beammp/settings', 'PUT', { ...collectBeammpSettings(), ...extra });
    const keyInput = document.getElementById('beammp-auth-key');
    if (keyInput) keyInput.value = '';
    fillBeammpForm(info);
    renderBeammp(info);
    return info.message;
  });
}

async function toggleBeammpTunnel(toggle) {
  const enabled = toggle.checked;
  await runAction(null, null, async () => {
    try {
      const info = await fetchJson('/api/beammp/settings', 'PUT', { tunnel: enabled });
      renderBeammp(info);
      return info.message;
    } catch (error) {
      toggle.checked = !enabled;
      throw error;
    }
  });
}

async function sendBeammpCommand(event) {
  event.preventDefault();
  const input = document.getElementById('beammp-command-input');
  const command = input ? input.value.trim() : '';
  if (!command) return;
  await runAction(null, null, async () => {
    const result = await fetchJson('/api/beammp/command', 'POST', { command });
    input.value = '';
    await loadBeammpConsole();
    return result.message;
  });
}

function bindBeammp() {
  if (document.body.dataset.page !== 'beammp') return;
  on('beammp-start-button', 'click', (event, button) => beammpAction('/api/beammp/start', 'Starting the BeamMP server — the first start downloads it…')(button));
  on('beammp-stop-button', 'click', (event, button) => beammpAction('/api/beammp/stop', 'Stopping the BeamMP server…')(button));
  on('beammp-restart-button', 'click', (event, button) => beammpAction('/api/beammp/restart', 'Restarting the BeamMP server…')(button));
  on('beammp-save-button', 'click', (event, button) => saveBeammpSettings(button));
  on('beammp-clear-key-button', 'click', (event, button) => {
    if (window.confirm('Forget the saved BeamMP AuthKey? The server cannot start until you paste a key again.')) {
      saveBeammpSettings(button, { clear_auth_key: true });
    }
  });
  on('beammp-settings-form', 'submit', (event) => {
    event.preventDefault();
    saveBeammpSettings(document.getElementById('beammp-save-button'));
  });
  on('beammp-tunnel', 'change', (event, toggle) => toggleBeammpTunnel(toggle));
  on('beammp-command-form', 'submit', (event) => sendBeammpCommand(event));
}

async function bootBeammp() {
  if (document.body.dataset.page !== 'beammp') return;
  bindBeammp();
  await Promise.all([loadBeammp(true), loadBeammpConsole()]);
  scheduleBeammpPoll();
}
