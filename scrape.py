#!/usr/bin/env python3
"""Haalt standen en programma's op en bouwt docs/index.html.

Gebruik:
    python scrape.py            normaal draaien
    python scrape.py --debug    ook de ruwe pagina's opslaan in debug/ en tonen wat er gevonden is
"""
import datetime as dt
import html as H
import difflib
import json
import os
import re
import statistics
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).parent
DATA = ROOT / "data.json"
OUT = ROOT / "docs" / "index.html"
SITE_URL = ""
HANDMATIG = ROOT / "handmatig.json"
TEMPLATE = ROOT / "template.html"
DEBUG = "--debug" in sys.argv
KAMPIOEN_HANDMATIG = "--kampioen" in sys.argv

SEASON_START_YEAR = 2026
O21_TOTAL_GAMES = None
FEEST_DAGEN = 14
TD_TEAMS = 18
TT_STAND_MAX_DAGEN = 10

SECTIONS = {
    "o21": {
        "voorjaar_clubs": ["Feyenoord O21", "PEC Zwolle O21", "SC Cambuur O21", "Willem II O21", "De Graafschap O21",
                           "FC Twente / Heracles O21", "Vitesse O21", "Excelsior O21"],
        "programma": "o21.json",
        "focus": {
            "Feyenoord O21": ["https://www.feyenoord.com/nl/academy/teams/feyenoord-o21"],
        },
        "highlight": ["Feyenoord O21"],
    },
    "td": {
        "stand_url": "https://www.vi.nl/competities/tweede-divisie/2026-2027/stand",
        "stand_teletekst": ["https://nos.nl/teletekst/833/2", "https://nos.nl/teletekst/833-2"],
        "programma": "jong.json",
        "teletekst": "https://nos.nl/teletekst/833",
        "focus": {
            "Jong Sparta": ["https://www.vi.nl/clubs/jong-sparta/wedstrijden"],
            "Jong Almere City": ["https://www.vi.nl/clubs/jong-almere-city/wedstrijden"],
        },
        "highlight": ["Jong Sparta", "Jong Almere City"],
    },
}

SHORT_NAMES = {
    "FC Twente / Heracles O21": "Twente/Heracles O21",
    "FC Twente / Heracles Academie": "Twente/Heracles",
    "Volendam (amateurs)": "Volendam (am.)",
}

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; o21-dashboard/1.0; persoonlijk project)"}
MONTHS = {"jan": 1, "feb": 2, "mrt": 3, "maa": 3, "apr": 4, "mei": 5, "jun": 6,
          "jul": 7, "aug": 8, "sep": 9, "okt": 10, "nov": 11, "dec": 12}
WEEKDAYS = ["ma", "di", "wo", "do", "vr", "za", "zo"]
MONTHS_NL = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]

