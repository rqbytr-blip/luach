#!/usr/bin/env python3
"""לוח המאור (ישיבת אור החיים) -> שני יומני iCalendar לכל עיר (זמני היום; שבת וחגים). ספרייה סטנדרטית בלבד.

  python3 maor_ics.py                 איסוף ימים חסרים לשנה קדימה + הפקה
  python3 maor_ics.py --refresh       איסוף מחדש של כל הטווח + הפקה
  python3 maor_ics.py --build-only    הפקה מהנתונים השמורים
"""
import argparse, html, json, re, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
DATA, OUT = ROOT / "data", ROOT / "ics"
BASE = "https://maor.orhachaim.org/"
TALLIT_PAGE = BASE + "%D7%90%D7%95%D7%A8-%D7%94%D7%97%D7%99%D7%99%D7%9D/"  # עמוד "אור החיים", שבו מתפרסם גם זמן טלית ותפילין
TALLIT = "זמן טלית ותפילין"
CITIES = {  # ערכי cal_city מתוך בורר הערים באתר
    "jerusalem": ("IL-Jerusalem", "ירושלים"),
    "tel-aviv": ("IL-Tel Aviv", "תל אביב"),
    "haifa": ("IL-Haifa", "חיפה"),
    "beer-sheva": ("IL-Be'er Sheva", "באר שבע"),
}
TZ = "Asia/Jerusalem"
# שבתות שבהן הכיתוב במקור חריג. הכותרת נשארת כבמקור; ההערה נוספת לתיאור בלבד.
PARASHA_NOTES = {
    "2027-05-22": "הכיתוב במקור מחליף את שם הפרשה. לפי רצף הפרשות זו שבת פרשת בהר.",
    "2027-06-12": "הכיתוב במקור מחליף את שם הפרשה. התאריך הוא ז׳ בסיוון, ולפי רצף הפרשות בארץ ישראל זו שבת פרשת נשא.",
    "2027-09-04": "הכיתוב במקור מחליף את שם הפרשה. לפי רצף הפרשות זו שבת פרשת שופטים.",
    "2027-10-02": "לפי התאריך העברי בעמוד המקור, שבת זו היא א׳ בתשרי, ראש השנה עצמו.",
    "2027-10-16": "לפי התאריך העברי בעמוד המקור, שבת זו היא ט״ו בתשרי, חג הסוכות עצמו.",
    "2027-10-23": "לפי התאריך העברי בעמוד המקור, שבת זו היא כ״ב בתשרי, שמיני עצרת ושמחת תורה.",
}


def url_for(d, code, page=BASE):
    return f"{page}?cal_day={d.day}&cal_month={d.month}&cal_year={d.year}&cal_city={quote(code)}"


def clean(s):
    s = html.unescape(html.unescape(re.sub(r"<[^>]+>", "", s)))
    return re.sub(r"\s+", " ", s).strip()


def pairs(pattern, text):
    return [[clean(a), clean(b)] for a, b in re.findall(pattern, text, re.S)]


def parse(text, d, code):
    """מחלץ את הזמנים; זורק ValueError אם העמוד אינו של העיר והתאריך שהתבקשו."""
    titles = set(re.findall(r'or-hachiem-times-date">\s*(.*?)\s*/\s*(\d{4}-\d\d-\d\d)\s*<', text))
    if {t[1] for t in titles} != {d.isoformat()}:
        raise ValueError(f"תאריך בעמוד: {titles}")
    selected = set(re.findall(r"<button type=\"button\" name=\"([^>]*?)\"\s*class='selected'", text))
    active = {html.unescape(c) for c in re.findall(
        r'orh-city-btn active"\s*href="[^"]*"\s*data-city="([^"]*)"', text)}
    if selected != {code} or active != {code}:
        raise ValueError(f"עיר בעמוד: {selected} {active}")
    body = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    rec = {
        "date": d.isoformat(), "city": code, "hebrew": clean(next(iter(titles))[0]),
        "daily": pairs(r'or_hachiem-times-title[^>]*>(.*?)</span>\s*<span class="or_hachiem-times-time[^>]*>(.*?)</span>', body),
        "weekly": pairs(r'<span class="shabbot-times-desc">(.*?)</span>\s*<span class="shabbot-times-time">(.*?)</span>', body),
        "shabbat": pairs(r'<td class="shabbot-times-desc">(.*?)</td>\s*<td class="shabbot-times-time">(.*?)</td>', body),
        "parasha": [clean(p) for p in re.findall(r'<div class="orh-parasha">(.*?)</div>', body, re.S)],
        "fetched": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
    }
    if not rec["daily"]:
        raise ValueError("אין זמני יום בעמוד")
    return rec


