/* הלוח שבפתיחה: ציר של יום אחד שאפשר לגרור, ומעבר לשבת שיוצא מתוך הסמן */
(() => {
'use strict';
const $ = id => document.getElementById(id), calm = matchMedia('(prefers-reduced-motion:reduce)');
const el = (t, c, x) => { const e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; };
const board = $('board'), line = $('line'), gold = $('gold'), faces = {day: $('f-day'), shabbat: $('f-shabbat')};
const radios = [...$('modes').querySelectorAll('button')];
const SPRING = 'cubic-bezier(.2,1.4,.4,1)', OUT = 'cubic-bezier(.2,.8,.2,1)';
let m = null, mode = 'day', day = 0, slug = 'netz', running = [], handle;

function put(node, t) { node.replaceChildren(t.replace(/[¼½¾]/, '')); const q = /[¼½¾]/.exec(t); if (q) node.append(el('sup', '', q[0])); }
function label(node, x) { const g = /^(.*?) (\(.*\))$/.exec(x.name); node.replaceChildren(g ? g[1] : x.name); if (g) node.append(' ', el('small', '', g[2])); if (x.calc) node.append(' ', el('small', '', 'מחושב')); }
const cur = () => m.days[day].times, sel = () => cur().find(x => x.slug === slug) || cur().find(x => x.slug === 'netz');
const A = 4 * 60, B = 25 * 60, pos = min => (min - A) / (B - A) * 100; // הציר נמתח מ-4:00 עד 1:00

/* ---------- ציירת היום ---------- */
function drawLine() {
  const t = Object.fromEntries(cur().map(x => [x.slug, x.min]));
  const seg = (c, a, b) => { const s = el('i', c); s.style.right = pos(a) + '%'; s.style.width = pos(b) - pos(a) + '%'; return s; };
  const track = el('div', 'track');
  track.append(seg('dawn', t.alot, t.netz), seg('sun', t.netz, t.shkia), seg('dusk', t.shkia, t.tzet), ...cur().map(x => { const k = el('u'); k.style.right = pos(x.min) + '%'; return k; }));
  handle = el('span', 'handle'); line.replaceChildren(track, handle);
}
function show(bump) {
  const x = sel(), d = m.days[day]; slug = x.slug;
  label($('big-name'), x); put($('big-time'), x.t);
  board.style.setProperty('--p', pos(x.min) / 100);
  const i = cur().indexOf(x); line.setAttribute('aria-valuemax', cur().length - 1); line.setAttribute('aria-valuenow', i); line.setAttribute('aria-valuetext', `${x.name}, ${x.t}`);
  $('trio').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b.dataset.slug === slug));
  if (bump && !calm.matches) $('big-time').animate([{transform: 'translateY(.05em) scale(.985)'}, {transform: 'none'}], {duration: 260, easing: SPRING});
}
function drawDay() {
  const d = m.days[day];
  $('d-date').textContent = `${d.today ? 'היום, ' : ''}יום ${d.name}, ${d.heb} · ${d.date}`; $('d-tag').textContent = m.tag;
  drawLine();
  $('trio').replaceChildren(...['shma-gra', 'shkia', 'tzet'].map(s => {
    const x = cur().find(y => y.slug === s), li = el('li'), b = el('button', 'press'), n = el('span'), t = el('time');
    b.type = 'button'; b.dataset.slug = s; label(n, x); put(t, x.t); b.append(n, t); b.onclick = () => { slug = s; show(true); }; li.append(b); return li;
  }));
  show(false); drawWeek(); window.Board.onday?.(d, m.city.name);
}
function drawWeek() {
  [...$('week').children].forEach((b, i) => b.setAttribute('aria-pressed', mode === 'shabbat' ? i === 6 : i === day));
}
function fit(node, max, room) { node.classList.remove('two'); node.style.fontSize = '100px'; const w = node.scrollWidth, two = node.textContent.length > 11; node.style.fontSize = `${two ? Math.min(max * .62, room / w * 170) : Math.min(max, room / w * 100)}px`; node.classList.toggle('two', two); }
function drawShabbat() {
  const s = m.shabbat, p = /^פרשת (.*)$/.exec(s.title);
  $('s-date').textContent = `שבת, ${s.heb} · ${s.date}`; $('s-tag').textContent = m.tag;
  $('s-pre').textContent = p ? 'פרשת' : ''; $('s-title').textContent = p ? p[1] : s.title;
  label($('s-enter-name'), s.enter || {name: 'כניסת שבת'}); put($('s-enter'), s.enter ? s.enter.t : '');
  $('s-trio').replaceChildren(...[s.exit, s.rt, s.next && {name: s.next.name, t: s.next.date}].filter(Boolean).map(x => { const li = el('li'), b = el('div'), n = el('span'), t = el('time'); label(n, x); put(t, x.t); b.append(n, t); li.append(b); return li; }));
}
const refit = () => { if (m && !faces.shabbat.hidden) { const w = faces.shabbat.clientWidth; if (w) fit($('s-title'), Math.min(w * .3, innerWidth >= 900 ? 200 : innerHeight <= 640 ? 68 : 124), w - 4); } };
addEventListener('resize', refit); document.fonts?.ready.then(refit);

