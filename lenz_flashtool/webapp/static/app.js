// _     _____ _   _ _____   _____ _   _  ____ ___  ____  _____ ____  ____
//| |   | ____| \ | |__  /  | ____| \ | |/ ___/ _ \|  _ \| ____|  _ \/ ___|
//| |   |  _| |  \| | / /   |  _| |  \| | |  | | | | | | |  _| | |_) \___ \
//| |___| |___| |\  |/ /_   | |___| |\  | |__| |_| | |_| | |___|  _ < ___) |
//|_____|_____|_| \_/____|  |_____|_| \_|\____\___/|____/|_____|_| \_|____/
//
// Shows what the local server reads. All decoding happens in Python; this file only labels and draws.
// Device data goes into the page as text, never as markup.

const LIVE_INTERVAL = 150; // ms between live readings
const GRAPH_READINGS = 120; // about 20 seconds
const LIVE_FAILURES_ALLOWED = 3; // one lost frame is not worth an alarm

const PROBLEMS = {
  connection: 'The FlashTool cannot be reached. Check the USB cable, and close any other program that uses it. Then read again.',
  no_encoder: 'The FlashTool answers, but there is no encoder on this channel. Check the encoder cable, or select the other channel.',
  no_reply: 'No answer from the encoder. Check the encoder cable and power, then read again.',
  damaged_reply: 'The answer was damaged, so it is not shown. Read again. If it keeps happening, check the cables.',
  server: 'The local server has stopped. Start it again in the terminal, then read again.',
};
const RESTART_QUESTION = 'Turn on channel 1?\n\nThis switches the power of both encoders off and on. '
  + 'Do not do it while an encoder is in use or being calibrated.';
const STATE_NAMES = {
  SetupLock: 'Setup lock', FlashLock: 'Flash lock', Zeroing: 'Zeroing', ClearDifLUT: 'Clear DifLUT',
  AmplitudeCalibration: 'Amplitude cal.', ArcCalibration: 'Arc calibration', Flashing: 'Flashing',
  ClearDifFlash: 'Clear dif flash', FlashDifLUT: 'Flash DifLUT', UserBankState: 'User bank',
};
const OPTION_NAMES = {
  LOCKED: 'Locked', UNLOCKED: 'Unlocked', IDLE: 'Idle', REQ: 'Req.', DONE: 'Done', SECOND_TURN: '2nd turn',
  DISABLED: 'Disabled', ENABLED: 'Enabled', CRC_FAULT: 'CRC fault', DIFLUT_REQ: 'DifLUT request',
};
const FLAG_NAMES = {
  FLAGS_FW_CRC32_CHECK_FAIL: 'Firmware CRC failed', FLAGS_FLASH_FW_ERROR: 'Flash write error',
  FLAGS_STARTUP_ERROR: 'Startup error', FLAGS_BL_CRC32_CHECK_FAIL: 'Bootloader CRC failed',
  FLAGS_STAY_IN_BL: 'Staying in bootloader', FLAGS_OTP_SERIAL_DATE_ERROR: 'Serial or date error',
  FLAGS_OTP_DEVID_ERROR: 'Device ID error', FLAGS_DEVID_NULL: 'Device ID empty',
  FLAGS_FLASH_KEY_ERROR: 'Flash key error', FLAGS_KEY_NULL: 'Key not programmed',
  FLAGS_RDP_AA: 'Read-out protection', FLAGS_BISS_ERR: 'BiSS error', FLAGS_BISS_WARN: 'BiSS warning',
};
const HARMONIC_COLORS = ['#0a4fa8', '#14171a', '#a34a00', '#5d646c'];

const $ = (id) => document.getElementById(id);
const hex = (value, digits) => `0x${value.toString(16).toUpperCase().padStart(digits, '0')}`;
const signed = (value) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value);
const orMissing = (value, missing = 'Not set') => value ?? missing;

function element(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children.map(String));
  return node;
}
function parent(tag, attributes, ...children) {
  const node = element(tag, attributes);
  node.append(...children);
  return node;
}
function shape(tag, attributes, text) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

// ---- server

class ReadingError extends Error {
  constructor(code, detail, channel) {
    super(detail);
    this.code = code;
    this.channel = channel;
  }
}

