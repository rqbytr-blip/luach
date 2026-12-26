#!/usr/bin/env python3
"""לוח המאור (ישיבת אור החיים) -> שני יומני iCalendar לכל עיר (זמני היום; שבת וחגים). ספרייה סטנדרטית בלבד.

  python3 maor_ics.py                 איסוף ימים חסרים לשנה קדימה + הפקה
  python3 maor_ics.py --refresh       איסוף מחדש של כל הטווח + הפקה
  python3 maor_ics.py --build-only    הפקה מהנתונים השמורים
"""
import argparse, html, json, re, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from math import acos, asin, ceil, cos, degrees, floor, radians, sin, tan
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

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
SITE = "https://rqbytr-blip.github.io/luach/"
# ערים שאינן בלוח. הזמנים מחושבים מראש (checks/model/tabn.py) ונשמרים ב-data/computed.json עד סוף 2029.
COMPUTED = json.loads((DATA / "computed.json").read_text("utf-8")) if (DATA / "computed.json").exists() else {"start": "2026-12-20", "cities": {}}
# דקות שני עד שישי בארבע ערי הלוח, אחרי הצלבה עם הדקות שהלוח מדפיס בשנים אחרות (checks/model/tab4.py).
WEEKDAY = json.loads((DATA / "weekday.json").read_text("utf-8")) if (DATA / "weekday.json").exists() else {"start": "2026-12-20", "cities": {}}
DISCLAIMER = ("הזמנים בעיר זו אינם הזמנים הרשמיים שפורסמו בלוח המאור. הם חושבו בעזרת בינה מלאכותית, "
              "על בסיס הזמנים שבלוח המקורי, וייתכנו הבדלים. למעשה יש להתייעץ עם רב.")
# שבתות שבהן הלוח כותב כיתוב אחר במקום שם הפרשה. ביומן מופיע השם הנכון, והכיתוב המקורי נשמר בתיאור.
PARASHA_FIX = {"2027-05-22": "פרשת בהר", "2027-06-12": "פרשת נשא", "2027-09-04": "פרשת שופטים"}
# כמה דקות לפני השקיעה מדליקים נרות, לפי מנהג המקום. בכל עיר שאינה כאן: 20, כמו בלוח המאור.
CANDLES = {"jerusalem": 40, "petah-tikva": 40, "beitar-illit": 40, "beit-shemesh": 40,
           "haifa": 30, "nahariya": 30, "safed": 30, "tiberias": 30, "afula": 30,
           "elad": 30, "modiin-illit": 30, "netivot": 30, "ofakim": 30, "bnei-brak": 22}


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


def ends(text):
    """'15:59-04' -> (959, 964): הערך של ראשון והערך של שבת, לפי הסדר שבלוח (הסיום יכול לחצות שעה או לרדת)."""
    m = re.fullmatch(r"(\d{1,2}):(\d\d)-(\d\d)", text)
    if not m:
        return None
    a = int(m[1]) * 60 + int(m[2])
    return a, min((h * 60 + int(m[3]) for h in range(int(m[1]) - 1, int(m[1]) + 2)), key=lambda x: abs(x - a))