/* ---------- חול / שבת ---------- */
function setMode(to, focus) {
  if (!m || to === mode) return;
  const back = mode; mode = to; running.forEach(a => a.cancel()); running = [];
  document.documentElement.dataset.mode = to;
  radios.forEach(b => { const on = b.dataset.mode === to; b.setAttribute('aria-checked', on); b.tabIndex = on ? 0 : -1; if (on && focus) b.focus(); });
  drawWeek();
  for (const k in faces) { faces[k].hidden = false; faces[k].inert = k !== to; faces[k].classList.toggle('off', k !== to); }
  refit();
  const go = (n, k, o) => { const a = n.animate(k, {fill: 'backwards', ...o}); running.push(a); return a; };
  if (calm.matches) { go(faces[to], [{opacity: 0}, {opacity: 1}], {duration: 200}); return; }
  const R = board.getBoundingClientRect(), L = line.getBoundingClientRect(), p = +getComputedStyle(board).getPropertyValue('--p');
  const x = L.right - p * L.width - R.left, y = L.top + L.height / 2 - R.top, far = Math.hypot(Math.max(x, R.width - x), Math.max(y, R.height - y));
  const c = r => `circle(${r}px at ${x}px ${y}px)`, shut = `inset(0 ${p * 100 - 1}% 0 ${99 - p * 100}% round 40px)`, open = 'inset(-20px -20px -20px -20px round 0px)';
  const rise = (face, wait) => [...face.children].filter(n => n !== line).forEach((n, i) => go(n, [{opacity: 0, transform: 'translateY(22px) scale(.97)'}, {opacity: 1, transform: 'none'}], {duration: 440, delay: wait + i * 45, easing: SPRING}));
  go(board, [{transform: 'scale(1)'}, {transform: 'scale(.982)', offset: .25}, {transform: 'scale(1)'}], {duration: 520, easing: 'ease-out'});
  if (to === 'shabbat') { // הציר נסגר אל הסמן, הסמן מתמלא בזהב
    [...faces.day.children].filter(n => n !== line).forEach(n => go(n, [{opacity: 1}, {opacity: 0}], {duration: 150, fill: 'both'}));
    go(line, [{clipPath: open, opacity: 1}, {clipPath: shut, opacity: 1}], {duration: 210, easing: 'cubic-bezier(.5,0,.8,.4)', fill: 'both'});
    go(gold, [{clipPath: c(6)}, {clipPath: c(far + 10)}], {duration: 460, delay: 170, easing: 'cubic-bezier(.45,0,.15,1)', fill: 'backwards'});
    rise(faces.shabbat, 330);
  } else { // הזהב חוזר אל הסמן והציר נפתח ממנו
    go(faces.shabbat, [{opacity: 1}, {opacity: 0}], {duration: 130, fill: 'both'});
    go(gold, [{clipPath: c(far + 10), opacity: 1}, {clipPath: c(6), opacity: 1}], {duration: 380, easing: 'cubic-bezier(.5,0,.2,1)'});
    go(line, [{clipPath: shut}, {clipPath: open}], {duration: 380, delay: 290, easing: OUT});
    rise(faces.day, 250);
  }
  Promise.allSettled(running.map(a => a.finished)).then(r => { if (mode === to && r.every(q => q.status === 'fulfilled')) { running.forEach(a => a.cancel()); running = []; } });
}
$('modes').addEventListener('click', e => { const b = e.target.closest('button'); if (b) setMode(b.dataset.mode); });
$('modes').addEventListener('keydown', e => { if (/^Arrow/.test(e.key)) { e.preventDefault(); setMode(mode === 'day' ? 'shabbat' : 'day', true); } });