def load(name):
    recs, f = {}, DATA / f"{name}.jsonl"
    if f.exists():
        for line in f.read_text("utf-8").splitlines():
            try:
                r = json.loads(line)
                recs[r["date"]] = r  # הרשומה האחרונה קובעת
            except ValueError:
                pass  # שורה קטועה מהרצה שנעצרה
    return recs


def get(d, code, page=BASE):
    err = None
    for n in range(4):
        try:
            req = urllib.request.Request(url_for(d, code, page), headers={"User-Agent": "Mozilla/5.0 (calendar export)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return parse(r.read().decode("utf-8"), d, code)
        except Exception as e:
            err = e
            time.sleep(5 * 2 ** n)
    raise err


def collect_tallit(key, days, workers, refresh):
    """הזמן אחיד לכל בלוק שבועי: נבדקים היום הראשון והאחרון בבלוק, וכל בלוק מאומת מול העמוד הראשי."""
    code, main = CITIES[key][0], load(key)
    have = {} if refresh else load(f"{key}-tallit")
    blocks, prev = [], None
    for iso in (d.isoformat() for d in days):
        if iso in have or iso not in main:
            prev = None; continue
        sig = (main[iso]["weekly"], main[iso]["shabbat"])
        if sig == prev:
            blocks[-1].append(iso)
        else:
            blocks.append([iso])
        prev = sig

    def one(block):
        def value(iso):
            r = get(date.fromisoformat(iso), code, TALLIT_PAGE)
            rows = r["weekly"] + r["shabbat"]
            if [x for x in rows if x[0] != TALLIT] != main[iso]["weekly"] + main[iso]["shabbat"] or r["daily"] != main[iso]["daily"]:
                raise ValueError(f"{iso}: שני העמודים אינם תואמים")
            return dict(rows).get(TALLIT)
        try:
            vals = {i: value(i) for i in {block[0], block[-1]}}
            if len(set(vals.values())) > 1:
                vals = {i: value(i) for i in block}
            return [{"date": i, "tallit": vals.get(i, vals[block[0]])} for i in block], None
        except Exception as e:
            return [], f"{block[0]}..{block[-1]}: {e}"
    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(one, blocks))
    with open(DATA / f"{key}-tallit.jsonl", "a", encoding="utf-8") as f:
        for recs, _ in res:
            f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in recs)
    print(f"{key} טלית ותפילין: {len(blocks)} בלוקים", *[e for _, e in res if e], flush=True)


def collect(key, days, workers, refresh):
    code = CITIES[key][0]
    have = {} if refresh else load(key)
    todo = [d for d in days if d.isoformat() not in have]
    failed, lock = [], threading.Lock()
    DATA.mkdir(exist_ok=True)
    with open(DATA / f"{key}.jsonl", "a", encoding="utf-8") as f:
        def one(d):
            try:
                rec = get(d, code)
                with lock:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
            except Exception as e:
                with lock:
                    failed.append((d.isoformat(), str(e)))
        with ThreadPoolExecutor(workers) as ex:
            list(ex.map(one, todo))
    print(f"{key}: נאספו {len(todo) - len(failed)}/{len(todo)}, נכשלו {len(failed)}", *failed, flush=True)


# ---------- iCalendar ----------
def esc(s):
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line):
    out, cur, size, limit = [], "", 0, 75
    for ch in line:
        n = len(ch.encode())
        if size + n > limit:
            out.append(cur); cur, size, limit = "", 0, 74
        cur += ch; size += n
    return "\r\n ".join(out + [cur])


VTZ = """BEGIN:VTIMEZONE
TZID:Asia/Jerusalem
BEGIN:STANDARD
DTSTART:20131027T020000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
TZOFFSETFROM:+0300
TZOFFSETTO:+0200
TZNAME:IST
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:20130329T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=FR;BYMONTHDAY=23,24,25,26,27,28,29
TZOFFSETFROM:+0200
TZOFFSETTO:+0300
TZNAME:IDT
END:DAYLIGHT
END:VTIMEZONE""".split("\n")


