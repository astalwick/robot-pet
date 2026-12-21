import { escapeHtml } from './dom.js';
import { appendLog } from './logs.js';
import { configStore } from './config-store.js';

const DEBUG = new URLSearchParams(location.search).has('debug');

const GAIN_KEYS = ['input_gain', 'output_gain'];

let latestVoice = null;
let voiceRowsReady = false;
let voiceWantEnabled = false;
let voiceTelemetryEnabled = false;
let voiceHydrated = false;
let lastVoiceDbgKey = '';
let lastVoiceButtonLabel = '';
let lastTalkButtonLabel = '';
let lastTalkButtonState = '';
let personalitiesLoaded = false;
let pendingPersonality = null;
let pendingEngine = null;
let settingsEngine = null;  // whose settings configStore.voice holds

const VOICE_SESSION_STATUSES = new Set(['starting', 'listening', 'hearing', 'thinking', 'speaking']);

function voiceDbg(step, detail) {
  if (DEBUG) console.log('[dashboard voice]', step, detail || '');
}

function voiceUiPending() {
  return voiceWantEnabled !== voiceTelemetryEnabled;
}

function voiceCardStatus(voice, stale, lastError) {
  if (stale) return { text: 'STALE', cls: 'err' };
  if (voiceUiPending()) {
    return { text: voiceWantEnabled ? 'STARTING' : 'STOPPING', cls: 'warn' };
  }
  const status = voice.status || 'unknown';
  return { text: status.toUpperCase(), cls: voiceStatusClass(status, lastError) };
}

function voiceStatusClass(status, lastError) {
  if (lastError || status === 'error' || status === 'stale') return 'err';
  if (status === 'starting' || status === 'reconnecting' || status === 'hearing' || status === 'thinking') return 'warn';
  if (status === 'listening' || status === 'speaking') return 'ok';
  if (status === 'waiting') return 'muted';
  return 'muted';
}

function formatDoa(doa) {
  if (!doa || !doa.connected) return { text: '--', cls: 'muted' };
  if (doa.relative_degrees == null) return { text: 'listening', cls: 'muted' };
  const degrees = doa.relative_degrees;
  let where;
  if (Math.abs(degrees) <= 15) where = 'front';
  else if (degrees > 0) where = `left ${degrees}°`;
  else where = `right ${-degrees}°`;
  if (!doa.fresh) return { text: `${where} (${doa.age_seconds}s ago)`, cls: 'muted' };
  return { text: where, cls: 'ok' };
}

function voiceActivityRow() {
  return `
      <div class="row voice-activity-row">
        <span class="label">activity</span>
        <span class="bar-cell"></span>
        <span class="value muted voice-activity" data-voice-value="status">--</span>
      </div>
    `;
}

function voiceValueRow(key, label = key) {
  return `
      <div class="row">
        <span class="label">${escapeHtml(label)}</span>
        <span class="bar-cell"></span>
        <span class="value muted" data-voice-value="${key}">--</span>
      </div>
    `;
}

function gainControlRow(label, key) {
  return `
      <div class="row control-row">
        <span class="label">${escapeHtml(label)}</span>
        <span class="bar-cell">
          <input type="range" min="0" max="3" step="0.1" value="1.0" data-voice-key="${key}" aria-label="${escapeHtml(label)}">
        </span>
        <span class="value" data-voice-value="${key}">1.0</span>
      </div>
    `;
}

function engineRow() {
  return `
      <div class="row control-row">
        <span class="label">engine</span>
        <span class="bar-cell">
          <select id="voice-engine-select" title="Switch voice engine (restarts the voice service)" aria-label="Voice engine">
            <option value="voice1">Voice1</option>
            <option value="voice2">Voice2</option>
          </select>
        </span>
        <span class="value" data-voice-value="engine">--</span>
      </div>
    `;
}

function ensureVoiceRows() {
  if (voiceRowsReady) return;
  document.getElementById('voice-rows').innerHTML = [
    voiceActivityRow(),
    engineRow(),
    voiceValueRow('direction', 'speaker dir'),
    voiceValueRow('listen'),
    voiceValueRow('personality'),
    voiceValueRow('input'),
    voiceValueRow('output'),
    voiceValueRow('channel'),
    gainControlRow('mic gain', 'input_gain'),
    gainControlRow('speaker', 'output_gain'),
    voiceValueRow('error'),
  ].join('');
  voiceRowsReady = true;
}

function setVoiceValue(key, value, cls = '') {
  const element = document.querySelector(`[data-voice-value="${key}"]`);
  if (!element) return;
  element.textContent = value;
  const activity = key === 'status' ? ' voice-activity' : '';
  element.className = `value${activity} ${cls}`.trim();
}

function updateGainControl(key) {
  const raw = configStore.voice.get(key);
  const gain = Number(raw == null ? 1.0 : raw);
  const input = document.querySelector(`input[data-voice-key="${key}"]`);
  if (input) input.value = gain.toFixed(1);
  setVoiceValue(key, gain.toFixed(1));
}

