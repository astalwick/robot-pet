const HORIZON_DEFAULT = 30.0;

const COLORS = {
  bg: '#020a10',
  grid: '#0a2538',
  gridStrong: '#143a52',
  tick: '#3a6080',
  text: '#c0e8f0',
  textDim: '#6a8a9a',
  accent: '#00d4ff',
  mic: '#00d4ff',
  scribeGate: '#fb923c',
  border: '#0a4f6a',
};

const PHASE_ROWS = [
  { name: 'hearing',     color: '#facc15', label: 'transcript' },
  { name: 'thinking',    color: '#7dd3fc', label: 'thinking' },
  { name: 'speaking',    color: '#c084fc', label: 'speaking' },
];

const ASSISTANT_COLOR = '#c084fc';

const EVENT_STYLES = {
  turn_start:       { color: '#7dd3fc', glyph: '▶', label: 'turn' },
  turn_first_token: { color: '#7dd3fc', glyph: '◇', label: 'token1' },
};

const LANE_RATIOS_NORMAL = {
  audio: 0.16,
  state: 0.22,
  events: 0.22,
  transcript: 0.16,
};

const LANE_RATIOS_MAXIMIZED = {
  audio: 0.12,
  state: 0.16,
  events: 0.15,
  transcript: 0.38,
};

// Timeline level pair: [t, mic_peak]
const IDX_MIC = 1;

let canvas = null;
let ctx = null;
let wrap = null;
let hoverEl = null;
let pauseButton = null;
let maximizeButton = null;
let section = null;
let paused = false;
let maximized = false;
let dpr = 1;
let viewW = 0;
let viewH = 0;

let serverRef = 0;
let browserRefAt = 0;
let frozenRef = null;
let horizon = HORIZON_DEFAULT;
let levels = [];
let events = [];
let hoverX = null;
let rafToken = null;

export function initVoiceTimeline() {
  canvas = document.getElementById('voice-timeline-canvas');
  wrap = document.getElementById('voice-timeline-canvas-wrap');
  hoverEl = document.getElementById('voice-timeline-hover');
  pauseButton = document.getElementById('voice-timeline-pause');
  maximizeButton = document.getElementById('voice-timeline-maximize');
  section = document.getElementById('voice-timeline-section');
  if (!canvas || !wrap) return;
  ctx = canvas.getContext('2d');

  resize();
  window.addEventListener('resize', resize);
  if (window.ResizeObserver) new ResizeObserver(resize).observe(wrap);

  canvas.addEventListener('mousemove', onHover);
  canvas.addEventListener('mouseleave', () => { hoverX = null; hoverEl.classList.add('hidden'); });
  if (pauseButton) pauseButton.addEventListener('click', onPause);
  if (maximizeButton) maximizeButton.addEventListener('click', onMaximize);

  scheduleFrame();
}

export function updateVoiceTimeline(timeline) {
  if (!timeline) return;
  if (paused) return;
  const nextRef = Number(timeline.ref) || 0;
  if (nextRef === serverRef) return;
  serverRef = nextRef;
  browserRefAt = performance.now() / 1000;
  horizon = Number(timeline.horizon_secs) || HORIZON_DEFAULT;
  levels = Array.isArray(timeline.levels) ? timeline.levels : [];
  events = Array.isArray(timeline.events) ? timeline.events : [];
}

function onPause() {
  paused = !paused;
  if (paused) {
    frozenRef = effectiveRef();
    pauseButton.classList.add('armed', 'timeline-paused');
    pauseButton.textContent = 'Resume';
  } else {
    frozenRef = null;
    pauseButton.classList.remove('armed', 'timeline-paused');
    pauseButton.textContent = 'Pause';
  }
}

function onMaximize() {
  maximized = !maximized;
  if (section) section.classList.toggle('maximized', maximized);
  maximizeButton.textContent = maximized ? 'Minimize' : 'Maximize';
  resize();
}

function effectiveRef() {
  if (paused && frozenRef != null) return frozenRef;
  return serverRef + (performance.now() / 1000 - browserRefAt);
}

function resize() {
  if (!canvas || !wrap) return;
  dpr = window.devicePixelRatio || 1;
  const nextW = Math.max(1, wrap.clientWidth);
  const nextH = Math.max(1, wrap.clientHeight);
  if (nextW === viewW && nextH === viewH) return;
  viewW = nextW;
  viewH = nextH;
  canvas.width = Math.floor(viewW * dpr);
  canvas.height = Math.floor(viewH * dpr);
}