RE_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
RE_DMY = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})")
RE_DM_NAME = re.compile(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?(?:\s+(\d{4}))?")
RE_TIME = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
RE_SCORE = re.compile(r"(?<!\d)(\d{1,2})\s*[-\u2013:]\s*(\d{1,2})(?!\d)")


def fetch(url):
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    if DEBUG:
        d = ROOT / "debug"
        d.mkdir(exist_ok=True)
        name = re.sub(r"[^a-z0-9]+", "_", url.lower())[-80:] + ".html"
        (d / name).write_text(r.text, encoding="utf-8")
    return BeautifulSoup(r.text, "html.parser")


TT_NAMEN = {
    "gvvv": "GVVV", "bvv barendrecht": "Barendrecht", "ijsselm'vogels": "IJsselmeervogels", "jong sparta": "Jong Sparta",
    "quick boys": "Quick Boys", "de treffers": "De Treffers", "rohda raalte": "Rohda Raalte", "hsv hoek": "Hoek",
    "kloetinge": "Kloetinge", "jong almere c.": "Jong Almere City", "kozakken boys": "Kozakken Boys", "afc": "AFC",
    "rijnsburgse b.": "Rijnsburgse Boys", "spakenburg": "Spakenburg", "koninklijke hfc": "HFC",
    "rkav volendam": "Volendam (amateurs)", "hhc hardenberg": "HHC", "katwijk": "Katwijk",
    "barendrecht": "Barendrecht", "ijss'vogels": "IJsselmeervogels", "jong almere": "Jong Almere City",
    "kon.hfc": "HFC", "kozakken b.": "Kozakken Boys", "rijnsburg.b.": "Rijnsburgse Boys",
    "rkav v'dam": "Volendam (amateurs)", "hhc har'berg": "HHC",
}
TT_DAGEN = {"maandag": 0, "dinsdag": 1, "woensdag": 2, "donderdag": 3, "vrijdag": 4, "zaterdag": 5, "zondag": 6}
RE_TT_DAG = re.compile(r"^\s*(maandag|dinsdag|woensdag|donderdag|vrijdag|zaterdag|zondag)\s*:?\s*$", re.I)
RE_TT_RIJ = re.compile(r"^\s*(\S.*?)\s+(\d{1,2}|afg)\s+(\S.*?)\s+(\d{1,2}|afg)\s*$")
RE_TT_STAND = re.compile(
    r"^\s*(\d{1,2})\.\s+(\S.*?)\s*(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,3})\s+(\d{1,3})\s*-\s*(\d{1,3})\s*$")
RE_TT_STAND_PER = re.compile(r"stand per (\d{1,2})/(\d{1,2})", re.I)


def tt_club(naam, namen):
    schoon = naam.replace("\u2019", "'").replace("\u00b4", "'").replace("`", "'").strip()
    sleutel = re.sub(r"\s+", " ", schoon.lower())
    if sleutel in TT_NAMEN:
        return TT_NAMEN[sleutel]
    dichtbij = difflib.get_close_matches(schoon, list(namen), n=1, cutoff=0.75)
    return dichtbij[0] if dichtbij else None


def laatste_dag(dagnaam, vandaag):
    doel = TT_DAGEN[dagnaam.lower()]
    return vandaag - dt.timedelta(days=(vandaag.weekday() - doel) % 7)


def parse_teletekst(tekst, namen, today):
    vandaag = dt.date.fromisoformat(today)
    dag, out = None, []
    for regel in tekst.splitlines():
        m = RE_TT_DAG.match(regel)
        if m:
            dag = m.group(1)
            continue
        m = RE_TT_RIJ.match(regel)
        if not (m and dag):
            continue
        h, a = tt_club(m.group(1), namen), tt_club(m.group(3), namen)
        if not (h and a):
            continue
        if m.group(2) == "afg" or m.group(4) == "afg":
            if {h, a} & set(SECTIONS["td"]["highlight"]):
                print(f"::warning::teletekst: {h} - {a} is afgelast ({dag}); pas de datum aan in jong.json als het is verplaatst")
            continue
        out.append({"date": laatste_dag(dag, vandaag).isoformat(), "home": h, "away": a,
                    "score": f"{int(m.group(2))}-{int(m.group(4))}"})
    return out


def teletekst_tekst(soup):
    pre = soup.find("pre")
    tekst = pre.get_text("") if pre else soup.get_text("\n")
    return tekst.replace("\xa0", " ").replace("\u2019", "'")


def haal_teletekst(url, namen, today):
    tekst = teletekst_tekst(fetch(url))
    uit = parse_teletekst(tekst, namen, today)
    m = re.search(r"\b1/(\d)\b", tekst)
    for n in range(2, min(int(m.group(1)), 4) + 1 if m else 1):
        try:
            uit += parse_teletekst(teletekst_tekst(fetch(f"{url}/{n}")), namen, today)
        except Exception as e:
            print(f"WAARSCHUWING teletekst subpagina {n} niet te lezen: {e}")
    if DEBUG:
        print("Teletekst gevonden:", uit)
    return uit


def teletekst_toepassen(lijsten, cfg, namen, today):
    try:
        bewaard = dict(json.loads(DATA.read_text(encoding="utf-8")).get("td", {}).get("teletekst", {}))
    except Exception:
        bewaard = {}
    try:
        gevonden = haal_teletekst(cfg["teletekst"], namen, today)
    except Exception as e:
        print(f"WAARSCHUWING teletekst niet beschikbaar ({e}); alleen eerder bewaarde uitslagen en {cfg['programma']} tellen")
        gevonden = []
    fixtures = {(m["date"], m["home"], m["away"]) for l in lijsten.values() for m in l}
    for g in gevonden:
        sleutel = (g["date"], g["home"], g["away"])
        if sleutel in fixtures:
            bewaard["|".join(sleutel)] = g["score"]
        elif set(cfg["focus"]) & {g["home"], g["away"]}:
            print(f"::warning::teletekst: {g['home']} - {g['away']} ({g['date']}) staat niet in {cfg['programma']} "
                  f"(andere datum of verplaatst?)")
    for focus, lijst in lijsten.items():
        for m in lijst:
            tt = bewaard.get("|".join((m["date"], m["home"], m["away"])))
            if not tt:
                continue
            if m["score"] is None:
                m["score"] = tt
            elif m["score"] != tt:
                print(f"::warning::{cfg['programma']} zegt {m['score']}, teletekst {tt} voor {m['date']} {m['home']} - {m['away']}; "
                      f"jouw invoer wordt gebruikt")
    return bewaard


def parse_teletekst_stand(tekst):
    namen = sorted(set(TT_NAMEN.values()))
    rows = []
    for regel in tekst.splitlines():
        m = RE_TT_STAND.match(regel)
        if not m:
            continue
        naam = m.group(2)
        team = tt_club(naam, namen)
        if not team:
            raise ValueError(f"onbekende club in teletekst-stand: '{naam.strip()}' (voeg toe aan TT_NAMEN)")
        pos, gs, w, g, v, pt, dv, dtg = (int(x) for x in (m.group(1), *m.groups()[2:]))
        if w + g + v != gs or 3 * w + g != pt:
            raise ValueError(f"rij klopt rekenkundig niet: {regel.strip()}")
        rows.append({"pos": pos, "team": team, "gs": gs, "dv": dv, "dt": dtg, "ds": dv - dtg, "pt": pt})
    if len(rows) != TD_TEAMS or [r["pos"] for r in rows] != list(range(1, TD_TEAMS + 1)):
        raise ValueError(f"verwachtte {TD_TEAMS} rijen met posities 1 t/m {TD_TEAMS}, kreeg {len(rows)}")
    if len({r["team"] for r in rows}) != len(rows):
        raise ValueError("een club komt dubbel voor in de teletekst-stand")
    return rows


def haal_teletekst_stand(urls, today):
    laatste = None
    for url in urls:
        try:
            tekst = teletekst_tekst(fetch(url))
            rows = parse_teletekst_stand(tekst)
        except Exception as e:
            laatste = e
            if DEBUG:
                print(f"   teletekst-stand {url}: {e}")
            continue
        per = RE_TT_STAND_PER.search(tekst)
        if per:
            vandaag = dt.date.fromisoformat(today)
            dag, maand = int(per[1]), int(per[2])
            try:
                datum = dt.date(vandaag.year, maand, dag)
                if datum > vandaag:
                    datum = dt.date(vandaag.year - 1, maand, dag)
                leeftijd = (vandaag - datum).days
            except ValueError:
                leeftijd = 0
            if leeftijd > TT_STAND_MAX_DAGEN:
                laatste = ValueError(f"teletekst-stand is {leeftijd} dagen oud ({per[0]})")
                continue
        if DEBUG:
            print(f"Teletekst-stand via {url}: {per[0] if per else 'datum onbekend'} ({len(rows)} teams)")
        return rows, (f"teletekst {per[0]}" if per else "teletekst")
    raise ValueError(laatste or "geen teletekst-stand-URL ingesteld")


def to_int(s):
    s = s.strip().replace("\u2212", "-").replace("+", "")
    return int(s) if re.fullmatch(r"-?\d+", s) else None


def layouts(nums, need_goals):
    n, out = len(nums), []
    for gi in range(n):
        for i in range(n - 2):
            if gi in (i, i + 1, i + 2) or nums[i] + nums[i + 1] + nums[i + 2] != nums[gi]:
                continue
            p = 3 * nums[i] + nums[i + 1]
            for j in range(n):
                if nums[j] != p or j in (gi, i, i + 1, i + 2):
                    continue
                used = {gi, i, i + 1, i + 2, j}
                if not need_goals:
                    out.append((gi, i, j, None, None))
                    continue
                for x in range(n - 1):
                    y = x + 1
                    if x in used or y in used:
                        continue
                    if any(c not in used | {x, y} and nums[c] == nums[x] - nums[y] for c in range(n)):
                        out.append((gi, i, j, x, y))
    return out


def parse_standings(soup):
    from collections import Counter
    for table in soup.find_all("table"):
        raw = []
        for tr in table.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(cells) < 5 or to_int(cells[0]) is None:
                continue
            team_idx = next((i for i, c in enumerate(cells[1:], 1)
                             if re.search(r"[A-Za-z]{2}", c)), None)
            if team_idx is None:
                continue
            rest = cells[team_idx + 1:]
            goals = next((c for c in rest if re.fullmatch(r"\d+\s*[-:]\s*\d+", c)), None)
            nums = [to_int(c) for c in rest if to_int(c) is not None]
            if len(nums) < 3:
                continue
            raw.append((to_int(cells[0]), cells[team_idx], nums, goals, cells))
        if len(raw) < 4:
            continue
        codes = [t.split()[-1] for _, t, _, _, _ in raw if len(t.split()) > 1]
        if (len(codes) >= 0.8 * len(raw) and len(set(codes)) > 2
                and all(re.fullmatch(r"[A-Z0-9]{2,4}", c) for c in codes)):
            raw = [(p, t.rsplit(" ", 1)[0] if len(t.split()) > 1 else t, n, g, c) for p, t, n, g, c in raw]
        votes = Counter()
        for _, _, nums, goals, _ in raw:
            for lay in set(layouts(nums, goals is None)):
                votes[lay] += 1
        best = votes.most_common(1)[0][0] if votes else None
        if best and votes[best] < 0.6 * len(raw):
            best = None
        rows = []
        for pos, team, nums, goals, cells in raw:
            if best and len(nums) > max(i for i in best if i is not None):
                gi, i, j, x, y = best
                gs, pt = nums[gi], nums[j]
                dv, dt_ = ([int(v) for v in re.split(r"\s*[-:]\s*", goals)] if goals else [nums[x], nums[y]])
            else:
                gs, pt = nums[0], nums[-1]
                if goals:
                    dv, dt_ = [int(v) for v in re.split(r"\s*[-:]\s*", goals)]
                elif len(nums) >= 4:
                    dv, dt_ = nums[-4], nums[-3]
                else:
                    continue
            if DEBUG and len(rows) < 3:
                print("   stand rij:", cells, "->", gs, dv, dt_, pt)
            rows.append({"pos": pos, "team": team, "gs": gs,
                         "dv": dv, "dt": dt_, "ds": dv - dt_, "pt": pt})
        return rows
    raise ValueError("geen standtabel gevonden")


def parse_date(text):
    m = RE_ISO.search(text)
    if m:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    m = RE_DMY.search(text)
    if m:
        return dt.date(int(m[3]), int(m[2]), int(m[1]))
    for m in RE_DM_NAME.finditer(text):
        mon = MONTHS.get(m[2][:3].lower())
        if mon:
            year = int(m[3]) if m[3] else (SEASON_START_YEAR if mon >= 7 else SEASON_START_YEAR + 1)
            try:
                return dt.date(year, mon, int(m[1]))
            except ValueError:
                pass
    return None


def find_teams(text, names):
    low, taken, found = text.lower(), [], []
    for name in sorted(names, key=len, reverse=True):
        start = 0
        while True:
            i = low.find(name.lower(), start)
            if i < 0:
                break
            span = (i, i + len(name))
            if not any(span[0] < b and a < span[1] for a, b in taken):
                taken.append(span)
                found.append((i, name))
            start = i + 1
    return list(dict.fromkeys(n for _, n in sorted(found)))


def parse_matches(soup, names, focus):
    seen, out = set(), []
    for el in soup.find_all(["tr", "li", "article", "div", "a"]):
        text = el.get_text(" ", strip=True)
        if not text or len(text) > 300:
            continue
        teams = find_teams(text, names)
        if len(teams) != 2 or focus not in teams:
            continue
        date = None
        t = el.find("time")
        if t is not None and t.get("datetime"):
            date = parse_date(t["datetime"])
        date = date or parse_date(text)
        if date is None:
            prev = el.find_previous(string=lambda s: s and parse_date(s))
            date = parse_date(prev) if prev else None
        if date is None:
            continue
        clean = RE_ISO.sub(" ", RE_DMY.sub(" ", text))
        tm = RE_TIME.search(clean)
        clean2 = RE_TIME.sub(" ", clean)
        clean2 = RE_DM_NAME.sub(lambda m: " " if MONTHS.get(m[2][:3].lower()) else m[0], clean2)
        sc = RE_SCORE.search(clean2)
        score = f"{sc[1]}-{sc[2]}" if sc else None
        if score is None and date <= dt.date.today():
            rest = clean2
            for t_ in teams:
                rest = re.sub(re.escape(t_), " ", rest, flags=re.I)
            nums = re.findall(r"(?<![\w'])(\d{1,2})(?![\w'])", rest)
            if len(nums) == 2:
                score = f"{nums[0]}-{nums[1]}"
        key = (date, teams[0], teams[1])
        if key in seen:
            continue
        seen.add(key)
        out.append({"date": date.isoformat(), "time": f"{int(tm[1]):02d}:{tm[2]}" if tm else "",
                    "home": teams[0], "away": teams[1], "score": score})
        if DEBUG:
            print("   gevonden rij:", repr(text[:200]))
    return out


def pick(matches, today):
    played = [m for m in matches if m["score"] and m["date"] <= today]
    upcoming = [m for m in matches if not m["score"] and m["date"] >= today]
    last = max(played, key=lambda m: m["date"]) if played else None
    nxt = sorted(upcoming, key=lambda m: (m["date"], m["time"]))[:2]
    return {"last": last, "next": nxt}


def esc(s):
    return H.escape(str(s))


def fmt_date(iso, time=""):
    d = dt.date.fromisoformat(iso)
    s = f"{WEEKDAYS[d.weekday()]} {d.day} {MONTHS_NL[d.month - 1]}"
    return esc(s) + (f"<br>{esc(time)}" if time else "")


def team_html(name, focus):
    return f"<b>{esc(name)}</b>" if name == focus else esc(name)


def match_row(m, focus, invert=False):
    cls, label = "n", ""
    if m["score"]:
        a, b = [int(x) for x in m["score"].split("-")]
        mine, theirs = (a, b) if m["home"] == focus else (b, a)
        cls = "w" if mine > theirs else "l" if mine < theirs else "g"
        if invert:
            cls = {"w": "l", "l": "w"}.get(cls, cls)
        label = m["score"]
    else:
        label = "thuis" if m["home"] == focus else "uit"
    return (f'<div class="m"><div class="d">{fmt_date(m["date"], "" if m["score"] else m["time"])}</div>'
            f'<div class="t">{team_html(m["home"], focus)} - {team_html(m["away"], focus)}</div>'
            f'<div class="s {cls}">{esc(label)}</div></div>')


def match_block(info, focus, invert=False):
    h = '<div class="lab">Vorige uitslag</div>'
    h += match_row(info["last"], focus, invert) if info.get("last") else '<div class="d