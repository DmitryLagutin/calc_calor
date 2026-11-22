const test = require('node:test');
const assert = require('node:assert/strict');
const plan = require('../webapp/menu-plan.json');
const { nutrition, shopping, portion } = require('../webapp/menu-model.js');

test('seven complete days stay near 1600 kcal with protein target and simple portions', () => {
  assert.equal(plan.days.length, 7);
  for (const day of plan.days) {
    assert.deepEqual(day.meals.map(m => m.slot), ['Завтрак', 'Обед', 'Перекус', 'Ужин']);
    const items = day.meals.flatMap(m => m.items);
    const totals = nutrition(plan.foods, items);
    assert.ok(totals[0] >= 1580 && totals[0] <= 1600, `${day.name}: ${totals[0]}`);
    assert.ok(totals[1] >= 180 && totals[1] <= 200, `${day.name}: protein ${totals[1]}`);
    assert.ok(totals[2] >= 35.5);
    assert.deepEqual(items.filter(([key]) => key === 'exp'), [['exp', 250], ['exp', 250]]);
    assert.ok([0, 80].includes(items.filter(([key]) => key === 'bulgur').reduce((s, [, g]) => s + g, 0)));
    for (const [key, weight] of items) {
      if (['caramel', 'ricecakes', 'bulgur', 'egg', 'yogurt', 'exp'].includes(key)) {
        assert.ok(portion(plan.foods[key], weight), `${key}: whole portions required`);
      }
    }
    assert.deepEqual(items.filter(([key]) => key === 'yogurt'), [['yogurt', 250]]);
    for (const meal of [day.meals[1], day.meals[3]]) {
      const portions = Object.fromEntries(meal.items);
      assert.equal(portions.tomato, 100);
      assert.equal(portions.cucumber, 100);
      assert.equal(portions.arugula, 25);
    }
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
  assert.ok(Math.abs(nutrition(plan.foods, day.meals.flatMap(m => m.items))[0] - 1593.66) < 0.001);
});

test('shopping counts edible eggs and rounds packs up, including leftovers', () => {
  const rows = Object.fromEntries(shopping(plan).map(row => [row.key, row]));
  assert.equal(rows.egg.grams, 450);
  assert.equal(rows.egg.packs, 1);
  assert.equal(rows.exp.packs, 14);
  assert.equal(rows.cottage, undefined);
  assert.equal(rows.yogurt.grams, 1750);
  assert.equal(rows.yogurt.packs, 7);
  assert.equal(rows.bulgur.grams, 400);
  assert.equal(rows.bulgur.packs, 1);
  assert.equal(rows.beef.grams, 1000);
  assert.equal(rows.ricecakes.grams, 20);
  assert.equal(rows.ricecakes.packs, 1);
  assert.equal(rows.caramel.grams, 110);
  assert.equal(rows.caramel.packs, 2);
  assert.equal(rows.turkey.grams, 675);
  assert.equal(rows.turkey.packs, 2);
  assert.equal(rows.tuna.packs, 2);
  assert.equal(rows.corn.packs, 2); // Separate small cans for Monday and Thursday.
  assert.equal(rows.mexican.grams, 400);
  assert.equal(rows.arugula.grams, 350);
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
  assert.equal(plan.foods.cottage, undefined);
  assert.match(plan.foods.oil.name, /нерафинированное/);
  assert.deepEqual(plan.foods.oil.n, [898, 0, 99.8, 0]);
  assert.doesNotMatch(JSON.stringify(plan), /walnut|орех/i);
  const recipes = JSON.stringify(plan.recipes);
  assert.doesNotMatch(recipes, /мультиварк|на пару|измельч|обжар|овсян/i);
});

test('sweet meals already include caramel cakes and turkey uses poultry cooking temperature', () => {
  assert.equal(nutrition(plan.foods, [['caramel', 25]])[0], 80);
  for (const day of plan.days) {
    assert.ok([undefined, 10].includes(Object.fromEntries(day.meals[0].items).caramel));
    assert.ok([10, 20].includes(Object.fromEntries(day.meals[2].items).caramel));
  }
  assert.match(JSON.stringify(plan.recipes.turkey), /74 °C/);
  assert.doesNotMatch(JSON.stringify(plan.recipes.turkey), /71 °C/);
});


test('portion labels show whole units and keep estimated weights explicit', () => {
  assert.deepEqual(portion(plan.foods.bulgur, 80), {count:1, label:'пак.', approximate:false});
  assert.equal(portion(plan.foods.bulgur, 40), null);
  assert.deepEqual(portion(plan.foods.caramel, 20), {count:2, label:'шт.', approximate:true});
  assert.equal(portion(plan.foods.caramel, 15), null);
  assert.equal(portion(plan.foods.beef, 200), null);
  assert.equal(portion(plan.foods.yogurt, 250).count, 1);
  assert.equal(portion(plan.foods.egg, 100).count, 2);
  assert.doesNotMatch(JSON.stringify(plan.recipes), /половину сваренного|40 г сухой/);
  assert.equal(plan.days.filter(day => day.meals.some(meal => meal.items.some(([key]) => key === 'bulgur'))).length, 5);
});
