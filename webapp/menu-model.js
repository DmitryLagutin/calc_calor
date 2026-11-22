'use strict';

const MenuModel = (() => {
  function nutrition(foods, items) {
    return items.reduce((total, [key, weight]) => total.map((v, i) => v + foods[key].n[i] * weight / 100), [0, 0, 0, 0]);
  }

  function shopping(plan) {
    const totals = {};
    plan.days.forEach(day => day.meals.forEach(meal => meal.items.forEach(([key, weight]) => {
      totals[key] = (totals[key] || 0) + weight;
    })));
    return Object.entries(totals).map(([key, grams]) => ({
      key, grams,
      packs: plan.foods[key].kind === 'produce' ? null : Math.ceil(grams / plan.foods[key].pack),
    }));
  }
  function portion(food, weight) {
    if (!food.unitGrams || !food.unitLabel) return null;
    const count = weight / food.unitGrams;
    if (!Number.isInteger(count) || count < 1) return null;
    return { count, label: food.unitLabel, approximate: Boolean(food.unitApproximate) };
  }
  return { nutrition, shopping, portion };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = MenuModel;
