'use strict';

const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tg) { tg.ready(); tg.expand(); }

// Тема — из Telegram, вне его — из системы. Bootstrap переключается одним атрибутом.
function applyTheme() {
  const dark = tg && tg.colorScheme
    ? tg.colorScheme === 'dark'
    : Boolean(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.setAttribute('data-bs-theme', dark ? 'dark' : 'light');
}
applyTheme();
if (tg && tg.onEvent) tg.onEvent('themeChanged', applyTheme);
if (window.matchMedia) {
  const query = window.matchMedia('(prefers-color-scheme: dark)');
  if (query.addEventListener) query.addEventListener('change', applyTheme);
}

// Вне Telegram своей подписи нет: используем последнюю, полученную при
// открытии из Telegram. Сервер всё равно отклонит её, когда она устареет.
function initData() {
  if (tg && tg.initData) {
    try { localStorage.setItem('initData', tg.initData); } catch (e) { /* приватный режим */ }
    return tg.initData;
  }
  const fromUrl = new URLSearchParams(location.search).get('initData');
  if (fromUrl) {
    try { localStorage.setItem('initData', fromUrl); } catch (e) { /* приватный режим */ }
    return fromUrl;
  }
  try { return localStorage.getItem('initData') || ''; } catch (e) { return ''; }
}

const INSIDE_TELEGRAM = Boolean(tg && tg.initData);
const AUTH_HEADER = { 'X-Telegram-Init-Data': initData() };
const MEALS = [
  { value: 'breakfast', label: 'Завтрак', icon: 'bi-sunrise-fill' },
  { value: 'lunch', label: 'Обед', icon: 'bi-sun-fill' },
  { value: 'dinner', label: 'Ужин', icon: 'bi-moon-stars-fill' },
  { value: 'snack', label: 'Перекус', icon: 'bi-cup-hot-fill' },
];
const MACROS = [
  { key: 'protein', label: 'Белки', color: 'var(--kc-protein)', chip: 'chip--p', short: 'Б' },
  { key: 'fat', label: 'Жиры', color: 'var(--kc-fat)', chip: 'chip--f', short: 'Ж' },
  { key: 'carbs', label: 'Углеводы', color: 'var(--kc-carbs)', chip: 'chip--c', short: 'У' },
];

const fmt = (value, digits = 0) => Number(value).toLocaleString('ru-RU', { maximumFractionDigits: digits });
const kcal = (value) => fmt(Math.round(value)) + ' ккал';
const grams = (value) => fmt(Math.round(value)) + ' г';
const kg = (value) => fmt(value, 1) + ' кг';

const $ = (id) => document.getElementById(id);
const all = (selector) => Array.from(document.querySelectorAll(selector));

// Выбранный день общий для ввода и дневника: всё, что сказано или снято,
// уходит именно в него. «Сегодня» берём у сервера — он знает часовой пояс.
const state = { day: null, today: null, undoTimer: null, lastPhoto: null };

// --- сеть -----------------------------------------------------------------

async function request(path, options = {}) {
  const headers = Object.assign({}, AUTH_HEADER, options.headers || {});
  if (options.body && !(options.body instanceof FormData)) headers['Content-Type'] = 'application/json';
  // Пути относительные: приложение живёт в подкаталоге (/calories/).
  const response = await fetch(path.replace(/^\//, ''), Object.assign({}, options, { headers }));
  if (!response.ok) {
    let detail = 'Ошибка ' + response.status;
    try {
      const body = await response.json();
      if (typeof body.detail === 'string') detail = body.detail;
      else if (Array.isArray(body.detail)) detail = 'Проверьте введённые значения';
    } catch (e) { /* тело не json */ }
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  return response;
}

async function api(path, options = {}) {
  const response = await request(path, options);
  return response.status === 204 ? null : response.json();
}

function toast(text, ms = 3000) {
  const node = $('toast');
  node.textContent = text;
  node.hidden = false;
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => { node.hidden = true; }, ms);
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(name, extra = '') {
  return el('i', 'bi ' + name + (extra ? ' ' + extra : ''));
}

function haptic(kind) {
  if (!tg || !tg.HapticFeedback) return;
  if (kind === 'success' || kind === 'error') tg.HapticFeedback.notificationOccurred(kind);
  else tg.HapticFeedback.impactOccurred(kind || 'light');
}

// --- даты -----------------------------------------------------------------

function parseIso(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d);
}

function isoDate(value) {
  return value.getFullYear() + '-'
    + String(value.getMonth() + 1).padStart(2, '0') + '-'
    + String(value.getDate()).padStart(2, '0');
}

function addDays(iso, days) {
  const value = parseIso(iso);
  value.setDate(value.getDate() + days);
  return isoDate(value);
}

function dayTitle(iso) {
  if (iso === state.today) return 'Сегодня';
  if (iso === addDays(state.today, -1)) return 'Вчера';
  if (iso === addDays(state.today, -2)) return 'Позавчера';
  return parseIso(iso).toLocaleDateString('ru-RU', { weekday: 'short', day: 'numeric', month: 'long' });
}

// «за вчера», «за 25 октября» — для подписей, куда уходит запись
function dayInPhrase(iso) {
  if (iso === state.today) return 'за сегодня';
  if (iso === addDays(state.today, -1)) return 'за вчера';
  if (iso === addDays(state.today, -2)) return 'за позавчера';
  return 'за ' + parseIso(iso).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });
}

function weeksText(weeks) {
  if (weeks <= 1) return 'около недели';
  if (weeks < 9) return '~' + weeks + ' нед.';
  return '~' + Math.round(weeks / 4.35) + ' мес.';
}

// Точка в конце фразы, если её уже не поставило сокращение («мес.»)
function sentence(text) {
  return text.endsWith('.') ? text : text + '.';
}

// --- выбор дня ------------------------------------------------------------

function setDay(iso) {
  if (!iso || (state.today && iso > state.today)) return;
  state.day = iso;
  renderDaybars();
  refreshCurrent();
}

function renderDaybars() {
  const isToday = state.day === state.today;
  all('[data-day-label]').forEach((node) => { node.textContent = dayTitle(state.day); });
  all('[data-day-picker]').forEach((node) => { node.value = state.day; node.max = state.today; });
  all('[data-day-next]').forEach((node) => { node.disabled = isToday; });
  all('[data-pastday]').forEach((node) => { node.hidden = isToday; });
  all('[data-pastday-text]').forEach((node) => { node.textContent = 'Добавляете еду ' + dayInPhrase(state.day); });
}

all('[data-day-prev]').forEach((node) => node.addEventListener('click', () => setDay(addDays(state.day, -1))));
all('[data-day-next]').forEach((node) => node.addEventListener('click', () => setDay(addDays(state.day, 1))));
all('[data-day-today]').forEach((node) => node.addEventListener('click', () => setDay(state.today)));
all('[data-day-picker]').forEach((node) => node.addEventListener('change', () => setDay(node.value)));

// --- экраны ---------------------------------------------------------------

const LOADERS = { capture: loadToday, diary: loadDiary, report: loadReport, profile: loadProfile };
let currentScreen = 'capture';

function refreshCurrent() {
  const load = LOADERS[currentScreen];
  if (load) load();
}

all('.tabbar__tab').forEach((tab) => {
  tab.addEventListener('click', () => {
    all('.tabbar__tab').forEach((t) => t.classList.remove('tabbar__tab--active'));
    all('.screen').forEach((s) => s.classList.remove('screen--active'));
    tab.classList.add('tabbar__tab--active');
    currentScreen = tab.dataset.screen;
    $('screen-' + currentScreen).classList.add('screen--active');
    window.scrollTo(0, 0);
    haptic('light');
    refreshCurrent();
  });
});

// --- главная цифра --------------------------------------------------------

function statusLevel(status) {
  if (status.is_over) return 'over';
  return status.used_percent >= 90 ? 'near' : 'ok';
}

function renderRing(status) {
  const SIZE = 180;
  const RADIUS = 76;
  const STROKE = 13;
  const circumference = 2 * Math.PI * RADIUS;
  const ratio = status.target.kcal ? Math.min(1, status.eaten.kcal / status.target.kcal) : 0;
  const svgns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(svgns, 'svg');
  svg.setAttribute('viewBox', '0 0 ' + SIZE + ' ' + SIZE);
  svg.setAttribute('class', 'ring');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', 'Съедено ' + kcal(status.eaten.kcal) + ' из ' + kcal(status.target.kcal));

  const circle = (className, dash) => {
    const node = document.createElementNS(svgns, 'circle');
    node.setAttribute('cx', SIZE / 2);
    node.setAttribute('cy', SIZE / 2);
    node.setAttribute('r', RADIUS);
    node.setAttribute('fill', 'none');
    node.setAttribute('stroke-width', STROKE);
    node.setAttribute('stroke-linecap', 'round');
    node.setAttribute('class', className);
    if (dash !== undefined) {
      node.setAttribute('stroke-dasharray', dash + ' ' + circumference);
      node.setAttribute('transform', 'rotate(-90 ' + SIZE / 2 + ' ' + SIZE / 2 + ')');
    }
    return node;
  };
  svg.appendChild(circle('ring__track'));
  if (ratio > 0) svg.appendChild(circle('ring__value', ratio * circumference));

  const text = (y, className, value) => {
    const node = document.createElementNS(svgns, 'text');
    node.setAttribute('x', SIZE / 2);
    node.setAttribute('y', y);
    node.setAttribute('text-anchor', 'middle');
    node.setAttribute('class', className);
    node.textContent = value;
    return node;
  };
  svg.appendChild(text(SIZE / 2 + 6, 'ring__big', fmt(Math.abs(status.left_kcal))));
  svg.appendChild(text(SIZE / 2 + 30, 'ring__small', status.is_over ? 'ккал сверх нормы' : 'ккал осталось'));
  return svg;
}

function progressBar(percent, color) {
  const bar = el('div', 'progress');
  bar.setAttribute('role', 'progressbar');
  const fill = el('div', 'progress-bar');
  fill.style.width = Math.max(0, Math.min(100, percent)) + '%';
  if (color) fill.style.background = color;
  bar.appendChild(fill);
  return bar;
}

function renderMacros(node, status) {
  node.innerHTML = '';
  MACROS.forEach((macro) => {
    const eaten = status.eaten[macro.key];
    const target = status.target[macro.key];
    const box = el('div', 'macro');
    const label = el('div', 'macro__label');
    const dot = el('span', 'macro__dot');
    dot.style.background = macro.color;
    label.appendChild(dot);
    label.appendChild(document.createTextNode(macro.label));
    box.appendChild(label);
    box.appendChild(el('div', 'macro__value', fmt(Math.round(eaten)) + ' / ' + grams(target)));
    box.appendChild(progressBar(target ? (eaten / target) * 100 : 0, macro.color));
    node.appendChild(box);
  });
}

async function fetchDay(iso) {
  const data = await api('/api/day' + (iso ? '?day=' + iso : ''));
  if (!state.today && data.status.is_today) state.today = data.status.day;
  return data;
}

async function loadToday() {
  try {
    const data = await fetchDay(state.day);
    const status = data.status;
    const hero = $('hero');
    hero.classList.remove('hero--near', 'hero--over');
    const level = statusLevel(status);
    if (level !== 'ok') hero.classList.add('hero--' + level);

    const wrap = $('ring-wrap');
    wrap.innerHTML = '';
    wrap.appendChild(renderRing(status));
    const parts = ['Съедено ' + kcal(status.eaten.kcal) + ' из ' + kcal(status.target.kcal)];
    if (status.target_source === 'default') parts.push('норма по умолчанию');
    $('today-hint').textContent = parts.join(' · ');
    renderMacros($('macros'), status);
    renderGoal($('goal'), data.goal);
  } catch (error) {
    $('today-hint').textContent = error.message;
  }
}

// --- индикатор до цели ----------------------------------------------------

const MIN_INTAKE_DAYS = 3;
const shortDate = (iso) => parseIso(iso).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' });
const longDate = (iso) => parseIso(iso).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });
const signedKg = (value) => (value ? (value > 0 ? '+' : '−') + fmt(Math.abs(value), 1) + ' кг' : 'без изменений');

