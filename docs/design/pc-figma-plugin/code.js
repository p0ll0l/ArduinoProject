// Плагин Figma: рисует шесть экранов приложения «Умный дом» для ПК.
// Все слои обычные (рамки, прямоугольники, текст), их можно редактировать вручную.
// Шрифт: Inter (есть в Figma по умолчанию, поддерживает кириллицу).

const FONT = 'Inter';
const C = {
  bg: '#F4F6F8', card: '#FFFFFF', line: '#D9DEE5', hair: '#E5E7EB',
  text: '#1F2937', muted: '#4B5563', blue: '#2563EB', blueDark: '#1D4ED8',
  blueLight: '#E4ECFD', green: '#15803D', greenBg: '#DCFCE7', greenText: '#166534',
  warn: '#B45309', pill: '#E5E7EB', pillText: '#374151', field: '#9AA5B5',
  orange: '#C2410C', white: '#FFFFFF',
  amberBg: '#FEF3C7', amberText: '#92400E', redBg: '#FEE2E2', redText: '#991B1B',
};

// ---------- мелкие помощники ----------

function rgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return { r: ((n >> 16) & 255) / 255, g: ((n >> 8) & 255) / 255, b: (n & 255) / 255 };
}
const solid = (hex) => [{ type: 'SOLID', color: rgb(hex) }];

function rect(parent, x, y, w, h, o = {}) {
  const r = figma.createRectangle();
  parent.appendChild(r);
  r.x = x; r.y = y;
  r.resize(w, h);
  r.fills = o.fill ? solid(o.fill) : [];
  if (o.stroke) {
    r.strokes = solid(o.stroke);
    r.strokeWeight = 1;
    r.strokeAlign = 'INSIDE';
  }
  if (o.r !== undefined) r.cornerRadius = o.r;
  if (o.name) r.name = o.name;
  return r;
}

function ellipse(parent, x, y, d, fill) {
  const e = figma.createEllipse();
  parent.appendChild(e);
  e.x = x; e.y = y;
  e.resize(d, d);
  e.fills = solid(fill);
  return e;
}

// o: size, bold, color, w (ширина для переноса строк)
function text(parent, s, x, y, o = {}) {
  const t = figma.createText();
  parent.appendChild(t);
  t.fontName = { family: FONT, style: o.bold ? 'Semi Bold' : 'Regular' };
  t.fontSize = o.size || 14;
  t.characters = s;
  t.fills = solid(o.color || C.text);
  if (o.w) {
    t.textAutoResize = 'HEIGHT';
    t.resize(o.w, t.height);
  }
  t.x = x; t.y = y;
  return t;
}

// Ширина текста: создаём, измеряем, удаляем.
function textWidth(parent, s, size, bold) {
  const t = text(parent, s, 0, 0, { size, bold });
  const w = t.width;
  t.remove();
  return w;
}

function hline(parent, x, y, w) {
  return rect(parent, x, y, w, 1, { fill: C.hair });
}

function card(parent, x, y, w, h, name) {
  return rect(parent, x, y, w, h, { fill: C.card, stroke: C.line, r: 12, name: name || 'Карточка' });
}

// kind: 'p' (основная), 'on' (выбранная), иначе обычная
function button(parent, x, y, label, kind, pad = 14) {
  const t = text(parent, label, 0, 0, {
    size: 14, bold: kind === 'p' || kind === 'on',
    color: kind === 'p' ? C.white : kind === 'on' ? C.blueDark : C.text,
  });
  const w = Math.ceil(t.width) + pad * 2;
  const r = rect(parent, x, y, w, 44, {
    fill: kind === 'p' ? C.blue : kind === 'on' ? C.blueLight : C.white,
    stroke: kind === 'p' || kind === 'on' ? C.blue : C.field, r: 8, name: 'Кнопка: ' + label,
  });
  parent.appendChild(t); // поднять текст над рамкой
  t.x = x + pad;
  t.y = y + 22 - t.height / 2;
  return { w, r };
}