def event(uid, stamp, start, summary, desc, url):
    return ["BEGIN:VEVENT", f"UID:{uid}@maor-orhachaim.ics", f"DTSTAMP:{stamp}", *start,
            f"SUMMARY:{esc(summary)}", f"DESCRIPTION:{esc(desc)}", f"URL:{url}",
            "TRANSP:TRANSPARENT", "END:VEVENT"]


def allday(d):
    return [f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{d + timedelta(1):%Y%m%d}"]


def write(name, title, events, tz, color):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//maor-ics//Luach HaMaor//HE", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{esc(title)}", f"X-WR-TIMEZONE:{TZ}",
             f"X-APPLE-CALENDAR-COLOR:{color}",
             "REFRESH-INTERVAL;VALUE=DURATION:P1D", "X-PUBLISHED-TTL:P1D"]
    lines += (VTZ if tz else []) + [l for e in events for l in e] + ["END:VCALENDAR"]
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_bytes(("\r\n".join(map(fold, lines)) + "\r\n").encode("utf-8"))
    print(f"ics/{name}: {len(events)} אירועים")


FRAC = {"": 0, "¼": 15, "½": 30, "¾": 45}


def clock(s):
    m = re.fullmatch(r"(\d{1,2}):(\d\d)([¼½¾]?)", s)
    return m and (int(m[1]), int(m[2]), FRAC[m[3]])


def minutes(s):
    m = re.match(r"(\d{1,2}):(\d\d)", s)
    return int(m[1]) * 60 + int(m[2])


def clock_shift(rec):
    """הזמנים השבועיים מתחלפים בבת אחת, ולכן ביום של מעבר שעון הם נקובים עדיין (או כבר) בשעון חורף.
    מחזיר את ההפרש בדקות שיש להוסיף כדי להציב את אותו רגע בשעון של אותו יום."""
    noon, z = dict(rec["weekly"]).get("חצות היום והלילה"), dict(rec["daily"])
    if not noon:
        return 0
    mid = (minutes(z["הנץ החמה"]) + minutes(z["שקיעה"])) / 2
    diff = mid - minutes(noon)
    return 0 if abs(diff) < 30 else 60 if diff > 0 else -60


def span(text):
    """'5:36-37' -> (דקות התחלה, דקות סיום); 'H:MM-MM' שבו הסיום יכול לחצות שעה או לרדת."""
    m = re.fullmatch(r"(\d{1,2}):(\d\d)-(\d\d)", text)
    if not m:
        return None
    a = int(m[1]) * 60 + int(m[2])
    b = min((h * 60 + int(m[3]) for h in range(int(m[1]) - 1, int(m[1]) + 2)), key=lambda x: abs(x - a))
    return min(a, b), max(a, b)


SLUGS = {"הנץ החמה": "netz", "שקיעה": "shkia", "עלות השחר": "alot", "צאת הכוכבים": "tzet",
         'סו"ז ק"ש מג"א': "shma-mga", 'סו"ז ק"ש גר"א': "shma-gra", "סוף זמן תפילה": "tefila", TALLIT: "tallit",
         "מנחה גדולה": "mincha-gedola", "מנחה קטנה": "mincha-ktana", "פלג המנחה": "plag", "חצות היום והלילה": "chatzot"}
LRM = "\u200e"  # שומר על סדר נכון של "6:36½" בתוך שורה עברית


def at(d, secs):
    t = datetime(d.year, d.month, d.day) + timedelta(seconds=secs)
    return f";TZID={TZ}:{t:%Y%m%dT%H%M%S}"


# ---------- חגים וצומות: נקבעים מהתאריך העברי שהלוח מפרסם לכל יום (לפי מנהג ארץ ישראל) ----------
MONTHS = {"תשרי": 7, "חשון": 8, "כסלו": 9, "טבת": 10, "שבט": 11, "אדר א": 12, "אדר": 13, "אדר ב": 13,
          "ניסן": 1, "אייר": 2, "סיון": 3, "תמוז": 4, "אב": 5, "אלול": 6}
MONTH_NAMES = {7: "תשרי", 8: "חשוון", 9: "כסלו", 10: "טבת", 11: "שבט", 1: "ניסן", 2: "אייר", 3: "סיוון",
               4: "תמוז", 5: "אב", 6: "אלול"}
GEM = dict(zip("אבגדהוזחטיכל", (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 20, 30)))
HEB = "אבגדהוזח"