// Изменение с прошлого взвешивания: к цели — зелёным, от цели — красным
function changeTone(goal) {
  if (!goal.change_kg) return 'text-body-secondary';
  const towardGoal = goal.losing ? goal.change_kg < 0 : goal.change_kg > 0;
  return towardGoal ? 'text-success' : 'text-danger';
}

// Прогноз — ответ на вопрос «куда я приду при нынешнем питании»
function goalForecast(goal) {
  if (goal.reached) return ['Цель достигнута — поздравляю! Задайте новую в профиле.'];
  if (goal.expenditure == null) return ['Заполните пол, год рождения и рост в профиле — посчитаю прогноз.'];

  const lines = [];
  const actual = goal.intake_source === 'actual';
  const basis = actual
    ? 'При вашем питании (в среднем ' + kcal(goal.intake) + ' за ' + goal.intake_days + ' дн.)'
    : 'Если держать норму ' + kcal(goal.intake);
  const weeks = Math.round(goal.forecast_days / 7);
  let forecast = basis + ' через ' + weeks + ' нед. будет ~' + kg(goal.forecast_kg);
  const goalWeek = goal.plan && goal.plan.length && goal.plan[goal.plan.length - 1].reaches_goal
    ? goal.plan[goal.plan.length - 1].week : null;
  if (goalWeek) {
    // Недели — из того же плана, что ниже, чтобы цифры не расходились
    forecast += ', цель — на ' + goalWeek + '-й неделе' + (goal.eta ? ', примерно к ' + longDate(goal.eta) : '');
  } else if (goal.plan_truncated) {
    forecast += ', до цели больше года';
  } else if (goal.weeks) {
    forecast += ', цель — ' + weeksText(goal.weeks) + (goal.eta ? ', примерно к ' + longDate(goal.eta) : '');
  } else {
    forecast += '. ' + (goal.losing ? 'Вес не снижается' : 'Вес не растёт')
      + ': расход ' + kcal(goal.expenditure) + ' в день';
  }
  lines.push(sentence(forecast));

  if (actual && goal.weeks_by_target && goal.weeks_by_target !== goal.weeks) {
    lines.push('Если держать норму — цель ' + sentence(weeksText(goal.weeks_by_target)));
  }
  if (!actual) {
    const need = Math.max(1, MIN_INTAKE_DAYS - goal.intake_days);
    lines.push('Прогноз по факту появится через ' + need + ' дн. записей'
      + (goal.intake_days ? ' (сейчас ' + goal.intake_days + ' из ' + MIN_INTAKE_DAYS + ')' : '') + '.');
  }
  return lines;
}

// План по неделям: какой вес ждать на конце каждой недели при нынешнем
// питании. Первые недели видны сразу, остальные — по кнопке.
const PLAN_VISIBLE = 4;

function renderPlan(goal) {
  if (!goal.plan || !goal.plan.length) return null;
  const box = el('div', 'plan');
  const title = el('div', 'plan__title');
  title.appendChild(icon('bi-calendar-week', 'me-1'));
  const last = goal.plan[goal.plan.length - 1];
  title.appendChild(document.createTextNode(goal.plan_truncated
    ? 'План на год — до цели дальше'
    : 'План по неделям — цель на ' + last.week + '-й неделе'));
  box.appendChild(title);

  const rows = el('div', 'plan__rows');
  goal.plan.forEach((point, index) => {
    const row = el('div', 'plan__row' + (point.reaches_goal ? ' plan__row--goal' : '') + (index >= PLAN_VISIBLE ? ' plan__row--more' : ''));
    row.appendChild(el('span', 'plan__week', point.reaches_goal ? 'Цель' : 'Нед. ' + point.week));
    row.appendChild(el('span', 'plan__date', (point.reaches_goal ? '' : 'до ') + shortDate(point.day)));
    row.appendChild(el('span', 'plan__weight', kg(point.weight_kg)));
    row.appendChild(el('span', 'plan__change ' + (point.change_kg === 0 ? '' : ((goal.losing ? point.change_kg < 0 : point.change_kg > 0) ? 'text-success' : 'text-danger')),
      signedKg(point.change_kg).replace('без изменений', '0')));
    rows.appendChild(row);
  });
  box.appendChild(rows);

  if (goal.plan.length > PLAN_VISIBLE) {
    const toggle = el('button', 'btn btn-link btn-sm px-0', 'Показать все ' + goal.plan.length + ' нед.');
    toggle.type = 'button';
    toggle.addEventListener('click', () => {
      const open = box.classList.toggle('plan--open');
      toggle.textContent = open ? 'Свернуть' : 'Показать все ' + goal.plan.length + ' нед.';
    });
    box.appendChild(toggle);
  }
  if (goal.plan_truncated) {
    box.appendChild(el('div', 'small text-body-secondary', 'При таком питании до цели больше года.'));
  }
  return box;
}

