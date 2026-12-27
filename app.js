(() => {
'use strict';
// הקישורים תמיד לכתובת הציבורית של היומנים, גם כשהדף נפתח מתצוגה מקדימה
const BASE = 'https://rqbytr-blip.github.io/luach/ics/';
const $ = id => document.getElementById(id), root = document.documentElement;
const calm = matchMedia('(prefers-reduced-motion:reduce)'), sheet = matchMedia('(max-width:719px)');
const byKey = new Map(CITIES.map(c => [c[0], {key: c[0], name: c[1], luach: !!c[2], candles: c[3], note: c[4]}]));
const url = (kind, k) => `${BASE}${kind === 'day' ? 'or-hachaim' : 'shabbat'}-${k}.ics`;
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const say = t => { $('say').textContent = ''; setTimeout(() => $('say').textContent = t, 60); };
const store = { get() { try { return localStorage.getItem('city'); } catch { return null; } }, set(v) { try { localStorage.setItem('city', v); } catch {} } };

/* ---------- מכשיר ---------- */
const ua = navigator.userAgent;
const device = /Android/i.test(ua) ? 'android' : /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1) ? 'ios' : /Macintosh/.test(ua) ? 'mac' : '';
$('droid').hidden = device !== 'android';

/* ---------- עיר ---------- */
const params = new URLSearchParams(location.search);
let city = byKey.get(params.get('city')) || byKey.get(store.get()) || byKey.get('jerusalem');

function paintCity(animate) {
  $('add-day').href = url('day', city.key).replace('https:', 'webcal:');
  $('add-shabbat').href = url('shabbat', city.key).replace('https:', 'webcal:');
  $('add-day').setAttribute('aria-label', `הוספת זמני היום, ${city.name}`);
  $('add-shabbat').setAttribute('aria-label', `הוספת שבת וחגים, ${city.name}`);
  $('source').textContent = city.luach ? 'על בסיס לוח המאור' : 'זמנים מחושבים';
  $('source').classList.toggle('calc', !city.luach);
  $('candle').textContent = `נרות: ${city.candles} דקות לפני השקיעה`;
  $('city').setAttribute('aria-label', `העיר שלי: ${city.name}. החלפת עיר`);
  const notes = $('notes'); notes.replaceChildren();
  if (!city.luach) {
    const p = el('p', '', 'זמנים לא רשמיים. למעשה יש להתייעץ עם רב. '), a = el('a', '', 'איך חושב');
    a.href = '#computed'; p.append(a); notes.append(p);
  }
  if (city.note) notes.append(el('p', '', city.note));
  $('after').replaceChildren(); $('manual').hidden = true;
  $('city').classList.toggle('long', city.name.length > 8);
  swap($('city-name'), city.name, animate);
}
function swap(node, text, animate) { // הטקסט מתחלף מיד, רק הכניסה מונפשת
  if (node.textContent === text) return;
  node.textContent = text;
  if (animate && node.animate) node.animate([{opacity: 0, transform: calm.matches ? 'none' : 'translateY(.5em)'}, {opacity: 1, transform: 'none'}], {duration: 340, easing: 'cubic-bezier(.2,1.4,.4,1)'});
}
function pick(key) {
  city = byKey.get(key); store.set(key);
  if (params.has('city')) { params.set('city', key); history.replaceState(null, '', `?${params}${location.hash}`); }
  paintCity(true); preview(true); say(`נבחרה ${city.name}`);
}

/* ---------- השבוע שמוצג בלוח, מתוך קובצי היומן ---------- */
const utc = s => { s = s.replace(/-/g, ''); return new Date(Date.UTC(+s.slice(0, 4), s.slice(4, 6) - 1, +s.slice(6, 8))); };
const plus = (d, n) => new Date(+d + n * 864e5), iso = d => d.toISOString().slice(0, 10).replace(/-/g, '');
const short = d => `${d.getUTCDate()}.${d.getUTCMonth() + 1}.${d.getUTCFullYear()}`;
const mins = t => { const m = /(\d+):(\d\d)/.exec(t); return m[1] * 60 + +m[2]; };
const DAYS = ['ראשון', 'שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שבת'];
function now() {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Jerusalem', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).formatToParts(new Date()).map(x => [x.type, x.value]));
  return {day: utc(p.year + p.month + p.day), min: +p.hour * 60 + +p.minute};
}
function week(data) {
  const t = now(), first = utc(data.from), last = plus(first, data.days.length - 1);
  const on = d => data.shabbat.filter(x => x[0] === iso(d)), exit = d => on(d).find(x => /^צאת שבת/.test(x[1]));
  let ref = t.day, live = ref >= first && ref <= last;
  if (live && ref.getUTCDay() === 6 && exit(ref) && t.min >= mins(exit(ref)[2])) ref = plus(ref, 1); // אחרי צאת השבת מוצג השבוע הבא
  let sun = plus(ref, -ref.getUTCDay());
  const full = d => d >= first && plus(d, 6) <= last && exit(plus(d, 6));
  if (!full(sun)) { sun = plus(last, -last.getUTCDay()); while (!full(sun)) sun = plus(sun, -7); live = false; }
  const days = DAYS.map((name, i) => {
    const date = plus(sun, i), row = data.days[Math.round((date - first) / 864e5)], list = row[1].split(' ');
    return {i, name, date: short(date), heb: row[0], today: live && +date === +t.day, times: data.slugs.map((slug, n) => {
      if (list[n] === '-') return null;
      const m = mins(list[n]); // חצות הלילה בשעון קיץ חל אחרי 00:00
      return {slug, name: data.labels[n] + (slug === 'tzet' && row[3] ? ' ' + row[3] : ''), t: list[n], min: slug === 'chatzot-layla' && m < 300 ? m + 1440 : m, calc: city.luach && !!(row[2] >> n & 1)};
    }).filter(Boolean)};
  });
  const sat = plus(sun, 6), ev = x => x && {name: x[1], t: x[2], calc: !!x[3]}, title = on(sat).find(x => !x[2] && /^(פרשת|שבת)/.test(x[1]));
  const ahead = data.shabbat.find(x => x[0] > iso(sat) && !x[2] && !/^(פרשת|שבת|ערב)/.test(x[1]));
  const today = days.findIndex(d => d.today);
  return {city, live, days, now: t.min, start: today >= 0 && today < 6 ? today : today === 6 ? 5 : 0,
    tag: live ? 'תצוגה מקדימה' : 'תצוגה מקדימה, תאריך לדוגמה',
    shabbat: {heb: days[6].heb, date: days[6].date, eve: days[5].date, title: title ? title[1] : 'שבת', enter: ev(on(plus(sat, -1)).find(x => /^כניסת שבת/.test(x[1]))), exit: ev(exit(sat)), rt: ev(on(sat).find(x => /^צאת ר"ת/.test(x[1]))), next: ahead && {name: ahead[1], date: short(utc(ahead[0])).replace(/\.\d+$/, '')}}};
}
window.Board.onday = (d, name) => { // כל הזמנים של היום שנבחר בלוח
  $('all-cap').textContent = `${name}, יום ${d.name} · ${d.date}`;
  $('all').replaceChildren(...d.times.map(x => { const li = el('li'), t = el('time'), n = el('span'); window.Board.put(t, x.t); window.Board.label(n, x); li.append(t, n); return li; }));
};
let load = 0;
async function preview(animate) {
  const id = ++load, c = city;
  try {
    const r = await fetch(`preview/${c.key}.json`); if (!r.ok) throw 0;
    const j = await r.json(); if (id !== load) return;
    window.Board.paint(week(j), animate);
  } catch (e) { if (id === load) window.Board.fail(); if (e) console.warn('preview', e); } // ההוספה ממשיכה לעבוד גם בלי התצוגה
}
function arrows(list, choose) { return e => {
  const i = list.indexOf(document.activeElement); if (i < 0) return;
  const step = {ArrowLeft: 1, ArrowDown: 1, ArrowRight: -1, ArrowUp: -1}[e.key]; if (!step) return;
  e.preventDefault(); choose(list[(i + step + list.length) % list.length]);
}; }

/* ---------- בורר ערים ---------- */
const ALIAS = {'tel-aviv': 'תא יפו תל אביב יפו', 'beer-sheva': 'בש באר שבע', 'petah-tikva': 'פת פתח תקוה', 'rishon-lezion': 'ראשלצ ראשון', 'modiin': 'מודיעין מכבים רעות', 'modiin-illit': 'קרית ספר', 'beitar-illit': 'ביתר', 'bnei-brak': 'בב בני ברק', 'beit-shemesh': 'רמת בית שמש'};
const norm = s => s.toLowerCase().normalize('NFKD').replace(/[\u0591-\u05c7]/g, '').replace(/[^א-תa-z0-9]/g, '')
  .replace(/[ךםןףץ]/g, c => ({'ך': 'כ', 'ם': 'מ', 'ן': 'נ', 'ף': 'פ', 'ץ': 'צ'})[c]).replace(/וו/g, 'ו').replace(/יי/g, 'י');
const index = [...byKey.values()].map(c => ({c, words: [c.name, c.key, ...(ALIAS[c.key] || '').split(' '), ALIAS[c.key] || ''].map(norm).filter(Boolean)}));
const dlg = $('picker'), q = $('q'), box = $('cities'); let active = null;
function setActive(o, scroll = true) { active?.classList.remove('on'); active = o || null; if (o) { o.classList.add('on'); q.setAttribute('aria-activedescendant', o.id); if (scroll) o.scrollIntoView({block: 'nearest'}); } else q.removeAttribute('aria-activedescendant'); }
function list() {
  const n = norm(q.value);
  const hit = index.map(x => ({...x, r: !n ? 1 : x.words.includes(n) ? 0 : x.words[0].startsWith(n) ? 1 : x.words.some(w => w.startsWith(n)) ? 2 : n.length > 1 && x.words.some(w => w.includes(n)) ? 3 : 9})).filter(x => x.r < 9).sort((a, b) => a.r - b.r).map(x => x.c);
  box.replaceChildren(...[['על בסיס לוח המאור', hit.filter(c => c.luach)], ['זמנים מחושבים', hit.filter(c => !c.luach)]].filter(g => g[1].length).map(([t, cs], i) => {
    const g = el('div', 'group'), h = el('p', '', t); h.id = `g${i}`; g.setAttribute('role', 'group'); g.setAttribute('aria-labelledby', h.id);
    const opts = el('div', 'opts'); opts.setAttribute('role', 'presentation');
    opts.append(...cs.map(c => { const o = el('div', 'opt', c.name); o.id = `c-${c.key}`; o.dataset.key = c.key; o.setAttribute('role', 'option'); o.setAttribute('aria-selected', c === city); return o; }));
    g.append(h, opts); return g;
  }));
  $('none').hidden = !!hit.length; $('none').textContent = hit.length ? '' : `לא מצאנו את "${q.value.trim()}". אפשר לבחור עיר קרובה מתוך 30 הערים.`;
  setActive(n ? document.getElementById(`c-${hit[0]?.key}`) : box.querySelector('[aria-selected=true]'));
}
function place() {
  if (sheet.matches) { dlg.style.cssText = ''; return; }
  const r = $('city').parentElement.getBoundingClientRect(), low = r.top + $('city').offsetHeight + 10, h = Math.min(520, innerHeight - 32, Math.max(360, innerHeight - low - 16));
  dlg.style.cssText = `width:${Math.max(380, Math.min(r.width, 480))}px;height:${h}px;right:${document.documentElement.clientWidth - r.right}px;top:${Math.max(16, Math.min(low, innerHeight - h - 16))}px`;
}
$('city').setAttribute('role', 'button'); $('city').setAttribute('aria-haspopup', 'dialog');
function openPicker(e) {
  e.preventDefault(); q.value = ''; dlg.showModal(); place(); list();
  if (matchMedia('(pointer:coarse)').matches) $('picker-t').focus({preventScroll: true}); else q.focus();
  box.scrollTop = 0; active?.scrollIntoView({block: 'nearest'});
}
$('city').addEventListener('click', openPicker);
$('city').addEventListener('keydown', e => { if (e.key === ' ') openPicker(e); });
function shut() {
  if (!dlg.open || dlg.dataset.out) return;
  if (calm.matches) return dlg.close();
  dlg.dataset.out = 1; setTimeout(() => { delete dlg.dataset.out; dlg.close(); }, 170);
}
$('picker-x').addEventListener('click', shut);
dlg.addEventListener('cancel', e => { e.preventDefault(); shut(); });
dlg.addEventListener('click', e => {
  if (e.target === dlg) { const r = dlg.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) shut(); return; }
  const o = e.target.closest('.opt'); if (o) { shut(); pick(o.dataset.key); }
});
q.addEventListener('input', list);
q.addEventListener('keydown', e => {
  const all = [...box.querySelectorAll('.opt')], i = all.indexOf(active);
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (all.length) setActive(all[(i + (e.key === 'ArrowDown' ? 1 : -1) + all.length) % all.length]); }
  else if (e.key === 'Enter') { e.preventDefault(); if (active) { shut(); pick(active.dataset.key); } }
});
addEventListener('resize', () => dlg.open && place());
const vv = window.visualViewport;
function fit() { // מקלדת פתוחה בטלפון: המגירה ממלאת בדיוק את האזור שנשאר גלוי
  const kb = dlg.open && sheet.matches && vv.scale < 1.05 && vv.height < innerHeight - 120;
  dlg.classList.toggle('kb', kb);
  if (kb) { dlg.style.setProperty('--vt', vv.offsetTop + 'px'); dlg.style.setProperty('--vh', vv.height + 'px'); }
}
if (vv) for (const e of ['resize', 'scroll']) vv.addEventListener(e, fit);
dlg.addEventListener('close', () => dlg.classList.remove('kb'));

/* ---------- הוספה והעתקה ---------- */
const added = new Set();
for (const kind of ['day', 'shabbat']) $(`add-${kind}`).addEventListener('click', () => {
  added.add(kind); const other = kind === 'day' ? 'shabbat' : 'day', box = $('after');
  setTimeout(() => {
    const text = device === 'android' ? 'אם נשאלתם באיזו אפליקציה לפתוח, בחרו ICSx⁵.' : device === 'ios' ? 'אשרו את המינוי ביומן: "חיפוש", ואז ✓. לסנכרון בין המכשירים בחרו בחשבון iCloud.' : 'אשרו את המינוי ביומן. לסנכרון בין המכשירים בחרו iCloud.';
    box.replaceChildren(el('b', '', text), ...(added.has(other) ? [] : [el('span', '', ` אחר כך חזרו לכאן והוסיפו גם את ${other === 'day' ? 'זמני היום' : 'שבת וחגים'}.`)]));
  }, 350);
});
document.querySelectorAll('.copy').forEach(b => { b.hidden = false; b.addEventListener('click', async () => {
  const link = url(b.dataset.copy, city.key); let ok = false;
  try { await navigator.clipboard.writeText(link); ok = true; } catch {}
  if (ok) { $('manual').hidden = true; b.textContent = 'הקישור הועתק'; b.classList.add('ok'); say('הקישור הועתק'); clearTimeout(b.t); b.t = setTimeout(() => { b.textContent = 'העתקת קישור'; b.classList.remove('ok'); }, 2200); }
  else { $('manual').hidden = false; $('manual-url').value = link; $('manual-url').focus(); $('manual-url').select(); }
}); });
document.addEventListener('pointerdown', e => { const p = e.target.closest('.press'); if (!p) return; const r = p.getBoundingClientRect(); p.style.setProperty('--x', e.clientX - r.left + 'px'); p.style.setProperty('--y', e.clientY - r.top + 'px'); }, {passive: true});
document.addEventListener('touchstart', () => {}, {passive: true}); // מפעיל :active ב-Safari

/* ---------- עזרה לפי מכשיר וקישורים ישירים ---------- */
const devs = [...$('dev').querySelectorAll('button')];
let dev = device || 'ios';
function setDev(d, focus) {
  dev = d; devs.forEach(b => { const on = b.dataset.dev === d; b.setAttribute('aria-checked', on); b.tabIndex = on ? 0 : -1; if (on && focus) b.focus(); });
  document.querySelectorAll('#help [data-for]').forEach(e => e.hidden = !e.dataset.for.split(' ').includes(d));
}
$('dev').hidden = false;
$('dev').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { setDev(b.dataset.dev); if (b.dataset.dev === 'android') $('android').open = true; } });
$('dev').addEventListener('keydown', arrows(devs, b => setDev(b.dataset.dev, true)));
setDev(dev); if (dev === 'android') $('android').open = true;
function jump(smooth) {
  let t; try { t = document.getElementById(decodeURIComponent(location.hash.slice(1))); } catch {} if (!t) return;
  const d = t.closest('details');
  if (d) {
    const f = d.dataset.for?.split(' '); if (f && !f.includes(dev)) setDev(f[0]);
    d.open = true; d.classList.remove('hit'); void d.offsetWidth; d.classList.add('hit');
  }
  t.scrollIntoView({behavior: smooth && !calm.matches ? 'smooth' : 'auto', block: 'start'});
}
addEventListener('hashchange', () => jump(false));
document.addEventListener('click', e => { const a = e.target.closest('a[href^="#"]'); if (!a || a.id === 'city' || e.defaultPrevented) return; e.preventDefault(); if (location.hash !== a.hash) history.pushState(null, '', a.hash); jump(true); const s = $(a.hash.slice(1))?.querySelector('summary'); s?.focus({preventScroll: true}); });
addEventListener('popstate', () => jump(false));

if (location.hash !== '#all-cities') $('all-cities').open = false;
let moved = false; for (const e of ['wheel', 'touchmove', 'keydown']) addEventListener(e, () => moved = true, {once: true, passive: true});
paintCity(false); preview(false).then(() => { if (location.hash && !moved) jump(false); }); // השעות שנטענו דוחפות את ההמשך
if (location.hash) { jump(false); document.fonts?.ready.then(() => jump(false)); }
root.classList.add('ready');
})();
