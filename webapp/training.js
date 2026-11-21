'use strict';

const trainingState = {
  selectedDay: null,
  month: null,
  dayData: null,
  calendar: null,
  progressKey: null,
  timer: null,
  timerRemaining: 120,
  timerRunning: false,
};

LOADERS.training = loadTraining;

const TRAINING_KINDS = {
  strength: 'Силовая',
  light: 'Облегчённая',
  recovery: 'Восстановление',
};

async function loadTraining() {
  if (!state.today) await fetchDay(null);
  if (!trainingState.selectedDay) trainingState.selectedDay = state.today;
  trainingState.month = trainingState.selectedDay.slice(0, 7);
  await Promise.all([
    loadTrainingCalendar(),
    loadTrainingDay(),
    loadTrainingHistory(),
    loadBodyMetrics(),
  ]);
}

async function selectTrainingDay(day) {
  trainingState.selectedDay = day;
  trainingState.month = day.slice(0, 7);
  await Promise.all([
    loadTrainingCalendar(),
    loadTrainingDay(),
    loadBodyMetrics(),
  ]);
}

function shiftTrainingMonth(offset) {
  const [year, month] = trainingState.month.split('-').map(Number);
  const next = new Date(year, month - 1 + offset, 1);
  const iso = isoDate(next);
  selectTrainingDay(iso).catch((error) => toast(error.message));
}

$('training-month-prev').addEventListener('click', () => shiftTrainingMonth(-1));
$('training-month-next').addEventListener('click', () => shiftTrainingMonth(1));
$('training-today').addEventListener('click', () => {
  selectTrainingDay(state.today).catch((error) => toast(error.message));
});

async function loadTrainingCalendar() {
  const [year, month] = trainingState.month.split('-').map(Number);
  trainingState.calendar = await api('/api/training/calendar?year=' + year + '&month=' + month);
  renderTrainingCalendar();
}

function renderTrainingCalendar() {
  const data = trainingState.calendar;
  if (!data) return;
  const monthStart = parseIso(data.year + '-' + String(data.month).padStart(2, '0') + '-01');
  $('training-month-label').textContent = monthStart.toLocaleDateString('ru-RU', { month: 'long', year: 'numeric' });
  const box = $('training-calendar');
  box.innerHTML = '';
  const blanks = (monthStart.getDay() + 6) % 7;
  for (let i = 0; i < blanks; i += 1) box.appendChild(el('span'));

  data.days.forEach((day) => {
    const button = el('button', 'training-calendar__day training-calendar__day--'
      + (day.kind === 'recovery' ? 'recovery' : 'training'));
    button.type = 'button';
    if (day.day === trainingState.selectedDay) button.classList.add('training-calendar__day--selected');
    if (day.day === state.today) button.classList.add('training-calendar__day--today');
    if (day.status === 'completed') button.classList.add('training-calendar__day--completed');
    button.setAttribute('aria-label', longDate(day.day) + ', ' + day.name);
    button.appendChild(el('span', 'training-calendar__day-number', String(parseIso(day.day).getDate())));
    button.appendChild(el('span', 'training-calendar__day-name', day.kind === 'recovery' ? 'Отдых' : day.name.replace('Full Body ', '')));
    if (day.session_id) {
      button.appendChild(el('span', 'training-calendar__progress', day.completed_sets + '/' + day.total_sets));
    }
    button.addEventListener('click', () => {
      selectTrainingDay(day.day).catch((error) => toast(error.message));
    });
    box.appendChild(button);
  });
}

async function loadTrainingDay() {
  trainingState.dayData = await api('/api/training/day?day=' + trainingState.selectedDay);
  renderTrainingDay();
  renderTrainingExerciseOptions();
}

function trainingHeader(data) {
  const card = el('div', 'card border-0 shadow-sm p-3 mb-2');
  const head = el('div', 'training-day__head');
  const title = el('div');
  title.appendChild(el('div', 'training-day__date', longDate(data.day)));
  const name = el('div', 'training-exercise__title', data.plan.name);
  name.appendChild(el('span', 'badge text-bg-light ms-2', TRAINING_KINDS[data.plan.kind] || data.plan.kind));
  title.appendChild(name);
  head.appendChild(title);
  const edit = el('button', 'btn btn-sm btn-outline-secondary text-nowrap', 'Изменить план');
  edit.type = 'button';
  edit.addEventListener('click', openTrainingPlanEditor);
  head.appendChild(edit);
  card.appendChild(head);
  if (data.plan.note) card.appendChild(el('div', 'training-day__note', data.plan.note));
  return card;
}