async function get(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new ReadingError('server', '');
  }
  const type = response.headers.get('Content-Type') ?? '';
  if (!type.startsWith('application/json')) throw new ReadingError('unknown', `HTTP ${response.status}`);
  const content = await response.json();
  if (!response.ok) throw new ReadingError(content.error, content.detail, content.channel);
  return content;
}

function showProblem(error) {
  $('problem').hidden = !error;
  if (!error) return;
  const text = PROBLEMS[error.code] ?? 'Reading failed. Read again.';
  $('problem').replaceChildren(text, ...(error.message ? [element('small', {}, error.message)] : []));
}

// ---- parameters

/** Rows are [label, text, register field]. Selecting one marks the bytes of its field. */
function parameterTable(id, rows, fields) {
  $(id).replaceChildren(...rows.map(([label, text, name]) => {
    const { address, size } = fields[name];
    const button = element('button', { type: 'button', 'aria-pressed': 'false' }, label);
    const row = parent('tr', { class: 'pick', 'data-field': name },
      parent('th', { scope: 'row' }, button), element('td', {}, text), element('td', {}, hex(address, 2)));
    row.addEventListener('click', () => mark(name, address, size));
    return row;
  }));
}

let marked = null;
function mark(name, address, size) {
  marked = marked === name ? null : name;
  for (const row of document.querySelectorAll('.pick')) {
    const on = row.dataset.field === marked;
    row.classList.toggle('marked', on);
    row.querySelector('button').setAttribute('aria-pressed', on);
  }
  for (const cell of $('fixed-bytes').querySelectorAll('span')) {
    const at = Number(cell.dataset.address);
    cell.classList.toggle('marked', marked !== null && at >= address && at < address + size);
  }
}

function numberTable(id, head, rows) {
  $(id).replaceChildren(
    parent('tr', {}, ...head.map((text) => element('th', { scope: 'col' }, text))),
    ...rows.map(([label, ...values], i) => parent('tr', {},
      element('th', { scope: 'row', class: `h${i}` }, label), ...values.map((value) => element('td', {}, value)))),
  );
}

function byteGrid(id, bytes, start) {
  $(id).replaceChildren(...bytes.flatMap((byte, i) => {
    const cell = element('span', { 'data-address': start + i, class: byte ? '' : 'zero' }, hex(byte, 2).slice(2));
    return i % 16 ? [cell] : [element('b', {}, hex(start + i, 2)), cell];
  }));
}

function code({ code: value, name }, idle) {
  if (value === 0) return idle;
  const short = name?.replace('BISS_COMMANDSTATE_', '');
  return short ? `${hex(value, 2)} ${short}` : hex(value, 2);
}

function amplitudeChart(amplitude) {
  const all = Object.values(amplitude).flat();
  const scale = 130 / Math.max(1, ...all.map(Math.abs));
  const x = (value) => 150 + value * scale;
  $('amplitude').replaceChildren(...[['Sin', 'sin'], ['Cos', 'cos']].flatMap(([label, key]) => {
    const [minLow, minHigh, maxLow, maxHigh] = amplitude[key];
    const svg = shape('svg', { viewBox: '0 0 300 45', role: 'img', 'aria-label': `${label} limits` });
    svg.append(shape('path', { d: 'M12 17H288M150 9V25', stroke: '#aab1b8' }));
    for (const [a, b, anchor, at] of [[minLow, minHigh, 'start', 12], [maxLow, maxHigh, 'end', 288]]) {
      svg.append(
        shape('rect', { x: Math.min(x(a), x(b)), y: 8, width: Math.max(2, Math.abs(x(b) - x(a))), height: 18, fill: '#0a4fa8' }),
        shape('text', { x: at, y: 42, 'text-anchor': anchor, 'font-size': 13 }, `${signed(a)} to ${signed(b)}`));
    }
    return [element('b', {}, label), svg];
  }));
}

