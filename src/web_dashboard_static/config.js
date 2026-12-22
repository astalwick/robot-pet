import { escapeHtml } from './dom.js';
import { configStore, loadAll } from './config-store.js';

function fieldHtml(field, values, section) {
  const value = values[field.key];
  const inputId = `config-${section}-${field.key}`;
  if (field.type === 'boolean') {
    return `
        <div class="field">
          <label for="${inputId}">${escapeHtml(field.label)}</label>
          <input type="checkbox" id="${inputId}" data-section="${section}" data-key="${field.key}" ${value ? 'checked' : ''}>
          <span class="help">${escapeHtml(field.help)}</span>
        </div>
      `;
  }
  if (field.type === 'number') {
    const minAttr = field.min !== undefined ? ` min="${field.min}"` : '';
    const maxAttr = field.max !== undefined ? ` max="${field.max}"` : '';
    const stepAttr = field.step !== undefined ? ` step="${field.step}"` : ' step="any"';
    return `
        <div class="field">
          <label for="${inputId}">${escapeHtml(field.label)}</label>
          <input type="number" id="${inputId}" data-section="${section}" data-key="${field.key}" value="${Number(value)}"${minAttr}${maxAttr}${stepAttr}>
          <span class="help">${escapeHtml(field.help)}</span>
        </div>
      `;
  }
  if (field.type === 'text') {
    return `
        <div class="field">
          <label for="${inputId}">${escapeHtml(field.label)}</label>
          <input type="text" id="${inputId}" data-section="${section}" data-key="${field.key}" value="${escapeHtml(value || '')}">
          <span class="help">${escapeHtml(field.help)}</span>
        </div>
      `;
  }
  if (field.type === 'select') {
    const options = (field.options || []).map((option) => {
      const selected = option === value ? ' selected' : '';
      return `<option value="${escapeHtml(option)}"${selected}>${escapeHtml(option)}</option>`;
    }).join('');
    return `
        <div class="field">
          <label for="${inputId}">${escapeHtml(field.label)}</label>
          <select id="${inputId}" data-section="${section}" data-key="${field.key}">
            ${options}
          </select>
          <span class="help">${escapeHtml(field.help)}</span>
        </div>
      `;
  }
  return `
      <div class="field">
        <label for="${inputId}">${escapeHtml(field.label)}</label>
        <input id="${inputId}" data-section="${section}" data-key="${field.key}" value="${Number(value).toFixed(2)}" inputmode="decimal">
        <span class="help">${escapeHtml(field.help)}</span>
      </div>
    `;
}

function renderConfigFields() {
  const driveHtml = configStore.drive.fields.map((field) => fieldHtml(field, configStore.drive.server, 'drive')).join('');
  const visionHtml = configStore.vision.fields.map((field) => fieldHtml(field, configStore.vision.server, 'vision')).join('');
  const voiceHtml = configStore.voice.fields.map((field) => fieldHtml(field, configStore.voice.server, 'voice')).join('');
  const sensorsHtml = configStore.sensors.fields.map((field) => fieldHtml(field, configStore.sensors.server, 'sensors')).join('');
  const localizationHtml = configStore.localization.fields.map((field) => fieldHtml(field, configStore.localization.server, 'localization')).join('');
  document.getElementById('config-fields').innerHTML = `
      <h3 class="config-section">Drive</h3>
      ${driveHtml}
      <h3 class="config-section">Vision</h3>
      ${visionHtml}
      <h3 class="config-section">Voice</h3>
      ${voiceHtml}
      <h3 class="config-section">Sensors &amp; safety</h3>
      ${sensorsHtml}
      <h3 class="config-section">Localization</h3>
      ${localizationHtml}
    `;
}

function closeConfig() {
  document.getElementById('config-modal').classList.add('hidden');
}

async function openConfig() {
  const modal = document.getElementById('config-modal');
  const error = document.getElementById('config-error');
  error.textContent = '';
  modal.classList.remove('hidden');

  const results = await loadAll();
  const messages = [];
  if (results[0].error) messages.push(`Drive: ${results[0].error}`);
  if (results[1].error) messages.push(`Vision: ${results[1].error}`);
  if (results[2].error) messages.push(`Voice: ${results[2].error}`);
  if (results[3].error) messages.push(`Sensors: ${results[3].error}`);
  if (results[4].error) messages.push(`Localization: ${results[4].error}`);
  error.textContent = messages.join('\n');

  renderConfigFields();
}

function changed(section, values) {
  return Object.keys(values).some((key) => {
    const saved = section.server[key];
    // drive's numbers come out of the form as text
    return typeof saved === 'number' ? Number(values[key]) !== saved : values[key] !== saved;
  });
}

async function applyConfig(event) {
  event.preventDefault();
  const error = document.getElementById('config-error');
  error.textContent = '';

  const driveValues = {};
  const visionValues = {};
  const voiceValues = {};
  const sensorsValues = {};
  const localizationValues = {};
  event.currentTarget.querySelectorAll('input[data-section], select[data-section]').forEach((input) => {
    let target = voiceValues;
    if (input.dataset.section === 'drive') target = driveValues;
    else if (input.dataset.section === 'vision') target = visionValues;
    else if (input.dataset.section === 'sensors') target = sensorsValues;
    else if (input.dataset.section === 'localization') target = localizationValues;
    if (input.type === 'checkbox') {
      target[input.dataset.key] = input.checked;
    } else if (input.type === 'text' || input.tagName === 'SELECT') {
      target[input.dataset.key] = input.value;
    } else {
      target[input.dataset.key] = Number(input.value);
    }
  });

  const messages = [];
  const visionResult = await configStore.vision.apply(visionValues);
  if (!visionResult.ok) messages.push(`Vision: ${visionResult.error}`);
  const voiceResult = await configStore.voice.apply(voiceValues);
  if (!voiceResult.ok) messages.push(`Voice: ${voiceResult.error}`);
  // saving any of these restarts services, which can end a move or a trip, so only on a change
  if (changed(configStore.drive, driveValues)) {
    const driveResult = await configStore.drive.apply(driveValues);
    if (!driveResult.ok) messages.push(`Drive: ${driveResult.error}`);
  }
  if (changed(configStore.sensors, sensorsValues)) {
    const sensorsResult = await configStore.sensors.apply(sensorsValues);
    if (!sensorsResult.ok) messages.push(`Sensors: ${sensorsResult.error}`);
  }
  if (changed(configStore.localization, localizationValues)) {
    const localizationResult = await configStore.localization.apply(localizationValues);
    if (!localizationResult.ok) messages.push(`Localization: ${localizationResult.error}`);
  }

  if (messages.length) {
    error.textContent = messages.join('\n');
    return;
  }
  closeConfig();
}

export function bindConfigHandlers(bindOn) {
  bindOn('config-button', 'click', openConfig);
  bindOn('config-cancel', 'click', closeConfig);
  bindOn('config-modal', 'click', (event) => {
    if (event.target.id === 'config-modal') closeConfig();
  });
  bindOn('config-form', 'submit', applyConfig);
}
