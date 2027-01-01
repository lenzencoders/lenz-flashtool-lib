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
const BANKS = 37; // 0 to 36
const BANK_NAMES = ['Calibration', 'Firmware', 'Service', 'Data sheet', 'Data sheet']; // the others are user banks

const PROBLEMS = {
  connection: 'The FlashTool cannot be reached. Check the USB cable, and close any other program that uses it. Then read again.',
  no_encoder: 'The FlashTool answers, but there is no encoder on this channel. Check the encoder cable, or select the other channel. If its firmware does not run, switch on “Advanced” and use “Power cycle to BL”.',
  no_reply: 'The FlashTool does not answer. Unplug its USB cable, plug it in again, then read again.',
  damaged_reply: 'The answer was damaged, so it is not shown. Read again. If it keeps happening, check the cables.',
  versions: 'The FlashTool did not give its versions. Everything else works. Try again.',
  backup: 'Nothing was changed: the backup could not be written or read.',
  no_backup: 'No backup was made. Try again.',
  other_encoder: 'Nothing was changed: this is not the encoder that the page showed before. Check the values, then try again.',
  old_firmware: 'Nothing was changed: these settings need encoder firmware 1.14 or newer.',
  not_saved: 'The change is not confirmed. The page shows what the encoder reports now. Check it before you try again.',
  firmware_files: 'Nothing was changed: choose two files together, the .hex file and the _nonce.bin file that belongs to it.',
  firmware_file: 'Nothing was changed: the firmware files are damaged or not complete.',
  firmware_refused: 'The encoder refused this firmware and keeps the old one. It is probably for another encoder model, or the nonce file belongs to other firmware.',
  not_updated: 'The firmware update is not confirmed. If the encoder does not work, choose the files again and repeat the update.',
  no_firmware: 'The encoder has no working firmware, so it sends no angle. Choose the firmware files again and repeat the update.',
  in_bootloader: 'The encoder waits in its bootloader, so it sends no angle. Choose the firmware files to update it, or reboot the encoder to start its firmware again.',
  no_bootloader: 'The encoder did not stay in its bootloader, because its firmware runs. To update it, choose the firmware files: an update starts the bootloader by itself.',
  old_server: 'Nothing was changed: the local server is older than this page. Stop it with Ctrl+C in the terminal, start it again, then reload the page.',
  server: 'The local server has stopped. Start it again in the terminal, then read again.',
};
const MODES = { // name, and what each channel is for
  default_spi: ['Default', 'Channel 1: off. Channel 2: SPI.'],
  spi_spi: ['SPI–SPI', 'Channel 1: SPI. Channel 2: SPI. The page can read both.'],
  ab_spi: ['AB–SPI', 'Channel 1: AB signal, which the page does not read. Channel 2: SPI.'],
  ab_uart: ['AB–UART', 'Channel 1: AB signal, which the page does not read. Channel 2: UART (RS-485).'],
  spi_uart_irs: ['SPI–UART IRS', 'Channel 1: SPI. Channel 2: UART for IRS encoders. The page cannot read encoders in this mode.'],
};
const CHANNEL_1_HINT = 'No encoder answers on channel 1. The page can read channel 1 only in mode SPI–SPI.';
const MODE_HINTS = { // shown when no encoder answers
  ab_uart: 'No encoder answers. In mode AB–UART the page can read only channel 2, with a UART encoder.',
  spi_uart_irs: 'The page cannot read encoders in mode SPI–UART IRS. Select another mode to read.',
};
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
const grouped = (value) => value.toLocaleString('en').replaceAll(',', ' ');
const ORIGINAL_ZERO = 'Original';
const OFFSET_STEPS = 2 ** 24; // in one turn
const offsetAngle = (offset) => degreesMinutesSeconds(offset * 360 / OFFSET_STEPS);
const zeroText = (offset) => (offset === 0 ? ORIGINAL_ZERO : offsetAngle(offset));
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
  constructor(code, { detail = '', channel, mode, versions } = {}) {
    super(detail);
    this.code = code;
    this.channel = channel;
    this.mode = mode;
    this.versions = versions;
  }
}

async function get(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new ReadingError('server');
  }
  if (response.status === 401) location.reload(); // the server was started again: it asks for its new access code
  if (response.status === 404) throw new ReadingError('old_server'); // the page is read from disk, the server's code is not
  const type = response.headers.get('Content-Type') ?? '';
  if (!type.startsWith('application/json')) throw new ReadingError('unknown', { detail: `HTTP ${response.status}` });
  const content = await response.json();
  if (!response.ok) throw new ReadingError(content.error, content);
  return content;
}

function showProblem(error) {
  $('problem').hidden = !error;
  if (!error) return;
  const hint = error.code === 'no_encoder' && (MODE_HINTS[error.mode] ?? (error.channel === 1 && error.mode !== 'spi_spi' && CHANNEL_1_HINT));
  const text = hint || (PROBLEMS[error.code] ?? 'Reading failed. Read again.');
  $('problem').replaceChildren(text, ...(error.message ? [element('small', {}, error.message)] : []));
}

function degreesMinutesSeconds(degrees) {
  const hundredths = Math.floor(degrees * 360000); // whole numbers, so that seconds never show as 60.00
  const pad = (value, length) => String(value).padStart(length, '0');
  return `${Math.floor(hundredths / 360000)}° ${pad(Math.floor(hundredths / 6000) % 60, 2)}′ ${pad((hundredths % 6000 / 100).toFixed(2), 5)}″`;
}