function scheduleFrame() {
  if (rafToken != null) return;
  const tick = () => {
    rafToken = null;
    render();
    rafToken = requestAnimationFrame(tick);
  };
  rafToken = requestAnimationFrame(tick);
}

function timeToX(t, ref) {
  const age = ref - t;
  return viewW * (1 - age / horizon);
}

function laneRects() {
  const ratios = maximized ? LANE_RATIOS_MAXIMIZED : LANE_RATIOS_NORMAL;
  const total = ratios.audio + ratios.state + ratios.events + ratios.transcript;
  const usable = viewH - 18;
  const scale = usable / total;
  let y = 4;
  const make = (h) => { const r = { y, h: h * scale }; y += r.h + 2; return r; };
  return {
    audio: make(ratios.audio),
    state: make(ratios.state),
    events: make(ratios.events),
    transcript: make(ratios.transcript),
    axisY: viewH - 14,
  };
}

function render() {
  if (!ctx) return;
  ctx.save();
  ctx.scale(dpr, dpr);
  ctx.fillStyle = COLORS.bg;
  ctx.fillRect(0, 0, viewW, viewH);

  const ref = effectiveRef();
  const lanes = laneRects();

  drawTimeAxis(ref, lanes.axisY);
  drawAudioLane(ref, lanes.audio);
  drawStateLane(ref, lanes.state);
  drawEventsLane(ref, lanes.events);
  drawTranscriptLane(ref, lanes.transcript);
  if (paused) drawPausedBadge();
  if (hoverX != null) drawCrosshair(ref, hoverX, lanes);

  ctx.restore();
}

function drawTimeAxis(ref, y) {
  ctx.strokeStyle = COLORS.grid;
  ctx.lineWidth = 1;
  ctx.fillStyle = COLORS.textDim;
  ctx.font = '10px "JetBrains Mono", monospace';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  for (let secs = 0; secs <= horizon; secs += 5) {
    const x = viewW * (1 - secs / horizon);
    ctx.beginPath();
    ctx.moveTo(x, y - 2);
    ctx.lineTo(x, y + 3);
    ctx.stroke();
    ctx.fillText(secs === 0 ? 'now' : `-${secs}s`, x, y + 4);
  }
}

const MIC_SCALE_FLOOR = 300;
// Keep in sync with FLOOR_RMS in src/voice3/ears.py, times the mic board's gain: 10 times 30 on the robot
const MIC_SCRIBE_SEND_RMS_MIN = 300;

function seriesScaleMax(samples, idx, floor) {
  let maxObserved = floor;
  for (const sample of samples) {
    if (sample[idx] > maxObserved) maxObserved = sample[idx];
  }
  return maxObserved * 1.15;
}

function drawLevelLine(rect, max, level, color) {
  const y = rect.y + rect.h - (level / max) * rect.h;
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.2;
  ctx.setLineDash([4, 3]);
  ctx.beginPath();
  ctx.moveTo(0, y);
  ctx.lineTo(viewW, y);
  ctx.stroke();
  ctx.setLineDash([]);
  return y;
}

function drawAudioLane(ref, rect) {
  drawLaneBackground(rect, 'MIC');
  if (levels.length < 2) return;
  const max = seriesScaleMax(levels, IDX_MIC, MIC_SCALE_FLOOR);
  drawAudioGrid(rect);
  drawSeries(levels, rect, ref, max, IDX_MIC, COLORS.mic);
  const gateY = drawLevelLine(rect, max, MIC_SCRIBE_SEND_RMS_MIN, COLORS.scribeGate);
  ctx.fillStyle = COLORS.textDim;
  ctx.font = '9px "JetBrains Mono", monospace';
  ctx.textAlign = 'left';
  ctx.textBaseline = 'top';
  ctx.fillText(`max ${Math.round(max)}`, 4, rect.y + 2);
  ctx.textAlign = 'right';
  ctx.textBaseline = 'bottom';
  ctx.fillStyle = COLORS.scribeGate;
  ctx.fillText(`stt ${MIC_SCRIBE_SEND_RMS_MIN}`, viewW - 4, gateY - 2);
}

function drawAudioGrid(rect) {
  ctx.strokeStyle = COLORS.grid;
  ctx.lineWidth = 1;
  for (let i = 1; i < 4; i++) {
    const y = rect.y + (rect.h * i) / 4;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(viewW, y);
    ctx.stroke();
  }
}