// Один и тот же индикатор — на главном экране и в профиле
function renderGoal(box, goal) {
  box.innerHTML = '';
  if (!goal) {
    box.hidden = true;
    return;
  }
  box.hidden = false;

  const head = el('div', 'goal__head');
  const title = el('div', 'goal__title');
  const badge = el('span', 'goal__icon');
  badge.appendChild(icon(goal.reached ? 'bi-trophy-fill' : 'bi-flag-fill'));
  title.appendChild(badge);
  const words = el('div');
  words.appendChild(el('div', '', goal.reached ? 'Цель достигнута' : 'Осталось ' + kg(goal.left_kg)));
  const sub = el('div', 'small text-body-secondary fw-normal');
  sub.appendChild(document.createTextNode('Сейчас ' + kg(goal.current_kg)));
  if (goal.change_kg != null && goal.previous_day) {
    sub.appendChild(document.createTextNode(' · '));
    sub.appendChild(el('span', 'fw-semibold ' + changeTone(goal), signedKg(goal.change_kg)));
    sub.appendChild(document.createTextNode(' с ' + shortDate(goal.previous_day)));
  }
  sub.appendChild(document.createTextNode(' · цель ' + kg(goal.target_kg)));
  words.appendChild(sub);
  title.appendChild(words);
  head.appendChild(title);
  const weigh = el('button', 'btn btn-sm btn-outline-primary rounded-pill text-nowrap');
  weigh.appendChild(icon('bi-speedometer2', 'me-1'));
  weigh.appendChild(document.createTextNode('Вес'));
  weigh.addEventListener('click', () => askWeight(goal.current_kg));
  head.appendChild(weigh);
  box.appendChild(head);

  box.appendChild(progressBar(goal.percent));
  const scale = el('div', 'goal__scale');
  scale.appendChild(el('span', '', kg(goal.start_kg)));
  scale.appendChild(el('span', 'fw-semibold', goal.percent + '% пути'));
  scale.appendChild(el('span', '', kg(goal.target_kg)));
  box.appendChild(scale);

  const eta = el('div', 'goal__eta');
  goalForecast(goal).forEach((line, index) => {
    eta.appendChild(el('div', index === 0 ? '' : 'small text-body-secondary mt-1', line));
  });
  box.appendChild(eta);
  const plan = renderPlan(goal);
  if (plan) box.appendChild(plan);
}

function askWeight(current) {
  const { body, close } = openSheet('Вес сегодня');
  body.appendChild(el('div', 'small text-body-secondary', 'Взвешивайтесь утром натощак — так цифры сравнимы. Если взвеситесь ещё раз сегодня, запишется последнее.'));
  const input = numberInput(current);
  input.classList.add('form-control-lg', 'mt-3');
  body.appendChild(input);
  const row = el('div', 'd-flex gap-2 mt-3');
  const save = el('button', 'btn btn-success flex-fill', 'Сохранить');
  const cancel = el('button', 'btn btn-outline-secondary flex-fill', 'Отмена');
  row.appendChild(save);
  row.appendChild(cancel);
  body.appendChild(row);
  cancel.addEventListener('click', close);
  save.addEventListener('click', async () => {
    const value = num(input);
    if (!value) { toast('Введите вес'); return; }
    try {
      const profile = await api('/api/profile', { method: 'PATCH', body: JSON.stringify({ weight_kg: value }) });
      close();
      haptic('success');
      // Сразу говорим, что изменилось: иначе кажется, что взвешивание ничего не дало
      const goal = profile.progress;
      const parts = ['Вес ' + kg(value)];
      if (goal && goal.change_kg != null && goal.previous_day) {
        parts.push(signedKg(goal.change_kg) + ' с ' + shortDate(goal.previous_day));
      }
      if (goal && !goal.reached) parts.push('до цели ' + kg(goal.left_kg));
      parts.push('норма ' + kcal(profile.target.kcal));
      toast(parts.join(' · '), 5000);
      refreshCurrent();
    } catch (error) { toast(error.message); }
  });
  input.focus();
  input.select();
}

// --- голос ----------------------------------------------------------------
// Тап начинает запись, повторный тап заканчивает. Удержание не годится:
// на iPhone touch- и mouse-события конфликтуют, запись обрывалась через
// доли секунды, а кнопка залипала в состоянии «записываю».

const MIN_RECORDING_MS = 900;
const IDLE_STATUS = 'Нажмите и скажите, что съели';

let recorder = null;
let chunks = [];
let recordingStartedAt = 0;
let levelTimer = null;
let tickTimer = null;
let audioContext = null;
let recordedType = '';

// Safari на iPhone пишет только audio/mp4, Chrome — audio/webm.
function pickMimeType() {
  const candidates = ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus'];
  if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) return '';
  return candidates.find((type) => MediaRecorder.isTypeSupported(type)) || '';
}

function extensionFor(mimeType) {
  if (!mimeType) return 'webm';
  if (mimeType.includes('mp4')) return 'mp4';
  if (mimeType.includes('ogg')) return 'ogg';
  if (mimeType.includes('webm')) return 'webm';
  return 'bin';
}

function setMicState(mode) {
  const mic = $('mic');
  mic.classList.remove('mic--recording', 'mic--busy');
  if (mode === 'recording') mic.classList.add('mic--recording');
  if (mode === 'busy') mic.classList.add('mic--busy');
  mic.innerHTML = '';
  mic.appendChild(icon(mode === 'recording' ? 'bi-stop-fill' : (mode === 'busy' ? 'bi-hourglass-split' : 'bi-mic-fill')));
  $('level').hidden = mode !== 'recording';
  if (mode !== 'recording') $('level-fill').style.width = '0%';
}

function formatElapsed(ms) {
  const total = Math.floor(ms / 1000);
  return Math.floor(total / 60) + ':' + String(total % 60).padStart(2, '0');
}

// Реальный уровень с микрофона — единственное честное подтверждение,
// что звук доходит до приложения.
function startLevelMeter(stream) {
  try {
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) return;
    audioContext = new Context();
    const source = audioContext.createMediaStreamSource(stream);
    const analyser = audioContext.createAnalyser();
    analyser.fftSize = 512;
    source.connect(analyser);
    const buffer = new Uint8Array(analyser.frequencyBinCount);
    levelTimer = setInterval(() => {
      analyser.getByteTimeDomainData(buffer);
      let sum = 0;
      for (let i = 0; i < buffer.length; i++) {
        const value = (buffer[i] - 128) / 128;
        sum += value * value;
      }
      const percent = Math.min(100, Math.round(Math.sqrt(sum / buffer.length) * 320));
      $('level-fill').style.width = percent + '%';
      $('level-fill').classList.toggle('level__fill--quiet', percent < 4);
    }, 100);
  } catch (error) {
    // Без индикатора запись всё равно идёт — это не повод её прерывать
  }
}

function stopLevelMeter() {
  clearInterval(levelTimer);
  levelTimer = null;
  if (audioContext) {
    audioContext.close().catch(() => undefined);
    audioContext = null;
  }
}

async function startRecording() {
  if (!navigator.mediaDevices || !window.MediaRecorder) {
    toast('Запись голоса тут недоступна — введите текстом или сфотографируйте');
    return;
  }
  setMicState('busy');
  $('capture-status').textContent = 'Включаю микрофон…';

  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (error) {
    setMicState('idle');
    $('capture-status').textContent = 'Микрофон недоступен — введите текстом';
    toast('Нет доступа к микрофону: ' + (error && error.name ? error.name : 'ошибка'));
    return;
  }

  chunks = [];
  const mimeType = pickMimeType();
  recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
  recordedType = recorder.mimeType || mimeType || 'audio/webm';
  recordingStartedAt = Date.now();

  recorder.ondataavailable = (event) => { if (event.data && event.data.size) chunks.push(event.data); };
  recorder.onstop = async () => {
    stream.getTracks().forEach((track) => track.stop());
    stopLevelMeter();
    clearInterval(tickTimer);
    const duration = Date.now() - recordingStartedAt;
    const blob = new Blob(chunks, { type: recordedType });
    if (duration < MIN_RECORDING_MS || blob.size < 2000) {
      setMicState('idle');
      $('capture-status').textContent = 'Слишком коротко — нажмите, скажите фразу, нажмите ещё раз';
      return;
    }
    await sendVoice(blob, duration);
  };

  // Запрашиваем данные раз в секунду: так запись не теряется,
  // даже если браузер решит выгрузить буфер.
  recorder.start(1000);
  startLevelMeter(stream);
  setMicState('recording');
  const listening = () => 'Слушаю  ' + formatElapsed(Date.now() - recordingStartedAt) + ' — нажмите, чтобы закончить';
  tickTimer = setInterval(() => { $('capture-status').textContent = listening(); }, 200);
  $('capture-status').textContent = listening();
  haptic('medium');
}