function techniqueBlock(item) {
  const details = el('details');
  details.appendChild(el('summary', '', 'Техника выполнения'));
  details.appendChild(el('p', '', item.technique || 'Инструкция пока не добавлена.'));
  if (item.demo_url) {
    const link = el('a', 'd-inline-block mt-2', 'Демонстрация');
    link.href = item.demo_url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    details.appendChild(link);
  }
  return details;
}

function renderTrainingDay() {
  const data = trainingState.dayData;
  const box = $('training-day');
  box.innerHTML = '';
  if (!data) return;
  box.appendChild(trainingHeader(data));
  const session = data.session;

  if (session) {
    const progress = el('div', 'small text-body-secondary mb-2');
    progress.id = 'training-session-progress';
    progress.textContent = 'Выполнено подходов: ' + session.completed_sets + ' из ' + session.total_sets;
    box.appendChild(progress);
  } else if (data.plan.kind !== 'recovery' && data.plan.exercises.length) {
    const start = el('button', 'btn btn-success w-100 mb-3 py-2', 'Начать тренировку');
    start.type = 'button';
    start.addEventListener('click', async () => {
      start.disabled = true;
      try {
        trainingState.dayData.session = await api('/api/training/sessions', {
          method: 'POST', body: JSON.stringify({ day: data.day }),
        });
        renderTrainingDay();
        await Promise.all([loadTrainingCalendar(), loadTrainingHistory()]);
      } catch (error) {
        toast(error.message);
      } finally {
        start.disabled = false;
      }
    });
    box.appendChild(start);
  }

  const exercises = session ? session.exercises : data.plan.exercises;
  exercises.forEach((item, index) => {
    const card = el('div', 'card border-0 shadow-sm training-exercise');
    const done = session && item.sets.every((one) => one.completed);
    if (done) card.classList.add('training-exercise--done');
    card.appendChild(el('div', 'training-exercise__title', (index + 1) + '. ' + item.name));
    const setsCount = session ? item.sets.length : item.sets;
    card.appendChild(el('div', 'training-exercise__plan',
      (item.weight_guide || 'Вес по самочувствию') + ' · ' + setsCount + ' × ' + item.reps
      + (item.kind === 'base' ? ' · базовое' : ' · изолирующее')));
    card.appendChild(techniqueBlock(item));
    if (session) renderTrainingSets(card, item);
    box.appendChild(card);
  });

  if (!exercises.length) {
    box.appendChild(el('div', 'card border-0 shadow-sm p-3 text-body-secondary',
      data.plan.kind === 'recovery' ? 'Сегодня восстановление. Можно прогуляться по самочувствию.' : 'В этот день пока не добавлены упражнения.'));
  }
  if (session) renderTrainingSessionControls(box, session);
}

function renderTrainingSets(card, item) {
  const list = el('div', 'training-sets');
  item.sets.forEach((one) => {
    const row = el('div', 'training-set' + (one.completed ? ' training-set--done' : ''));
    row.appendChild(el('span', 'training-set__number', String(one.set_number)));
    const weight = el('input', 'form-control');
    weight.type = 'number';
    weight.min = '0';
    weight.max = '1000';
    weight.step = '0.5';
    weight.inputMode = 'decimal';
    weight.placeholder = 'кг';
    weight.setAttribute('aria-label', 'Вес подхода ' + one.set_number + ', кг');
    weight.value = one.weight_kg == null ? '' : String(one.weight_kg);
    const reps = el('input', 'form-control');
    reps.type = 'number';
    reps.min = '0';
    reps.max = '100';
    reps.step = '1';
    reps.inputMode = 'numeric';
    reps.placeholder = 'повт.';
    reps.setAttribute('aria-label', 'Повторения подхода ' + one.set_number);
    reps.value = one.reps == null ? '' : String(one.reps);
    weight.addEventListener('change', () => saveTrainingSet(one.id, { weight_kg: floatOrNull(weight) }, row));
    reps.addEventListener('change', () => saveTrainingSet(one.id, { reps: intOrNull(reps) }, row));
    row.appendChild(weight);
    row.appendChild(reps);
    const check = el('input', 'form-check-input training-set__check');
    check.type = 'checkbox';
    check.checked = one.completed;
    check.setAttribute('aria-label', 'Подход выполнен');
    check.addEventListener('change', async () => {
      await saveTrainingSet(one.id, { completed: check.checked }, row);
      if (check.checked) startRestTimer(item.kind);
    });
    row.appendChild(check);
    const rest = el('button', 'btn btn-sm btn-outline-secondary training-set__rest');
    rest.type = 'button';
    rest.setAttribute('aria-label', 'Запустить таймер отдыха');
    rest.appendChild(icon('bi-stopwatch'));
    rest.addEventListener('click', () => startRestTimer(item.kind));
    row.appendChild(rest);
    list.appendChild(row);
  });
  card.appendChild(list);
}

