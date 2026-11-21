const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');

function setup() {
  const nodes = new Map();
  function element(tag = 'div', className = '', text = '') {
    return {
      tag, className, textContent: text, children: [], attributes: {}, events: {}, value: '120',
      appendChild(child) { this.children.push(child); return child; },
      set innerHTML(value) { this.children = []; this.textContent = value; },
      setAttribute(name, value) { this.attributes[name] = value; },
      addEventListener(name, handler) { this.events[name] = handler; },
      classList: { add() {} },
    };
  }
  const pending = [];
  const context = vm.createContext({
    LOADERS: {}, state: { today: '2026-11-21' },
    $: id => { if (!nodes.has(id)) nodes.set(id, element()); return nodes.get(id); },
    el: element, labeled: (parent, label, input) => input,
    localStorage: { getItem() { return null; } },
    longDate: day => day, toast() {},
    api: url => new Promise((resolve, reject) => pending.push({ url, resolve, reject })),
  });
  vm.runInContext(fs.readFileSync('webapp/training.js', 'utf8'), context);
  const run = source => vm.runInContext(source, context);
  const text = node => [node.textContent, ...node.children.map(text)].join(' ');
  return { run, pending, nodes, text };
}

function day(date, name = 'Жим ногами 45°') {
  return {
    day: date, plan: { name: 'Full Body A', kind: 'strength', weekday: (new Date(date + 'T12:00:00Z').getUTCDay() + 6) % 7,
      exercises: [{ name, weight_guide: '80–120 кг', sets: 3, reps: '10', kind: 'base' }] },
    session: null,
  };
}

test('late day response cannot replace the last selected day', async () => {
  const ui = setup();
  const first = ui.run("trainingState.selectedDay = '2026-11-23'; loadTrainingDay()");
  const second = ui.run("trainingState.selectedDay = '2026-11-24'; loadTrainingDay()");
  ui.pending[1].resolve(day('2026-11-24', 'Вторник')); await second;
  ui.pending[0].resolve(day('2026-11-23', 'Понедельник')); await first;
  assert.equal(ui.run('trainingState.dayData.day'), '2026-11-24');
  assert.match(ui.text(ui.nodes.get('training-day')), /Вторник/);
  assert.doesNotMatch(ui.text(ui.nodes.get('training-day')), /Понедельник/);
});

test('late error does not replace a successful selection', async () => {
  const ui = setup();
  const first = ui.run("trainingState.selectedDay = '2026-11-23'; loadTrainingDay()");
  const second = ui.run("trainingState.selectedDay = '2026-11-24'; loadTrainingDay()");
  ui.pending[1].resolve(day('2026-11-24', 'Вторник')); await second;
  ui.pending[0].reject(new Error('network')); await first;
  assert.match(ui.text(ui.nodes.get('training-day')), /Вторник/);
});

test('failed selection clears old exercises and offers retry', async () => {
  const ui = setup();
  ui.run(`trainingState.dayData = ${JSON.stringify(day('2026-11-23', 'Старое упражнение'))}; renderTrainingDay()`);
  const request = ui.run("trainingState.selectedDay = '2026-11-24'; loadTrainingDay()");
  assert.doesNotMatch(ui.text(ui.nodes.get('training-day')), /Старое упражнение/);
  ui.pending[0].reject(new Error('network')); await request;
  assert.match(ui.text(ui.nodes.get('training-day')), /Повторить/);
});

test('screen shows current plan, without session controls or long rules', () => {
  const ui = setup();
  const data = day('2026-11-23');
  data.session = { completed_sets: 0, total_sets: 0, exercises: [] };
  ui.run(`trainingState.dayData = ${JSON.stringify(data)}; renderTrainingDay()`);
  const content = ui.text(ui.nodes.get('training-day'));
  assert.match(content, /Жим ногами 45°/);
  assert.match(content, /80–120 кг/);
  assert.match(content, /3 × 10/);
  assert.doesNotMatch(content, /Начать|Изменить|Выполнено|Техника|Таймер/);
});

test('weekend shows recovery without exercise controls', () => {
  const ui = setup();
  ui.run(`trainingState.dayData = ${JSON.stringify({ day: '2026-11-21', plan: { name: 'Восстановление', kind: 'recovery', weekday: 5, exercises: [] } })}; renderTrainingDay()`);
  const content = ui.text(ui.nodes.get('training-day'));
  assert.match(content, /Восстановление/);
  assert.doesNotMatch(content, /Начать|Изменить/);
});