function stopRecording() {
  clearInterval(tickTimer);
  if (recorder && recorder.state === 'recording') {
    setMicState('busy');
    $('capture-status').textContent = 'Обрабатываю запись…';
    recorder.stop();
  } else {
    setMicState('idle');
  }
  recorder = null;
}

function isRecording() {
  return Boolean(recorder && recorder.state === 'recording');
}

async function sendVoice(blob, duration) {
  const form = new FormData();
  form.append('file', blob, 'voice.' + extensionFor(blob.type));
  form.append('day', state.day);
  await withBusy('Распознаю запись ' + formatElapsed(duration) + '…',
    () => api('/api/capture/voice', { method: 'POST', body: form }));
}

async function withBusy(statusText, action) {
  setMicState('busy');
  $('capture-status').textContent = statusText;
  try {
    showResult(await action());
  } catch (error) {
    $('result').hidden = true;
    haptic('error');
    toast(error.message, 4000);
  } finally {
    setMicState('idle');
    $('capture-status').textContent = IDLE_STATUS;
    loadToday();
  }
}

// Один обработчик на клик: touch- и mouse-события на iPhone дублируются.
$('mic').addEventListener('click', () => {
  if (isRecording()) stopRecording();
  else startRecording();
});

// --- фото и текст ---------------------------------------------------------

// Последний снимок держим в памяти: если модель не разобрала, что на нём,
// его можно отправить ещё раз с подсказкой, не переснимая. На сервере
// фото не хранится.
async function recognizePhoto(file, caption) {
  state.lastPhoto = file;
  const form = new FormData();
  form.append('file', file, file.name || 'photo.jpg');
  form.append('day', state.day);
  if (caption) form.append('caption', caption);
  // Большой стол модель разбирает до полуминуты — говорим об этом,
  // чтобы ожидание не выглядело зависанием
  const slow = setTimeout(() => {
    $('capture-status').textContent = 'Много всего на фото — разбираю каждое блюдо, ещё немного…';
  }, 8000);
  try {
    await withBusy(caption ? 'Смотрю ещё раз с подсказкой…' : 'Смотрю, что на фото…',
      () => api('/api/capture/photo', { method: 'POST', body: form }));
  } finally {
    clearTimeout(slow);
  }
}

async function sendPhoto(event) {
  const file = event.target.files[0];
  if (!file) return;
  event.target.value = '';
  await recognizePhoto(file, '');
}

$('photo').addEventListener('change', sendPhoto);
$('gallery').addEventListener('change', sendPhoto);

// Подстраховка для iOS: если клик по label не дошёл до input,
// открываем выбор файла явно.
all('label.btn').forEach((label) => {
  label.addEventListener('click', (event) => {
    if (event.target.tagName === 'INPUT') return;
    const input = label.querySelector('input[type="file"]');
    if (!input) return;
    event.preventDefault();
    input.click();
  });
});

$('text-toggle').addEventListener('click', () => {
  const form = $('text-form');
  form.hidden = !form.hidden;
  if (!form.hidden) $('text-input').focus();
});

$('text-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const input = $('text-input');
  const text = input.value.trim();
  if (!text) return;
  // Введённое не теряем, пока запрос не удался.
  await withBusy('Считаю…', async () => {
    const result = await api('/api/capture/text', { method: 'POST', body: JSON.stringify({ text, day: state.day }) });
    input.value = '';
    return result;
  });
});

// --- результат ------------------------------------------------------------

function heard(card, result) {
  if (result.transcript && result.source === 'voice') {
    const line = el('div', 'result__text mt-2');
    line.appendChild(icon('bi-soundwave', 'me-1'));
    line.appendChild(document.createTextNode('«' + result.transcript + '»'));
    card.appendChild(line);
  }
}

function titleLine(iconName, text) {
  const title = el('div', 'result__title');
  title.appendChild(icon(iconName, 'me-2'));
  title.appendChild(document.createTextNode(text));
  return title;
}

function showResult(result) {
  const card = $('result');
  card.hidden = false;
  card.className = 'card border-0 shadow-sm result';
  card.innerHTML = '';

  if (result.status === 'saved') {
    const over = result.day_status && result.day_status.is_over;
    if (over) card.classList.add('result--over');
    const [head, ...rest] = result.message.split('. ');
    card.appendChild(titleLine(over ? 'bi-exclamation-circle-fill text-danger' : 'bi-check-circle-fill text-success', head));
    if (rest.length) card.appendChild(el('div', 'result__text', rest.join('. ')));
    const list = el('ul', 'list-group list-group-flush mt-2');
    result.items.forEach((item) => {
      const row = el('li', 'list-group-item d-flex justify-content-between px-0 bg-transparent');
      row.appendChild(el('span', 'text-truncate', item.name + (item.grams ? ', ' + item.grams + ' г' : '')));
      row.appendChild(el('span', 'fw-semibold text-nowrap ms-2', kcal(item.kcal)));
      list.appendChild(row);
    });
    card.appendChild(list);
    heard(card, result);

    if (result.ingest_id) {
      const undo = el('button', 'btn btn-sm btn-outline-secondary mt-2');
      undo.appendChild(icon('bi-arrow-counterclockwise', 'me-1'));
      undo.appendChild(document.createTextNode('Отменить'));
      undo.addEventListener('click', async () => {
        try {
          await api('/api/capture/undo/' + result.ingest_id, { method: 'POST' });
          card.hidden = true;
          toast('Запись отменена');
          loadToday();
        } catch (error) { toast(error.message); }
      });
      card.appendChild(undo);
      clearTimeout(state.undoTimer);
      state.undoTimer = setTimeout(() => { undo.remove(); }, 30000);
    }
    haptic('success');
    return;
  }

  if (result.status === 'question') {
    card.classList.add('result--ask');
    card.appendChild(titleLine('bi-chat-heart-fill text-primary', 'Ответ'));
    card.appendChild(el('div', 'mt-1', result.message));
    return;
  }

  card.classList.add('result--warn');
  if (result.status === 'needs_food') {
    card.appendChild(titleLine('bi-question-circle-fill text-warning', result.message));
    heard(card, result);
    if (result.source === 'photo') renderPhotoHint(card);
    return;
  }
  renderConfirmForm(card, result);
}

// Модель не разобрала фото: подсказка и тот же снимок — ещё раз
function renderPhotoHint(card) {
  const form = el('form', 'input-group mt-3');
  const hint = el('input', 'form-control');
  hint.placeholder = 'Что на фото? Например: сливки 10%, 50 мл';
  const retry = el('button', 'btn btn-primary');
  retry.type = 'submit';
  retry.appendChild(icon('bi-arrow-repeat', 'me-1'));
  retry.appendChild(document.createTextNode('Ещё раз'));
  form.appendChild(hint);
  form.appendChild(retry);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!hint.value.trim()) { hint.focus(); return; }
    if (!state.lastPhoto) { toast('Снимок не сохранился — сфотографируйте ещё раз'); return; }
    await recognizePhoto(state.lastPhoto, hint.value.trim());
  });
  card.appendChild(form);

  const manual = el('button', 'btn btn-link btn-sm px-0 mt-2');
  manual.type = 'button';
  manual.appendChild(icon('bi-pencil', 'me-1'));
  manual.appendChild(document.createTextNode('Ввести вручную'));
  manual.addEventListener('click', () => entrySheet(null, { day: state.day, meal: 'snack' }));
  card.appendChild(manual);
  hint.focus();
}

const LOW_CONFIDENCE = 0.5;
const SHARES = [{ label: '¼', value: 0.25 }, { label: '½', value: 0.5 }, { label: 'всё', value: 1 }];