function drawSeries(samples, rect, ref, max, idx, color) {
  ctx.beginPath();
  let started = false;
  for (const sample of samples) {
    const x = timeToX(sample[0], ref);
    if (x < -2 || x > viewW + 2) continue;
    const y = rect.y + rect.h - (sample[idx] / max) * rect.h;
    if (!started) { ctx.moveTo(x, y); started = true; }
    else ctx.lineTo(x, y);
  }
  if (!started) return;
  ctx.lineWidth = 1.4;
  ctx.strokeStyle = color;
  ctx.stroke();
}

function drawStateLane(ref, rect) {
  drawLaneBackground(rect, 'STATE');
  const innerY = rect.y + 4;
  const innerH = rect.h - 6;
  const rowH = innerH / PHASE_ROWS.length;
  for (let i = 0; i < PHASE_ROWS.length; i++) {
    const row = PHASE_ROWS[i];
    const y = innerY + i * rowH;
    ctx.fillStyle = '#0a1822';
    ctx.fillRect(0, y, viewW, rowH - 1);

    const intervals = phaseIntervals(row.name, ref);
    ctx.fillStyle = row.color;
    for (const [start, end] of intervals) {
      const x1 = Math.max(0, timeToX(start, ref));
      const x2 = Math.min(viewW, timeToX(end, ref));
      if (x2 <= x1) continue;
      ctx.globalAlpha = 0.75;
      ctx.fillRect(x1, y, x2 - x1, rowH - 1);
      ctx.globalAlpha = 1;
    }
    ctx.fillStyle = '#6a8a9a';
    ctx.font = '9px "JetBrains Mono", monospace';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(row.label, 4, y + rowH / 2);
  }
}

function phaseIntervals(name, ref) {
  const phaseEvents = events.filter((e) => e.type === 'phase' && e.name === name);
  if (!phaseEvents.length) return [];
  phaseEvents.sort((a, b) => a.t - b.t);
  const intervals = [];
  let openAt = null;
  for (const event of phaseEvents) {
    if (event.on && openAt == null) {
      openAt = event.t;
    } else if (!event.on && openAt != null) {
      intervals.push([openAt, event.t]);
      openAt = null;
    }
  }
  if (openAt != null) intervals.push([openAt, ref]);
  return intervals;
}

function drawEventsLane(ref, rect) {
  drawLaneBackground(rect, 'EVENTS');
  const cutoff = ref - horizon;
  const visible = events.filter((e) => e.t >= cutoff && EVENT_STYLES[e.type]);
  visible.sort((a, b) => a.t - b.t);

  const lanes = [];
  ctx.font = '10px "JetBrains Mono", monospace';
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';

  for (const event of visible) {
    const style = EVENT_STYLES[event.type];
    const x = timeToX(event.t, ref);
    const labelWidth = ctx.measureText(style.label).width + 12;
    let laneIdx = 0;
    while (laneIdx < lanes.length && lanes[laneIdx] > x) laneIdx++;
    lanes[laneIdx] = x + labelWidth;
    const laneCount = Math.max(3, lanes.length);
    const laneH = (rect.h - 8) / laneCount;
    const y = rect.y + 4 + laneIdx * laneH + laneH / 2;

    ctx.strokeStyle = withAlpha(style.color, 0.4);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, rect.y + 4);
    ctx.lineTo(x, rect.y + rect.h - 4);
    ctx.stroke();

    ctx.fillStyle = style.color;
    ctx.fillText(style.glyph + ' ' + style.label, x + 3, y);
  }
}

function drawTranscriptLane(ref, rect) {
  drawLaneBackground(rect, 'TRANSCRIPT');
  const cutoff = ref - horizon;
  const items = transcriptItems(ref, cutoff);
  if (!items.length) return;
  ctx.font = '11px "JetBrains Mono", monospace';
  ctx.textBaseline = 'middle';
  ctx.textAlign = 'left';

  const rowH = 18;
  const rowCount = Math.max(2, Math.floor((rect.h - 8) / rowH));
  const maxChars = maximized ? 120 : 40;
  const rowEnds = new Array(rowCount).fill(-Infinity);

  for (const item of items) {
    const x = timeToX(item.t, ref);
    const label = item.wrap[0] + item.text.slice(0, maxChars) + item.wrap[1];
    const width = ctx.measureText(label).width + 10;

    let rowIdx = 0;
    while (rowIdx < rowCount - 1 && rowEnds[rowIdx] > x) rowIdx++;
    rowEnds[rowIdx] = x + width;

    const y = rect.y + 4 + rowIdx * rowH + rowH / 2;
    const boxY = y - 8;
    ctx.fillStyle = withAlpha(item.color, 0.18);
    ctx.fillRect(x, boxY, width, 16);
    ctx.strokeStyle = item.color;
    ctx.lineWidth = 1;
    ctx.strokeRect(x + 0.5, boxY + 0.5, width - 1, 15);
    ctx.fillStyle = COLORS.text;
    ctx.fillText(label, x + 4, y);
  }
}

