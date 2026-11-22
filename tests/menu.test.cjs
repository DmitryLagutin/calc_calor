const test = require('node:test');
const assert = require('node:assert/strict');
const plan = require('../webapp/menu-plan.json');
const { nutrition, shopping } = require('../webapp/menu-model.js');

test('seven complete days stay near 1600 kcal with one drink and whole bulgur bags', () => {
  assert.equal(plan.days.length, 7);
  for (const day of plan.days) {
    assert.deepEqual(day.meals.map(m => m.slot), ['Завтрак', 'Обед', 'Перекус', 'Ужин']);
    const items = day.meals.flatMap(m => m.items);
    const totals = nutrition(plan.foods, items);
    assert.ok(totals[0] >= 1550 && totals[0] <= 1650, `${day.name}: ${totals[0]}`);
    assert.ok(totals[1] >= 150 && totals[1] <= 170);
    assert.equal(items.filter(([key]) => key === 'exp').reduce((s, [, g]) => s + g, 0), 250);
    assert.equal(items.filter(([key]) => key === 'bulgur').reduce((s, [, g]) => s + g, 0), 80);
    for (const meal of day.meals) {
      assert.ok(plan.recipes[meal.recipe]);
      for (const [key, g] of meal.items) {
        assert.ok(plan.foods[key]);
        assert.ok(g > 0);
      }
    }
  }
});

test('nutrition uses grams and label calories without intermediate rounding', () => {
  assert.deepEqual(nutrition(plan.foods, [['exp', 250]]), [150, 30, 0, 6.25]);
  assert.deepEqual(nutrition(plan.foods, []), [0, 0, 0, 0]);
  const day = plan.days[0];
  assert.ok(Math.abs(nutrition(plan.foods, day.meals.flatMap(m => m.items))[0] - 1630.11) < 0.001);
});

test('shopping counts edible eggs and rounds packs up, including leftovers', () => {
  const rows = Object.fromEntries(shopping(plan).map(row => [row.key, row]));
  assert.equal(rows.egg.grams, 350);
  assert.equal(rows.egg.packs, 1);
  assert.equal(rows.exp.packs, 7);
  assert.equal(rows.cottage.packs, 7);
  assert.equal(rows.bulgur.grams, 560);
  assert.equal(rows.bulgur.packs, 2);
  assert.equal(rows.beef.grams, 1975);
  assert.equal(rows.ricecakes.grams, 140);
  assert.equal(rows.ricecakes.packs, 2);
  assert.equal(rows.caramel.grams, 175);
  assert.equal(rows.caramel.packs, 2);
  assert.equal(rows.walnut, undefined);
  assert.equal(rows.chicken.grams, 450);
  for (const row of Object.values(rows)) {
    if (row.packs) assert.ok(row.packs * plan.foods[row.key].pack >= row.grams);
  }
});

test('foods link to retailer, with no oats or recipes requiring broken appliances', () => {
  for (const food of Object.values(plan.foods)) {
    assert.equal(new URL(food.url).hostname, '5ka.ru');
    assert.equal(food.n.length, 4);
    assert.ok(food.n.every(v => Number.isFinite(v) && v >= 0));
  }
  assert.equal(plan.foods.oats, undefined);
  assert.doesNotMatch(JSON.stringify(plan), /walnut|орех/i);
  const recipes = JSON.stringify(plan.recipes);
  assert.doesNotMatch(recipes, /мультиварк|на пару|измельч|обжар|овсян/i);
});

test('caramel breakfast alternative adds only 2 kcal and keeps the protein target', () => {
  assert.equal(nutrition(plan.foods, [['caramel', 25]])[0], 80);
  for (const day of plan.days) {
    const items = day.meals.flatMap(m => m.items);
    const changed = items.map(([key, weight]) => key === 'ricecakes' ? ['caramel', 25] : [key, weight]);
    const base = nutrition(plan.foods, items);
    const alternative = nutrition(plan.foods, changed);
    assert.ok(Math.abs(alternative[0] - base[0] - 2) < 0.00001);
    assert.ok(alternative[0] <= 1650);
    assert.ok(alternative[1] >= 150 && alternative[1] <= 170);
  }
});