function harmonicChart(harmonics) {
  const largest = Math.max(1, ...harmonics.map(([re, im]) => Math.hypot(re, im)));
  $('polar').replaceChildren(
    shape('circle', { r: 60, fill: 'none', stroke: '#d5d9dd' }), shape('circle', { r: 30, fill: 'none', stroke: '#e8ebed' }),
    shape('path', { d: 'M-60 0H60M0-60V60', stroke: '#d5d9dd' }),
    ...harmonics.flatMap(([re, im], i) => {
      const [cx, cy, color] = [re / largest * 56, -im / largest * 56, HARMONIC_COLORS[i]];
      return [shape('path', { d: `M0 0L${cx} ${cy}`, stroke: color, 'stroke-width': 3 }), shape('circle', { cx, cy, r: 4, fill: color })];
    }));
  numberTable('harmonics', ['', 'Real', 'Imag.', 'Size', 'Phase'], harmonics.map(([re, im], i) => [
    `H${i}`, signed(re), signed(im), Math.hypot(re, im).toFixed(0),
    `${signed(Math.round(Math.atan2(im, re) * 180 / Math.PI))}°`]));
}

function quantity(id, value, unit, missing) {
  $(id).replaceChildren(...(value === null ? [missing] : [String(value), element('small', {}, unit)]));
}

function showRegisters(reading) {
  const { fields } = reading.fixed;
  const value = (name) => fields[name].value;
  const config = value('OutCfg');
  const serial = orMissing(value('SerialNum'));
  const device = orMissing(value('DevID'), 'No device ID');

  $('device').textContent = device;
  $('serial').textContent = `Serial ${serial}`;
  $('resolution').textContent = config.resolution;
  $('direction').textContent = config.direction === 'CW' ? 'Clockwise counts up' : 'Counter-clockwise counts up';
  quantity('supply', (value('Vcc') / 1000).toFixed(3), 'V');
  quantity('temperature', value('EncoderTemp'), '°C', 'None');
  quantity('external', value('ExternalTemp'), '°C', 'None');

  parameterTable('identity', [
    ['Serial number', serial, 'SerialNum'],
    ['Device ID', device, 'DevID'],
    ['Manufacturer ID', orMissing(value('MfrID')), 'MfrID'],
    ['Produced (UTC)', value('ProdDate')?.slice(0, 16).replace('T', ' ') ?? 'Not set', 'ProdDate'],
    ['Program version', value('ProgramVer'), 'ProgramVer'],
    ['Bootloader version', value('BootloaderVer'), 'BootloaderVer'],
    ['Profile ID', hex(value('ProfileID'), 4), 'ProfileID'],
    ['Selected bank', value('BankSelect'), 'BankSelect'],
    ['EDS bank', value('EDSBankNum'), 'EDSBankNum'],
  ], fields);
  parameterTable('output', [
    ['Resolution', config.resolution, 'OutCfg'],
    ['Direction', config.direction, 'OutCfg'],
    ['Position offset', config.position_offset, 'OutCfg'],
    ['Signal amplitude', value('SignalAmp'), 'SignalAmp'],
    ['Calibration phase', value('CalPhase'), 'CalPhase'],
    ['Excitation phase', value('ExcPhase'), 'ExcPhase'],
    ['Calibration params', hex(value('CalParams'), 8), 'CalParams'],
    ['1st harmonic', value('FirstHarm').join(', '), 'FirstHarm'],
  ], fields);
  parameterTable('command', [
    ['Command state', code(value('CommandState'), 'Idle'), 'CommandState'],
    ['Last command', code(value('CMD'), 'None'), 'CMD'],
  ], fields);

  const state = value('EncoderState');
  $('state-code').textContent = `${hex(state.code, 4)} at ${hex(fields.EncoderState.address, 2)}`;
  $('state').replaceChildren(...state.states.map(({ name, value: current, options }) => {
    const texts = options.map((option) => OPTION_NAMES[option] ?? option);
    if (current >= options.length) texts[current] = `Unknown (${current})`;
    return parent('tr', {}, element('th', { scope: 'row' }, STATE_NAMES[name] ?? name),
      parent('td', {}, ...texts.map((text, i) => element('span', i === current ? { class: 'on', 'aria-current': 'true' } : {}, text))));
  }));

  const errors = value('ErrorFlags');
  const count = errors.flags.filter((flag) => flag.set).length;
  $('flags-code').textContent = `${count} of ${errors.flags.length} set, ${hex(errors.code, 4)} at ${hex(fields.ErrorFlags.address, 2)}`;
  $('flags').replaceChildren(...errors.flags.map(({ bit, name, set }) =>
    parent('li', set ? { class: 'on' } : {}, element('i', {}, bit), FLAG_NAMES[name] ?? name)));

  const { amplitude, coarse_offsets: offsets, harmonics } = reading.calibration; // null: not known for this model
  $('amplitude-section').hidden = !amplitude;
  $('coarse-section').hidden = !offsets;
  $('harmonics-section').hidden = !harmonics;
  $('bank-note').hidden = Boolean(amplitude && offsets && harmonics);
  if (amplitude) amplitudeChart(amplitude);
  if (offsets) {
    numberTable('coarse', ['Channel', 'Zero low', 'Zero high', 'Pos. low', 'Neg. high'],
      offsets.map((row, i) => [i, ...row.map(signed)]));
  }
  if (harmonics) harmonicChart(harmonics);
  byteGrid('fixed-bytes', reading.fixed.bytes, 0x40);
  byteGrid('bank-bytes', reading.calibration.bytes, 0x00);

  const again = marked; // keep the selection when reading again
  marked = null;
  if (again) mark(again, fields[again].address, fields[again].size);

  $('port').textContent = reading.simulated ? 'Demo' : `LENZ FlashTool on ${reading.port}`;
  $('demo').hidden = !reading.simulated;
}