function transcriptItems(ref, cutoff) {
  const items = [];
  for (const event of events) {
    if (event.t < cutoff) continue;
    if (event.type === 'partial' && event.text) {
      items.push({ t: event.t, text: String(event.text), wrap: ['…', ''], color: COLORS.textDim });
    } else if (event.type === 'commit' && event.text) {
      items.push({ t: event.t, text: String(event.text), wrap: ['"', '"'], color: COLORS.accent });
    } else if (event.type === 'assistant') {
      items.push({ t: event.t, text: String(event.text), wrap: ['‹', '›'], color: ASSISTANT_COLOR });
    }
  }
  items.sort((a, b) => a.t - b.t);
  return items;
}

function drawLaneBackground(rect, label) {
  ctx.strokeStyle = COLORS.gridStrong;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, rect.y);
  ctx.lineTo(viewW, rect.y);
  ctx.stroke();

  ctx.fillStyle = COLORS.textDim;
  ctx.font = '9px "JetBrains Mono", monospace';
  ctx.textAlign = 'right';
  ctx.textBaseline = 'top';
  ctx.fillText(label, viewW - 4, rect.y + 2);
}

function drawPausedBadge() {
  ctx.fillStyle = 'rgba(0, 212, 255, 0.18)';
  ctx.fillRect(viewW - 64, 2, 60, 16);
  ctx.strokeStyle = COLORS.accent;
  ctx.strokeRect(viewW - 64 + 0.5, 2.5, 59, 15);
  ctx.fillStyle = COLORS.accent;
  ctx.font = 'bold 10px "JetBrains Mono", monospace';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText('PAUSED', viewW - 34, 10);
}

function drawCrosshair(ref, x, lanes) {
  ctx.strokeStyle = withAlpha(COLORS.accent, 0.6);
  ctx.lineWidth = 1;
  ctx.setLineDash([4, 3]);
  ctx.beginPath();
  ctx.moveTo(x, lanes.audio.y);
  ctx.lineTo(x, lanes.transcript.y + lanes.transcript.h);
  ctx.stroke();
  ctx.setLineDash([]);
}

function onHover(event) {
  const rect = canvas.getBoundingClientRect();
  const x = event.clientX - rect.left;
  hoverX = x;
  const ref = effectiveRef();
  const t = ref - horizon * (1 - x / viewW);

  const sample = nearestSample(t);
  const nearbyEvents = events.filter((e) => Math.abs(e.t - t) < 0.4);
  const lines = [];
  lines.push(`t  -${(ref - t).toFixed(1)}s`);
  if (sample) lines.push(`mic peak  ${sample[IDX_MIC]}`);
  for (const ev of nearbyEvents.slice(-4)) {
    const extra = (ev.type === 'phase' ? `${ev.name} ${ev.on ? 'on' : 'off'}` : '')
      || (ev.text ? String(ev.text).slice(0, 40) : '');
    lines.push(`> ${ev.type}${extra ? ' ' + extra : ''}`);
  }
  hoverEl.textContent = lines.join('\n');
  hoverEl.classList.remove('hidden');
  const wrapRect = wrap.getBoundingClientRect();
  const left = Math.min(wrapRect.width - 200, Math.max(8, x + 12));
  hoverEl.style.left = `${left}px`;
}

function nearestSample(t) {
  if (!levels.length) return null;
  let best = null;
  let bestDiff = Infinity;
  for (const sample of levels) {
    const d = Math.abs(sample[0] - t);
    if (d < bestDiff) { bestDiff = d; best = sample; }
  }
  return bestDiff < 0.25 ? best : null;
}

function withAlpha(hex, alpha) {
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}