// Ряд кнопок, прижатых к правому краю
function buttonsRight(parent, rightX, y, items, pad = 14) {
  const widths = items.map(([label, kind]) => Math.ceil(textWidth(parent, label, 14, kind === 'p' || kind === 'on')) + pad * 2);
  let x = rightX - widths.reduce((a, b) => a + b, 0) - 16 * (items.length - 1);
  items.forEach(([label, kind], i) => {
    button(parent, x, y, label, kind, pad);
    x += widths[i] + 16;
  });
}

// anchor: 'left' (x слева) или 'right' (x справа). cy: центр по вертикали.
function pill(parent, x, cy, label, fill, color, anchor) {
  const t = text(parent, label, 0, 0, { size: 13, bold: true, color });
  const w = Math.ceil(t.width) + 24;
  const left = anchor === 'right' ? x - w : x;
  rect(parent, left, cy - 13, w, 26, { fill, r: 13, name: 'Метка: ' + label });
  parent.appendChild(t);
  t.x = left + 12;
  t.y = cy - t.height / 2;
  return w;
}

function chevron(parent, x, y) {
  const v = figma.createVector();
  parent.appendChild(v);
  v.vectorPaths = [{ windingRule: 'NONE', data: 'M 0 0 L 5 5 L 10 0' }];
  v.strokes = solid(C.muted);
  v.strokeWeight = 1.5;
  v.fills = [];
  v.x = x; v.y = y;
}

// Поле с подписью сверху. Возвращает нижнюю границу поля.
function field(parent, x, y, w, label, value, isSelect) {
  text(parent, label, x, y, { size: 13, color: C.muted });
  const top = y + 19;
  rect(parent, x, top, w, 40, { fill: C.white, stroke: C.field, r: 8, name: 'Поле: ' + label });
  const t = text(parent, value, x + 10, top, { size: 15 });
  t.y = top + 20 - t.height / 2;
  if (isSelect) chevron(parent, x + w - 22, top + 18);
  return top + 40;
}

function polyline(parent, ox, oy, pts, color, dash) {
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  const mx = Math.min(...xs);
  const my = Math.min(...ys);
  const d = pts.map((p, i) => (i ? 'L ' : 'M ') + (p[0] - mx) + ' ' + (p[1] - my)).join(' ');
  const v = figma.createVector();
  parent.appendChild(v);
  v.vectorPaths = [{ windingRule: 'NONE', data: d }];
  v.strokes = solid(color);
  v.strokeWeight = 2.5;
  v.fills = [];
  if (dash) v.dashPattern = dash;
  v.x = ox + mx; v.y = oy + my;
  return v;
}

function frame(parent, name, x, y, w, h) {
  const f = figma.createFrame();
  parent.appendChild(f);
  f.name = name;
  f.x = x; f.y = y;
  f.resize(w, h);
  f.fills = solid(C.bg);
  f.clipsContent = true;
  return f;
}

// ---------- общая шапка ----------

function topbar(f, active) {
  rect(f, 0, 0, 1280, 56, { fill: C.white, name: 'Шапка' });
  rect(f, 0, 55, 1280, 1, { fill: C.line });
  text(f, 'Умный дом', 24, 17, { size: 18, bold: true });

  let x = 170;
  ['Главная', 'История и журнал', 'Реле и правила', 'Настройки'].forEach((name) => {
    const on = name === active;
    const t = text(f, name, 0, 0, { size: 14, bold: on, color: on ? C.blueDark : C.muted });
    const w = Math.ceil(t.width) + 28;
    if (on) {
      rect(f, x, 8, w, 40, { fill: C.blueLight, r: 8, name: 'Вкладка: ' + name });
      f.appendChild(t);
    }
    t.x = x + 14;
    t.y = 28 - t.height / 2;
    x += w + 4;
  });

  // справа налево
  let rx = 1256;
  const last = text(f, 'последний пакет 12:03:41', 0, 0, { size: 13, color: C.muted });
  last.x = rx - last.width; last.y = 28 - last.height / 2;
  rx = last.x - 18;

  const st = text(f, 'Связь есть', 0, 0, { size: 14, bold: true, color: C.green });
  st.x = rx - st.width; st.y = 28 - st.height / 2;
  ellipse(f, st.x - 16, 23, 10, C.green);
  rx = st.x - 16 - 18;

  rect(f, rx - 130, 8, 130, 40, { fill: C.white, stroke: C.field, r: 8, name: 'Выбор устройства' });
  const dev = text(f, 'test-home', rx - 120, 0, { size: 15 });
  dev.y = 28 - dev.height / 2;
  chevron(f, rx - 22, 26);
  const lab = text(f, 'Устройство', 0, 0, { size: 13, color: C.muted });
  lab.x = rx - 130 - 8 - lab.width; lab.y = 28 - lab.height / 2;
}