/** Reads "45 30 12.5", "45° 30′ 12.5″" or "45.5" as degrees. Returns null if it is not an angle from 0° to below 360°. */
function parseAngle(text) {
  const number = String.raw`(\d+(?:\.\d*)?)\s*`;
  const pattern = new RegExp(`^${number}(?:°|\\s|$)\\s*(?:${number}(?:[′']|\\s|$)\\s*(?:${number}[″"]?)?)?$`);
  const parts = text.trim().replaceAll(',', '.').match(pattern);
  if (!parts) return null;
  const [degrees, minutes, seconds] = parts.slice(1).map((part) => Number(part ?? 0));
  const angle = degrees + minutes / 60 + seconds / 3600;
  return minutes < 60 && seconds < 60 && angle < 360 ? angle : null;
}

/**
 * Puts the signs into an angle while it is typed: "4530125" becomes "45° 30′ 12.5". A part ends when it is full or no
 * other digit fits, or at a space. So 12° is typed "12 " or "012". Text that cannot be an angle stays as it is.
 */
function addAngleSigns(text) {
  const [limits, lengths, signs] = [[360, 60, 60], [3, 2, 2], ['° ', '′ ', '″']];
  const parts = [''];
  for (const char of text.replaceAll(',', '.').replaceAll("'", '′').replaceAll('"', '″')) {
    const at = parts.length - 1;
    const part = parts[at];
    if (char === '.') {
      if (part === '' && at > 0) parts.pop(); // the sign came before the point of "45.5"
      if (!parts.at(-1).includes('.')) parts.push(`${parts.pop()}.`);
    } else if (/\d/.test(char)) {
      const isDecimal = part.includes('.');
      if (isDecimal ? at < 2 || !/\.\d\d$/.test(part) : part.length < lengths[at] && Number(part + char) < limits[at]) parts[at] += char;
      else if (at < 2) parts.push(char);
      else if (!isDecimal) parts[at] += `.${char}`;
    } else {
      const sign = '°′″'.indexOf(char);
      const isInPlace = sign === at || (sign === at - 1 && part === '');
      if (!/\s/.test(char) && (sign < 0 || !isInPlace)) return text;
      if (part !== '' && at < 2) parts.push('');
    }
  }
  const at = parts.length - 1;
  const part = parts[at];
  const isFull = at < 2 ? /^\d+$/.test(part) && (part.length === lengths[at] || part * 10 >= limits[at]) : /\.\d\d$/.test(part);
  return parts.map((each, i) => each + (i < at || isFull ? signs[i] : '')).join('');
}

/** Asks before something is switched off. Resolves to true or false. */
function ask(title, text, action) {
  const dialog = $('question');
  $('question-title').textContent = title;
  $('question-text').textContent = text;
  $('question-yes').textContent = action;
  dialog.returnValue = '';
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener('close', () => resolve(dialog.returnValue === 'yes'), { once: true });
  });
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

function amplitudeChart(amplitude, isEmpty) {
  const all = Object.values(amplitude).flat();
  const scale = 130 / Math.max(1, ...all.map(Math.abs));
  const x = (value) => 150 + value * scale;
  $('amplitude').replaceChildren(...[['Sin', 'sin'], ['Cos', 'cos']].flatMap(([label, key]) => {
    const [minLow, minHigh, maxLow, maxHigh] = amplitude[key];
    const svg = shape('svg', { viewBox: '0 0 300 45', role: 'img', 'aria-label': `${label} limits` });
    svg.append(shape('path', { d: 'M12 17H288M150 9V25', stroke: '#aab1b8' }));
    for (const [a, b, anchor, at] of [[minLow, minHigh, 'start', 12], [maxLow, maxHigh, 'end', 288]]) {
      if (isEmpty) svg.append(shape('text', { x: at, y: 42, 'text-anchor': anchor, 'font-size': 13 }, '–'));
      else svg.append(
        shape('rect', { x: Math.min(x(a), x(b)), y: 8, width: Math.max(2, Math.abs(x(b) - x(a))), height: 18, fill: '#0a4fa8' }),
        shape('text', { x: at, y: 42, 'text-anchor': anchor, 'font-size': 13 }, `${signed(a)} to ${signed(b)}`));
    }
    return [element('b', {}, label), svg];
  }));
}

function harmonicChart(harmonics, isEmpty) {
  const largest = Math.max(1, ...harmonics.map(([re, im]) => Math.hypot(re, im)));
  $('polar').replaceChildren(
    shape('circle', { r: 60, fill: 'none', stroke: '#d5d9dd' }), shape('circle', { r: 30, fill: 'none', stroke: '#e8ebed' }),
    shape('path', { d: 'M-60 0H60M0-60V60', stroke: '#d5d9dd' }),
    ...(isEmpty ? [] : harmonics).flatMap(([re, im], i) => {
      const [cx, cy, color] = [re / largest * 56, -im / largest * 56, HARMONIC_COLORS[i]];
      return [shape('path', { d: `M0 0L${cx} ${cy}`, stroke: color, 'stroke-width': 3 }), shape('circle', { cx, cy, r: 4, fill: color })];
    }));
  numberTable('harmonics', ['', 'Real', 'Imag.', 'Size', 'Phase'], harmonics.map(([re, im], i) => (isEmpty ? [`H${i}`, '–', '–', '–', '–'] : [
    `H${i}`, signed(re), signed(im), Math.hypot(re, im).toFixed(0),
    `${signed(Math.round(Math.atan2(im, re) * 180 / Math.PI))}°`])));
}

function quantity(id, value, unit, missing) {
  $(id).replaceChildren(...(value === null ? [missing] : [String(value), element('small', {}, unit)]));
}