/* ---------- מגע בציר ---------- */
line.setAttribute('role', 'slider'); line.tabIndex = 0; line.setAttribute('aria-label', 'זמני היום'); line.setAttribute('aria-valuemin', 0);
function near(e) { const r = line.getBoundingClientRect(), min = A + (r.right - e.clientX) / r.width * (B - A); const x = cur().reduce((a, b) => Math.abs(b.min - min) < Math.abs(a.min - min) ? b : a); if (x.slug !== slug) { slug = x.slug; show(true); navigator.vibrate?.(6); } }
line.addEventListener('pointerdown', e => { line.setPointerCapture(e.pointerId); line.classList.add('held'); near(e); });
line.addEventListener('pointermove', e => { if (line.classList.contains('held')) near(e); });
for (const k of ['pointerup', 'pointercancel']) line.addEventListener(k, () => line.classList.remove('held'));
line.addEventListener('keydown', e => { const i = cur().indexOf(sel()), n = {ArrowLeft: i + 1, ArrowDown: i - 1, ArrowRight: i - 1, ArrowUp: i + 1, Home: 0, End: cur().length - 1}[e.key]; if (n == null) return; e.preventDefault(); slug = cur()[Math.max(0, Math.min(cur().length - 1, n))].slug; show(true); });

window.Board = {put, label,
  paint(model, animate) {
    const first = !m; m = model;
    if (first) {
      day = m.start; const t = m.days[day];
      if (t.today) slug = (t.times.find(x => ['netz', 'shma-gra', 'chatzot', 'shkia', 'tzet'].includes(x.slug) && x.min > m.now) || {slug: 'netz'}).slug;
      $('week').append(...m.days.map(d => { const b = el('button', 'press'); b.type = 'button'; b.setAttribute('aria-label', d.i === 6 ? 'שבת' : `יום ${d.name}`); b.append(el('span', 'full', d.name), el('span', 'letter', 'אבגדהוש'[d.i])); b.onclick = () => { if (d.i === 6) return setMode('shabbat'); day = d.i; drawDay(); if (mode !== 'day') setMode('day'); else show(true); }; return b; }));
    }
    $('modes').hidden = $('week').hidden = line.hidden = false; $('fail').hidden = true; board.classList.remove('failed');
    for (const k in faces) { faces[k].hidden = false; faces[k].inert = k !== mode; faces[k].classList.toggle('off', k !== mode); }
    drawDay(); drawShabbat(); refit();
    // רמז אחד לגרירה: הסמן זז מעט הצידה וחוזר
    if (first && !calm.matches) setTimeout(() => { if (mode === 'day' && !line.classList.contains('held')) handle.animate([{translate: '0'}, {translate: '-14px'}, {translate: '9px'}, {translate: '0'}], {duration: 1100, easing: 'ease-in-out'}); }, 1100);
    if (animate) faces[mode].querySelectorAll('time,b,.cap').forEach((n, i) => n.animate(calm.matches ? [{opacity: 0}, {opacity: 1}] : [{opacity: 0, transform: 'translateY(.35em)'}, {opacity: 1, transform: 'none'}], {duration: 380, delay: calm.matches ? 0 : i * 45, easing: SPRING, fill: 'backwards'}));
  },
  _title(t) { m.shabbat.title = t; drawShabbat(); refit(); }, // לבדיקות: כל שמות השבתות
  fail() { board.classList.add('failed'); $('modes').hidden = $('week').hidden = true; faces.day.hidden = faces.shabbat.hidden = true; $('fail').hidden = false; }
};
})();
