const MAX_ROWS = 20;

const rows = [];            // newest first; a separator row starts each new session
const turns = new Map();    // `${sessionEpoch}:${turnId}` -> its row

let listEl = null;
let tallyEl = null;
let lastEventT = -1;
let highestTurnId = 0;
let sessionEpoch = 0;
let latencySummary = null;

export function initVoiceTurnStats() {
  listEl = document.getElementById('voice-turn-stats-list');
  tallyEl = document.getElementById('voice-turn-stats-tally');
}

export function updateVoiceTurnStats(timeline) {
  if (!timeline || !listEl) return;
  const ref = Number(timeline.ref) || 0;
  const events = Array.isArray(timeline.events) ? timeline.events : [];
  latencySummary = timeline.latency || latencySummary;

  // Server process restart: monotonic ref jumped backwards.
  if (lastEventT > 0 && ref + 1 < lastEventT) {
    resetAll();
  }

  for (const event of events) {
    const t = Number(event.t) || 0;
    if (t <= lastEventT) continue;
    lastEventT = t;
    ingestEvent(event, t);
  }

  render();
}

function ingestEvent(event, t) {
  const turnId = event.turn_id;
  if (turnId == null) return;

  if (event.type === 'turn_start') {
    if (turnId <= highestTurnId) beginNewSession();
    highestTurnId = turnId;
    const row = { turnId, start_t: t };
    turns.set(`${sessionEpoch}:${turnId}`, row);
    pushRow(row);
    return;
  }

  const row = turns.get(`${sessionEpoch}:${turnId}`);
  if (!row) return;
  switch (event.type) {
    case 'turn_first_token':
      if (row.first_token_ms == null) row.first_token_ms = Math.round((t - row.start_t) * 1000);
      break;
    case 'assistant_start':
      if (row.first_audio_ms == null) row.first_audio_ms = Math.round((t - row.start_t) * 1000);
      break;
  }
}

function beginNewSession() {
  sessionEpoch++;
  highestTurnId = 0;
  turns.clear();
  pushRow({ separator: true });
}

function resetAll() {
  turns.clear();
  rows.length = 0;
  highestTurnId = 0;
  sessionEpoch = 0;
  lastEventT = -1;
}

function pushRow(row) {
  rows.unshift(row);
  if (rows.length > MAX_ROWS) rows.length = MAX_ROWS;
}

function render() {
  const turnCount = rows.filter((row) => !row.separator).length;
  const tallyParts = [`turns ${turnCount}`];
  const latency = latestLatency();
  if (latency) tallyParts.push(latency);
  tallyEl.textContent = turnCount ? tallyParts.join(' · ') : 'no turns yet';

  listEl.innerHTML = '';
  for (const row of rows) {
    const line = document.createElement('div');
    if (row.separator) {
      line.className = 'turn-stat-separator';
      line.textContent = '— new session —';
    } else {
      line.className = 'turn-stat-row';
      line.textContent = `${`turn ${row.turnId}`.padEnd(9)}${formatTiming(row)}`;
    }
    listEl.appendChild(line);
  }
}

function formatTiming(row) {
  const parts = [];
  if (row.first_token_ms != null) parts.push(`token ${row.first_token_ms}ms`);
  if (row.first_audio_ms != null) parts.push(`audio ${row.first_audio_ms}ms`);
  return parts.length ? `  ${parts.join(' ')}` : '';
}

function latestLatency() {
  if (!latencySummary) return null;
  const last = latencySummary.last || null;
  const parts = [];
  if (last && last.input_to_audio_ms != null) parts.push(`last audio ${last.input_to_audio_ms}ms`);
  if (latencySummary.median_input_to_audio_ms != null) {
    parts.push(`median audio ${latencySummary.median_input_to_audio_ms}ms`);
  }
  return parts.length ? parts.join(' / ') : null;
}