function updateEngine(engine) {
  setVoiceValue('engine', engine || '--', engine ? '' : 'muted');
  if (!engine) return;
  if (engine !== settingsEngine) {
    settingsEngine = engine;
    configStore.voice.load();  // each engine has its own settings file
  }
  const select = document.getElementById('voice-engine-select');
  if (engine === pendingEngine) pendingEngine = null;
  if (pendingEngine === null && document.activeElement !== select) select.value = engine;
}

function updateVoiceToggleButton() {
  let text;
  if (voiceUiPending()) {
    text = voiceWantEnabled ? 'Starting' : 'Stopping';
  } else {
    text = voiceWantEnabled ? 'Voice On' : 'Voice Off';
  }
  let cls = 'warn';
  if (text === 'Voice On') cls = 'ok';
  else if (text === 'Voice Off') cls = 'muted';
  const className = `voice-toggle ${cls}`;
  for (const button of document.querySelectorAll('.voice-toggle')) {
    const label = button.querySelector('.voice-toggle-label');
    const timeline = button.classList.contains('voice-timeline-toggle');
    const nextClassName = timeline ? `${className} voice-timeline-toggle` : className;
    if (button.className !== nextClassName) button.className = nextClassName;
    if (label && label.textContent !== text) label.textContent = text;
    if (button.getAttribute('aria-label') !== text) button.setAttribute('aria-label', text);
  }
  if (text !== lastVoiceButtonLabel) {
    lastVoiceButtonLabel = text;
    voiceDbg('button', { label: text });
  }
}

function voiceInSession(voice) {
  return VOICE_SESSION_STATUSES.has(voice?.status);
}

function voiceHasError(voice) {
  return !!(voice?.last_error) || voice?.status === 'error';
}

function voiceServiceUp(voice) {
  return !!voice?.enabled;
}

function canControlSession(voice) {
  return voiceServiceUp(voice) && !voiceHasError(voice);
}

function updateTalkNowButton(voice) {
  const button = document.getElementById('voice-talk-now-button');
  if (!button) return;
  const wakeOn = displayWakeEnabled();
  const inSession = voiceInSession(voice);
  const canUse = wakeOn && canControlSession(voice);
  let text = 'Talk now';
  let title = 'Start a conversation session';
  let cls = '';
  if (!wakeOn) {
    title = 'Turn voice on to start a conversation session';
  } else if (inSession) {
    text = 'End session';
    title = 'End the conversation and return to wake word';
    cls = 'warn';
  }
  const nextDisabled = !canUse;
  const stateLabel = `${text}|${cls}|${nextDisabled}|${title}`;
  if (stateLabel === lastTalkButtonState) return;
  lastTalkButtonState = stateLabel;
  if (button.disabled !== nextDisabled) button.disabled = nextDisabled;
  if (button.textContent !== text) button.textContent = text;
  if (button.className !== cls) button.className = cls;
  if (button.title !== title) button.title = title;
  if (button.getAttribute('aria-label') !== text) button.setAttribute('aria-label', text);
  if (text !== lastTalkButtonLabel) {
    lastTalkButtonLabel = text;
    voiceDbg('talk-button', { label: text, inSession, canUse });
  }
}

function displayWakeEnabled() {
  if (configStore.voice.hasLocal('wake_word_enabled')) {
    return !!configStore.voice.get('wake_word_enabled');
  }
  return !!latestVoice && !!latestVoice.wake_word_enabled;
}

export function renderVoice(snapshot, sources) {
  const voiceSource = sources.voice || {};
  const voice = snapshot.voice || {};
  latestVoice = voice;
  const configFields = { ...voice };
  delete configFields.personality;
  configStore.voice.ingestServer(configFields);

  const prevTelemetry = voiceTelemetryEnabled;
  voiceTelemetryEnabled = !!voice.wake_word_enabled;
  if (!voiceHydrated) {
    voiceWantEnabled = voiceTelemetryEnabled;
    voiceHydrated = true;
    voiceDbg('hydrate', { fromTelemetry: voiceTelemetryEnabled, status: voice.status });
  }
  const dbgKey = `${voiceWantEnabled}|${voiceTelemetryEnabled}|${voice.status}|${voiceUiPending()}`;
  if (dbgKey !== lastVoiceDbgKey) {
    lastVoiceDbgKey = dbgKey;
    voiceDbg('telemetry', {
      telemetryChanged: prevTelemetry !== voiceTelemetryEnabled,
      prevTelemetry,
    });
  }

  const stale = voiceSource.stale !== false;
  const lastError = voice.last_error;
  const cardStatus = voiceCardStatus(voice, stale, lastError);
  const wakeOn = displayWakeEnabled();

  ensureVoiceRows();
  setVoiceValue('status', cardStatus.text, cardStatus.cls);
  updateEngine(voice.engine);
  const doa = formatDoa(voice.doa);
  setVoiceValue('direction', doa.text, doa.cls);
  setVoiceValue('listen', wakeOn ? 'wake on' : 'wake off', wakeOn ? 'ok' : 'muted');
  const personality = voice.personality || '--';
  setVoiceValue('personality', personality, personality === '--' ? 'muted' : '');
  syncPersonalitySelect(personality);
  setVoiceValue('input', voice.input_device || '--');
  setVoiceValue('output', voice.output_device || '--');
  setVoiceValue('channel', voice.capture_channel_index != null ? String(voice.capture_channel_index) : '--');
  updateGainControl('input_gain');
  updateGainControl('output_gain');
  setVoiceValue('error', lastError || '--', lastError ? 'err' : 'muted');
  updateVoiceToggleButton();
  updateTalkNowButton(voice);
}