// ---- angle ring

const needle = shape('g', { class: 'live' });
const angleText = shape('text', { class: 'live', y: 10, 'text-anchor': 'middle', 'font-size': 55, 'font-weight': 700, fill: '#fff' }, '–');
const minutesText = shape('text', { class: 'live', y: 42, 'text-anchor': 'middle', 'font-size': 20, fill: '#fff' });
const ringLabel = shape('text', { y: -46, 'text-anchor': 'middle', 'font-size': 14, fill: '#fff', 'font-family': 'Helvetica Neue, Arial, sans-serif' }, 'Angle');

function drawRing() {
  const point = (radius, degrees) => {
    const a = (degrees - 90) * Math.PI / 180;
    return `${(radius * Math.cos(a)).toFixed(2)} ${(radius * Math.sin(a)).toFixed(2)}`;
  };
  const ring = $('ring');
  ring.append(shape('circle', { r: 187, fill: '#083f88' }), shape('circle', { r: 126, fill: '#0a4fa8' }));
  for (let k = 0; k < 4; k++) { // four coil traces
    const points = Array.from({ length: 481 }, (_, i) => point(156.5 + 22 * Math.sin((i * 12 + k * 90) * Math.PI / 180), i * 0.75));
    ring.append(shape('path', { d: `M${points.join('L')}Z`, fill: 'none', stroke: k % 2 ? '#ffffff' : '#8fc0ff', 'stroke-width': k % 2 ? 1.5 : 2, opacity: 0.85 }));
  }
  for (const r of [129, 184]) ring.append(shape('circle', { r, fill: 'none', stroke: '#fff', 'stroke-width': 1.5 }));
  for (let a = 0; a < 360; a += 2) {
    ring.append(shape('path', { d: `M${point(191, a)}L${point(a % 30 === 0 ? 208 : a % 10 === 0 ? 202 : 196, a)}`, stroke: '#fff', 'stroke-width': a % 30 ? 1 : 2 }));
  }
  for (let a = 0; a < 360; a += 30) {
    const [x, y] = point(223, a).split(' ');
    ring.append(shape('text', { x, y: Number(y) + 5, 'text-anchor': 'middle', 'font-size': 15, fill: '#fff' }, a));
  }
  needle.append(shape('path', { d: 'M0-122V-190', stroke: '#ffe45c', 'stroke-width': 4 }), shape('path', { d: 'M0-186L-11-208H11Z', fill: '#ffe45c' }));
  needle.setAttribute('visibility', 'hidden');
  ring.append(needle, ringLabel, angleText, minutesText);
}

/** Removes the values of an encoder that is no longer the selected one. */
function clearValues() {
  $('values').hidden = true;
  $('device').textContent = 'Encoder';
  $('serial').textContent = 'Not read yet';
  for (const id of ['resolution', 'direction']) $(id).textContent = '';
  for (const id of ['raw', 'n-error', 'n-warning', 'crc', 'supply', 'current', 'temperature', 'external']) $(id).textContent = '–';
  angleText.textContent = '–';
  minutesText.textContent = '';
  needle.setAttribute('visibility', 'hidden');
  clearGraph();
}