async function saveTrainingSet(setId, patch, row) {
  try {
    const session = await api('/api/training/sets/' + setId, { method: 'PATCH', body: JSON.stringify(patch) });
    trainingState.dayData.session = session;
    if (patch.completed !== undefined) row.classList.toggle('training-set--done', patch.completed);
    const progress = $('training-session-progress');
    if (progress) progress.textContent = 'Выполнено подходов: ' + session.completed_sets + ' из ' + session.total_sets;
    loadTrainingCalendar().catch(() => undefined);
    if (trainingState.progressKey) loadTrainingProgress().catch(() => undefined);
  } catch (error) {
    toast(error.message);
  }
}

function renderTrainingSessionControls(box, session) {
  const card = el('div', 'card border-0 shadow-sm p-3 mt-2');
  card.appendChild(labeled(card, 'Заметка к тренировке', (() => {
    const note = el('textarea', 'form-control training-note');
    note.maxLength = 2000;
    note.value = session.note || '';
    note.id = 'training-session-note';
    return note;
  })()));
  const row = el('div', 'd-flex gap-2 mt-2');
  const save = el('button', 'btn btn-outline-success flex-fill', 'Сохранить заметку');
  save.type = 'button';
  save.addEventListener('click', async () => {
    try {
      trainingState.dayData.session = await api('/api/training/sessions/' + session.id, {
        method: 'PATCH', body: JSON.stringify({ note: $('training-session-note').value }),
      });
      toast('Заметка сохранена');
      loadTrainingHistory().catch(() => undefined);
    } catch (error) { toast(error.message); }
  });
  row.appendChild(save);
  const complete = el('button', 'btn ' + (session.status === 'completed' ? 'btn-outline-secondary' : 'btn-success') + ' flex-fill',
    session.status === 'completed' ? 'Вернуть в работу' : 'Завершить тренировку');
  complete.type = 'button';
  complete.addEventListener('click', async () => {
    try {
      trainingState.dayData.session = await api('/api/training/sessions/' + session.id, {
        method: 'PATCH',
        body: JSON.stringify({ status: session.status === 'completed' ? 'in_progress' : 'completed' }),
      });
      haptic('success');
      renderTrainingDay();
      await Promise.all([loadTrainingCalendar(), loadTrainingHistory()]);
    } catch (error) { toast(error.message); }
  });
  row.appendChild(complete);
  card.appendChild(row);
  box.appendChild(card);
}