function showRegisters(reading) {
  const { fields } = reading.fixed;
  const value = (name) => fields[name].value;
  const config = value('OutCfg'); // null in the bootloader, like everything from 0x4A to 0x5F. Bank 0 is empty then too
  const filled = (text) => (config ? text() : '–');
  const serial = orMissing(value('SerialNum'));
  const device = orMissing(value('DevID'), 'No device ID');

  $('device').textContent = device;
  $('serial').textContent = `Serial ${serial}`;
  $('resolution').textContent = config?.resolution ?? '';
  $('direction').textContent = !config ? '' : config.direction === 'CW' ? 'Clockwise counts up' : 'Counter-clockwise counts up';
  quantity('supply', config && (value('Vcc') / 1000).toFixed(3), 'V', '–');
  quantity('temperature', value('EncoderTemp'), '°C', filled(() => 'None'));
  quantity('external', value('ExternalTemp'), '°C', filled(() => 'None'));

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
    ['Resolution', filled(() => config.resolution), 'OutCfg'],
    ['Direction', filled(() => config.direction), 'OutCfg'],
    ['Zero position', filled(() => zeroText(config.position_offset)), 'OutCfg'],
    ['Raw offset', filled(() => grouped(config.position_offset)), 'OutCfg'],
    ['Signal amplitude', value('SignalAmp') ?? '–', 'SignalAmp'],
    ['Calibration phase', value('CalPhase') ?? '–', 'CalPhase'],
    ['Excitation phase', value('ExcPhase') ?? '–', 'ExcPhase'],
    ['Calibration params', filled(() => hex(value('CalParams'), 8)), 'CalParams'],
    ['1st harmonic', filled(() => value('FirstHarm').join(', ')), 'FirstHarm'],
  ], fields);
  parameterTable('command', [
    ['Command state', code(value('CommandState'), 'Idle'), 'CommandState'],
    ['Last command', code(value('CMD'), 'None'), 'CMD'],
  ], fields);

  const state = value('EncoderState');
  $('state-code').textContent = `${filled(() => hex(state.code, 4))} at ${hex(fields.EncoderState.address, 2)}`;
  if (!state) {
    $('state').replaceChildren(...Object.values(STATE_NAMES).map((name) => parent('tr', {}, element('th', { scope: 'row' }, name), element('td', {}, '–'))));
  } else $('state').replaceChildren(...state.states.map(({ name, value: current, options }) => {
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
  if (amplitude) amplitudeChart(amplitude, !config);
  if (offsets) {
    numberTable('coarse', ['Channel', 'Zero low', 'Zero high', 'Pos. low', 'Neg. high'],
      offsets.map((row, i) => [i, ...row.map((offset) => filled(() => signed(offset)))]));
  }
  if (harmonics) harmonicChart(harmonics, !config);
  byteGrid('fixed-bytes', reading.fixed.bytes, 0x40);

  const again = marked; // keep the selection when reading again
  marked = null;
  if (again) mark(again, fields[again].address, fields[again].size);

  $('port').textContent = reading.simulated ? 'Demo' : `FlashTool on ${reading.port.replace('/dev/', '')}`;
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
  for (const cell of document.querySelectorAll('.frame .bad')) cell.classList.remove('bad');
  lastAngle = null;
  angleText.textContent = '–';
  minutesText.textContent = '';
  needle.setAttribute('visibility', 'hidden');
  clearGraph();
}

let shownMode = null;
let lastAngle = null;

function showFlashTool({ channel, mode, versions }) {
  for (const button of $('channels').children) {
    button.setAttribute('aria-pressed', Number(button.dataset.channel) === channel);
  }
  shownMode = mode;
  $('mode').value = mode ?? '';
  $('flashtool-firmware').textContent = versions?.firmware ?? 'Not read';
  $('flashtool-bootloader').textContent = versions?.bootloader ?? 'Not read';
  $('current-note').textContent = channel === 1 ? 'only measured on channel 2' : 'measured by the FlashTool';
}

function frameValue(id, text, bad) {
  $(id).textContent = text;
  $(id).classList.toggle('bad', bad);
}

function showLive({ angle, current_ma: current }) {
  lastAngle = angle;
  const { degrees } = angle;
  needle.setAttribute('visibility', 'visible');
  needle.setAttribute('transform', `rotate(${degrees})`);
  angleText.textContent = `${(Math.floor(degrees * 10000) / 10000).toFixed(4)}°`;
  minutesText.textContent = degreesMinutesSeconds(degrees);
  $('raw').textContent = grouped(angle.raw);
  frameValue('n-error', angle.n_error, angle.n_error === 0); // active low: 0 means error or warning
  frameValue('n-warning', angle.n_warning, angle.n_warning === 0);
  frameValue('crc', `${hex(angle.crc, 2)} ${angle.crc_ok ? 'OK' : 'wrong'}`, !angle.crc_ok);
  quantity('current', current?.toFixed(1) ?? null, 'mA', '–'); // none on channel 1
  addToGraph(degrees);
}

function setLive(on) {
  ringLabel.textContent = on ? 'Angle, live' : 'Angle, not updating';
  for (const id of ['ring', 'graph', 'frame']) $(id).classList.toggle('stopped', !on);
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
        if (reading.channel !== last.channel || reading.mode !== last.mode) return void readAll(); // switched in another tab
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
let isBusy = false;

function setBusy(busy) {
  isBusy = busy;
  for (const button of [$('read'), $('reboot'), $('mode'), $('versions'), $('reset'), $('power-cycles'), ...$('channels').children]) button.disabled = busy;
  $('update').disabled = busy || last === null; // also if the values are old: an encoder without firmware must be repairable
  $('bank').disabled = busy || last === null || $('values').classList.contains('old');
  lockSettings(busy);
}

/** The settings can be changed only while the page shows what is in the encoder now. */
function lockSettings(busy) {
  const locked = busy || last === null || $('values').classList.contains('old') || !$('settings-note').hidden || !last.fixed.fields.OutCfg.value;
  for (const id of ['new-resolution', 'new-direction', 'new-offset', 'new-offset-angle', 'zero', 'backup']) $(id).disabled = locked;
  const { resolution, direction, offset } = shownSettings();
  $('original-zero').disabled = locked || offset === 0;
  $('restore').disabled = locked || backups.length === 0;
  const isUnchanged = $('new-resolution').value === resolution && $('new-direction').value === direction && newOffset === offset;
  $('save').disabled = locked || newOffset === null || isUnchanged;
}

function shownSettings() {
  const config = last?.fixed.fields.OutCfg.value;
  return { resolution: String(parseInt(config?.resolution, 10)), direction: config?.direction, offset: config?.position_offset };
}

function showSettings() {
  const { resolution, direction, offset } = shownSettings();
  if (!last.fixed.fields.OutCfg.value) { // in the bootloader
    $('new-resolution').value = $('new-direction').value = '';
    $('new-offset').value = $('new-offset-angle').value = '–';
    newOffset = null;
    $('offset-note').hidden = $('settings-note').hidden = true;
    return;
  }
  $('new-resolution').value = resolution;
  $('new-direction').value = direction;
  setNewOffset(offset);
  const [major, minor] = last.fixed.fields.ProgramVer.value.split('.').map(Number);
  $('settings-note').hidden = major > 1 || (major === 1 && minor >= 14);
}

let newOffset = null; // what the two offset fields say, or null if that is not an offset

function parseOffset(text) {
  const digits = text.replace(/\s/g, '');
  return /^\d+$/.test(digits) && Number(digits) < OFFSET_STEPS ? Number(digits) : null;
}

/** Takes a new offset. The field in which it is being typed stays as it is, and the other one follows. */
function setNewOffset(offset, typedIn = null) {
  newOffset = offset;
  const isInvalid = offset === null;
  for (const [id, text] of [['new-offset', grouped], ['new-offset-angle', offsetAngle]]) {
    if (id !== typedIn) $(id).value = isInvalid ? '' : text(offset);
    $(id).setAttribute('aria-invalid', isInvalid && id === typedIn);
  }
  $('offset-note').hidden = !isInvalid;
  $('offset-note').textContent = !isInvalid ? '' : typedIn === 'new-offset'
    ? `Enter a whole number from 0 to ${grouped(OFFSET_STEPS - 1)}.`
    : 'Enter degrees, minutes and seconds below 360°, for example 45 30 12.5.';
}

/** Writes both fields in full, when the typing is done. */
function showNewOffset() {
  if (newOffset !== null) setNewOffset(newOffset);
}

/** Asks the server to do something that interrupts the reading, then reads again. Resolves to the error, if any. */
async function change(status, path, content = {}) {
  liveRun++;
  setBusy(true);
  $('status').textContent = status;
  const failure = await get(path, { method: 'POST', body: JSON.stringify(content) }).then(() => null, (error) => error);
  await readAll(); // meets the same problem and shows it, if it is still there
  return failure;
}

async function rebootEncoder() {
  if (isAdvanced) return void change('Rebooting the encoder', '/api/restart');
  const text = 'This switches the power of the encoder on the selected channel off and on. Settings that are not saved in the encoder are lost.';
  if (await ask('Reboot the encoder?', text, 'Reboot')) await change('Rebooting the encoder', '/api/restart');
}

const POWER_WARNING = 'Do not do it while an encoder is in use or being calibrated.';

/** Changes the encoder that the page shows. The server refuses if another one is connected. Resolves to the error, if any. */
async function changeEncoder(status, path, content = {}, unknownProblem = 'not_saved') {
  const { channel, fixed } = last;
  const failure = await change(status, path, { channel, serial: fixed.fields.SerialNum.value, ...content });
  if (failure && ($('problem').hidden || (last && isInBootloader() && !$('values').classList.contains('old')))) { // says more than "in the bootloader"
    const isKnown = ['other_encoder', 'old_firmware', 'old_server', 'backup', 'firmware_file', 'firmware_refused', 'not_updated'].includes(failure.code);
    showProblem(isKnown ? failure : new ReadingError(unknownProblem, { detail: failure.message }));
  }
  return failure;
}

const saveText = () => `A backup is written first. This writes to the flash memory of encoder ${last.fixed.fields.SerialNum.value ?? 'without serial number'} on channel ${last.channel} and restarts it. ${POWER_WARNING}`;

/** The old and new zero position, both as an angle and as the raw offset. */
const zeroChange = (offset) => {
  const old = shownSettings().offset;
  return `Zero position: ${zeroText(old)} → ${zeroText(offset)}.\nRaw offset: ${grouped(old)} → ${grouped(offset)}.`;
};

async function setZero() {
  const faults = [lastAngle?.n_error === 0 && 'an error (nE is 0)', lastAngle?.n_warning === 0 && 'a warning (nW is 0)'].filter(Boolean);
  const warning = faults.length ? `The encoder reports ${faults.join(' and ')}, so its position may be wrong.\n\n` : '';
  const { offset } = shownSettings();
  const old = `Zero position now: ${zeroText(offset)}, raw offset ${grouped(offset)}.`;
  const text = `${warning}The present position of the shaft becomes 0°. Hold the shaft still until the page reads again.\n${old}\n\n${saveText()}`;
  if (await ask('Set zero here?', text, 'Set zero')) await changeEncoder('Setting the zero position', '/api/zero');
}

async function saveSettings() {
  const old = shownSettings();
  const [resolution, direction] = [$('new-resolution').value, $('new-direction').value];
  const offset = newOffset === old.offset ? null : newOffset; // null keeps the one in the encoder
  const changes = [];
  if (resolution !== old.resolution) changes.push(`Resolution: ${old.resolution}-bit → ${resolution}-bit.`);
  if (direction !== old.direction) changes.push(`Direction: ${old.direction} → ${direction}.${offset === null ? ' The zero position stays where it is.' : ''}`);
  if (offset !== null) changes.push(zeroChange(offset));
  if (await ask('Save in the encoder?', `${changes.join('\n')}\n\n${saveText()}`, 'Save')) {
    await changeEncoder('Saving in the encoder', '/api/output', { resolution: Number(resolution), direction, offset });
  }
}

async function restoreOriginalZero() {
  if (await ask('Restore the original zero?', `${zeroChange(0)}\n\n${saveText()}`, 'Restore')) {
    await changeEncoder('Restoring the original zero', '/api/original-zero');
  }
}

// ---- firmware

const hasNoFirmware = () => last.fixed.fields.ErrorFlags.value.flags.some(({ name, set }) => set && name === 'FLAGS_FW_CRC32_CHECK_FAIL');

/** What the file name says, for example "HAB039R_3_1_0_6.hex". The numbers are the encoder type and the version. */
function firmwareName(name) {
  const [, type, version] = name.match(/(?:_(\d+))?_(\d+_\d+_\d+)\.hex$/i) ?? [];
  return { model: name.match(/^[A-Z]{3}\d{3}/i)?.[0].toUpperCase(), type, version: version?.replaceAll('_', '.') };
}

function updateText(name, bytes) {
  const { fields } = last.fixed;
  const [type, ...numbers] = fields.ProgramVer.value.split('.');
  const encoderType = fields.BootloaderVer.value.split('.')[0]; // it is right even if the firmware is damaged
  const device = fields.DevID.value;
  const file = firmwareName(name);
  const version = file.version ? `${file.type ?? type}.${file.version}` : 'not in the file name';
  const isSame = file.version === numbers.join('.') && !hasNoFirmware();
  const others = [];
  if (file.model && device && file.model !== device) others.push(`model ${file.model}, but this encoder is ${device}`);
  if (file.type && file.type !== encoderType) others.push(`type ${file.type}, but this encoder has type ${encoderType}`);
  const minutes = Math.max(1, Math.ceil(bytes / 4600 * 4 / 60)); // a page takes 4 s and has about 4600 characters
  return [
    `File: ${name}\nProgram version: ${fields.ProgramVer.value} → ${version}.${isSame ? ' The encoder has this version already.' : ''}`,
    ...(others.length ? [`Check the file. Its name says ${others.join(', and ')}.`] : []),
    `This takes up to ${minutes} min. Do not unplug anything and do not stop the server until it is done. If it is interrupted, the encoder does not work until the update is repeated.`,
    'The present firmware cannot be read out or backed up. To go back to it, you need its files. Only the register values are saved to a file first.',
    `This changes encoder ${fields.SerialNum.value ?? 'without serial number'} on channel ${last.channel} and restarts it. ${POWER_WARNING}`,
  ].join('\n\n');
}

const UPDATE_STAGES = { saving: 'Saving the register values', starting: 'Starting the bootloader', restarting: 'Restarting the encoder' };

/** One of the two rows of the progress: its text on the left and right, and how much of its bar is filled, 0 to 1. */
function showUpdateRow(row, bar, title, detail, part) {
  $(row).querySelector('b').textContent = title;
  $(row).querySelector('span').textContent = detail;
  $(bar).value = part;
}

/** Shows the progress of an update until ``stop`` is called with the new version, or without one after a failure. */
function followUpdate() {
  const startedAt = performance.now();
  let pageTime = 4000; // in ms, until a page has been timed
  let pageAt = startedAt;
  let stageAt = startedAt;
  let before = {};
  let isRunning = true;

  const show = (progress) => {
    const { stage, pages, written, block, blocks, attempt, attempts, command_state: commandState } = progress;
    const now = performance.now();
    if (stage !== before.stage) stageAt = now;
    if (stage === 'sending' && (before.stage !== 'sending' || written !== before.written)) {
      if (written > before.written && before.attempt === 1) pageTime = (now - pageAt) / (written - before.written);
      pageAt = now;
    }
    before = progress;
    const isPage = !(stage in UPDATE_STAGES);
    const isAgain = isPage && attempt > 1;
    // The encoder does not say how far it is with writing, so that half of the page follows the clock
    const part = (block / blocks + (stage === 'writing' ? Math.min(1, (now - stageAt) / (pageTime / 2)) : 0)) / 2;
    const left = Math.ceil(((pages - written - part) * pageTime + 1000) / 1000);
    const step = stage === 'writing' ? (isAgain ? 'writing to flash' : 'Writing to flash memory') : `${isAgain ? 'b' : 'B'}lock ${block} of ${blocks}`;
    $('update-page').classList.toggle('again', isAgain);
    showUpdateRow('update-page', 'page-progress', isPage ? `Page ${written + 1}${isAgain ? ' again' : ''}` : UPDATE_STAGES[stage],
      isPage ? `${isAgain ? `Attempt ${attempt} of ${attempts}, ` : ''}${step}` : '', isPage ? block / blocks : written / pages);
    showUpdateRow('update-overall', 'update-progress', 'Overall',
      `${written} of ${pages} pages written, about ${left < 100 ? `${left} s` : `${Math.ceil(left / 60)} min`} left`, (written + part) / pages);
    if (isAdvanced && commandState) showStates({ command_state: commandState, error_flags: null, sends_angle: null, flashtool: null }); // the others are not read now
    $('status').textContent = `Updating the firmware${isPage ? `: page ${written + 1} of ${pages}` : ''}`;
  };

  const follow = async () => {
    while (isRunning) {
      const progress = await get('/api/firmware').catch(() => ({ stage: null }));
      if (isRunning && progress.stage) show(progress);
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
  };

  const setRunning = (running) => {
    isRunning = running;
    $('update').hidden = $('update-note').hidden = running;
  };
  $('update-page').classList.remove('again');
  showUpdateRow('update-page', 'page-progress', 'Checking the files', '', 0);
  showUpdateRow('update-overall', 'update-progress', 'Overall', '', 0);
  $('update-state').hidden = false;
  setRunning(true);
  follow();
  return (version) => {
    setRunning(false);
    $('update-state').hidden = !version;
    $('update-page').classList.remove('again');
    showUpdateRow('update-page', 'page-progress', 'All pages', before.pages ? `${before.pages} of ${before.pages} pages written` : '', 1);
    showUpdateRow('update-overall', 'update-progress', `Done. The encoder runs version ${version}`, `${Math.round((performance.now() - startedAt) / 1000)} s`, 1);
  };
}

async function updateFirmware() {
  const files = [...$('update-files').files];
  $('update-files').value = ''; // so that the same files can be chosen again
  const file = files.find(({ name }) => /\.hex$/i.test(name));
  const nonceFile = files.find(({ name }) => /_nonce\.bin$/i.test(name));
  const isPair = files.length === 2 && file && nonceFile && file.name.replace(/\.hex$/i, '') === nonceFile.name.replace(/_nonce\.bin$/i, '');
  if (!isPair) return void showProblem(new ReadingError('firmware_files', { detail: files.map(({ name }) => name).join(', ') }));
  const text = await file.text();
  const nonce = [...new Uint8Array(await nonceFile.arrayBuffer())].map((byte) => byte.toString(16).padStart(2, '0')).join('');
  if (!await ask('Update the firmware?', updateText(file.name, file.size), 'Update')) return;
  const stop = followUpdate();
  liveRun++; // stops the live readings: the encoder sends no angle in its bootloader
  setLive(false);
  let version;
  try {
    const failure = await changeEncoder('Updating the firmware', '/api/firmware', { name: file.name, text, nonce }, 'not_updated');
    if (!failure && $('problem').hidden) version = last.fixed.fields.ProgramVer.value; // read again after the update
  } finally {
    stop(version);
  }
}

// ---- banks

let shownBank = 0;

/** Shows the bytes of the selected bank. Bank 0 is part of every reading, the others are read here. */
async function showBank() {
  const bank = Number($('bank').value);
  let { bytes } = last.calibration;
  if (bank !== 0) {
    const query = new URLSearchParams({ channel: last.channel, bank });
    const serial = last.fixed.fields.SerialNum.value;
    if (serial !== null) query.set('serial', serial);
    ({ bytes } = await get(`/api/bank?${query}`));
    if (Number($('bank').value) !== bank) return; // another one was selected in the meantime
  }
  byteGrid('bank-bytes', bytes, 0x00);
  shownBank = bank;
}

async function selectBank() {
  try {
    await showBank();
  } catch (error) {
    $('bank').value = shownBank;
    await readAll(); // meets the same problem and shows it, if it is still there
    if ($('problem').hidden) showProblem(error);
  }
}

// ---- backups

let backups = []; // of the shown encoder, the latest first

const backupTime = (backup) => backup.read_at.slice(0, 19).replace('T', ' ');

async function readBackups() {
  const serial = last.fixed.fields.SerialNum.value;
  backups = [];
  $('backup-note').textContent = '';
  if (serial === null) return void ($('backup-note').textContent = 'Backups of an encoder without a serial number cannot be restored here.');
  try {
    const content = await get(`/api/backups?${new URLSearchParams({ serial })}`);
    backups = content.backups;
    const latest = backups.length ? `Latest backup: ${backupTime(backups[0])}.` : 'No backup of this encoder yet.';
    const isEmpty = !last.fixed.fields.OutCfg.value;
    $('backup-note').textContent = `${isEmpty ? 'No backup is possible in the bootloader, where the settings are empty. ' : ''}${latest} Folder: ${content.folder}`;
  } catch {
    $('backup-note').textContent = 'The backups cannot be listed.'; // the encoder can still be read
  }
}

async function restoreBackup() {
  const choice = $('question-choice');
  const now = shownSettings();
  const show = () => {
    const { resolution, direction, offset } = backups[choice.value];
    const changes = [];
    if (String(resolution) !== now.resolution) changes.push(`Resolution: ${now.resolution}-bit → ${resolution}-bit.`);
    if (direction !== now.direction) changes.push(`Direction: ${now.direction} → ${direction}.`);
    if (offset !== now.offset) changes.push(zeroChange(offset));
    $('question-yes').disabled = changes.length === 0;
    $('question-text').textContent = changes.length
      ? `${changes.join('\n')}\nThe calibration is not restored.\n\n${saveText()}`
      : 'The encoder has the same resolution, direction and zero position now. There is nothing to restore.';
  };
  choice.replaceChildren(...backups.map((backup, i) => element('option', { value: i }, `${backupTime(backup)}, ${backup.resolution}-bit ${backup.direction}`)));
  choice.addEventListener('change', show);
  choice.hidden = false;
  const answer = ask('Restore a backup?', '', 'Restore');
  show();
  const isYes = await answer;
  const { name } = backups[choice.value];
  choice.removeEventListener('change', show);
  choice.hidden = true;
  $('question-yes').disabled = false;
  if (isYes) await changeEncoder('Restoring the backup', '/api/restore', { name });
}

async function selectMode() {
  const mode = $('mode').value;
  $('mode').value = shownMode ?? ''; // until it is done
  const [name, channels] = MODES[mode];
  const text = `${channels} This switches the power of both encoders off and on. ${POWER_WARNING}`;
  if (await ask(`Select mode ${name}?`, text, 'Select')) await change('Selecting the mode', '/api/mode', { mode });
}

async function readVersions() {
  const text = `This reboots the encoder: the FlashTool gives its versions only while it restarts. ${POWER_WARNING}`;
  if (!await ask('Read the FlashTool versions?', text, 'Restart and read')) return;
  const failure = await change('Reading the FlashTool versions', '/api/versions');
  if (failure && $('problem').hidden) showProblem(new ReadingError('versions', { detail: failure.message }));
}

async function resetFlashTool() {
  const text = `It goes back to mode Default and channel 2. The encoders can restart too. ${POWER_WARNING}`;
  if (isAdvanced || await ask('Reset the FlashTool?', text, 'Reset')) await change('Resetting the FlashTool', '/api/reset');
}

const isInBootloader = () => !last.fixed.fields.OutCfg.value; // its settings are empty there

async function readAll() {
  liveRun++;
  setBusy(true);
  $('status').textContent = 'Reading';
  try {
    last = await get('/api/registers');
    const encoder = `${last.channel} ${last.fixed.fields.SerialNum.value}`;
    if (encoder !== graphEncoder) {
      clearGraph();
      $('bank').value = 0;
      $('update-state').hidden = true; // the result for the other encoder
    }
    graphEncoder = encoder;
    showFlashTool(last);
    showRegisters(last);
    showSettings();
    await showBank();
    await readBackups();
    showProblem(null);
    $('status').textContent = `All registers read at ${last.read_at.slice(11, 19)}, checksums OK`;
    $('values').hidden = false;
    if (isInBootloader()) setLive(false); // it still answers, with angle 0
    else liveLoop();
  } catch (error) {
    if (!(error instanceof ReadingError)) error.code = 'unknown';
    if (error.channel) showFlashTool(error);
    if (error.channel && last && error.channel !== last.channel) {
      last = null;
      clearValues();
      $('update-state').hidden = true;
    }
    showProblem(error);
    setLive(false);
    $('status').textContent = last ? `Not read. Values are from ${last.read_at.slice(11, 19)}` : 'Not read';
  }
  $('values').classList.toggle('old', !$('problem').hidden);
  if ($('problem').hidden && isInBootloader()) showProblem(new ReadingError(hasNoFirmware() ? 'no_firmware' : 'in_bootloader'));
  $('export').disabled = last === null;
  setBusy(false);
}

// ---- advanced

const COMMAND_STATES = { // the names in the register table are those of the encoder firmware
  0: 'Idle', 2: 'Page written', 3: 'Page refused, wrong CRC', 4: 'Firmware CRC failed', 5: 'Serial number written', 6: 'Serial number refused',
  7: 'Key written', 8: 'Key refused', 9: 'Key empty', 10: 'Device ID written', 11: 'Device ID refused', 12: 'Page empty', 240: 'Busy, starting', 255: 'Busy, writing flash',
};
const UART_ERRORS = ['None', 'Wrong checksum', 'Queue full', 'BiSS error', 'BiSS write fault', 'BiSS read fault', 'Request without data', 'Wrong length', 'Unknown command', 'Wrong mode'];
const BISS_FAULTS = ['None', 'No answer from the encoder', 'Write fault', 'Wrong CRC in the answer'];

let isAdvanced = false;
let advancedRun = 0; // stops the loop of the time before
let states = {};
const shownLines = {};

/** Shows the states. Those that are not given stay as they are, and null means that they could not be read. */
function showStates(changes) {
  states = { ...states, ...changes };
  const { command_state: command, error_flags: errors, sends_angle: sendsAngle, flashtool } = states;
  const name = (names, value) => (value === 0 ? names[0] : `${value}: ${names[value] ?? 'Unknown'}`);
  const flagNames = { ...FLAG_NAMES, FLAGS_STARTUP_ERROR: 'Startup error (staying in bootloader now)' };
  const flags = errors?.flags.filter(({ set }) => set).map(({ bit, name: flag }) => `${bit}: ${flagNames[flag] ?? flag}`);
  const rows = [
    ['Command state', command && name(COMMAND_STATES, command.code), command && [3, 4, 6, 8, 11, 12].includes(command.code)],
    ['Error flags', flags && (flags.join(', ') || 'None'), flags?.length > 0],
    ['Angle', sendsAngle == null ? null : sendsAngle ? 'New angles arrive' : 'No new angle', sendsAngle === false],
    // The FlashTool keeps these until it is reset, also when everything works again. So they are red only while the encoder cannot be read
    ['Last BiSS fault', flashtool && name(BISS_FAULTS, flashtool.biss_fault), !command && flashtool?.biss_fault > 0],
    ['Last UART error', flashtool && name(UART_ERRORS, flashtool.uart_error), !command && flashtool?.uart_error > 0],
  ];
  $('states').replaceChildren(...rows.map(([label, text, isBad]) => parent('tr', {},
    element('th', { scope: 'row', ...(label.startsWith('Last') && { title: 'The FlashTool keeps it until it is reset' }) }, label), element('td', isBad ? { class: 'bad' } : {}, text ?? 'Not read'))));
}

/** Shows lines with their times, if they have changed. */
function showLines(id, lines) {
  const list = $(id);
  const text = JSON.stringify(lines);
  if (shownLines[id] === text) return; // so that a selected text stays selected
  shownLines[id] = text;
  list.replaceChildren(...lines.map(([time, text, kind]) => parent('li', kind ? { class: kind } : {}, element('span', {}, time), text)));
}

/** Keeps the advanced part up to date while it is shown. */
async function followAdvanced() {
  const kinds = { WARNING: 'warning', ERROR: 'bad' };
  const run = ++advancedRun;
  let statesAt = -Infinity; // the first time at once
  while (isAdvanced && run === advancedRun) {
    if (!document.hidden) {
      await Promise.all([
        get('/api/firmware').then(({ steps }) => {
          showLines('steps', steps.map(({ time, text, is_bad: isBad }) => [time, text, isBad ? 'bad' : '']));
        }).catch(() => {}),
        get('/api/log').then(({ events }) => showLines('log', events.map(({ time, text, level }) => [time, text, kinds[level] ?? '']).reverse())).catch(() => {}),
      ]);
      if (!isBusy && performance.now() - statesAt > 1000) { // not during an update, because this uses the FlashTool
        await get('/api/states').then(showStates, () => showStates({ command_state: null, error_flags: null, sends_angle: null, flashtool: null }));
        statesAt = performance.now();
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
}

function setAdvanced(on) {
  isAdvanced = on;
  sessionStorage.setItem('advanced', on ? 'yes' : 'no'); // until the browser tab is closed
  $('advanced-switch').setAttribute('aria-pressed', on);
  $('advanced').hidden = $('power-cycles').hidden = !on;
  if (!on) return;
  showStates({});
  followAdvanced();
}

async function enterBootloader() {
  $('update-state').hidden = true;
  const failure = await change('Power cycling to the bootloader', '/api/bootloader');
  if (failure && $('problem').hidden) showProblem(failure);
}

function exportReading() {
  const { DevID, SerialNum } = last.fixed.fields;
  const name = ['encoder', DevID.value, SerialNum.value, last.read_at.slice(0, 19)].filter(Boolean).join('_');
  const link = element('a', { download: `${name.replace(/[^\w-]+/g, '-')}.json` });
  link.href = URL.createObjectURL(new Blob([JSON.stringify(last, null, 2)], { type: 'application/json' }));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

$('year').textContent = new Date().getFullYear();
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
$('reboot').addEventListener('click', rebootEncoder);
$('mode').addEventListener('change', selectMode);
$('versions').addEventListener('click', readVersions);
$('reset').addEventListener('click', resetFlashTool);
$('save').addEventListener('click', saveSettings);
$('new-offset').addEventListener('input', (event) => {
  setNewOffset(parseOffset(event.target.value), 'new-offset');
  lockSettings(false);
});
$('new-offset-angle').addEventListener('input', (event) => {
  const field = event.target;
  if (field.selectionStart === field.value.length) { // not while something in the middle is corrected
    const isDeleting = event.inputType?.startsWith('delete');
    field.value = isDeleting ? field.value.replace(/[°′]$/, '') : addAngleSigns(field.value); // a sign and its space go together
  }
  const angle = parseAngle(field.value);
  setNewOffset(angle === null ? null : Math.round(angle / 360 * OFFSET_STEPS) % OFFSET_STEPS, 'new-offset-angle');
  lockSettings(false);
});
for (const id of ['new-offset', 'new-offset-angle']) {
  const field = $(id);
  let isFirstClick = false;
  field.addEventListener('change', showNewOffset);
  // The first click selects everything, so that typing replaces the old value. The next one places the cursor
  field.addEventListener('pointerdown', () => { isFirstClick = document.activeElement !== field; });
  field.addEventListener('click', () => { if (isFirstClick && field.selectionStart === field.selectionEnd) field.select(); });
}
$('zero').addEventListener('click', setZero);
$('original-zero').addEventListener('click', restoreOriginalZero);
$('backup').addEventListener('click', () => changeEncoder('Backing up', '/api/backup', {}, 'no_backup'));
$('restore').addEventListener('click', restoreBackup);
for (const id of ['new-resolution', 'new-direction']) $(id).addEventListener('change', () => lockSettings(false));
for (const button of $('channels').children) {
  button.addEventListener('click', () => {
    if (button.getAttribute('aria-pressed') === 'false') change('Selecting the channel', '/api/channel', { channel: Number(button.dataset.channel) });
  });
}
$('power-cycles').addEventListener('click', enterBootloader);
$('advanced-switch').addEventListener('click', () => setAdvanced(!isAdvanced));
$('update').addEventListener('click', () => $('update-files').click());
$('update-files').addEventListener('change', updateFirmware);
$('bank').append(...Array.from({ length: BANKS }, (_, bank) => element('option', { value: bank }, `Bank ${bank}: ${BANK_NAMES[bank] ?? 'User'}`)));
$('bank').addEventListener('change', selectBank);
$('export').addEventListener('click', exportReading);
get('/api/version').then(({ library }) => { $('library').textContent = library; }, () => {}); // it stays a dash with an older server
setAdvanced(sessionStorage.getItem('advanced') === 'yes');
readAll();