// ---------- экраны ----------

function screenMain(f) {
  topbar(f, 'Главная');

  // источник показаний
  card(f, 24, 80, 1232, 44, 'Карточка: источник показаний');
  const pw = pill(f, 42, 102, 'Реальные данные', C.greenBg, C.greenText, 'left');
  const src = text(f, 'Arduino Nano · COM5', 42 + pw + 12, 0, { size: 13, color: C.muted });
  src.y = 102 - src.height / 2;
  const nr = text(f, 'Последняя запись: время замера неизвестно · принято в 10:21', 0, 0, { size: 13, color: C.muted });
  nr.x = 1238 - nr.width; nr.y = 102 - nr.height / 2;

  const metrics = [
    ['Температура', '23,4', '°C', 'в норме'],
    ['Влажность', 'н/д', '', 'датчик не ответил (NA)'],
    ['Освещённость', '620', '', 'отсчёты АЦП'],
    ['Угарный газ, MQ-7', '310', '', 'отсчёты АЦП, не ppm'],
  ];
  const y1 = 140;
  metrics.forEach(([label, value, unit, note], i) => {
    const x = 24 + i * 312, y = y1;
    card(f, x, y, 296, 150, 'Карточка: ' + label);
    text(f, label, x + 18, y + 16, { size: 13, color: C.muted });
    const v = text(f, value, x + 18, y + 38, { size: 44, bold: true });
    if (unit) text(f, unit, x + 18 + v.width + 6, y + 38 + v.height - 30, { size: 16, color: C.muted });
    text(f, note, x + 18, y + 108, { size: 13, color: C.muted, w: 260 });
  });

  // реле
  const y2 = y1 + 166;
  card(f, 24, y2, 608, 204, 'Карточка: Реле');
  text(f, 'Реле (физические выходы)', 42, y2 + 16, { size: 16, bold: true });
  [['Канал 1 · Вентилятор', 'правило: влажность выше 65 %', 'ВКЛ', C.greenBg, C.greenText],
   ['Канал 2 · Освещение', 'правило: вечер 18:00–23:00', 'ВЫКЛ', C.pill, C.pillText]].forEach((r, i) => {
    const ry = y2 + 52 + i * 44;
    hline(f, 42, ry, 572);
    const n = text(f, r[0], 42, 0, { size: 14 });
    n.y = ry + 22 - n.height / 2;
    const m = text(f, r[1], 250, 0, { size: 13, color: C.muted });
    m.y = ry + 22 - m.height / 2;
    pill(f, 614, ry + 22, r[2], r[3], r[4], 'right');
  });

  // уведомления
  card(f, 648, y2, 608, 204, 'Карточка: Уведомления');
  text(f, 'Уведомления', 666, y2 + 16, { size: 16, bold: true });
  [['12:01', 'Влажность выше порога 70 %', true],
   ['11:40', 'Связь с устройством восстановлена', false],
   ['11:32', 'Нет данных более 30 с', false]].forEach((r, i) => {
    const ry = y2 + 52 + i * 44;
    hline(f, 666, ry, 572);
    const tm = text(f, r[0], 666, 0, { size: 13, color: C.muted });
    tm.y = ry + 22 - tm.height / 2;
    const msg = text(f, r[1], 726, 0, { size: 14, bold: r[2], color: r[2] ? C.warn : C.text });
    msg.y = ry + 22 - msg.height / 2;
  });
}

