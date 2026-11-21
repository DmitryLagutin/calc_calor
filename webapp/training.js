"use strict";

const trainingState = {
  selectedDay: null,
  week: null,
  dayData: null,
  requestId: 0,
  loadId: 0,
};

const TRAINING_DAYS = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота', 'Воскресенье'];
const TRAINING_SHORT_DAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const TRAINING_KINDS = { strength: 'Силовая', light: 'Облегчённая', recovery: 'Восстановление' };

LOADERS.training = loadTraining;

async function loadTraining() {
  const loadId = ++trainingState.loadId;
  try {
    if (!state.today) await fetchDay(null);
    if (loadId !== trainingState.loadId) return;
    if (!trainingState.selectedDay) trainingState.selectedDay = state.today;
    const week = await api('/api/training/week?day=' + state.today);
    if (loadId !== trainingState.loadId) return;
    trainingState.week = week;
    if (!week.days.some((day) => day.day === trainingState.selectedDay)) {
      trainingState.selectedDay = state.today;
    }
    renderTrainingWeek();
    await loadTrainingDay();
  } catch (error) {
    if (loadId === trainingState.loadId) renderTrainingError(loadTraining);
  }
}

function selectTrainingDay(day) {
  trainingState.selectedDay = day;
  renderTrainingWeek();
  return loadTrainingDay();
}

function renderTrainingWeek() {
  const box = $('training-week');
  box.innerHTML = '';
  if (!trainingState.week) return;
  trainingState.week.days.forEach((day) => {
    const selected = day.day === trainingState.selectedDay;
    const button = el('button', 'btn training-week__day ' + (selected ? 'btn-success' : 'btn-light'));
    button.type = 'button';
    button.setAttribute('aria-pressed', String(selected));
    button.setAttribute('aria-label', TRAINING_DAYS[day.weekday] + ', ' + day.name);
    button.appendChild(el('span', 'training-week__name', TRAINING_SHORT_DAYS[day.weekday]));
    button.appendChild(el('span', 'training-week__program',
      day.kind === 'recovery' ? 'Отдых' : day.name.replace('Full Body ', '')));
    button.addEventListener('click', () => selectTrainingDay(day.day));
    box.appendChild(button);
  });
}

async function loadTrainingDay() {
  const requestId = ++trainingState.requestId;
  const day = trainingState.selectedDay;
  trainingState.dayData = null;
  const box = $('training-day');
  box.innerHTML = '';
  box.setAttribute('aria-busy', 'true');
  box.appendChild(el('div', 'text-body-secondary py-3', 'Загружаю упражнения…'));
  try {
    const data = await api('/api/training/day?day=' + day);
    if (requestId !== trainingState.requestId || day !== trainingState.selectedDay) return;
    trainingState.dayData = data;
    renderTrainingDay();
  } catch (error) {
    if (requestId === trainingState.requestId) renderTrainingError(loadTrainingDay);
  } finally {
    if (requestId === trainingState.requestId) box.setAttribute('aria-busy', 'false');
  }
}

function renderTrainingError(retry) {
  const box = $('training-day');
  box.innerHTML = '';
  const card = el('div', 'card border-0 shadow-sm p-3');
  card.appendChild(el('p', 'text-body-secondary mb-2', 'Не удалось загрузить упражнения. Проверьте соединение.'));
  const button = el('button', 'btn btn-outline-success', 'Повторить');
  button.type = 'button';
  button.addEventListener('click', retry);
  card.appendChild(button);
  box.appendChild(card);
}

function renderTrainingDay() {
  const data = trainingState.dayData;
  const box = $('training-day');
  box.innerHTML = '';
  if (!data) return;
  const plan = data.plan;
  const header = el('div', 'training-day__header');
  header.appendChild(el('h2', 'training-day__title', TRAINING_DAYS[plan.weekday]));
  header.appendChild(el('div', 'text-body-secondary small',
    plan.kind === 'recovery' ? 'Восстановление' : plan.name + ' · ' + (TRAINING_KINDS[plan.kind] || '')));
  box.appendChild(header);

  if (!plan.exercises.length) {
    box.appendChild(el('div', 'card border-0 shadow-sm p-3 text-body-secondary',
      plan.kind === 'recovery' ? 'День отдыха. Силовой тренировки нет.' : 'На этот день упражнений нет.'));
    return;
  }

  const list = el('ol', 'training-exercises');
  plan.exercises.forEach((item, index) => {
    const card = el('li', 'card border-0 shadow-sm training-exercise');
    const heading = el('div', 'training-exercise__heading');
    heading.appendChild(el('span', 'training-exercise__number', String(index + 1)));
    heading.appendChild(el('h3', 'training-exercise__title', item.name));
    card.appendChild(heading);
    const values = el('div', 'training-exercise__values');
    const weight = el('div');
    weight.appendChild(el('div', 'training-exercise__label', 'Ориентир веса'));
    weight.appendChild(el('div', 'training-exercise__value', item.weight_guide || 'По самочувствию'));
    const reps = el('div');
    reps.appendChild(el('div', 'training-exercise__label', 'Подходы × повторы'));
    reps.appendChild(el('div', 'training-exercise__value', item.sets + ' × ' + item.reps));
    values.appendChild(weight);
    values.appendChild(reps);
    card.appendChild(values);
    list.appendChild(card);
  });
  box.appendChild(list);
}