def hebrew_day(text):
    """'ט״ז בַּאֲדָר ב׳ תשפ״ז' -> (13, 16, 'אדר ב')"""
    w = re.sub(r"[\u0591-\u05c7׳״'\"]", "", text).split()
    name = " ".join(w[1:-1])[1:].replace("וו", "ו").replace("מרחשון", "חשון")
    return MONTHS[name], sum(GEM[c] for c in w[0]), name


FIXED = {
    (7, 1): ("rosh-hashana-1", "ראש השנה א׳"), (7, 2): ("rosh-hashana-2", "ראש השנה ב׳"),
    (7, 9): ("erev-kippur", "ערב יום הכיפורים"), (7, 10): ("kippur", "יום הכיפורים"),
    (7, 14): ("erev-sukkot", "ערב סוכות"), (7, 15): ("sukkot", "סוכות"),
    **{(7, 15 + i): (f"sukkot-chm-{i}", f"חול המועד סוכות {HEB[i - 1]}׳") for i in range(1, 6)},
    (7, 21): ("hoshana-raba", "הושענא רבה"), (7, 22): ("shmini-atzeret", "שמיני עצרת ושמחת תורה"),
    (11, 15): ("tu-bishvat", "ט״ו בשבט"),
    (12, 14): ("purim-katan", "פורים קטן"), (12, 15): ("shushan-purim-katan", "שושן פורים קטן"),
    (13, 14): ("purim", "פורים"), (13, 15): ("shushan-purim", "שושן פורים"),
    (1, 14): ("erev-pesach", "ערב פסח"), (1, 15): ("pesach", "פסח"),
    **{(1, 15 + i): (f"pesach-chm-{i}", f"חול המועד פסח {HEB[i - 1]}׳") for i in range(1, 6)},
    (1, 21): ("pesach-7", "שביעי של פסח"), (2, 14): ("pesach-sheni", "פסח שני"), (2, 18): ("lag-baomer", "ל״ג בעומר"),
    (3, 5): ("erev-shavuot", "ערב שבועות"), (3, 6): ("shavuot", "שבועות"),
    (5, 15): ("tu-beav", "ט״ו באב"), (6, 29): ("erev-rosh-hashana", "ערב ראש השנה"),
}
FASTS = {(7, 3): ("gedalia", "צום גדליה"), (10, 10): ("tevet", "צום עשרה בטבת"), (13, 13): ("esther", "תענית אסתר"),
         (4, 17): ("tamuz", "צום י״ז בתמוז"), (5, 9): ("av", "תשעה באב")}


def holidays(d, recs, key):
    """[(slug, כותרת)] לאירועי יום שלם, ו-(slug, שם) של צום שחל בפועל ביום זה או None."""
    heb = lambda x: hebrew_day(recs[x.isoformat()]["hebrew"]) if x.isoformat() in recs else None
    month, day, name = heb(d)
    out, fast = [], None
    if (month, day) in FIXED:
        slug, title = FIXED[month, day]
        if key == "jerusalem" and slug == "shushan-purim":
            title = "שושן פורים (פורים בירושלים)"
        out.append((slug, title))
    if day == 30 or (day == 1 and month != 7):
        # ביום ל׳ ראש החודש הוא של החודש הבא
        nxt = {12: "אדר ב׳", 11: "אדר"}.get(month) if day == 30 else {"אדר א": "אדר א׳", "אדר ב": "אדר ב׳", "אדר": "אדר"}.get(name)
        if day == 30 and month == 11:
            after = next((h for h in (heb(d + timedelta(i)) for i in (1, 2)) if h and h[1] < 30), None)
            nxt = {"אדר א": "אדר א׳"}.get(after[2] if after else "", "אדר")
        nxt = nxt or MONTH_NAMES[(month % 12 + 1) if day == 30 else month]
        out.append(("rosh-chodesh", f"ראש חודש {nxt}"))
    for i in range(8):  # חנוכה: שמונה ימים מכ״ה בכסלו
        if heb(d - timedelta(i)) == (9, 25, "כסלו"):
            out.append((f"chanuka-{i + 1}", f"חנוכה {HEB[i]}׳"))
    wd = d.weekday()
    if (month, day) in FASTS and wd != 5:
        fast = FASTS[month, day]
    yesterday = heb(d - timedelta(1))
    if wd == 6 and yesterday and yesterday[:2] in FASTS and yesterday[:2] != (13, 13):
        fast = (FASTS[yesterday[:2]][0], FASTS[yesterday[:2]][1] + " (נדחה)")
    if wd == 3 and (month, day) == (13, 11):
        fast = ("esther", "תענית אסתר (מוקדמת)")
    return out, fast