function screenHistory(f) {
  topbar(f, 'История и журнал');
  let x = 24;
  [['Час', ''], ['Сутки', 'on'], ['Неделя', ''], ['Свой период', '']].forEach(([label, kind]) => {
    x += button(f, x, 80, label, kind).w + 16;
  });
  const info = text(f, 'Календарные сутки: 06.12.2026, 00:00–24:00 · замеров: 144', x - 4, 0, { size: 13, color: C.muted });
  info.y = 102 - info.height / 2;

  // график
  const cy = 140;
  card(f, 24, cy, 1232, 262, 'Карточка: График');
  text(f, 'Температура и влажность', 42, cy + 16, { size: 16, bold: true });
  const ox = 42, oy = cy + 43;
  [30, 85, 140].forEach((gy) => rect(f, ox, oy + gy, 1180, 1, { fill: C.hair }));
  // две линии с разрывом между x=450 и x=600 (пропуск измерений)
  polyline(f, ox, oy, [[0, 95], [150, 80], [300, 55], [450, 40]], C.blue);
  polyline(f, ox, oy, [[600, 60], [750, 90], [900, 115], [1050, 100], [1180, 85]], C.blue);
  polyline(f, ox, oy, [[0, 60], [150, 75], [300, 100], [450, 115]], C.orange, [6, 4]);
  polyline(f, ox, oy, [[600, 95], [750, 70], [900, 50], [1050, 65], [1180, 80]], C.orange, [6, 4]);
  const ly = cy + 230;
  rect(f, ox, ly, 24, 3, { fill: C.blue });
  const l1 = text(f, 'Температура, °C', ox + 32, 0, { size: 13, color: C.muted });
  l1.y = ly + 1.5 - l1.height / 2;
  const l2x = ox + 32 + l1.width + 24;
  polyline(f, l2x, ly - 1.5, [[0, 0], [24, 0]], C.orange, [6, 4]).strokeWeight = 3;
  const l2 = text(f, 'Влажность, %', l2x + 32, 0, { size: 13, color: C.muted });
  l2.y = ly + 1.5 - l2.height / 2;
  const gapNote = text(f, 'Разрыв линии: пропуск измерений', l2x + 32 + l2.width + 24, 0, { size: 13, color: C.muted });
  gapNote.y = ly + 1.5 - gapNote.height / 2;
  const stats = text(f, 'Мин. 20,0 °C · Среднее 22,1 °C · Макс. 24,0 °C · Замеров 144', 0, 0, { size: 13 });
  stats.x = 1238 - stats.width; stats.y = ly + 1.5 - stats.height / 2;

  // таблица
  const ty = 418;
  card(f, 24, ty, 1232, 222, 'Карточка: Журнал измерений');
  text(f, 'Журнал измерений', 42, ty + 16, { size: 16, bold: true });
  const cols = [0, 190, 360, 510, 640, 810];
  const head = ['Время', 'Температура, °C', 'Влажность, %', 'Свет, АЦП', 'CO MQ-7, АЦП', 'Источник времени'];
  const rows = [
    ['06.12 12:00:00', '25,3', '42,9', '887', '309', 'часы платы'],
    ['06.12 11:50:00', 'н/д', 'н/д', '870', '312', 'часы платы'],
    ['06.12 11:40:03', '25,1', '43,4', '861', '306', 'время приёма'],
    ['06.12 11:30:00', '24,8', '44,0', '840', '303', 'часы платы'],
  ];
  const hy = ty + 50;
  head.forEach((h, i) => {
    const t = text(f, h, 42 + cols[i], 0, { size: 14, bold: true, color: C.muted });
    t.y = hy + 15 - t.height / 2;
  });
  rows.forEach((r, ri) => {
    const ry = hy + 31 + ri * 31;
    hline(f, 42, ry, 1196);
    r.forEach((c, i) => {
      const t = text(f, c, 42 + cols[i], 0, { size: 14 });
      t.y = ry + 15 - t.height / 2;
    });
  });
}