// Строка правки позиции: галочка «я это ел», название, граммы и ккал.
// При смене граммов калории пересчитываются пропорционально, как и на
// сервере при правке записи. Доли ¼/½/всё — от видимого на фото количества:
// на общем столе человек ест часть блюда, а не всю салатницу.
function editItemRow(list, item, options = {}) {
  const row = el('div', 'edit-item');
  const head = el('div', 'edit-item__head');
  const check = el('input', 'form-check-input edit-item__check');
  check.type = 'checkbox';
  check.checked = options.checked !== false;
  check.setAttribute('aria-label', 'Я это ел');
  const name = el('input', 'form-control form-control-sm');
  name.value = item.name;
  name.placeholder = 'Блюдо';
  head.appendChild(check);
  head.appendChild(name);
  if (item.confidence != null && item.confidence < LOW_CONFIDENCE) {
    const doubt = el('span', 'badge rounded-pill text-bg-warning edit-item__doubt', 'проверьте');
    doubt.title = 'Модель не уверена в этой позиции';
    head.appendChild(doubt);
  }
  const unitInput = (value, unit, placeholder) => {
    const group = el('div', 'input-group input-group-sm');
    const input = el('input', 'form-control');
    input.inputMode = 'numeric';
    input.value = value;
    input.placeholder = placeholder;
    group.appendChild(input);
    group.appendChild(el('span', 'input-group-text', unit));
    return { group, input };
  };
  const weight = unitInput(item.grams || '', 'г', 'граммы');
  const energy = unitInput(item.kcal, 'ккал', 'ккал');
  const remove = el('button', 'icon-btn');
  remove.type = 'button';
  remove.setAttribute('aria-label', 'Убрать позицию');
  remove.appendChild(icon('bi-x-circle'));

  const base = { grams: item.grams || 0, kcal: item.kcal, protein: item.protein || 0, fat: item.fat || 0, carbs: item.carbs || 0 };
  const changed = () => { if (options.onChange) options.onChange(); };
  row._checked = () => check.checked;
  row._value = () => {
    const g = num(weight.input);
    const ratio = base.grams ? g / base.grams : (base.kcal ? num(energy.input) / base.kcal : 1);
    return {
      name: name.value.trim(),
      grams: g,
      kcal: num(energy.input),
      protein: Math.round(base.protein * ratio * 10) / 10,
      fat: Math.round(base.fat * ratio * 10) / 10,
      carbs: Math.round(base.carbs * ratio * 10) / 10,
    };
  };
  const shareButtons = [];
  const markShare = (value) => shareButtons.forEach(([button, share]) => button.classList.toggle('active', share === value));
  weight.input.addEventListener('input', () => {
    const g = num(weight.input);
    if (base.grams && g > 0) energy.input.value = Math.round(base.kcal * g / base.grams);
    markShare(null);
    changed();
  });
  energy.input.addEventListener('input', () => { markShare(null); changed(); });
  check.addEventListener('change', () => { row.classList.toggle('edit-item--off', !check.checked); changed(); });
  remove.addEventListener('click', () => { row.remove(); changed(); });
  row.classList.toggle('edit-item--off', !check.checked);

  row.appendChild(head);
  const nums = el('div', 'edit-item__nums');
  [weight.group, energy.group, remove].forEach((node) => nums.appendChild(node));
  row.appendChild(nums);

  if (base.kcal > 0) {
    const shares = el('div', 'btn-group btn-group-sm edit-item__shares');
    shares.setAttribute('role', 'group');
    shares.setAttribute('aria-label', 'Моя доля');
    SHARES.forEach((share) => {
      const button = el('button', 'btn btn-outline-secondary', share.label);
      button.type = 'button';
      button.addEventListener('click', () => {
        if (base.grams) weight.input.value = Math.round(base.grams * share.value);
        energy.input.value = Math.round(base.kcal * share.value);
        check.checked = true;
        row.classList.remove('edit-item--off');
        markShare(share.value);
        changed();
      });
      shareButtons.push([button, share.value]);
      shares.appendChild(button);
    });
    row.appendChild(shares);
    markShare(1);
  }
  list.appendChild(row);
}

function mealSelect(value) {
  const select = el('select', 'form-select');
  MEALS.forEach((meal) => {
    const option = el('option', '', meal.label);
    option.value = meal.value;
    if (meal.value === value) option.selected = true;
    select.appendChild(option);
  });
  return select;
}

function labeled(parent, label, control) {
  const wrap = el('div');
  wrap.appendChild(el('label', 'form-label', label));
  wrap.appendChild(control);
  parent.appendChild(wrap);
  return control;
}

function renderConfirmForm(card, result) {
  card.appendChild(titleLine(result.source === 'photo' ? 'bi-camera-fill text-primary' : 'bi-pencil-square text-warning',
    result.message || 'Проверьте запись'));
  // На общем столе заранее ничего не отмечено: человек сам выбирает своё
  const shared = result.scene === 'table';
  card.appendChild(el('div', 'result__text', 'Запишу ' + dayInPhrase(result.day) + '. '
    + (shared ? 'Отметьте галочкой своё и выберите долю — ¼, ½ или всё.' : 'Снимите галочку с лишнего, поправьте граммы — калории пересчитаются.')));
  heard(card, result);

  const total = el('div', 'edit-total');
  const list = el('div', 'mt-1');
  const selected = () => Array.from(list.children).filter((node) => node._checked()).map((node) => node._value()).filter((item) => item.name);
  const updateTotal = () => {
    const items = selected();
    const sum = items.reduce((acc, item) => acc + item.kcal, 0);
    total.textContent = items.length ? 'Выбрано: ' + items.length + ' · ' + kcal(sum) : 'Ничего не выбрано';
  };
  result.items.forEach((item) => editItemRow(list, item, { checked: !shared, onChange: updateTotal }));
  card.appendChild(list);

  const add = el('button', 'btn btn-link btn-sm px-0');
  add.type = 'button';
  add.appendChild(icon('bi-plus-circle', 'me-1'));
  add.appendChild(document.createTextNode('позиция'));
  add.addEventListener('click', () => { editItemRow(list, { name: '', grams: 0, kcal: 0 }, { onChange: updateTotal }); updateTotal(); });
  card.appendChild(add);
  card.appendChild(total);
  updateTotal();

  const meal = labeled(card, 'Приём пищи', mealSelect(result.meal || 'snack'));

  const row = el('div', 'd-flex gap-2 mt-3');
  const save = el('button', 'btn btn-success flex-fill text-nowrap');
  save.appendChild(icon('bi-check-lg', 'me-1'));
  save.appendChild(document.createTextNode('Сохранить'));
  save.addEventListener('click', async () => {
    const items = selected();
    if (!items.length) { toast(shared ? 'Отметьте, что вы ели' : 'Нет ни одной позиции'); return; }
    try {
      const saved = await api('/api/capture/confirm', {
        method: 'POST',
        body: JSON.stringify({ items, day: result.day, meal: meal.value, source: result.source || 'manual', ingest_id: result.ingest_id }),
      });
      showResult(saved);
      loadToday();
    } catch (error) { toast(error.message); }
  });
  const cancel = el('button', 'btn btn-outline-secondary flex-fill', 'Отмена');
  cancel.addEventListener('click', () => { card.hidden = true; });
  row.appendChild(save);
  row.appendChild(cancel);
  card.appendChild(row);
}

// --- нижние листы ---------------------------------------------------------
// Свои, а не window.prompt: в Telegram WebView на iOS системные диалоги
// блокируются, и ввод молча не открывается.

function openSheet(title) {
  const backdrop = el('div', 'sheet-backdrop');
  const sheet = el('div', 'sheet');
  sheet.appendChild(el('div', 'sheet__title', title));
  const body = el('div');
  sheet.appendChild(body);
  backdrop.appendChild(sheet);
  document.body.appendChild(backdrop);
  const close = () => backdrop.remove();
  backdrop.addEventListener('click', (event) => { if (event.target === backdrop) close(); });
  return { body, close };
}

function askConfirm(title) {
  return new Promise((resolve) => {
    const { body, close } = openSheet(title);
    const row = el('div', 'd-flex gap-2 mt-3');
    const yes = el('button', 'btn btn-danger flex-fill', 'Удалить');
    const no = el('button', 'btn btn-outline-secondary flex-fill', 'Отмена');
    row.appendChild(yes);
    row.appendChild(no);
    body.appendChild(row);
    yes.addEventListener('click', () => { close(); resolve(true); });
    no.addEventListener('click', () => { close(); resolve(false); });
  });
}