function openTrainingPlanEditor() {
  const plan = trainingState.dayData.plan;
  const { body, close } = openSheet('План: ' + longDate(trainingState.selectedDay));
  const name = labeled(body, 'Название дня', el('input', 'form-control'));
  name.value = plan.name;
  const kind = labeled(body, 'Тип дня', select([
    { value: 'strength', label: 'Силовая' },
    { value: 'light', label: 'Облегчённая' },
    { value: 'recovery', label: 'Восстановление' },
  ], plan.kind));
  const note = labeled(body, 'Описание', el('textarea', 'form-control'));
  note.value = plan.note;
  const list = el('div');
  body.appendChild(list);

  const addExercise = (item) => {
    const wrap = el('div', 'training-plan-editor');
    const head = el('div', 'training-plan-editor__head');
    head.appendChild(el('strong', '', 'Упражнение'));
    const remove = el('button', 'btn btn-sm btn-link text-danger', 'Убрать');
    remove.type = 'button';
    remove.addEventListener('click', () => wrap.remove());
    head.appendChild(remove);
    wrap.appendChild(head);
    const exerciseName = labeled(wrap, 'Название', el('input', 'form-control'));
    exerciseName.value = item.name;
    const guide = labeled(wrap, 'Ориентир веса', el('input', 'form-control'));
    guide.value = item.weight_guide;
    const [c1, c2, c3] = columns(wrap, 3);
    const sets = labeled(c1, 'Подходы', numberInput(item.sets, 'numeric'));
    const reps = labeled(c2, 'Повторы', el('input', 'form-control'));
    reps.value = item.reps;
    const setKind = labeled(c3, 'Тип', select([
      { value: 'base', label: 'База' }, { value: 'isolation', label: 'Изол.' },
    ], item.kind));
    const technique = labeled(wrap, 'Техника', el('textarea', 'form-control'));
    technique.value = item.technique;
    const demo = labeled(wrap, 'Проверенная ссылка на демонстрацию', el('input', 'form-control'));
    demo.type = 'url';
    demo.placeholder = 'https://…';
    demo.value = item.demo_url;
    wrap._value = () => ({
      exercise_key: item.exercise_key || '',
      name: exerciseName.value.trim(),
      weight_guide: guide.value.trim(),
      sets: intOrNull(sets) || 1,
      reps: reps.value.trim(),
      kind: setKind.value,
      technique: technique.value.trim(),
      demo_url: demo.value.trim(),
    });
    list.appendChild(wrap);
  };
  plan.exercises.forEach(addExercise);
  const add = el('button', 'btn btn-outline-secondary w-100 mt-3', 'Добавить упражнение');
  add.type = 'button';
  add.addEventListener('click', () => addExercise({
    exercise_key: 'custom_' + Date.now(), name: '', weight_guide: '', sets: 2, reps: '10',
    kind: 'base', technique: '', demo_url: '',
  }));
  body.appendChild(add);
  const save = el('button', 'btn btn-success w-100 mt-3', 'Сохранить план');
  save.type = 'button';
  save.addEventListener('click', async () => {
    const exercises = Array.from(list.children).map((node) => node._value()).filter((item) => item.name);
    if (kind.value !== 'recovery' && !exercises.length) {
      toast('Добавьте хотя бы одно упражнение');
      return;
    }
    save.disabled = true;
    try {
      await api('/api/training/days/' + plan.weekday, {
        method: 'PUT',
        body: JSON.stringify({ name: name.value.trim(), kind: kind.value, note: note.value.trim(), exercises }),
      });
      close();
      toast('План изменён. Прошлые тренировки сохранены без изменений.');
      await Promise.all([loadTrainingDay(), loadTrainingCalendar()]);
    } catch (error) {
      toast(error.message, 5000);
    } finally {
      save.disabled = false;
    }
  });
  body.appendChild(save);
}

function renderTrainingExerciseOptions() {
  const selectNode = $('training-exercise-select');
  const options = trainingState.dayData.exercise_options || [];
  const previous = trainingState.progressKey;
  selectNode.innerHTML = '';
  options.forEach((item) => {
    const option = el('option', '', item.name);
    option.value = item.exercise_key;
    selectNode.appendChild(option);
  });
  trainingState.progressKey = options.some((item) => item.exercise_key === previous)
    ? previous : (options[0] ? options[0].exercise_key : null);
  selectNode.value = trainingState.progressKey || '';
  loadTrainingProgress().catch((error) => toast(error.message));
}

$('training-exercise-select').addEventListener('change', (event) => {
  trainingState.progressKey = event.target.value;
  loadTrainingProgress().catch((error) => toast(error.message));
});

async function loadTrainingProgress() {
  const box = $('training-progress');
  box.innerHTML = '';
  if (!trainingState.progressKey) {
    box.appendChild(el('div', 'training-chart__empty', 'Нет упражнений для отображения.'));
    return;
  }
  const end = trainingState.selectedDay;
  const data = await api('/api/training/progress?exercise_key=' + encodeURIComponent(trainingState.progressKey)
    + '&date_from=' + addDays(end, -179) + '&date_to=' + end);
  renderTrainingLineChart(box, data.items, 'weight_kg', 'Максимальный рабочий вес, кг', '#2a78d6');
}