function showChannel(channel) {
  for (const button of $('channels').children) {
    button.setAttribute('aria-pressed', Number(button.dataset.channel) === channel);
  }
  $('current-note').textContent = channel === 1 ? 'only measured on channel 2' : 'measured by the FlashTool';
}

function showLive({ angle, current_ma: current }) {
  const { degrees } = angle;
  const hundredths = Math.floor(degrees * 360000); // whole numbers, so that seconds never show as 60.00
  const pad = (value, length) => String(value).padStart(length, '0');
  needle.setAttribute('visibility', 'visible');
  needle.setAttribute('transform', `rotate(${degrees})`);
  angleText.textContent = `${(Math.floor(degrees * 10000) / 10000).toFixed(4)}°`;
  minutesText.textContent = `${Math.floor(hundredths / 360000)}° ${pad(Math.floor(hundredths / 6000) % 60, 2)}′ ${pad((hundredths % 6000 / 100).toFixed(2), 5)}″`;
  $('raw').textContent = angle.raw.toLocaleString('en').replaceAll(',', ' ');
  $('n-error').textContent = orMissing(angle.n_error, '–'); // channel 1 has no error bits, CRC or current
  $('n-warning').textContent = orMissing(angle.n_warning, '–');
  $('crc').textContent = angle.crc === null ? '–' : `${hex(angle.crc, 2)} ${angle.crc_ok ? 'OK' : 'wrong'}`;
  quantity('current', current?.toFixed(1) ?? null, 'mA', '–');
  addToGraph(degrees);
}

function setLive(on) {
  ringLabel.textContent = on ? 'Angle, live' : 'Angle, not updating';
  for (const id of ['ring', 'graph']) $(id).classList.toggle('stopped', !on);
}

// ---- angle graph

let angles = []; // the latest readings, oldest first
let readings = 0; // how many there were in total: the number of the last one
let graphEncoder = null; // a different encoder starts a new line
let pointerX = null;

function clearGraph() {
  angles = [];
  readings = 0;
  drawGraph();
}

function addToGraph(degrees) {
  angles.push(degrees);
  if (angles.length > GRAPH_READINGS) angles.shift();
  readings++;
  drawGraph();
}