function numberInput(value, mode = 'decimal') {
  const input = el('input', 'form-control');
  input.inputMode = mode;
  input.value = value === null || value === undefined ? '' : String(value).replace('.', ',');
  return input;
}

function num(input) {
  const value = parseFloat(String(input.value).replace(',', '.'));
  return Number.isFinite(value) ? value : 0;
}

function columns(parent, count) {
  const row = el('div', 'row g-2');
  parent.appendChild(row);
  return Array.from({ length: count }, () => {
    const col = el('div', 'col');
    row.appendChild(col);
    return col;
  });
}

// Лист позиции: и для новой записи, и для правки записи любого дня.
function entrySheet(entry, defaults) {
  const isNew = !entry;
  const data = entry || Object.assign({ name: '', grams: '', kcal: '', protein: '', fat: '', carbs: '' }, defaults);
  const { body, close } = openSheet(isNew ? 'Добавить вручную' : 'Запись');

  const name = labeled(body, 'Блюдо', el('input', 'form-control'));
  name.value = data.name;
  const [g1, g2] = columns(body, 2);
  const weight = labeled(g1, 'Граммы', numberInput(data.grams, 'numeric'));
  const energy = labeled(g2, 'Ккал', numberInput(data.kcal, 'numeric'));
  const [m1, m2, m3] = columns(body, 3);
  const protein = labeled(m1, 'Белки, г', numberInput(data.protein));
  const fat = labeled(m2, 'Жиры, г', numberInput(data.fat));
  const carbs = labeled(m3, 'Углев., г', numberInput(data.carbs));
  const [b1, b2] = columns(body, 2);
  const meal = labeled(b1, 'Приём пищи', mealSelect(data.meal || 'snack'));
  const day = el('input', 'form-control');
  day.type = 'date';
  day.value = data.day;
  day.max = state.today;
  labeled(b2, 'День', day);

  // Смена граммов пересчитывает КБЖУ в полях сразу: видно, что сохранится
  const base = { grams: num(weight), kcal: num(energy), protein: num(protein), fat: num(fat), carbs: num(carbs) };
  weight.addEventListener('input', () => {
    const g = num(weight);
    if (!base.grams || !g) return;
    const ratio = g / base.grams;
    energy.value = String(Math.round(base.kcal * ratio));
    [[protein, base.protein], [fat, base.fat], [carbs, base.carbs]].forEach(([input, value]) => {
      input.value = String(Math.round(value * ratio * 10) / 10).replace('.', ',');
    });
  });

  const row = el('div', 'd-flex gap-2 mt-3');
  const save = el('button', 'btn btn-success flex-fill', 'Сохранить');
  row.appendChild(save);
  if (!isNew) {
    const remove = el('button', 'btn btn-outline-danger');
    remove.setAttribute('aria-label', 'Удалить');
    remove.appendChild(icon('bi-trash3'));
    remove.addEventListener('click', async () => {
      close();
      if (!await askConfirm('Удалить «' + entry.name + '»?')) return;
      try {
        await api('/api/entries/' + entry.id, { method: 'DELETE' });
        toast('Удалено');
        refreshCurrent();
      } catch (error) { toast(error.message); }
    });
    row.appendChild(remove);
  }
  const cancel = el('button', 'btn btn-outline-secondary', 'Отмена');
  cancel.addEventListener('click', close);
  row.appendChild(cancel);
  body.appendChild(row);

  save.addEventListener('click', async () => {
    if (!name.value.trim()) { toast('Укажите блюдо'); return; }
    if (day.value && day.value > state.today) { toast('В будущий день записать нельзя'); return; }
    const payload = {
      name: name.value.trim(), grams: num(weight), kcal: num(energy),
      protein: num(protein), fat: num(fat), carbs: num(carbs),
      meal: meal.value, day: day.value || state.day,
    };
    try {
      if (isNew) await api('/api/entries', { method: 'POST', body: JSON.stringify(payload) });
      else await api('/api/entries/' + entry.id, { method: 'PATCH', body: JSON.stringify(payload) });
      close();
      haptic('success');
      toast(isNew ? 'Добавлено' : (payload.day !== entry.day ? 'Перенесено: ' + dayTitle(payload.day).toLowerCase() : 'Изменено'));
      refreshCurrent();
    } catch (error) { toast(error.message); }
  });
  if (isNew) name.focus();
}

// --- дневник --------------------------------------------------------------

function entryRow(entry) {
  const row = el('div', 'entry card border-0 shadow-sm');
  const main = el('div', 'entry__main');
  main.appendChild(el('div', 'entry__name', entry.name));
  const sub = [];
  if (entry.grams) sub.push(entry.grams + ' г');
  sub.push('Б ' + Math.round(entry.protein) + ' · Ж ' + Math.round(entry.fat) + ' · У ' + Math.round(entry.carbs));
  main.appendChild(el('div', 'entry__sub', sub.join(' · ')));
  row.appendChild(main);
  row.appendChild(el('div', 'entry__kcal', kcal(entry.kcal)));
  row.addEventListener('click', () => entrySheet(entry));
  return row;
}

async function loadDiary() {
  const summary = $('diary-summary');
  const box = $('diary');
  try {
    const data = await fetchDay(state.day);
    summary.innerHTML = '';
    box.innerHTML = '';
    const status = data.status;
    const level = statusLevel(status);

    const card = el('div', 'summary card border-0 shadow-sm');
    const top = el('div', 'd-flex justify-content-between align-items-end gap-2');
    const left = el('div');
    left.appendChild(el('div', 'small text-body-secondary', 'Съедено из ' + kcal(status.target.kcal)));
    left.appendChild(el('div', 'summary__kcal', kcal(status.eaten.kcal)));
    top.appendChild(left);
    const badgeClass = { ok: 'text-bg-success', near: 'text-bg-warning', over: 'text-bg-danger' }[level];
    top.appendChild(el('span', 'badge rounded-pill ' + badgeClass,
      status.is_over ? '+' + kcal(-status.left_kcal) : 'осталось ' + kcal(status.left_kcal)));
    card.appendChild(top);
    const colors = { ok: 'var(--kc-ok)', near: 'var(--kc-near)', over: 'var(--kc-over)' };
    const bar = progressBar(Math.min(100, status.used_percent), colors[level]);
    bar.classList.add('mt-2');
    bar.style.height = '8px';
    card.appendChild(bar);
    const chips = el('div', 'chips');
    MACROS.forEach((macro) => {
      chips.appendChild(el('span', 'chip ' + macro.chip,
        macro.short + ' ' + fmt(Math.round(status.eaten[macro.key])) + '/' + grams(status.target[macro.key])));
    });
    card.appendChild(chips);
    summary.appendChild(card);

    data.meals.forEach((meal) => {
      const info = MEALS.find((item) => item.value === meal.meal);
      const section = el('div', 'meal');
      const head = el('div', 'meal__head');
      const title = el('div', 'meal__title');
      const badge = el('span', 'meal__icon meal__icon--' + meal.meal);
      badge.appendChild(icon(info.icon));
      title.appendChild(badge);
      title.appendChild(document.createTextNode(meal.label));
      head.appendChild(title);
      head.appendChild(el('div', 'meal__kcal', meal.kcal ? kcal(meal.kcal) : ''));
      section.appendChild(head);
      meal.entries.forEach((entry) => section.appendChild(entryRow(entry)));
      const add = el('button', 'btn btn-link btn-sm add-link');
      add.appendChild(icon('bi-plus-circle-fill', 'me-1'));
      add.appendChild(document.createTextNode('добавить'));
      add.addEventListener('click', () => entrySheet(null, { meal: meal.meal, day: state.day }));
      section.appendChild(add);
      box.appendChild(section);
    });
  } catch (error) {
    box.innerHTML = '';
    box.appendChild(el('div', 'text-center text-body-secondary py-4', error.message));
  }
}

// --- аналитика ------------------------------------------------------------

const analytics = { period: 'week', anchor: null };

