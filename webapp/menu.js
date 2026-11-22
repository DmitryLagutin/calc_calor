'use strict';

const menuState = { plan: null, pending: null, selected: null };
LOADERS.menu = loadMenu;

async function loadMenu() {
  const box = $('menu-day');
  if (menuState.plan) { renderMenu(); return; }
  if (menuState.pending) return menuState.pending;
  box.setAttribute('aria-busy', 'true');
  box.replaceChildren(el('p', 'text-body-secondary py-3', 'Загружаю меню…'));
  menuState.pending = (async () => {
    try {
      const response = await fetch('static/menu-plan.json', { cache: 'no-cache' });
      if (!response.ok) throw new Error('Menu unavailable');
      const plan = await response.json();
      if (!Array.isArray(plan.days) || plan.days.length !== 7 || !plan.foods || !plan.recipes) {
        throw new Error('Invalid menu');
      }
      menuState.plan = plan;
      renderMenu();
    } catch (error) {
      menuState.plan = null;
      $('menu-week').replaceChildren();
      $('menu-extra').replaceChildren();
      box.replaceChildren(el('p', 'text-body-secondary', 'Не удалось загрузить меню. Проверьте соединение.'));
      const retry = el('button', 'btn btn-outline-success', 'Повторить');
      retry.type = 'button';
      retry.addEventListener('click', loadMenu);
      box.appendChild(retry);
    } finally {
      box.setAttribute('aria-busy', 'false');
      menuState.pending = null;
    }
  })();
  return menuState.pending;
}

function menuDetails(title, paragraphs = []) {
  const details = el('details', 'menu-details');
  details.appendChild(el('summary', '', title));
  paragraphs.forEach(text => details.appendChild(el('p', 'small text-body-secondary mt-2 mb-0', text)));
  return details;
}

function menuLink(title, url) {
  const link = el('a', 'menu-source', title);
  link.href = url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  return link;
}

function renderMenu() {
  const plan = menuState.plan;
  if (menuState.selected === null) {
    const date = state.today ? new Date(state.today + 'T12:00:00') : new Date();
    menuState.selected = (date.getDay() + 6) % 7;
  }
  const week = $('menu-week');
  week.replaceChildren();
  plan.days.forEach((day, index) => {
    const button = el('button', 'btn menu-week__day ' + (index === menuState.selected ? 'btn-success' : 'btn-light'), day.short);
    button.type = 'button';
    button.setAttribute('aria-label', day.name);
    button.setAttribute('aria-pressed', String(index === menuState.selected));
    button.addEventListener('click', () => { menuState.selected = index; renderMenuDay(); renderMenuWeekSelection(); });
    week.appendChild(button);
  });
  renderMenuDay();
  renderMenuExtras();
}

function renderMenuWeekSelection() {
  Array.from($('menu-week').children).forEach((button, index) => {
    const selected = index === menuState.selected;
    button.classList.toggle('btn-success', selected);
    button.classList.toggle('btn-light', !selected);
    button.setAttribute('aria-pressed', String(selected));
  });
}

function menuMacros(totals) {
  return `Б ${fmt(totals[1], 1)} · Ж ${fmt(totals[2], 1)} · У ${fmt(totals[3], 1)} г`;
}

function renderMenuDay() {
  const plan = menuState.plan;
  const day = plan.days[menuState.selected];
  const totals = MenuModel.nutrition(plan.foods, day.meals.flatMap(meal => meal.items));
  const box = $('menu-day');
  box.replaceChildren();
  const header = el('div', 'menu-day__header');
  header.appendChild(el('h2', 'training-day__title', day.name));
  header.appendChild(el('div', 'menu-day__energy', '≈ ' + kcal(totals[0])));
  header.appendChild(el('div', 'small text-body-secondary', menuMacros(totals)));
  header.appendChild(el('div', 'menu-protein', `Белок ${fmt(totals[1])} г · ориентир 180–200 г`));
  box.appendChild(header);
  day.meals.forEach(meal => {
    const card = el('article', 'card border-0 shadow-sm p-3 mb-2 menu-meal');
    const meta = el('div', 'd-flex justify-content-between gap-2 small text-body-secondary mb-1');
    meta.appendChild(el('span', '', meal.slot));
    meta.appendChild(el('span', 'text-nowrap', '≈ ' + kcal(MenuModel.nutrition(plan.foods, meal.items)[0])));
    card.appendChild(meta);
    card.appendChild(el('h3', 'menu-meal__title', meal.title));
    const ingredients = el('ul', 'menu-ingredients');
    meal.items.forEach(([key, weight]) => {
      const food = plan.foods[key];
      const item = el('li');
      item.appendChild(el('span', '', food.short));
      const portion = MenuModel.portion(food, weight);
      const amount = el('div', 'text-end text-nowrap');
      amount.appendChild(el('strong', '', portion ? `${portion.count} ${portion.label}` : grams(weight)));
      if (portion) amount.appendChild(el('div', 'small text-body-secondary', (portion.approximate ? '≈ ' : '') + grams(weight)));
      item.appendChild(amount);
      ingredients.appendChild(item);
    });
    card.appendChild(ingredients);
    if (meal.note) card.appendChild(el('p', 'small text-body-secondary mb-2', meal.note));
    const recipe = plan.recipes[meal.recipe];
    const details = menuDetails('Как приготовить · ' + recipe.time);
    const steps = el('ol', 'small text-body-secondary mt-2 mb-0 ps-3');
    recipe.steps.forEach(step => steps.appendChild(el('li', 'mb-2', step)));
    details.appendChild(steps);
    card.appendChild(details);
    box.appendChild(card);
  });
}

function renderMenuExtras() {
  const plan = menuState.plan;
  const extra = $('menu-extra');
  extra.replaceChildren();
  const shopping = menuDetails('Купить на неделю', ['Количество на одного человека. Сначала проверьте запасы дома; свежие продукты удобнее купить в два захода. Остатки упаковок не включены в калории меню.']);
  MenuModel.shopping(plan).forEach(row => {
    const food = plan.foods[row.key];
    const line = el('div', 'menu-shopping__item');
    line.appendChild(menuLink(food.name, food.url));
    let amount = grams(row.grams) + ' на неделю';
    if (food.unitApproximate) amount = '≈ ' + amount;
    const portion = MenuModel.portion(food, row.grams);
    if (portion && food.kind !== 'eggs') amount = `${portion.count} ${portion.label} · ` + amount;
    if (food.kind === 'eggs') amount = `${fmt(row.grams / 50)} яиц ≈ ${grams(row.grams)} без скорлупы`;
    if (row.packs) amount += ` · купить ${row.packs} уп.`;
    else amount += ' съедобной части + небольшой запас';
    line.appendChild(el('div', 'small mt-1', amount));
    if (food.note) line.appendChild(el('div', 'small text-body-secondary mt-1', food.note));
    shopping.appendChild(line);
  });
  extra.appendChild(shopping);
  extra.appendChild(menuDetails('Приготовить заранее и разогреть', plan.notes));
  const review = menuDetails('Расчёт и источники', plan.review);
  Object.values(plan.foods).forEach(food => {
    const row = el('div', 'menu-shopping__item');
    row.appendChild(menuLink(food.name, food.url));
    row.appendChild(el('div', 'small text-body-secondary', `${food.basis}, на 100 г: ${kcal(food.n[0])}; ${menuMacros(food.n)}`));
    review.appendChild(row);
  });
  plan.sources.forEach(source => review.appendChild(menuLink(source.title, source.url)));
  extra.appendChild(review);
}