async function loadTrainingHistory() {
  const end = state.today;
  const data = await api('/api/training/history?date_from=' + addDays(end, -179) + '&date_to=' + end);
  const box = $('training-history');
  box.innerHTML = '';
  if (!data.items.length) {
    box.appendChild(el('div', 'training-chart__empty', 'История появится после начала первой тренировки.'));
    return;
  }
  data.items.slice(0, 12).forEach((item) => {
    const row = el('div', 'card border-0 shadow-sm training-history__item');
    const main = el('div');
    main.appendChild(el('div', 'fw-semibold', shortDate(item.day) + ' · ' + item.name));
    main.appendChild(el('div', 'training-history__meta',
      (TRAINING_KINDS[item.kind] || item.kind) + ' · ' + item.completed_sets + '/' + item.total_sets + ' подходов'));
    row.appendChild(main);
    row.appendChild(el('span', 'badge ' + (item.status === 'completed' ? 'text-bg-success' : 'text-bg-light'),
      item.status === 'completed' ? 'Готово' : 'В работе'));
    row.addEventListener('click', () => selectTrainingDay(item.day).catch((error) => toast(error.message)));
    box.appendChild(row);
  });
}

async function loadBodyMetrics() {
  const end = trainingState.selectedDay;
  const data = await api('/api/training/metrics?date_from=' + addDays(end, -29) + '&date_to=' + end);
  const current = data.items.find((item) => item.day === end);
  $('metric-day').value = end;
  $('metric-day').max = state.today;
  $('metric-weight').value = current && current.weight_kg != null ? current.weight_kg : '';
  $('metric-waist').value = current && current.waist_cm != null ? current.waist_cm : '';
  $('metric-average').textContent = data.average_weight_7d == null
    ? 'За последние 7 дней взвешиваний нет.'
    : 'Средний вес за 7 дней: ' + kg(data.average_weight_7d) + ' · записей: ' + data.days_with_weight_7d;
  renderTrainingLineChart($('weight-chart'), data.items.filter((item) => item.weight_kg != null),
    'weight_kg', 'Утренний вес, кг', '#14874a');
  renderTrainingLineChart($('waist-chart'), data.items.filter((item) => item.waist_cm != null),
    'waist_cm', 'Обхват талии, см', '#d94f8a');
}

$('metric-save').addEventListener('click', async () => {
  const day = $('metric-day').value;
  if (!day) { toast('Выберите дату измерения'); return; }
  try {
    await api('/api/training/metrics', {
      method: 'PUT',
      body: JSON.stringify({
        day,
        weight_kg: floatOrNull($('metric-weight')),
        waist_cm: floatOrNull($('metric-waist')),
      }),
    });
    haptic('success');
    toast('Измерения сохранены');
    await selectTrainingDay(day);
  } catch (error) { toast(error.message, 4000); }
});