function screenRelays(f) {
  topbar(f, 'Реле и правила');

  // источник: физические выходы, не симуляция
  card(f, 24, 80, 1232, 44, 'Карточка: источник');
  const pw = pill(f, 42, 102, 'Физические выходы', C.greenBg, C.greenText, 'left');
  const src = text(f, 'Arduino Nano · два канала · правила и команды подтверждает плата', 42 + pw + 12, 0, { size: 13, color: C.muted });
  src.y = 102 - src.height / 2;

  const base = 140, H = 384;

  // два канала слева
  const channels = [
    { name: 'Канал 1 · Вентилятор', pill: ['ВКЛ', C.greenBg, C.greenText], note: 'подтверждено Arduino', waiting: false },
    { name: 'Канал 2 · Освещение', pill: ['Ожидание ответа', C.amberBg, C.amberText], note: 'команда отправлена', waiting: true },
  ];
  channels.forEach((ch, i) => {
    const y = base + i * 200;
    card(f, 24, y, 400, 184, 'Карточка: ' + ch.name);
    text(f, ch.name, 42, y + 16, { size: 16, bold: true });
    const pw2 = pill(f, 42, y + 58, ch.pill[0], ch.pill[1], ch.pill[2], 'left');
    const m = text(f, ch.note, 42 + pw2 + 10, 0, { size: 13, color: C.muted });
    m.y = y + 58 - m.height / 2;
    if (ch.waiting) {
      const bw = button(f, 42, y + 92, 'Перечитать состояние', '', 12).w;
      text(f, 'Управление недоступно, пока ждём ответ платы', 42 + bw + 12, y + 92, { size: 13, color: C.muted, w: 400 - 18 - (42 + bw + 12 - 24) });
    } else {
      let bx = 42;
      bx += button(f, bx, y + 92, 'Включить на 30 мин', 'p', 12).w + 8;
      bx += button(f, bx, y + 92, 'Выключить', '', 12).w + 8;
      button(f, bx, y + 92, 'Авто', 'on', 12);
    }
  });

  // правило
  const mx = 440, my = base;
  card(f, mx, my, 496, H, 'Карточка: Правило');
  const rt = text(f, 'Правило для канала 1', mx + 18, my + 16, { size: 16, bold: true });
  pill(f, mx + 18 + rt.width + 12, my + 26, 'Исполнение на Arduino', C.greenBg, C.greenText, 'left');
  field(f, mx + 18, my + 50, 200, 'Условие', 'Влажность выше порога', true);
  field(f, mx + 234, my + 50, 100, 'Включить при, %', '65', false);
  field(f, mx + 350, my + 50, 100, 'Выключить при, %', '60', false);
  text(f, 'Гистерезис 5 %. Правило записывается в плату и работает, даже если приложение закрыто.', mx + 18, my + 121, { size: 13, color: C.muted, w: 460 });
  let bx = mx + 18;
  bx += button(f, bx, my + 165, 'Записать в плату', 'p').w + 16;
  button(f, bx, my + 165, 'Стереть правило', '');
  ellipse(f, mx + 18, my + 224, 8, C.green);
  const ok = text(f, 'Сохранение подтверждено платой', mx + 32, 0, { size: 13, bold: true, color: C.green });
  ok.y = my + 228 - ok.height / 2;
  text(f, 'Правила только на ПК (исполнение на ПК)', mx + 18, my + 245, { size: 16, bold: true });
  [['Температура выше 26 °C → включить вентилятор'], ['CO выше 500 → сигнализация']].forEach((r, i) => {
    const ry = my + 276 + i * 44;
    hline(f, mx + 18, ry, 460);
    const t = text(f, r[0], mx + 18, 0, { size: 14, w: 290 });
    t.y = ry + 22 - t.height / 2;
    const wn = text(f, 'нужно приложение', 0, 0, { size: 14, bold: true, color: C.warn });
    wn.x = mx + 478 - wn.width;
    wn.y = ry + 22 - wn.height / 2;
  });

  // журнал команд
  const rx = 952;
  card(f, rx, my, 304, H, 'Карточка: Журнал команд');
  text(f, 'Журнал команд', rx + 18, my + 16, { size: 16, bold: true });
  [['12:02', 'Канал 1: правило записано, подтверждено платой', false],
   ['12:02', 'Канал 2: команда отправлена, ждём ответ', true],
   ['11:58', 'Канал 1: нет ответа, читаю состояние', true]].forEach((r, i) => {
    const ry = my + 50 + i * 58;
    hline(f, rx + 18, ry, 268);
    const tm = text(f, r[0], rx + 18, 0, { size: 13, color: C.muted });
    const msg = text(f, r[1], rx + 66, 0, { size: 14, bold: r[2], color: r[2] ? C.warn : C.text, w: 214 });
    msg.y = ry + 29 - msg.height / 2;
    tm.y = ry + 29 - tm.height / 2;
  });
}