function drawGraph() {
  const plot = $('graph-plot');
  const [left, right, top, bottom] = [32, plot.clientWidth - 7, 7, plot.clientHeight - 22];
  const first = readings - angles.length + 1;
  const x = (number) => left + (number - first) / (GRAPH_READINGS - 1) * (right - left);
  const y = (degrees) => bottom - degrees / 360 * (bottom - top);
  const parts = [];
  for (let degrees = 0; degrees <= 360; degrees += 90) {
    parts.push(
      shape('path', { d: `M${left} ${y(degrees)}H${right}`, stroke: '#fff', opacity: degrees ? 0.25 : 0.6 }),
      shape('text', { x: left - 7, y: y(degrees) + 4, 'text-anchor': 'end' }, degrees));
  }
  for (let number = Math.ceil(first / 30) * 30; number < first + GRAPH_READINGS; number += 30) {
    const anchor = x(number) > right - 16 ? 'end' : 'middle';
    parts.push(
      shape('path', { d: `M${x(number)} ${bottom}v4`, stroke: '#fff', opacity: 0.6 }),
      shape('text', { x: x(number), y: bottom + 18, 'text-anchor': anchor }, number));
  }
  if (angles.length) {
    // Between 359° and 1° the shaft passed zero, so the line stops at one edge and starts again at the other
    const line = angles.map((degrees, i) => {
      const at = `${x(first + i).toFixed(1)} ${y(degrees).toFixed(1)}`;
      return i && Math.abs(degrees - angles[i - 1]) <= 180 ? `L${at}` : `M${at}h0`;
    });
    parts.push(shape('path', { d: line.join(''), fill: 'none', stroke: '#ffe45c', 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));

    const last = angles.length - 1;
    const hovered = pointerX === null ? last : Math.round((pointerX - left) / (right - left) * (GRAPH_READINGS - 1));
    const shown = Math.min(last, Math.max(0, hovered));
    if (pointerX !== null) parts.push(shape('path', { d: `M${x(first + shown)} ${top}V${bottom}`, stroke: '#fff' }));
    parts.push(shape('circle', { cx: x(first + shown), cy: y(angles[shown]), r: 4, fill: '#ffe45c', stroke: '#0a4fa8', 'stroke-width': 2 }));
    $('graph-value').textContent = `No. ${first + shown}: ${angles[shown].toFixed(2)}°`;
  } else {
    $('graph-value').textContent = '';
  }
  plot.replaceChildren(...parts);
}

// ---- reading

let liveRun = 0; // a newer number ends the older loop

async function liveLoop() {
  const run = ++liveRun;
  let failures = 0;
  while (run === liveRun) {
    if (!document.hidden) {
      try {
        const reading = await get('/api/live');
        if (run !== liveRun) return;
        if (reading.channel !== last.channel) return void readAll(); // switched in another tab
        showLive(reading);
        setLive(true);
        failures = 0;
      } catch (error) {
        if (run !== liveRun) return;
        if (++failures >= LIVE_FAILURES_ALLOWED || error.code === 'connection' || error.code === 'server') {
          setLive(false);
          showProblem(error);
          return;
        }
      }
    }
    await new Promise((resolve) => setTimeout(resolve, LIVE_INTERVAL));
  }
}

let last = null;

function setBusy(busy) {
  for (const button of [$('read'), ...$('channels').children]) button.disabled = busy;
}

async function selectChannel(channel) {
  const select = (restart) => get('/api/channel', { method: 'POST', body: JSON.stringify({ channel, restart_encoders: restart }) });
  liveRun++;
  setBusy(true);
  try {
    await select(false).catch((error) => {
      if (error.code !== 'restart_needed') throw error;
      if (confirm(RESTART_QUESTION)) return select(true);
    });
  } catch {
    // readAll meets the same problem and shows it
  }
  await readAll();
}

async function readAll() {
  liveRun++;
  setBusy(true);
  $('status').textContent = 'Reading';
  try {
    last = await get('/api/registers');
    const encoder = `${last.channel} ${last.fixed.fields.SerialNum.value}`;
    if (encoder !== graphEncoder) clearGraph();
    graphEncoder = encoder;
    showChannel(last.channel);
    showRegisters(last);
    showProblem(null);
    $('status').textContent = `All registers read at ${last.read_at.slice(11, 19)}, checksums OK`;
    $('values').hidden = false;
    liveLoop();
  } catch (error) {
    if (!(error instanceof ReadingError)) error.code = 'unknown';
    if (error.channel) showChannel(error.channel);
    if (error.channel && last && error.channel !== last.channel) {
      last = null;
      clearValues();
    }
    showProblem(error);
    setLive(false);
    $('status').textContent = last ? `Not read. Values are from ${last.read_at.slice(11, 19)}` : 'Not read';
  }
  $('values').classList.toggle('old', !$('problem').hidden);
  $('export').disabled = last === null;
  setBusy(false);
}

function exportReading() {
  const { DevID, SerialNum } = last.fixed.fields;
  const name = ['encoder', DevID.value, SerialNum.value, last.read_at.slice(0, 19)].filter(Boolean).join('_');
  const link = element('a', { download: `${name.replace(/[^\w-]+/g, '-')}.json` });
  link.href = URL.createObjectURL(new Blob([JSON.stringify(last, null, 2)], { type: 'application/json' }));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

drawRing();
new ResizeObserver(drawGraph).observe($('graph-plot'));
$('graph-plot').addEventListener('pointermove', (event) => {
  pointerX = event.offsetX;
  drawGraph();
});
$('graph-plot').addEventListener('pointerleave', () => {
  pointerX = null;
  drawGraph();
});
$('read').addEventListener('click', readAll);
for (const button of $('channels').children) {
  button.addEventListener('click', () => {
    if (button.getAttribute('aria-pressed') === 'false') selectChannel(Number(button.dataset.channel));
  });
}
$('export').addEventListener('click', exportReading);
readAll();