async function handleSaveError(result) {
  if (!result || result.ok) return;
  appendLog(`voice config update failed: ${result.error}`);
}

function onVoiceToggle() {
  voiceWantEnabled = !voiceWantEnabled;
  updateVoiceToggleButton();
  const patch = voiceWantEnabled
    ? { enabled: true, wake_word_enabled: true }
    : { enabled: false, wake_word_enabled: false };
  configStore.voice.set(patch);
  configStore.voice.flush().then((result) => {
    handleSaveError(result);
    if (result && !result.ok) {
      voiceWantEnabled = voiceTelemetryEnabled;
      updateVoiceToggleButton();
    }
  });
}

function onVoiceGainInput(event) {
  const input = event.target;
  if (!input.dataset.voiceKey) return;
  if (!GAIN_KEYS.includes(input.dataset.voiceKey)) return;
  configStore.voice.set({ [input.dataset.voiceKey]: Number(input.value) });
}

function onVoiceGainCommit(event) {
  const input = event.target;
  if (!input.dataset.voiceKey) return;
  if (!GAIN_KEYS.includes(input.dataset.voiceKey)) return;
  configStore.voice.set({ [input.dataset.voiceKey]: Number(input.value) });
  configStore.voice.flush().then(handleSaveError);
}

async function populatePersonalitySelect() {
  const select = document.getElementById('voice-personality-select');
  if (!select || personalitiesLoaded) return;
  try {
    const response = await fetch('/voice/personalities');
    if (!response.ok) return;
    const body = await response.json();
    const names = Array.isArray(body.personalities) ? body.personalities : [];
    select.innerHTML = names
      .map((name) => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`)
      .join('');
    personalitiesLoaded = names.length > 0;
    if (latestVoice && latestVoice.personality) syncPersonalitySelect(latestVoice.personality);
  } catch (exc) {
    voiceDbg('personalities-fetch-failed', { error: String(exc) });
  }
}

function syncPersonalitySelect(personality) {
  const select = document.getElementById('voice-personality-select');
  if (!select || !personality || personality === '--') return;
  if (document.activeElement === select) return;
  if (pendingPersonality !== null) {
    if (personality !== pendingPersonality) return;
    pendingPersonality = null;
  }
  if (select.value === personality) return;
  if ([...select.options].some((option) => option.value === personality)) {
    select.value = personality;
  }
}

async function onPersonalityChange(event) {
  const name = event.target.value;
  if (!name) return;
  pendingPersonality = name;
  try {
    const response = await fetch('/voice/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cmd: 'set_personality', name }),
    });
    if (!response.ok) {
      pendingPersonality = null;
      const body = await response.json().catch(() => ({}));
      const detail = body.reason || body.error || response.statusText;
      appendLog(`set personality failed: ${detail}`);
      if (latestVoice && latestVoice.personality) syncPersonalitySelect(latestVoice.personality);
    }
  } catch (exc) {
    pendingPersonality = null;
    appendLog(`set personality failed: ${exc}`);
    if (latestVoice && latestVoice.personality) syncPersonalitySelect(latestVoice.personality);
  }
}

async function onEngineChange(event) {
  if (event.target.id !== 'voice-engine-select') return;
  pendingEngine = event.target.value;
  event.target.blur();
  let error;
  try {
    const response = await fetch('/voice/engine', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ engine: pendingEngine }),
    });
    if (!response.ok) error = (await response.json()).error;
  } catch (exc) {
    error = exc;
  }
  if (error) {
    pendingEngine = null;
    appendLog(`voice engine switch failed: ${error}`);
  }
}

async function onSessionControl() {
  if (!latestVoice || !displayWakeEnabled() || !canControlSession(latestVoice)) return;
  const inSession = latestVoice && voiceInSession(latestVoice);
  const cmd = inSession ? 'end_session' : 'talk_now';
  try {
    const response = await fetch('/voice/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cmd }),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      const detail = body.reason || body.error || response.statusText;
      appendLog(`${cmd} failed: ${detail}`);
    }
  } catch (exc) {
    appendLog(`${cmd} failed: ${exc}`);
  }
}

export function bindVoiceHandlers(bindOn) {
  bindOn('voice-toggle-button', 'click', onVoiceToggle);
  bindOn('voice-timeline-toggle-button', 'click', onVoiceToggle);
  bindOn('voice-talk-now-button', 'click', onSessionControl);
  bindOn('voice-personality-select', 'change', onPersonalityChange);
  bindOn('voice-rows', 'input', onVoiceGainInput);
  bindOn('voice-rows', 'change', onVoiceGainCommit);
  bindOn('voice-rows', 'change', onEngineChange);
  populatePersonalitySelect();
}