# ---------- פיזור הזמנים השבועיים לימים ----------
# הלוח מפרסם חצות, מנחה, פלג וטלית כטווח מראשון עד שבת. בעמוד של שבת מופיע כבר הטווח של השבוע הבא.
# כל זמן מחושב לפי הנוסחה שמשחזרת את קצות הטווחים שבלוח, ומעוגן לשני הקצוות שפורסמו לאותו שבוע:
#   חצות = רגע חצות השמש;  מנחה גדולה = חצות + חצי שעה זמנית, ולא פחות מ-30 דקות;  מנחה קטנה = שקיעה - 2.5 שעות זמניות;
#   פלג = 1.25 שעות זמניות לפני צאת הכוכבים;  טלית = כ-1.1 שעות זמניות לפני הזריחה.
# לכל עיר: קו רוחב, קו אורך, ולכל זמן (זווית זנית לשעה הזמנית, מקדם, תוספת קבועה בדקות שכוללת את אופן העיגול בלוח).
CHATZOT, GEDOLA, KTANA, PLAG = "חצות היום והלילה", "מנחה גדולה", "מנחה קטנה", "פלג המנחה"
MODEL = {
    "jerusalem": (31.778, 35.235, {CHATZOT: (90, 0, .04), GEDOLA: (91.9, .5, .54), KTANA: (91.6, -2.5, 1.58),
                                   PLAG: (91.4, -1.025, .16), TALLIT: (91.7, -1.075, -2.37)}),
    "tel-aviv": (32.07, 34.78, {CHATZOT: (90, 0, -.23), GEDOLA: (91.0, .5, .28), KTANA: (91.3, -2.5, -.32),
                                PLAG: (91.1, -1.05, 1.75), TALLIT: (90.9, -1.1, -.83)}),
    "haifa": (32.80, 34.99, {CHATZOT: (90, 0, -.03), GEDOLA: (91.4, .5, .48), KTANA: (91.2, -2.5, 1.22),
                             PLAG: (91.4, -1.05, 2.44), TALLIT: (91.2, -1.1, -1.05)}),
    "beer-sheva": (31.25, 34.79, {CHATZOT: (90, 0, .04), GEDOLA: (91.4, .5, .49), KTANA: (91.1, -2.5, 1.37),
                                  PLAG: (91.0, -.975, -1.28), TALLIT: (91.2, -1.075, -2.1)}),
}


def sun(d, minute):
    """נטיית השמש (רדיאנים) ומשוואת הזמן (דקות) לפי Meeus/NOAA, בדקה נתונה UTC."""
    t = ((d - date(2000, 1, 1)).days - .5 + minute / 1440) / 36525
    lon = (280.46646 + t * (36000.76983 + t * .0003032)) % 360
    an = radians(357.52911 + t * (35999.05029 - .0001537 * t))
    ecc = .016708634 - t * (.000042037 + .0000001267 * t)
    c = (sin(an) * (1.914602 - t * (.004817 + .000014 * t)) + sin(2 * an) * (.019993 - .000101 * t) + sin(3 * an) * .000289)
    om = radians(125.04 - 1934.136 * t)
    lam = radians(lon + c - .00569 - .00478 * sin(om))
    eps = radians(23 + (26 + (21.448 - t * 46.815) / 60) / 60 + .00256 * cos(om))
    y, l2 = tan(eps / 2) ** 2, 2 * radians(lon)
    eq = 4 * degrees(y * sin(l2) - 2 * ecc * sin(an) + 4 * ecc * y * sin(an) * cos(l2)
                     - .5 * y * y * sin(2 * l2) - 1.25 * ecc * ecc * sin(2 * an))
    return asin(sin(eps) * sin(lam)), eq


def horizon(d, lat, lon, zenith, side):
    """דקה UTC שבה השמש בזווית הזנית הנתונה: side=-1 בבוקר, 1 בערב, 0 חצות היום."""
    t = 720 - 4 * lon + side * 360
    for _ in range(4):
        dec, eq = sun(d, t)
        ha = degrees(acos((cos(radians(zenith)) - sin(radians(lat)) * sin(dec)) / (cos(radians(lat)) * cos(dec)))) if side else 0
        t = 720 - 4 * lon - eq + side * 4 * ha
    return t