function periodRange() {
  const anchor = parseIso(analytics.anchor || state.today);
  if (analytics.period === 'week') {
    const weekday = (anchor.getDay() + 6) % 7;  // понедельник — первый
    const from = new Date(anchor);
    from.setDate(anchor.getDate() - weekday);
    const to = new Date(from);
    to.setDate(from.getDate() + 6);
    return { from: isoDate(from), to: isoDate(to) };
  }
  const from = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
  const to = new Date(anchor.getFullYear(), anchor.getMonth() + 1, 0);
  return { from: isoDate(from), to: isoDate(to) };
}

function periodLabel(range) {
  if (analytics.period === 'week') {
    const options = { day: 'numeric', month: 'short' };
    return parseIso(range.from).toLocaleDateString('ru-RU', options) + ' — ' + parseIso(range.to).toLocaleDateString('ru-RU', options);
  }
  const text = parseIso(range.from).toLocaleDateString('ru-RU', { month: 'long', year: 'numeric' });
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function shiftPeriod(direction) {
  const anchor = parseIso(analytics.anchor || state.today);
  if (analytics.period === 'week') anchor.setDate(anchor.getDate() + 7 * direction);
  else anchor.setMonth(anchor.getMonth() + direction, 1);
  const iso = isoDate(anchor);
  analytics.anchor = iso > state.today ? state.today : iso;
  loadReport();
}

function stat(label, value, over, iconName, color) {
  const wrap = el('div', 'col-4');
  const box = el('div', 'stat card border-0 shadow-sm');
  const head = el('div', 'stat__label');
  const i = icon(iconName, 'me-1');
  i.style.color = color;
  head.appendChild(i);
  head.appendChild(document.createTextNode(label));
  box.appendChild(head);
  box.appendChild(el('div', 'stat__value' + (over ? ' stat__value--over' : ''), value));
  wrap.appendChild(box);
  return wrap;
}

// Столбцы ккал по дням и пунктир нормы. Цвет столбца — тот же светофор,
// что и у главной цифры: зелёный, жёлтый от 90%, красный сверх нормы.
function renderBars(days, target) {
  const WIDTH = 340;
  const HEIGHT = 170;
  const BOTTOM = 18;
  const TOP = 8;
  const svgns = 'http://www.w3.org/2000/svg';
  const max = Math.max(target * 1.25, ...days.map((day) => day.kcal), 1);
  const plot = HEIGHT - BOTTOM - TOP;
  const step = WIDTH / days.length;
  const barWidth = Math.max(3, Math.min(26, step * 0.62));

  const svg = document.createElementNS(svgns, 'svg');
  svg.setAttribute('viewBox', '0 0 ' + WIDTH + ' ' + HEIGHT);
  svg.setAttribute('class', 'bars');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', 'Калории по дням относительно нормы ' + kcal(target));

  days.forEach((day, index) => {
    const height = (day.kcal / max) * plot;
    const x = index * step + (step - barWidth) / 2;
    if (day.kcal > 0) {
      const bar = document.createElementNS(svgns, 'rect');
      bar.setAttribute('x', x);
      bar.setAttribute('y', TOP + plot - height);
      bar.setAttribute('width', barWidth);
      bar.setAttribute('height', Math.max(1, height));
      bar.setAttribute('rx', Math.min(5, barWidth / 3));
      const share = day.target_kcal ? day.kcal / day.target_kcal : 0;
      bar.setAttribute('class', 'bars__bar' + (share > 1 ? ' bars__bar--over' : (share >= 0.9 ? ' bars__bar--near' : '')));
      const title = document.createElementNS(svgns, 'title');
      title.textContent = parseIso(day.day).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' }) + ': ' + kcal(day.kcal);
      bar.appendChild(title);
      svg.appendChild(bar);
    }
    if (days.length <= 7 || index % 5 === 0 || index === days.length - 1) {
      const label = document.createElementNS(svgns, 'text');
      label.setAttribute('x', index * step + step / 2);
      label.setAttribute('y', HEIGHT - 4);
      label.setAttribute('text-anchor', 'middle');
      label.setAttribute('class', 'bars__axis' + (day.day === state.today ? ' bars__axis--today' : ''));
      const date = parseIso(day.day);
      label.textContent = days.length <= 7 ? date.toLocaleDateString('ru-RU', { weekday: 'short' }) : String(date.getDate());
      svg.appendChild(label);
    }
  });

  const y = TOP + plot - (target / max) * plot;
  const line = document.createElementNS(svgns, 'line');
  line.setAttribute('x1', 0);
  line.setAttribute('x2', WIDTH);
  line.setAttribute('y1', y);
  line.setAttribute('y2', y);
  line.setAttribute('class', 'bars__target');
  svg.appendChild(line);
  return svg;
}

function legendRow(color, title, sub, value, percent) {
  const row = el('div', 'legend-row card border-0 shadow-sm');
  const name = el('div', 'legend-row__name');
  const dot = el('span', 'legend-row__dot');
  dot.style.background = color;
  name.appendChild(dot);
  const text = el('div');
  text.appendChild(el('div', 'fw-semibold', title));
  if (sub) text.appendChild(el('div', 'small text-body-secondary', sub));
  name.appendChild(text);
  row.appendChild(name);
  const right = el('div', 'text-end');
  right.appendChild(el('div', 'fw-bold text-nowrap', value));
  if (percent !== undefined) right.appendChild(progressBar(percent, color));
  row.appendChild(right);
  return row;
}

async function loadReport() {
  if (!state.today) await fetchDay(null);
  const range = periodRange();
  $('period-label').textContent = periodLabel(range);
  $('period-next').disabled = range.to >= state.today;
  const stats = $('report-stats');
  const bars = $('bars');
  const box = $('report');
  try {
    const data = await api('/api/report?date_from=' + range.from + '&date_to=' + range.to);
    stats.innerHTML = '';
    bars.innerHTML = '';
    box.innerHTML = '';

    stats.appendChild(stat('Среднее', data.average_kcal ? fmt(data.average_kcal) : '—',
      data.average_kcal > data.target_kcal, 'bi-activity', 'var(--kc-ok)'));
    stats.appendChild(stat('Норма', fmt(data.target_kcal), false, 'bi-bullseye', 'var(--kc-protein)'));
    stats.appendChild(stat('Дней', String(data.days_with_entries), false, 'bi-calendar-check', 'var(--kc-carbs)'));

    if (!data.days_with_entries) {
      bars.appendChild(el('div', 'text-center text-body-secondary py-4', 'За этот период записей нет'));
      return;
    }
    bars.appendChild(renderBars(data.days, data.target_kcal));

    // Доли БЖУ — по калориям, а не по граммам: грамм жира в два с лишним
    // раза калорийнее, и по граммам картина была бы искажена
    const t = data.total;
    const parts = [
      { name: 'Белки', color: 'var(--kc-protein)', grams: t.protein, kcal: t.protein * 4 },
      { name: 'Жиры', color: 'var(--kc-fat)', grams: t.fat, kcal: t.fat * 9 },
      { name: 'Углеводы', color: 'var(--kc-carbs)', grams: t.carbs, kcal: t.carbs * 4 },
    ];
    const macroKcal = parts.reduce((sum, part) => sum + part.kcal, 0) || 1;
    const days = data.days_with_entries;
    box.appendChild(el('div', 'section-title', 'БЖУ в среднем за день'));
    parts.forEach((part) => {
      const share = Math.round((part.kcal / macroKcal) * 100);
      box.appendChild(legendRow(part.color, part.name, share + '% калорий', grams(part.grams / days), share));
    });

    box.appendChild(el('div', 'section-title', 'По приёмам пищи'));
    const mealTotal = data.by_meal.reduce((sum, meal) => sum + meal.kcal, 0) || 1;
    const mealColors = { breakfast: '#f7a133', lunch: '#20b38a', dinner: '#6f61f0', snack: '#e9608a' };
    data.by_meal.filter((meal) => meal.kcal).forEach((meal) => {
      const share = Math.round((meal.kcal / mealTotal) * 100);
      box.appendChild(legendRow(mealColors[meal.meal], meal.label, share + '% калорий', kcal(meal.kcal / days), share));
    });
  } catch (error) {
    bars.innerHTML = '';
    bars.appendChild(el('div', 'text-center text-body-secondary py-4', error.message));
  }
}

all('#period-switch .btn').forEach((button) => {
  button.addEventListener('click', () => {
    all('#period-switch .btn').forEach((other) => other.classList.remove('active'));
    button.classList.add('active');
    analytics.period = button.dataset.period;
    analytics.anchor = null;
    loadReport();
  });
});
$('period-prev').addEventListener('click', () => shiftPeriod(-1));
$('period-next').addEventListener('click', () => shiftPeriod(1));

// В Telegram WebView скачать файл нельзя — бот присылает его в чат.
// В браузере — обычное скачивание.
$('export').addEventListener('click', async () => {
  const range = periodRange();
  const to = range.to > state.today ? state.today : range.to;
  const button = $('export');
  button.disabled = true;
  try {
    if (INSIDE_TELEGRAM) {
      await api('/api/export/send', { method: 'POST', body: JSON.stringify({ date_from: range.from, date_to: to }) });
      haptic('success');
      toast('Файл отправлен в чат с ботом', 4000);
    } else {
      const response = await request('/api/export.xlsx?date_from=' + range.from + '&date_to=' + to);
      const blob = await response.blob();
      const match = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') || '');
      const link = el('a');
      link.href = URL.createObjectURL(blob);
      link.download = match ? match[1] : 'kalorii.xlsx';
      document.body.appendChild(link);
      link.click();
      setTimeout(() => { URL.revokeObjectURL(link.href); link.remove(); }, 1000);
      toast('Файл скачан');
    }
  } catch (error) {
    toast(error.message, 4000);
  } finally {
    button.disabled = false;
  }
});

// --- профиль --------------------------------------------------------------

function select(options, value) {
  const node = el('select', 'form-select');
  options.forEach((option) => {
    const item = el('option', '', option.label);
    item.value = option.value;
    if (option.value === value) item.selected = true;
    node.appendChild(item);
  });
  return node;
}

function intOrNull(input) {
  const value = parseInt(String(input.value).trim(), 10);
  return Number.isFinite(value) ? value : null;
}

function floatOrNull(input) {
  const value = parseFloat(String(input.value).replace(',', '.').trim());
  return Number.isFinite(value) ? value : null;
}

function switchRow(label, value, onChange) {
  const row = el('div', 'form-check form-switch d-flex justify-content-between align-items-center ps-0 py-2');
  const text = el('label', 'form-check-label', label);
  const input = el('input', 'form-check-input ms-2 flex-shrink-0');
  input.type = 'checkbox';
  input.setAttribute('role', 'switch');
  input.checked = value;
  input.style.width = '2.6em';
  input.style.height = '1.4em';
  input.addEventListener('change', async () => {
    try { await onChange(input.checked); toast('Сохранено'); } catch (error) { input.checked = !input.checked; toast(error.message); }
  });
  row.appendChild(text);
  row.appendChild(input);
  return row;
}

async function loadProfile() {
  const box = $('profile');
  try {
    const profile = await api('/api/profile');
    box.innerHTML = '';

    const target = el('div', 'target-card');
    target.appendChild(el('div', 'small opacity-75', 'Дневная норма'));
    target.appendChild(el('div', 'target-card__kcal', kcal(profile.target.kcal)));
    const source = {
      profile: 'По профилю: обмен ' + kcal(profile.bmr || 0) + ', расход ' + kcal(profile.expenditure || 0) + ' в день',
      manual: 'Задана вручную' + (profile.expenditure ? ' · расход по профилю ' + kcal(profile.expenditure) : ''),
      default: 'По умолчанию — заполните профиль, чтобы рассчитать свою',
    }[profile.target_source];
    target.appendChild(el('div', 'target-card__sub', source));
    const chips = el('div', 'chips');
    MACROS.forEach((macro) => chips.appendChild(el('span', 'chip ' + macro.chip, macro.label + ' ' + grams(profile.target[macro.key]))));
    target.appendChild(chips);
    box.appendChild(target);

    if (profile.progress) {
      const goalCard = el('div', 'goal card border-0 shadow-sm mt-0 mb-3');
      box.appendChild(goalCard);
      renderGoal(goalCard, profile.progress);
    }

    const form = el('div', 'form-card card border-0 shadow-sm');
    const [c1, c2] = columns(form, 2);
    const sex = labeled(c1, 'Пол', select([{ value: '', label: '—' }, { value: 'male', label: 'Мужской' }, { value: 'female', label: 'Женский' }], profile.sex || ''));
    const birth = labeled(c2, 'Год рождения', numberInput(profile.birth_year, 'numeric'));
    const [c3, c4, c5] = columns(form, 3);
    const height = labeled(c3, 'Рост, см', numberInput(profile.height_cm, 'numeric'));
    const weight = labeled(c4, 'Вес, кг', numberInput(profile.weight_kg));
    const targetWeight = labeled(c5, 'Цель, кг', numberInput(profile.target_weight_kg));
    const activity = labeled(form, 'Активность', select(profile.activities, profile.activity));
    const goal = labeled(form, 'Цель', select(profile.goals, profile.goal));
    const manual = labeled(form, 'Своя норма, ккал (пусто — рассчитать)', numberInput(profile.kcal_target, 'numeric'));

    const save = el('button', 'btn btn-success w-100 mt-3 py-2');
    save.appendChild(icon('bi-check2-circle', 'me-2'));
    save.appendChild(document.createTextNode('Сохранить и пересчитать'));
    save.addEventListener('click', async () => {
      try {
        await api('/api/profile', {
          method: 'PATCH',
          body: JSON.stringify({
            sex: sex.value || null,
            birth_year: intOrNull(birth),
            height_cm: intOrNull(height),
            weight_kg: floatOrNull(weight),
            target_weight_kg: floatOrNull(targetWeight),
            activity: activity.value,
            goal: goal.value,
            kcal_target: intOrNull(manual),
          }),
        });
        haptic('success');
        toast('Сохранено, норма пересчитана');
        loadProfile();
      } catch (error) { toast(error.message, 4000); }
    });
    form.appendChild(save);
    box.appendChild(form);

    box.appendChild(el('div', 'section-title', 'Сообщения в боте'));
    const settings = el('div', 'card border-0 shadow-sm px-3 py-1');
    settings.appendChild(switchRow('Утренний итог вчерашнего дня', profile.daily_digest_on, (value) => patchProfile({ daily_digest_on: value })));
    const time = el('div', 'd-flex justify-content-between align-items-center py-2');
    time.appendChild(el('span', '', 'Время сообщения'));
    const timeInput = el('input', 'form-control w-auto');
    timeInput.type = 'time';
    timeInput.value = profile.daily_digest_at;
    timeInput.addEventListener('change', async () => {
      try { await patchProfile({ daily_digest_at: timeInput.value }); toast('Время сохранено'); } catch (error) { toast(error.message); }
    });
    time.appendChild(timeInput);
    settings.appendChild(time);
    settings.appendChild(switchRow('Предупреждать о превышении нормы', profile.over_alerts_on, (value) => patchProfile({ over_alerts_on: value })));
    const zone = el('div', 'd-flex justify-content-between align-items-center py-2');
    zone.appendChild(el('span', '', 'Часовой пояс'));
    zone.appendChild(el('span', 'text-body-secondary small', profile.timezone));
    settings.appendChild(zone);
    const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (browserZone && browserZone !== profile.timezone) {
      const use = el('button', 'btn btn-link btn-sm px-0 pb-2', 'Использовать ' + browserZone);
      use.addEventListener('click', async () => {
        try {
          await patchProfile({ timezone: browserZone });
          state.today = null;
          await fetchDay(null);
          state.day = state.today;
          renderDaybars();
          loadProfile();
        } catch (error) { toast(error.message); }
      });
      settings.appendChild(use);
    }
    box.appendChild(settings);
  } catch (error) {
    box.innerHTML = '';
    box.appendChild(el('div', 'text-center text-body-secondary py-4', error.message));
  }
}

async function patchProfile(patch) {
  await api('/api/profile', { method: 'PATCH', body: JSON.stringify(patch) });
}

// --- сеть и офлайн --------------------------------------------------------

function updateOnlineState() { $('offline').hidden = navigator.onLine; }
window.addEventListener('online', () => { updateOnlineState(); refreshCurrent(); });
window.addEventListener('offline', updateOnlineState);
updateOnlineState();

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('sw.js').catch(() => { /* не критично */ });
}

(async function start() {
  setMicState('idle');
  try {
    await fetchDay(null);
    state.day = state.today;
    renderDaybars();
  } catch (error) {
    $('today-hint').textContent = error.message;
    return;
  }
  loadToday();
})();
