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
  return { nutrition, shopping };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = MenuModel;