def utc_offset(d, minute=720):
    """הפרש השעון בישראל בדקות, ברגע נתון (דקה UTC של אותו תאריך)."""
    t = datetime(d.year, d.month, d.day, tzinfo=timezone.utc) + timedelta(minutes=minute)
    return int(t.astimezone(ZoneInfo(TZ)).utcoffset().total_seconds() // 60)


def exact(key, label, d, shkia):
    """הזמן המחושב (דקות UTC, לא מעוגל) ליום אחד. shkia היא השקיעה שפורסמה בלוח, בדקות UTC."""
    lat, lon, params = MODEL[key]
    zenith, k, const = params[label]
    noon = horizon(d, lat, lon, zenith, 0)
    if label == CHATZOT:
        return noon + const
    rise, sset = (horizon(d, lat, lon, zenith, i) for i in (-1, 1))
    hour = (sset - rise) / 12
    if label == GEDOLA:
        return noon + max(30, k * hour) + const
    if label == TALLIT:
        return rise + k * hour + const
    return (shkia if label == PLAG and key == "jerusalem" else sset) + k * hour + const


def table(book, key, label, d):
    """ערך מטבלה מוכנה לפי תאריך, או None אם התאריך מחוץ לטבלה."""
    row = book["cities"].get(key, {}).get(label)
    i = (d - date.fromisoformat(book["start"])).days
    return row[i] if row and 0 <= i < len(row) else None


def spread(key, recs, tallit, issues):
    """{תאריך: {זמן: (דקות UTC לא מעוגלות, הטווח שבלוח, תאריך העמוד)}} לכל יום."""
    out, name = {}, CITIES[key][1]
    first, last = min(recs), max(recs)
    sunday = date.fromisoformat(first) - timedelta((date.fromisoformat(first).weekday() + 1) % 7)
    while sunday.isoformat() <= last:
        week = [sunday + timedelta(i) for i in range(7)]
        found = {}
        for page in (sunday + timedelta(i) for i in range(-1, 6)):  # שבת שלפני השבוע ועד יום שישי שלו
            iso = page.isoformat()
            vals = dict(recs[iso]["weekly"]) if iso in recs else {}
            if tallit.get(iso, {}).get("tallit"):
                vals[TALLIT] = tallit[iso]["tallit"]
            for label, text in vals.items():
                if found.setdefault(label, (text, page))[0] != text:
                    issues.append(f"{iso} {name}: טווח שונה באותו שבוע, {label} {text}")
        for label in (TALLIT, CHATZOT, GEDOLA, KTANA, PLAG):
            if label not in found:
                issues.append(f"{sunday} {name}: אין טווח שבועי ל{label}"); continue
            text, page = found[label]
            pub = ends(text)
            if not pub:
                issues.append(f"{page} {name}: ערך לא צפוי {label}={text!r}"); continue
            raw = []
            for d in week:
                ready = table(WEEKDAY, key, label, d)
                if ready is not None:
                    # הדקה כבר מעוגלת לפי כלל הלוח; רק חצות נשמר לא מעוגל, בשביל חצות הלילה
                    raw.append(ready if label == CHATZOT else ceil(ready - 1e-6))
                    continue
                z = recs.get(d.isoformat())
                c = clock(dict(z["daily"])["שקיעה"]) if z else None
                raw.append(exact(key, label, d, c[0] * 60 + c[1] + c[2] / 60 - utc_offset(d) if c
                                 else horizon(d, *MODEL[key][:2], 91.7, 1)))
            fix = []
            for value, target in ((raw[0], pub[0]), (raw[6], pub[1])):
                gap = target - value
                gap -= round(gap / 60) * 60  # הפרשי שעון (UTC, קיץ/חורף) הם שעות שלמות
                # התיקון הקטן ביותר שאחריו העיגול נותן בדיוק את הדקה שבלוח
                fix.append(0 if abs(gap) < .499 else gap - .499 if gap > 0 else gap + .499)
                if abs(fix[-1]) > .6:
                    issues.append(f"{sunday} {name}: סטייה של {fix[-1]:.2f} דק׳ בין החישוב ללוח, {label} {text}")
            for i, d in enumerate(week):
                if d.isoformat() in recs:
                    value = raw[i] + fix[0] + (fix[1] - fix[0]) * i / 6
                    base = round((value - pub[0]) / 60) * 60
                    value = min(max(value, base + min(pub) - .499), base + max(pub) + .499)  # לא לצאת מהטווח שבלוח
                    out.setdefault(d, {})[label] = (value, text, page)
        sunday += timedelta(7)
    return out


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
YOMTOV = {(7, 1), (7, 2), (7, 10), (7, 15), (7, 22), (1, 15), (1, 21), (3, 6)}
CHOL_HAMOED = {(7, i) for i in range(16, 22)} | {(1, i) for i in range(16, 21)}
FASTS = {(7, 3): ("gedalia", "צום גדליה"), (10, 10): ("tevet", "צום עשרה בטבת"), (13, 13): ("esther", "תענית אסתר"),
         (4, 17): ("tamuz", "צום י״ז בתמוז"), (5, 9): ("av", "תשעה באב")}


def yomtov(d, recs):
    r = recs.get(d.isoformat())
    return bool(r) and hebrew_day(r["hebrew"])[:2] in YOMTOV


def holy(d, recs):
    return d.weekday() == 5 or yomtov(d, recs)


def tefillin_day(d, recs):
    """אין זמן טלית ותפילין בשבת, ביום טוב ובחול המועד."""
    return not holy(d, recs) and hebrew_day(recs[d.isoformat()]["hebrew"])[:2] not in CHOL_HAMOED


def tefillin_note(d, recs):
    av = lambda x: x.isoformat() in recs and hebrew_day(recs[x.isoformat()]["hebrew"])[:2] == (5, 9)
    if (av(d) and d.weekday() != 5) or (d.weekday() == 6 and av(d - timedelta(1))):
        return "\nתשעה באב: יש נוהגים להניח תפילין רק במנחה."
    return ""


def tzet_title(d, recs):
    """צאת הכוכבים קודם לצאת השבת והחג, ולכן הכותרת מבהירה שהיום עוד לא יצא."""
    t = "צאת הכוכבים"
    if d.weekday() == 5:
        return t + " (לפני צאת השבת)"
    if yomtov(d, recs) and not holy(d + timedelta(1), recs):
        kippur = hebrew_day(recs[d.isoformat()]["hebrew"])[:2] == (7, 10)
        return t + (" (לפני צאת יום הכיפורים)" if kippur else " (לפני צאת החג)")
    return t


def parasha_title(d, r):
    h = hebrew_day(r["hebrew"])[:2]
    if h in YOMTOV:
        return "שבת " + FIXED[h][1].replace(" א׳", "").replace(" ב׳", "")
    if h in CHOL_HAMOED:
        return "שבת חול המועד " + ("פסח" if h[0] == 1 else "סוכות")
    return PARASHA_FIX.get(d.isoformat()) or " | ".join(r["parasha"])


def holidays(d, recs, key):
    """[(slug, כותרת)] לאירועי יום שלם, ו-(slug, שם) של צום שחל בפועל ביום זה או None."""
    heb = lambda x: hebrew_day(recs[x.isoformat()]["hebrew"]) if x.isoformat() in recs else None
    month, day, name = heb(d)
    out, fast = [], None
    if (month, day) in FIXED:
        slug, title = FIXED[month, day]
        if key == "jerusalem" and slug == "shushan-purim":
            title = "שושן פורים (פורים בירושלים)"
        if key == "jerusalem" and slug == "purim":
            title = "פורים בשאר הערים (בירושלים מחר)"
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
    title, raw = parasha_title(d, r), " | ".join(r["parasha"])
    extra = f"\n\nהכיתוב בלוח לשבת זו: {raw}. השם בכותרת נקבע לפי התאריך העברי ורצף הפרשות." if title != raw else ""
    return event(uid, r["fetched"], allday(d), title, f"{r['hebrew']}{extra}\n\nמקור: {u}", u)


def special_days(key, name, d, r, sh, recs, point, stamp, u, issues, leave):
    """חגים, צומות, הדלקת נרות וצאת השבת או החג ליום אחד. recs הן רשומות הלוח שמהן נלקחים התאריך העברי ומבנה השבתות.
    leave(יום, תווית) מחזירה שעת יציאה מחושבת, לימים שבהם הלוח לא מפרסם אותה."""
    shabbat = []
    days_off, fast = holidays(d, recs, key)
    src = f"{name}, {r['hebrew']}\nנקבע לפי התאריך העברי שבלוח."
    day = f"{key}-{d:%Y%m%d}"
    link = (lambda x: url_for(x, CITIES[key][0])) if key in CITIES else (lambda x: SITE)
    by = "שבלוח" if key in CITIES else "המחושב"
    for slug, title in days_off:
        shabbat.append(event(f"chag-{slug}-{day}", stamp, allday(d), title, src, u))
    if fast:
        slug, title = fast
        shabbat.append(event(f"fast-{slug}-{day}", stamp, allday(d), title, src, u))
        eve = recs.get((d - timedelta(1)).isoformat())
        if slug == "av":
            if eve:
                point(shabbat, f"fast-start-{slug}", d - timedelta(1), dict(eve["daily"])["שקיעה"], f"תחילת {title}",
                      f"{name}\nהצום מתחיל בשקיעה של ערב הצום, לפי זמן השקיעה {by}.", link(d - timedelta(1)))
        else:
            point(shabbat, f"fast-start-{slug}", d, dict(r["daily"])["עלות השחר"], f"תחילת {title}",
                  f"{name}\nהצום מתחיל בעלות השחר, לפי הזמן {by}.")
        point(shabbat, f"fast-end-{slug}", d, dict(r["daily"])["צאת הכוכבים"], f"סוף {title}",
              f"{name}\nהוצב לפי זמן צאת הכוכבים {by}. הלוח עצמו לא מפרסם שעת סיום לצום.")
    if hebrew_day(r["hebrew"])[:2] == (1, 14):
        # חמץ: אכילה עד סוף השעה הזמנית הרביעית, ביעור עד סוף החמישית. אורך השעה נלמד מהזמנים של אותו יום.
        def m(label):
            h, mi, sec = clock(dict(r["daily"])[label])
            return h * 60 + mi + sec / 60
        mga, gra, tefila = m('סו"ז ק"ש מג"א'), m('סו"ז ק"ש גר"א'), m("סוף זמן תפילה")
        for slug, who, hour, eat in (("mga", 'מג"א', (mga - m("עלות השחר")) / 3, None), ("gra", 'גר"א', tefila - gra, tefila)):
            eat = mga + hour if eat is None else eat
            for part, title, t in (("eat", "סוף אכילת חמץ", eat), ("burn", "סוף ביעור חמץ", eat + hour)):
                t = floor(t + 1e-6)
                point(shabbat, f"chametz-{part}-{slug}", d, f"{t // 60}:{t % 60:02}", f"{title} ({who}, מחושב)",
                      f"{name}, ערב פסח\nזמן מחושב לפי שיטת ה{who}. הוא אינו מופיע בלוח המאור, ונגזר מזמני היום {by}."
                      "\nייתכן הפרש של דקה או שתיים, ולכן אין להמתין לרגע האחרון. לשאלה לפי איזו שיטה לנהוג יש לפנות לרב.")
    tomorrow, after = recs.get((d + timedelta(1)).isoformat()), d + timedelta(2)
    friday, chag = d.weekday() == 4, yomtov(d, recs)
    made = "\nהשעה אינה מופיעה בלוח. היא חושבה לפי השקיעה של אותו יום ולפי ההפרש הנהוג בלוח."
    ember = "\nמדליקים רק אחרי השעה הזו, ומאש שדלקה מלפני החג."
    if friday or (not holy(d, recs) and yomtov(d + timedelta(1), recs)):
        if "הדלקת נרות" not in sh:
            issues.append(f"{d} {name}: אין הדלקת נרות"); return shabbat
        head = parasha_title(d + timedelta(1), tomorrow) if friday and tomorrow else r["hebrew"]
        before, (h, m, _) = CANDLES.get(key, 20), clock(sh["הדלקת נרות"])
        m += h * 60 - (before - 20)
        note = f"\nלפי מנהג המקום, {before} דקות לפני השקיעה."
        if before != 20 and key in CITIES:
            note += f" בלוח המאור מופיע {LRM}{sh['הדלקת נרות']}{LRM}, 20 דקות לפני השקיעה."
        title = "כניסת שבת" if friday else "הדלקת נרות"
        if tomorrow and hebrew_day(tomorrow["hebrew"])[:2] == (7, 10):
            title = "כניסת שבת ויום הכיפורים" if friday else "הדלקת נרות וכניסת יום הכיפורים"
        if friday and chag:
            title += " (מאש קיימת)"
            note += "\nהיום יום טוב, ולכן מדליקים רק מאש שדלקה מלפני החג."
        point(shabbat, "candles", d, f"{m // 60}:{m % 60:02}", title, f"{name}, {head}{note}")
        go_on = yomtov(after, recs)  # אחרי היום הקדוש הזה מתחיל מיד יום טוב נוסף
        for label, slug in (("צאת שבת", "motzei"), ('צאת ר"ת', "motzei-rt")):
            if label in sh and (friday or not holy(after, recs)):
                title = label if friday or slug != "motzei" else "צאת החג"
                if slug == "motzei" and tomorrow and hebrew_day(tomorrow["hebrew"])[:2] == (7, 10):
                    title = "צאת יום הכיפורים"
                note = ""
                if go_on:
                    title, note = ("צאת שבת והדלקת נרות החג", ember) if slug == "motzei" else (label + " (החג נמשך)", "")
                point(shabbat, slug, d + timedelta(1), sh[label], title, f"{name}, {head}\n{label}: {sh[label]}{note}")
    if chag and d.weekday() != 5 and yomtov(d + timedelta(1), recs) and d.weekday() != 4:
        t = leave(d, "צאת שבת")
        if t:
            point(shabbat, "candles2", d, t, "הדלקת נרות החג (מאש קיימת)", f"{name}, {r['hebrew']}{ember}{made}")
    if chag and holy(d - timedelta(1), recs) and not holy(d + timedelta(1), recs):
        for label, slug, title in (("צאת שבת", "motzei2", "צאת החג"), ('צאת ר"ת', "motzei-rt2", 'צאת ר"ת')):
            t = leave(d, label)
            if t:
                point(shabbat, slug, d, t, title, f"{name}, {r['hebrew']}{made}")
            else:
                issues.append(f"{d} {name}: אין {title}")
    return shabbat


ORDER = ["עלות השחר", TALLIT, "הנץ החמה", 'סו"ז ק"ש מג"א', 'סו"ז ק"ש גר"א', "סוף זמן תפילה", CHATZOT, GEDOLA, KTANA, PLAG, "שקיעה", "צאת הכוכבים"]


def build_computed(key, city, base, issues):
    """עיר שאינה בלוח: התאריך העברי, הפרשה ומבנה השבתות מרשומות ירושלים, והשעות מהטבלה המחושבת."""
    name, times, evs, shabbat = city["he"], city["times"], [], []
    book = {"start": COMPUTED["start"], "cities": {key: times}}
    for iso, r in sorted(base.items()):
        d = date.fromisoformat(iso)
        day, stamp = f"{key}-{d:%Y%m%d}", r["fetched"]
        if table(book, key, "netz", d) is None:
            issues.append(f"{iso} {name}: אין זמנים מחושבים"); continue

        def text(slug, on):
            t = floor(table(book, key, slug, on) + .5)
            t += utc_offset(on, t)
            return f"{t // 60}:{t % 60:02}"

        def point(out, uid, on, hhmm, title, desc, url=SITE):
            h, mi = map(int, hhmm.split(":"))
            out.append(event(f"{uid}-{day}", stamp, ["DTSTART" + at(on, h * 3600 + mi * 60)],
                             f"{title} {LRM}{hhmm}{LRM}", f"{desc}\n\n{DISCLAIMER}", url))

        for label in ORDER:
            slug, title, extra = SLUGS[label], label, ""
            if label == TALLIT:
                if not tefillin_day(d, base):
                    continue
                extra = tefillin_note(d, base)
            if slug == "tzet":
                title = tzet_title(d, base)
            if label == CHATZOT:
                title = "חצות היום"
            if slug == "netz":
                extra = "\nהזריחה הנראית המוקדמת בעיר, מעל ההרים שממזרח, בהתאמה ללוחות חי. בחלק מהשכונות היא מאוחרת יותר."
                if city["flat_sunrise"]:
                    title, extra = "הנץ החמה (מישורי)", "\nחושב לאופק פתוח, בלי ההרים שממזרח. הזריחה הנראית בעיר מאוחרת יותר."
            if slug in ("shkia", "tzet", "plag") and city["flat_sunset"]:
                extra += "\nחושב לאופק פתוח, בלי ההרים שממערב. בפועל השמש נעלמת מאחוריהם מוקדם יותר."
            point(evs, slug, d, text(slug, d), title, f"{name}, {r['hebrew']}{extra}")
        a = table(book, key, "chatzot", d)
        nxt = table(book, key, "chatzot", d + timedelta(1))
        mid = floor((a + (a if nxt is None else nxt)) / 2 + 720 + .5)
        mid += utc_offset(d, mid)
        point(evs, "chatzot-layla", d + timedelta(mid // 1440), f"{mid % 1440 // 60}:{mid % 60:02}", "חצות הלילה",
              f"{name}, הלילה שבין {d:%-d.%-m} ל-{d + timedelta(1):%-d.%-m}")
        if d.weekday() == 5 and r["parasha"]:
            shabbat.append(parasha_event(f"parasha-{day}", d, r, url_for(d, CITIES["jerusalem"][0])))
        mine = dict(r, daily=[[x, text(SLUGS[x], d)] for x in ("עלות השחר", 'סו"ז ק"ש מג"א', 'סו"ז ק"ש גר"א', "סוף זמן תפילה", "שקיעה", "צאת הכוכבים")])
        eve = base.get((d - timedelta(1)).isoformat())
        recs = dict(base)
        if eve:
            recs[eve["date"]] = dict(eve, daily=[["שקיעה", text("shkia", d - timedelta(1))]])
        slugs = {"הדלקת נרות": ("candles", 0), "צאת שבת": ("motzei", 1), 'צאת ר"ת': ("motzei-rt", 1)}
        sh = {x: text(slugs[x][0], d + timedelta(slugs[x][1])) for x, _ in r["shabbat"]}
        shabbat += special_days(key, name, d, mine, sh, recs, point, stamp, SITE, issues,
                                lambda on, x: text(slugs[x][0], on))
    write(f"or-hachaim-{key}.ics", f"זמני היום – {name} (מחושב)", evs, True, "#2F78B7")
    write(f"shabbat-{key}.ics", f"שבת וחגים – {name} (מחושב)", shabbat, True, "#CDAA3F")


def build(days):
    issues, data = [], {k: load(k) for k in CITIES}
    for key, (code, name) in CITIES.items():
        evs, shabbat = [], []
        days_values = spread(key, data[key], load(f"{key}-tallit"), issues)
        for iso, r in sorted(data[key].items()):
            d = date.fromisoformat(iso)
            u, day, stamp = url_for(d, code), f"{key}-{d:%Y%m%d}", r["fetched"]

            def point(out, uid, on, text, title, desc, url=u):
                c = clock(text)
                if not c:
                    issues.append(f"{iso} {name}: ערך לא צפוי {title}={text!r}"); return
                out.append(event(f"{uid}-{day}", stamp, ["DTSTART" + at(on, c[0] * 3600 + c[1] * 60 + c[2])],
                                 f"{title} {LRM}{text}{LRM}", desc, url))

            for label, text in r["daily"]:
                point(evs, SLUGS[label], d, text, tzet_title(d, data[key]) if label == "צאת הכוכבים" else label,
                      f"{name}, {r['hebrew']}")
            for label, (value, text, page) in days_values.get(d, {}).items():
                if label == TALLIT and not tefillin_day(d, data[key]):
                    continue
                sun0 = d - timedelta((d.weekday() + 1) % 7)
                note = (f"\nבלוח מופיע טווח לכל השבוע ({sun0:%-d.%-m} עד {sun0 + timedelta(6):%-d.%-m}): {LRM}{text}{LRM}"
                        + ("\nהדקה ליום זה היא הדקה שבלוח." if d.weekday() in (5, 6) else
                           "\nהדקה ליום זה אינה מופיעה בלוח. היא חושבה בעזרת בינה מלאכותית, בתוך הטווח שבלוח, וייתכן הפרש של דקה."))
                if label == TALLIT:
                    note += tefillin_note(d, data[key])
                if utc_offset(d) != utc_offset(sun0):
                    note += "\nהטווח בלוח נקוב בשעון שלפני מעבר השעון באותו שבוע. האירוע לפי השעון שנוהג ביום זה."
                link = url_for(page, code, TALLIT_PAGE) if label == TALLIT else url_for(page, code)

                def put(slug, title, utc, desc):
                    utc = floor(utc + .5)
                    t = utc + utc_offset(d, utc)
                    on, t = d + timedelta(t // 1440), t % 1440
                    evs.append(event(f"{slug}-{day}", stamp, ["DTSTART" + at(on, t * 60)],
                                     f"{title} {LRM}{t // 60}:{t % 60:02}{LRM}", desc, link))

                put(SLUGS[label], "חצות היום" if label == CHATZOT else label, value, f"{name}, {r['hebrew']}{note}")
                if label == CHATZOT:  # אמצע הלילה שאחרי היום: בדיוק בין חצות היום הזה לחצות היום הבא
                    nxt = days_values.get(d + timedelta(1), {}).get(CHATZOT, (value,))[0]
                    put("chatzot-layla", "חצות הלילה", (value + nxt) / 2 + 720,
                        f"{name}, הלילה שבין {d:%-d.%-m} ל-{d + timedelta(1):%-d.%-m}"
                        "\nהזמן אינו מופיע בלוח. הוא חושב כאמצע בין חצות היום של שני הימים, וייתכן הפרש של דקה.")
            def leave(on, label):
                """השקיעה של היום ועוד ההפרש שבין השקיעה ליציאה בשבת הקודמת."""
                for i in range(1, 9):
                    eve, sat = data[key].get((on - timedelta(i + 1)).isoformat()), data[key].get((on - timedelta(i)).isoformat())
                    if eve and sat and (on - timedelta(i)).weekday() == 5 and label in dict(eve["shabbat"]):
                        def t(x):
                            h, m, sec = clock(dict(x["daily"])["שקיעה"])
                            return h * 60 + m + sec / 60
                        v = t(data[key][on.isoformat()]) + minutes(dict(eve["shabbat"])[label]) - t(sat)
                        v = -floor(-v)
                        return f"{v // 60}:{v % 60:02}"

            if d.weekday() == 5 and r["parasha"]:
                shabbat.append(parasha_event(f"parasha-{day}", d, r, u))
            shabbat += special_days(key, name, d, r, dict(r["shabbat"]), data[key], point, stamp, u, issues, leave)
        write(f"or-hachaim-{key}.ics", f"זמני היום – {name}", evs, True, "#2F78B7")
        write(f"shabbat-{key}.ics", f"שבת וחגים – {name}", shabbat, True, "#CDAA3F")
        issues += [f"{d} {name}: חסר יום" for d in days if d.isoformat() not in data[key]]
    for key, city in COMPUTED["cities"].items():
        build_computed(key, city, data["jerusalem"], issues)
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