// Мастер настройки: step 1..4
function wizardCard(f, step, title, build) {
  // сначала считаем высоту по содержимому на временной рамке, потом рисуем по центру
  const cx = 50, w = 700, pad = 18;
  const probe = frame(f.parent, 'tmp', -5000, -5000, 800, 560);
  const h = wizardBody(probe, cx, 0, w, pad, step, title, build) + pad;
  probe.remove();
  const top = Math.round((560 - h) / 2);
  card(f, cx, top, w, h, 'Карточка: мастер');
  wizardBody(f, cx, top, w, pad, step, title, build);
}

function wizardBody(f, cx, top, w, pad, step, title, build) {
  let sx = cx + pad;
  const y0 = top + pad;
  ['Сопряжение', 'Порт', 'Пороги', 'Готово'].forEach((label, i) => {
    const on = i + 1 === step;
    ellipse(f, sx, y0, 28, on ? C.blue : C.hair);
    const n = text(f, String(i + 1), 0, 0, { size: 14, bold: true, color: on ? C.white : C.text });
    n.x = sx + 14 - n.width / 2; n.y = y0 + 14 - n.height / 2;
    const t = text(f, label, sx + 36, 0, { size: 14, bold: on, color: on ? C.blueDark : C.muted });
    t.y = y0 + 14 - t.height / 2;
    sx += 36 + t.width + 24;
  });
  const h2 = text(f, title, cx + pad, y0 + 44, { size: 22, bold: true });
  return build(f, cx + pad, h2.y + h2.height + 16, w - pad * 2);
}

function screenWizardPort(f) {
  wizardCard(f, 2, 'Выберите порт устройства', (p, x, y, w) => {
    [['COM5', 'JDY-31 · Bluetooth', true], ['COM3', 'Стандартный последовательный порт', false]].forEach((r, i) => {
      const ry = y + i * 40;
      hline(p, x, ry, w);
      const a = text(p, r[0], x, 0, { size: 14 });
      a.y = ry + 20 - a.height / 2;
      const b = text(p, r[1], x + 100, 0, { size: 14, color: r[2] ? C.text : C.muted });
      b.y = ry + 20 - b.height / 2;
      if (r[2]) pill(p, x + w, ry + 20, 'найдено', C.greenBg, C.greenText, 'right');
    });
    hline(p, x, y + 80, w);
    const note = text(p, 'Порт появляется после сопряжения модуля в настройках Bluetooth Windows.', x, y + 96, { size: 13, color: C.muted, w });
    const busy = text(p, 'Если модуль занят другим клиентом (телефон или другая программа), отключите его и повторите.', x, note.y + note.height + 8, { size: 13, color: C.muted, w });
    const by = busy.y + busy.height + 16;
    buttonsRight(p, x + w, by, [['Назад', ''], ['Проверить связь', ''], ['Далее', 'p']]);
    return by + 44;
  });
}