function renderTrainingLineChart(box, points, key, label, color) {
  box.innerHTML = '';
  box.appendChild(el('div', 'training-chart__label', label));
  const values = points.filter((point) => Number.isFinite(Number(point[key])));
  if (!values.length) {
    box.appendChild(el('div', 'training-chart__empty', 'Пока нет данных.'));
    return;
  }
  const latest = values[values.length - 1][key];
  box.appendChild(el('div', 'small text-body-secondary', 'Последнее: ' + fmt(latest, 1)));
  const svgns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(svgns, 'svg');
  svg.setAttribute('viewBox', '0 0 340 150');
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', label);
  const left = 30;
  const right = 330;
  const top = 15;
  const bottom = 120;
  const numbers = values.map((point) => Number(point[key]));
  let min = Math.min(...numbers);
  let max = Math.max(...numbers);
  const padding = Math.max((max - min) * 0.15, key === 'waist_cm' ? 1 : 0.5);
  min -= padding;
  max += padding;
  const x = (index) => values.length === 1 ? (left + right) / 2 : left + index * (right - left) / (values.length - 1);
  const y = (value) => bottom - (value - min) * (bottom - top) / (max - min || 1);
  const line = document.createElementNS(svgns, 'polyline');
  line.setAttribute('points', values.map((point, index) => x(index) + ',' + y(Number(point[key]))).join(' '));
  line.setAttribute('fill', 'none');
  line.setAttribute('stroke', color);
  line.setAttribute('stroke-width', '3');
  line.setAttribute('stroke-linecap', 'round');
  line.setAttribute('stroke-linejoin', 'round');
  svg.appendChild(line);
  values.forEach((point, index) => {
    const dot = document.createElementNS(svgns, 'circle');
    dot.setAttribute('cx', x(index));
    dot.setAttribute('cy', y(Number(point[key])));
    dot.setAttribute('r', '4');
    dot.setAttribute('fill', color);
    const title = document.createElementNS(svgns, 'title');
    title.textContent = shortDate(point.day) + ': ' + fmt(point[key], 1);
    dot.appendChild(title);
    svg.appendChild(dot);
  });
  [min + padding, max - padding].forEach((value, index) => {
    const text = document.createElementNS(svgns, 'text');
    text.setAttribute('x', '0');
    text.setAttribute('y', index === 0 ? bottom : top + 4);
    text.setAttribute('font-size', '10');
    text.setAttribute('fill', 'currentColor');
    text.textContent = fmt(value, 1);
    svg.appendChild(text);
  });
  const first = document.createElementNS(svgns, 'text');
  first.setAttribute('x', String(left));
  first.setAttribute('y', '142');
  first.setAttribute('font-size', '10');
  first.setAttribute('fill', 'currentColor');
  first.textContent = shortDate(values[0].day);
  svg.appendChild(first);
  const last = document.createElementNS(svgns, 'text');
  last.setAttribute('x', String(right));
  last.setAttribute('y', '142');
  last.setAttribute('font-size', '10');
  last.setAttribute('text-anchor', 'end');
  last.setAttribute('fill', 'currentColor');
  last.textContent = shortDate(values[values.length - 1].day);
  svg.appendChild(last);
  box.appendChild(svg);
}

function restSetting(kind) {
  const input = $(kind === 'base' ? 'rest-base' : 'rest-isolation');
  return Math.max(30, Math.min(300, intOrNull(input) || (kind === 'base' ? 120 : 75)));
}

function formatRest(seconds) {
  return String(Math.floor(seconds / 60)).padStart(2, '0') + ':' + String(seconds % 60).padStart(2, '0');
}

function renderRestTimer() {
  $('rest-display').textContent = formatRest(trainingState.timerRemaining);
  $('rest-toggle').textContent = trainingState.timerRunning ? 'Пауза' : 'Продолжить';
}

function startRestTimer(kind) {
  clearInterval(trainingState.timer);
  trainingState.timerRemaining = restSetting(kind);
  trainingState.timerRunning = true;
  renderRestTimer();
  trainingState.timer = setInterval(() => {
    trainingState.timerRemaining -= 1;
    if (trainingState.timerRemaining <= 0) {
      clearInterval(trainingState.timer);
      trainingState.timerRemaining = 0;
      trainingState.timerRunning = false;
      haptic('success');
      toast('Отдых закончен');
    }
    renderRestTimer();
  }, 1000);
}

$('rest-toggle').addEventListener('click', () => {
  if (trainingState.timerRunning) {
    clearInterval(trainingState.timer);
    trainingState.timerRunning = false;
    renderRestTimer();
  } else if (trainingState.timerRemaining > 0) {
    const remaining = trainingState.timerRemaining;
    startRestTimer('base');
    trainingState.timerRemaining = remaining;
    renderRestTimer();
  }
});

$('rest-reset').addEventListener('click', () => {
  clearInterval(trainingState.timer);
  trainingState.timerRunning = false;
  trainingState.timerRemaining = restSetting('base');
  renderRestTimer();
});

['rest-base', 'rest-isolation'].forEach((id) => {
  try {
    const saved = localStorage.getItem(id);
    if (saved) $(id).value = saved;
  } catch (error) { /* приватный режим */ }
  $(id).addEventListener('change', () => {
    $(id).value = restSetting(id === 'rest-base' ? 'base' : 'isolation');
    try { localStorage.setItem(id, $(id).value); } catch (error) { /* приватный режим */ }
  });
});
renderRestTimer();
