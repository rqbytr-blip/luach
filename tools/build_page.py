"""בונה את נתוני התצוגה של דף הנחיתה מתוך קובצי ה-ICS הקיימים. לא משנה אף קובץ יומן ואף חישוב.
   preview/<עיר>.json  שעות לתצוגה המקדימה, בדיוק כפי שהן ביומן
   index.html          רשימת הערים והקישורים, בין הסימונים <!--cities--> ו-/*cities*/
הרצה: python3 tools/build_page.py"""
import json, re, sys
from datetime import date, timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import maor_ics as M  # רק לקריאת רשימת הערים, מנהגי ההדלקה והדגלים

PUBLIC = "rqbytr-blip.github.io/luach/ics/"
SLUGS = ["alot", "tallit", "netz", "shma-mga", "shma-gra", "tefila", "chatzot", "mincha-gedola", "mincha-ktana", "plag", "shkia", "tzet", "chatzot-layla"]
NOTES = {  # הערות לפי עיר, מתוך סעיף "מקורות ודיוק"
    "jerusalem": "יש בירושלים קהילות שמדליקות 20 דקות לפני השקיעה.",
    "beit-shemesh": "בבית שמש המנהגים חלוקים. יש גם מי שמדליקים 20 או 30 דקות לפני השקיעה.",
    "herzliya": "הנץ והשקיעה הותאמו לפי הערים השכנות.",
    "afula": "בחלק מהשכונות השמש נראית כמה דקות אחרי הנץ שמופיע ביומן.",
    "beitar-illit": "בחלק מהשכונות השמש נראית כמה דקות אחרי הנץ שמופיע ביומן.",
}
OPEN = "השקיעה, הדלקת הנרות וצאת השבת חושבו לאופק פתוח. בפועל השמש נעלמת מאחורי ההרים מוקדם יותר."


def read(path):
    for block in path.read_bytes().decode().replace("\r\n ", "").split("BEGIN:VEVENT\r\n")[1:]:
        e = dict(l.split(":", 1) for l in block.split("\r\nEND:VEVENT")[0].split("\r\n"))
        start = next(v for k, v in e.items() if k.startswith("DTSTART"))
        un = lambda s: s.replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";").replace("\u200e", "")
        s = un(e["SUMMARY"])
        m = re.fullmatch(r"(.*?) (\d+:\d\d[¼½¾]?)", s) if "T" in start else None
        yield e["UID"].split("@")[0], start, (m[1], m[2]) if m else (s, ""), un(e["DESCRIPTION"])


def computed(desc):
    return int(bool(re.search(r"אינה מופיעה בלוח|אינו מופיע בלוח", desc)))


def city(key):
    days, labels = {}, {}
    for uid, start, (title, t), desc in read(ROOT / f"ics/or-hachaim-{key}.ics"):
        slug, day = re.fullmatch(rf"(.+)-{key}-(\d{{8}})", uid).groups()
        d = days.setdefault(day, {"t": {}, "c": 0})
        d["t"][slug] = t
        d["c"] |= computed(desc) << SLUGS.index(slug)
        base, _, extra = title.partition(" (")
        labels.setdefault(slug, base)
        if extra and slug == "tzet":
            d["x"] = "(" + extra
        if slug == "alot":
            d["h"] = re.sub(r"[\u0591-\u05c7]", "", desc.split("\n")[0].split(", ", 1)[1]).rsplit(" ", 1)[0]
    keys = sorted(days)
    first = date(int(keys[0][:4]), int(keys[0][4:6]), int(keys[0][6:]))
    assert keys == [f"{first + timedelta(i):%Y%m%d}" for i in range(len(keys))], key
    rows = [[days[k]["h"], " ".join(days[k]["t"].get(s, "-") for s in SLUGS), days[k]["c"], *([days[k]["x"]] if "x" in days[k] else [])] for k in keys]
    shab = sorted([start[:8], title, t, computed(desc)] for uid, start, (title, t), desc in read(ROOT / f"ics/shabbat-{key}.ics"))
    return {"from": first.isoformat(), "slugs": SLUGS, "labels": [labels[s] for s in SLUGS], "days": rows, "shabbat": shab}


def main():
    names = {k: v[1] for k, v in M.CITIES.items()} | {k: {"modiin": "מודיעין"}.get(k, v["he"]) for k, v in sorted(M.COMPUTED["cities"].items(), key=lambda x: x[1]["he"].replace("-", "").split("מכבים")[0])}
    assert len(names) == 30
    (ROOT / "preview").mkdir(exist_ok=True)
    out = []
    for key, name in names.items():
        (ROOT / f"preview/{key}.json").write_text(json.dumps(city(key), ensure_ascii=False, separators=(",", ":")), "utf-8")
        flat = key in M.COMPUTED["cities"] and M.COMPUTED["cities"][key]["flat_sunset"]
        out.append([key, name, int(key in M.CITIES), M.CANDLES.get(key, 20), OPEN if flat else NOTES.get(key, "")])
    page = (ROOT / "index.html").read_text("utf-8")
    lis = "\n".join(f'<li><b>{n}</b> <a href="webcal://{PUBLIC}or-hachaim-{k}.ics">זמני היום</a> <a href="webcal://{PUBLIC}shabbat-{k}.ics">שבת וחגים</a></li>' for k, n, *_ in out)
    page = re.sub(r"(?s)<!--cities-->.*?<!--/cities-->", lambda _: f"<!--cities-->\n{lis}\n<!--/cities-->", page)
    page = re.sub(r"(?s)/\*cities\*/.*?/\*/cities\*/", lambda _: "/*cities*/" + json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "/*/cities*/", page)
    (ROOT / "index.html").write_text(page, "utf-8")
    print(len(out), "ערים")


if __name__ == "__main__":
    main()