function screenWizardThresholds(f) {
  wizardCard(f, 3, 'Пороги уведомлений', (p, x, y, w) => {
    const fw = (w - 16) / 2;
    field(p, x, y, fw, 'Температура ниже, °C', '16', false);
    field(p, x + fw + 16, y, fw, 'Температура выше, °C', '28', false);
    field(p, x, y + 75, fw, 'Влажность выше, %', '70', false);
    field(p, x + fw + 16, y + 75, fw, 'Нет данных более, с', '30', false);
    const note = text(p, 'Свет и угарный газ показываются в единицах АЦП (0–1023).', x, y + 166, { size: 13, color: C.muted, w });
    const by = note.y + note.height + 16;
    buttonsRight(p, x + w, by, [['Назад', ''], ['Далее', 'p']]);
    return by + 44;
  });
}

function stateCard(f, x, y, title, badge, fill, color, body) {
  card(f, x, y, 400, 160, 'Карточка: ' + title);
  text(f, title, x + 18, y + 16, { size: 13, color: C.muted });
  pill(f, x + 18, y + 54, badge, fill, color, 'left');
  text(f, body, x + 18, y + 80, { size: 14, w: 364 });
}

function screenStates(f) {
  text(f, 'Состояния и ошибки', 24, 24, { size: 22, bold: true });
  text(f, 'Дополняют основные экраны по замечаниям дизайн-ревью (#51)', 24, 58, { size: 13, color: C.muted });
  [
    ['История · пустой период', 'Замеров: 0', C.pill, C.pillText, 'За выбранный период данных нет. Выберите другой период.'],
    ['Реле · ожидание ответа', 'Ожидание ответа', C.amberBg, C.amberText, 'Команда отправлена, плата ещё не ответила. Кнопки управления недоступны.'],
    ['Реле · тайм-аут', 'Нет ответа', C.redBg, C.redText, 'Плата не ответила за 3 с. Правило могло примениться: нажмите «Перечитать состояние».'],
    ['Реле · ошибка платы', 'Плата отклонила команду', C.redBg, C.redText, 'Код ошибки: ARG. Проверьте значения порогов и повторите.'],
    ['Подключение · ожидание', 'Ожидание первого пакета DATA', C.amberBg, C.amberText, 'Порт открыт, данных пока нет. Обычно пакет приходит в течение 10 секунд.'],
    ['Подключение · модуль занят', 'Модуль занят', C.redBg, C.redText, 'Отключите второй клиент (телефон или другую программу) и повторите.'],
  ].forEach((it, i) => {
    stateCard(f, 24 + (i % 3) * 416, 96 + Math.floor(i / 3) * 176, it[0], it[1], it[2], it[3], it[4]);
  });
}

// ---------- запуск ----------

async function main() {
  await figma.loadFontAsync({ family: FONT, style: 'Regular' });
  await figma.loadFontAsync({ family: FONT, style: 'Semi Bold' });

  const page = figma.currentPage;
  const screens = [
    ['Главный экран', 0, 0, 1280, 720, screenMain],
    ['История и журнал', 1360, 0, 1280, 720, screenHistory],
    ['Реле и правила', 0, 840, 1280, 720, screenRelays],
    ['Мастер: порт', 1360, 840, 800, 560, screenWizardPort],
    ['Мастер: пороги', 2240, 840, 800, 560, screenWizardThresholds],
    ['Состояния и ошибки', 0, 1680, 1280, 456, screenStates],
  ];
  const frames = screens.map(([name, x, y, w, h, draw]) => {
    const f = frame(page, name, x, y, w, h);
    draw(f);
    return f;
  });
  page.selection = frames;
  figma.viewport.scrollAndZoomIntoView(frames);
  figma.closePlugin('Готово: создано экранов — ' + frames.length);
}

main().catch((e) => {
  figma.notify('Ошибка плагина: ' + e.message, { error: true });
  figma.closePlugin();
});