def parasha_event(uid, d, r, u):
    extra = PARASHA_NOTES.get(d.isoformat())
    extra = f"\n\nהערת היומן (לא מהמקור): {extra}" if extra else ""
    return event(uid, r["fetched"], allday(d), " | ".join(r["parasha"]), f"{r['hebrew']}{extra}\n\nמקור: {u}", u)


def build(days):
    issues, data = [], {k: load(k) for k in CITIES}
    for key, (code, name) in CITIES.items():
        evs, shabbat, tallit = [], [], load(f"{key}-tallit")
        for iso, r in sorted(data[key].items()):
            d = date.fromisoformat(iso)
            u, day, stamp = url_for(d, code), f"{key}-{d:%Y%m%d}", r["fetched"]

            def point(out, uid, on, text, title, desc, url=u):
                c = clock(text)
                if not c:
                    issues.append(f"{iso} {name}: ערך לא צפוי {title}={text!r}"); return
                out.append(event(f"{uid}-{day}", stamp, ["DTSTART" + at(on, c[0] * 3600 + c[1] * 60 + c[2])],
                                 f"{title} {LRM}{text}{LRM}", desc, url))

            missing = "" if r["weekly"] else "\nהערת היומן (לא מהמקור): בתאריך זה הלוח לא פרסם זמן טלית ותפילין, חצות, מנחה ופלג."
            if missing:
                issues.append(f"{iso} {name}: אין זמנים שבועיים בעמוד")
            for label, text in r["daily"]:
                point(evs, SLUGS[label], d, text, label,
                      f"{name}, {r['hebrew']}" + (missing if label == "הנץ החמה" else ""))
            shift = clock_shift(r)
            if shift:
                issues.append(f"{iso} {name}: זמנים שבועיים בשעון אחר, הוצבו לפי השעון של אותו יום")
            t = tallit.get(iso, {}).get("tallit")
            if r["weekly"] and not t:
                issues.append(f"{iso} {name}: אין זמן טלית ותפילין")
            for label, text in ([[TALLIT, t]] if t else []) + r["weekly"]:
                sp = span(text)
                if not sp:
                    issues.append(f"{iso} {name}: ערך לא צפוי {label}={text!r}"); continue
                x, y = sp[0] + shift, sp[1] + shift
                hour, rest = text.split(":", 1)
                shown = f"{int(hour) + shift // 60}:{rest}"  # הכותרת לפי השעון של אותו יום
                desc = f"{name}, {r['hebrew']}\nטווח שבועי כפי שפורסם בלוח: {LRM}{text}{LRM}\nהלוח מפרסם זמן זה לכל השבוע, מתחילת השבוע ועד סופו, ולא דקה לכל יום."
                if label == TALLIT and y > x:
                    x = y  # תחילת זמן: מוצב בקצה המאוחר, כדי שלא יוצג לפני הזמן באף יום בשבוע
                    desc += "\nהאירוע מוצב בקצה המאוחר של הטווח."
                if shift:
                    desc += "\nהערת היומן (לא מהמקור): בלוח הזמן נקוב בשעון חורף. האירוע הוצב לפי שעון קיץ, שנוהג ביום זה."
                evs.append(event(f"{SLUGS[label]}-{day}", stamp,
                                 ["DTSTART" + at(d, x * 60)] + (["DTEND" + at(d, y * 60)] if y > x else []),
                                 f"{label} {LRM}{shown}{LRM}", desc,
                                 url_for(d, code, TALLIT_PAGE) if label == TALLIT else u))
            if d.weekday() == 5 and r["parasha"]:
                shabbat.append(parasha_event(f"parasha-{day}", d, r, u))
            days_off, fast = holidays(d, data[key], key)
            src = f"{name}, {r['hebrew']}\nנקבע לפי התאריך העברי שבלוח."
            for slug, title in days_off:
                shabbat.append(event(f"chag-{slug}-{day}", stamp, allday(d), title, src, u))
            if fast:
                slug, title = fast
                shabbat.append(event(f"fast-{slug}-{day}", stamp, allday(d), title, src, u))
                eve = data[key].get((d - timedelta(1)).isoformat())
                if slug == "av":
                    if eve:
                        point(shabbat, f"fast-start-{slug}", d - timedelta(1), dict(eve["daily"])["שקיעה"], f"תחילת {title}",
                              f"{name}\nהצום מתחיל בשקיעה של ערב הצום, לפי זמן השקיעה שבלוח.", url_for(d - timedelta(1), code))
                else:
                    point(shabbat, f"fast-start-{slug}", d, dict(r["daily"])["עלות השחר"], f"תחילת {title}",
                          f"{name}\nהצום מתחיל בעלות השחר, לפי הזמן שבלוח.")
                point(shabbat, f"fast-end-{slug}", d, dict(r["daily"])["צאת הכוכבים"], f"סוף {title}",
                      f"{name}\nהוצב לפי זמן צאת הכוכבים שבלוח. הלוח עצמו לא מפרסם שעת סיום לצום.")
            # בלוק זמני השבת/חג מסתיים ביום ההדלקה: יום שישי, או ערב חג באמצע השבוע
            tomorrow = data[key].get((d + timedelta(1)).isoformat())
            friday, sh = d.weekday() == 4, dict(r["shabbat"])
            if friday or (tomorrow and tomorrow["shabbat"] != r["shabbat"]):
                if "הדלקת נרות" not in sh:
                    issues.append(f"{iso} {name}: אין הדלקת נרות"); continue
                head = tomorrow["parasha"][0] if friday and tomorrow and tomorrow["parasha"] else r["hebrew"]
                point(shabbat, "candles", d, sh["הדלקת נרות"], "כניסת שבת" if friday else "הדלקת נרות",
                      f"{name}, {head}\nהדלקת נרות: {sh['הדלקת נרות']}")
                for label, slug in (("צאת שבת", "motzei"), ('צאת ר"ת', "motzei-rt")):
                    if label in sh:
                        title = label if friday or slug != "motzei" else "צאת החג"
                        if title == "צאת החג" and hebrew_day(tomorrow["hebrew"])[:2] == (7, 10):
                            title = "צאת יום הכיפורים"
                        point(shabbat, slug, d + timedelta(1), sh[label], title, f"{name}, {head}\n{label}: {sh[label]}")
        write(f"or-hachaim-{key}.ics", f"זמני היום – {name}", evs, True, "#2F78B7")
        write(f"shabbat-{key}.ics", f"שבת וחגים – {name}", shabbat, True, "#CDAA3F")
        issues += [f"{d} {name}: חסר יום" for d in days if d.isoformat() not in data[key]]
    evs = []
    for iso in sorted(set().union(*data.values())):
        d = date.fromisoformat(iso)
        if d.weekday() != 5:
            continue
        recs = [(k, data[k][iso]) for k in CITIES if iso in data[k]]
        names = {tuple(r["parasha"]) for _, r in recs}
        if len(names) != 1 or not next(iter(names)):
            issues.append(f"{iso}: שם פרשה חסר או שונה בין הערים {names}")
        named = next(((k, r) for k, r in recs if r["parasha"]), None)
        if not named:
            continue
        k, r = named
        u = url_for(d, CITIES[k][0])
        evs.append(parasha_event(f"parasha-{d:%Y%m%d}", d, r, u))
    write("parasha.ics", "פרשת השבוע", evs, False, "#CDAA3F")
    (OUT / "report.txt").write_text("\n".join(issues) + "\n", "utf-8")
    print(f"חריגות: {len(issues)} (פירוט ב-ics/report.txt)")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--start", type=date.fromisoformat, default=date.today())
    p.add_argument("--days", type=int, default=366)
    p.add_argument("--city", choices=CITIES)
    p.add_argument("--workers", type=int, default=4, help="בקשות במקביל לכל עיר")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--build-only", action="store_true")
    p.add_argument("--fetch-only", action="store_true")
    a = p.parse_args()
    days = [a.start + timedelta(i) for i in range(a.days)]
    if not a.build_only:
        def both(k):
            collect(k, days, a.workers, a.refresh)
            collect_tallit(k, days, a.workers, a.refresh)
        ts = [threading.Thread(target=both, args=(k,))
              for k in ([a.city] if a.city else CITIES)]
        [t.start() for t in ts]; [t.join() for t in ts]
    if not a.fetch_only:
        build(days)


if __name__ == "__main__":
    main()
