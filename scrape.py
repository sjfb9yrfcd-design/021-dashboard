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
# Eigen domein? Zet hier je link, bijvoorbeeld "https://dashboard.voorbeeld.nl/". Leeg laten = automatisch
# afleiden uit je GitHub-repo (https://GEBRUIKER.github.io/REPO/). Nodig voor het plaatje bij het delen van de link.
SITE_URL = ""
HANDMATIG = ROOT / "handmatig.json"  # wedstrijden die je zelf invult als de bron ze mist
TEMPLATE = ROOT / "template.html"
DEBUG = "--debug" in sys.argv
KAMPIOEN_HANDMATIG = "--kampioen" in sys.argv  # handmatig doorgeven dat Feyenoord najaarskampioen is

# ---------------------------------------------------------------- instellingen
SEASON_START_YEAR = 2026  # seizoen 2026-2027 (voor datums zonder jaartal)
# Aantal wedstrijden per team in de O21-najaarscompetitie. None = automatisch: thuis en uit tegen
# elke tegenstander, dus 2 x (aantal teams - 1). Vul een getal in als het aantal anders is.
O21_TOTAL_GAMES = None
# Zoveel dagen na het behalen van de najaarstitel blijven banner en confetti staan; daarna alleen een subtiele badge.
FEEST_DAGEN = 14
# Vanaf deze datum toont de O21-kaart op het Overzicht de voorjaarscompetitie.
VOORJAAR_START = "2027-01-16"
# Tweede Divisie: aantal clubs, en hoe oud (in dagen) de teletekst-stand mag zijn voordat we terugvallen op vi.nl.
TD_TEAMS = 18
TT_STAND_MAX_DAGEN = 10

SECTIONS = {
    "o21": {
        # Voorjaarscompetitie: er is nog geen bron voor de stand, dus alle clubs staan op 0 punten uit 0 wedstrijden.
        # Zodra er een pagina is om te scrapen: zet hier een "stand_url" bij (de lijst hieronder wordt dan niet meer gebruikt).
        "voorjaar_clubs": ["Feyenoord O21", "PEC Zwolle O21", "SC Cambuur O21", "Willem II O21", "De Graafschap O21",
                           "FC Twente / Heracles O21", "Vitesse O21", "Excelsior O21"],
        "programma": "o21.json",  # wedstrijden en uitslagen vul je zelf in (zie o21.json); de stand komt van de site
        "focus": {
            "Feyenoord O21": ["https://www.feyenoord.com/nl/academy/teams/feyenoord-o21"],
        },
        "highlight": ["Feyenoord O21"],
    },
    "td": {
        "stand_url": "https://www.vi.nl/competities/tweede-divisie/2026-2027/stand",  # terugval als teletekst niet lukt
        # Eerst de stand van NOS Teletekst (pagina 833-2) proberen; de eerste URL die werkt wordt gebruikt.
        "stand_teletekst": ["https://nos.nl/teletekst/833/2", "https://nos.nl/teletekst/833-2"],
        "programma": "jong.json",  # programma van de Jong-teams (zie jong.json); de club-URL's hieronder worden dan niet meer gebruikt
        "teletekst": "https://nos.nl/teletekst/833",  # uitslagen van het weekend; vult lege scores in jong.json automatisch aan
        "focus": {
            "Jong Sparta": [
                "https://www.vi.nl/clubs/jong-sparta/wedstrijden",
            ],
            "Jong Almere City": [
                "https://www.vi.nl/clubs/jong-almere-city/wedstrijden",
            ],
        },
        "highlight": ["Jong Sparta", "Jong Almere City"],
    },
}

# Alleen voor de tabellen: lange namen korter weergeven (links de naam op de site, rechts de korte naam)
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


# ---------------------------------------------------------------- ophalen
def fetch(url):
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    if DEBUG:
        d = ROOT / "debug"
        d.mkdir(exist_ok=True)
        name = re.sub(r"[^a-z0-9]+", "_", url.lower())[-80:] + ".html"
        (d / name).write_text(r.text, encoding="utf-8")
    return BeautifulSoup(r.text, "html.parser")


# ---------------------------------------------------------------- teletekst (uitslagen en stand Tweede Divisie)
# NOS Teletekst pagina 833 toont de uitslagen van het weekend in vaste kolommen, met afgekorte clubnamen.
# Pagina 833-2 toont de stand. Links de naam in teletekst (kleine letters), rechts de naam zoals in de stand.
TT_NAMEN = {
    "gvvv": "GVVV", "bvv barendrecht": "Barendrecht", "ijsselm'vogels": "IJsselmeervogels", "jong sparta": "Jong Sparta",
    "quick boys": "Quick Boys", "de treffers": "De Treffers", "rohda raalte": "Rohda Raalte", "hsv hoek": "Hoek",
    "kloetinge": "Kloetinge", "jong almere c.": "Jong Almere City", "kozakken boys": "Kozakken Boys", "afc": "AFC",
    "rijnsburgse b.": "Rijnsburgse Boys", "spakenburg": "Spakenburg", "koninklijke hfc": "HFC",
    "rkav volendam": "Volendam (amateurs)", "hhc hardenberg": "HHC", "katwijk": "Katwijk",
    # afkortingen zoals ze op de standpagina (833-2) staan
    "barendrecht": "Barendrecht", "ijss'vogels": "IJsselmeervogels", "jong almere": "Jong Almere City",
    "kon.hfc": "HFC", "kozakken b.": "Kozakken Boys", "rijnsburg.b.": "Rijnsburgse Boys",
    "rkav v'dam": "Volendam (amateurs)", "hhc har'berg": "HHC",
}
TT_DAGEN = {"maandag": 0, "dinsdag": 1, "woensdag": 2, "donderdag": 3, "vrijdag": 4, "zaterdag": 5, "zondag": 6}
RE_TT_DAG = re.compile(r"^\s*(maandag|dinsdag|woensdag|donderdag|vrijdag|zaterdag|zondag)\s*:?\s*$", re.I)
RE_TT_RIJ = re.compile(r"^\s*(\S.*?)\s+(\d{1,2}|afg)\s+(\S.*?)\s+(\d{1,2}|afg)\s*$")
# Standrij: "1. Quick Boys   17 15  1  1  46  41-10" = positie, naam, gespeeld, w, g, v, punten, doelpunten
RE_TT_STAND = re.compile(
    r"^\s*(\d{1,2})\.\s+(\S.*?)\s*(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,3})\s+(\d{1,3})\s*-\s*(\d{1,3})\s*$")
RE_TT_STAND_PER = re.compile(r"stand per (\d{1,2})/(\d{1,2})", re.I)


def tt_club(naam, namen):
    """Clubnaam uit de teletekst omzetten naar de naam in de stand; None als de club onbekend is."""
    schoon = naam.replace("\u2019", "'").replace("\u00b4", "'").replace("`", "'").strip()
    sleutel = re.sub(r"\s+", " ", schoon.lower())
    if sleutel in TT_NAMEN:
        return TT_NAMEN[sleutel]
    dichtbij = difflib.get_close_matches(schoon, list(namen), n=1, cutoff=0.75)
    return dichtbij[0] if dichtbij else None


def laatste_dag(dagnaam, vandaag):
    """Datum van de meest recente dag met die naam (vandaag meegeteld)."""
    doel = TT_DAGEN[dagnaam.lower()]
    return vandaag - dt.timedelta(days=(vandaag.weekday() - doel) % 7)


def parse_teletekst(tekst, namen, today):
    """Leest teletekst-tekst en geeft [{"date","home","away","score"}] voor gespeelde wedstrijden (score "2-1").

    Afgelaste wedstrijden (afg) worden overgeslagen. Rijen met onbekende clubs (bijv. een andere competitie op een
    vervolgpagina) worden genegeerd."""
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
            if {h, a} & set(SECTIONS["td"]["highlight"]):  # alleen melden als het een Jong-team is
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
    """Haalt de teletekstpagina (en eventuele vervolgsubpagina's) op en geeft de gespeelde wedstrijden."""
    tekst = teletekst_tekst(fetch(url))
    uit = parse_teletekst(tekst, namen, today)
    m = re.search(r"\b1/(\d)\b", tekst)  # "1/2" = pagina bestaat uit 2 subpagina's
    for n in range(2, min(int(m.group(1)), 4) + 1 if m else 1):
        try:
            uit += parse_teletekst(teletekst_tekst(fetch(f"{url}/{n}")), namen, today)
        except Exception as e:
            print(f"WAARSCHUWING teletekst subpagina {n} niet te lezen: {e}")
    if DEBUG:
        print("Teletekst gevonden:", uit)
    return uit


def teletekst_toepassen(lijsten, cfg, namen, today):
    """Vult lege scores in de programma's aan met teletekst-uitslagen en geeft de bewaarde uitslagen terug.

    Gevonden uitslagen worden bewaard in data.json (de teletekstpagina wordt elke week overschreven). Een score die je
    zelf in het programmabestand invult, wint altijd."""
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


# ---------------------------------------------------------------- teletekst: stand (833-2)
def parse_teletekst_stand(tekst):
    """Leest de stand van teletekst (833-2) en geeft de rijen in dezelfde vorm als parse_standings.

    Geeft een ValueError als er iets niet klopt (onbekende club, rekenfout, niet alle clubs gevonden); de aanroeper
    valt dan terug op de stand van vi.nl."""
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
    """Probeert de teletekst-stand-URL's een voor een. Geeft (rijen, 'per dd/mm'); ValueError/fout als niets lukt."""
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


# ---------------------------------------------------------------- stand
def to_int(s):
    s = s.strip().replace("\u2212", "-").replace("+", "")
    return int(s) if re.fullmatch(r"-?\d+", s) else None


def layouts(nums, need_goals):
    """Alle indelingen (kolompositie van gespeeld, w/g/v, punten, doelpunten) die rekenkundig kloppen.

    Controle: gewonnen + gelijk + verloren = gespeeld, punten = 3 x gewonnen + gelijk,
    en doelpunten voor - tegen = doelsaldo.
    """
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
    """Zoekt de eerste tabel met rijen als: positie, team, cijfers..., punten.

    De kolomvolgorde hoeft niet bekend te zijn: per tabel wordt de indeling gekozen die voor de meeste
    rijen rekenkundig klopt.
    """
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
        # Sommige sites zetten een afkorting achter de clubnaam ("Jong Sparta SP2"): die halen we weg
        codes = [t.split()[-1] for _, t, _, _, _ in raw if len(t.split()) > 1]
        if (len(codes) >= 0.8 * len(raw) and len(set(codes)) > 2
                and all(re.fullmatch(r"[A-Z0-9]{2,4}", c) for c in codes)):
            raw = [(p, t.rsplit(" ", 1)[0] if len(t.split()) > 1 else t, n, g, c) for p, t, n, g, c in raw]
        votes = Counter()
        for _, _, nums, goals, _ in raw:
            for lay in set(layouts(nums, goals is None)):
                votes[lay] += 1
        best = votes.most_common(1)[0][0] if votes else None
        if best and votes[best] < 0.6 * len(raw):  # te weinig rijen sluiten aan: terugvallen op de eenvoudige indeling
            best = None
        rows = []
        for pos, team, nums, goals, cells in raw:
            if best and len(nums) > max(i for i in best if i is not None):
                gi, i, j, x, y = best
                gs, pt = nums[gi], nums[j]
                dv, dt_ = ([int(v) for v in re.split(r"\s*[-:]\s*", goals)] if goals else [nums[x], nums[y]])
            else:  # terugval als er geen sluitende indeling is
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


# ---------------------------------------------------------------- wedstrijden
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
    """Teams in volgorde van voorkomen; langste namen eerst, zodat 'Volendam (amateurs)' wint van 'Volendam'."""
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
        if date is None:  # datum staat soms in een kop boven de wedstrijd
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
            # sommige sites zetten de twee cijfers los van elkaar, zonder streepje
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
                    "home": teams[0], "away": teams[1],
                    "score": score})
        if DEBUG:
            print("   gevonden rij:", repr(text[:200]))
    return out


def pick(matches, today):
    played = [m for m in matches if m["score"] and m["date"] <= today]
    upcoming = [m for m in matches if not m["score"] and m["date"] >= today]
    last = max(played, key=lambda m: m["date"]) if played else None
    nxt = sorted(upcoming, key=lambda m: (m["date"], m["time"]))[:2]
    return {"last": last, "next": nxt}


# ---------------------------------------------------------------- bouwen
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
        if invert:  # bij de Jong-teams is een verlies gunstig voor Feyenoord
            cls = {"w": "l", "l": "w"}.get(cls, cls)
        label = m["score"]
    else:
        label = "thuis" if m["home"] == focus else "uit"
    return (f'<div class="m"><div class="d">{fmt_date(m["date"], "" if m["score"] else m["time"])}</div>'
            f'<div class="t">{team_html(m["home"], focus)} - {team_html(m["away"], focus)}</div>'
            f'<div class="s {cls}">{esc(label)}</div></div>')


def match_block(info, focus, invert=False):
    h = '<div class="lab">Vorige uitslag</div>'
    h += match_row(info["last"], focus, invert) if info.get("last") else '<div class="d">Niet gevonden</div>'
    h += '<div class="lab">Volgende wedstrijden</div>'
    h += "".join(match_row(m, focus, invert) for m in info.get("next", [])) or '<div class="d">Niet gevonden</div>'
    return h


def table_html(rows, highlight, cls, strip=""):
    head = ("<thead><tr><th>#</th><th>Team</th><th title='Gespeeld'>GS</th><th>DV</th>"
            "<th>DT</th><th>DS</th><th>Pt</th></tr></thead>")
    body = ""
    for r in rows:
        row_cls = f' class="{cls}"' if any(h.lower() == r["team"].lower() for h in highlight) else ""
        ds = f'{r["ds"]:+d}' if r["ds"] else "0"
        shown = SHORT_NAMES.get(r["team"], r["team"])
        if strip and shown.endswith(strip):
            shown = shown[: -len(strip)]
        body += (f'<tr{row_cls}><td>{r["pos"]}</td><td title="{esc(r["team"])}">{esc(shown)}</td><td>{r["gs"]}</td>'
                 f'<td>{r["dv"]}</td><td>{r["dt"]}</td><td>{ds}</td><td class="pt">{r["pt"]}</td></tr>')
    return f"<table>{head}<tbody>{body}</tbody></table>"


def punten(n):
    return f"{n} punt" if n == 1 else f"{n} punten"


def o21_najaar(data):
    """De bevroren stand van de afgesloten najaarscompetitie (data["o21_najaar"]). Valt terug op data["o21"]["table"]
    voor een data.json van vóór de voorjaarscompetitie."""
    return data.get("o21_najaar") or data["o21"]["table"]


def o21_tabellen_html(data):
    """(voorjaarstabel, najaarstabel) als HTML voor de O21-pagina."""
    hl = SECTIONS["o21"]["highlight"]
    voor = data["o21"]["table"]
    nog_niet = " \u00b7 nog niet gestart" if all(r["gs"] == 0 for r in voor) else ""
    return (f'<div class="lab">Voorjaarscompetitie{nog_niet}</div>' + table_html(voor, hl, "me", " O21"),
            '<div class="lab" style="margin-top:18px">Najaarscompetitie (afgesloten)</div>'
            + table_html(o21_najaar(data), hl, "me", " O21"))


def is_najaarskampioen(table, total_games=None):
    """True als Feyenoord O21 wiskundig niet meer te achterhalen is in de najaarscompetitie.

    Alle concurrenten kunnen met hun resterende wedstrijden maximaal (punten + 3 x resterend) halen;
    Feyenoord moet daar strikt boven staan (bij gelijk aantal punten telt het nog niet als zeker).
    """
    fey = next((r for r in table if r["team"] == "Feyenoord O21"), None)
    others = [r for r in table if r["team"] != "Feyenoord O21"]
    if not fey or not others:
        return False
    total = total_games or O21_TOTAL_GAMES or 2 * (len(table) - 1)
    best_rival = max(r["pt"] + 3 * max(total - r["gs"], 0) for r in others)
    return fey["pt"] > best_rival


def markeer_kampioen(data, today, handmatig=False):
    """Legt vast (in data.json) sinds wanneer Feyenoord najaarskampioen is. Wordt nooit meer overschreven.

    handmatig=True (via `python scrape.py --kampioen`) legt de titel vast, ook als de bron nog niet bijgewerkt is."""
    if "najaarskampioen" in data:
        return
    if handmatig:
        data["najaarskampioen"] = {"sinds": today, "handmatig": True}
    elif is_najaarskampioen(o21_najaar(data)):
        data["najaarskampioen"] = {"sinds": today}


def kampioen_dagen(data, today=None):
    """None = niet kampioen; anders het aantal dagen sinds de titel (0 = vandaag)."""
    sinds = data.get("najaarskampioen", {}).get("sinds")
    if not sinds:  # nog niet vastgelegd, maar wel zeker volgens de huidige tabel
        return 0 if is_najaarskampioen(o21_najaar(data)) else None
    today = today or dt.date.today()
    return max((today - dt.date.fromisoformat(sinds)).days, 0)


def jong_referentie(td):
    """De club waarop het laagst geklasseerde Jong-team moet inlopen: de 8e club zonder Jong-team.

    Feyenoord heeft genoeg aan \u00e9\u00e9n Jong-team in het rechterrijtje. Dat lukt alleen niet als allebei de Jong-teams
    in het linkerrijtje (plek 1 t/m 9) eindigen; er blijven dan 7 plekken over voor de overige clubs. Zolang er nog
    geen Jong-team in de top 8 staat is dit dus de nummer 8; staat er al \u00e9\u00e9n in de top 8, dan is het de nummer 9."""
    namen = SECTIONS["td"]["highlight"]
    jong = [r for r in td if r["team"] in namen]
    rest = sorted((r for r in td if r["team"] not in namen), key=lambda r: r["pos"])
    index = 9 - len(jong)
    return rest[index] if jong and len(rest) > index else None


def jong_status(td):
    """Laagst geklasseerde Jong-team en zijn afstand (in punten) tot de referentie (zie jong_referentie)."""
    jong = [r for r in td if r["team"] in SECTIONS["td"]["highlight"]]
    ref = jong_referentie(td)
    if not jong or not ref:
        return None
    low = max(jong, key=lambda r: r["pos"])
    return {"team": low["team"], "pos": low["pos"], "pt": low["pt"], "gap": ref["pt"] - low["pt"],
            "referentie": ref["team"], "ref_pos": ref["pos"], "ref_pt": ref["pt"]}


# Eenmalige aanvulling: afstand van beide Jong-teams tot de nummer 8/9 in rondes waarvan alleen het laagste
# Jong-team bewaard was. Wordt alleen gebruikt als een ronde nog geen "teams" heeft.
HISTORIE_AANVULLING = {13: {"Jong Sparta": 6, "Jong Almere City": 7}}


def update_historie(data, today):
    """Bewaart per speelronde de positie van het laagste Jong-team en de afstand tot de nummer 8/9, plus de
    afstand van beide Jong-teams ("teams", voor de grafiek).

    De speelronde is het mediane aantal gespeelde wedstrijden in de Tweede Divisie. Binnen dezelfde ronde
    wordt de laatste stand bewaard, zodat de waarde aan het eind van de ronde blijft staan."""
    td = data["td"]["table"]
    status = jong_status(td)
    if not td or not status:
        return
    ronde = statistics.median_low([r["gs"] for r in td])
    ref_pt = status["ref_pt"]
    teams = {r["team"]: {"pos": r["pos"], "pt": r["pt"], "gap": ref_pt - r["pt"]}
             for r in td if r["team"] in SECTIONS["td"]["highlight"]}
    historie = data.setdefault("historie", {})
    historie[str(ronde)] = dict(status, ronde=ronde, datum=today, teams=teams)
    for r, gaps in HISTORIE_AANVULLING.items():
        e = historie.get(str(r))
        if e is not None and "teams" not in e:
            e["teams"] = {naam: {"gap": g} for naam, g in gaps.items()}


JONG_KLEUREN = {"Jong Sparta": ("var(--red)", ""), "Jong Almere City": ("var(--ink)", "6 4")}


def verloop_jong_svg(hist):
    """Lijngrafiek: afstand in punten tot de nummer 8/9 per speelronde, voor elk Jong-team een eigen lijn.

    Hoger = verder van het linkerrijtje = gunstig voor Feyenoord. De nul-lijn is de nummer 8/9 zelf."""
    rondes = [e for e in hist if e.get("teams")]
    if len(rondes) < 2:
        return ""
    namen = [n for n in SECTIONS["td"]["highlight"] if any(n in e["teams"] for e in rondes)]
    waarden = [e["teams"][n]["gap"] for e in rondes for n in namen if n in e["teams"]]
    lo, hi = min(0, min(waarden)), max(waarden)
    stap = next(z for z in (1, 2, 5, 10, 20) if (hi - lo) / z <= 5)
    lo, hi = (lo // stap) * stap, -(-hi // stap) * stap
    W, H, L, R, T, B = 320, 208, 28, 16, 16, 38
    n = len(rondes)
    x = lambda i: L + (W - L - R) * (i / (n - 1) if n > 1 else 0.5)
    y = lambda v: T + (H - T - B) * (1 - (v - lo) / (hi - lo))
    delen = []
    for t in range(lo, hi + 1, stap):
        zwaar = t == 0
        delen.append(f'<line x1="{L}" y1="{y(t):.1f}" x2="{W - R}" y2="{y(t):.1f}" stroke="var(--mute)" '
                     f'stroke-width="{1.2 if zwaar else 0.5}" opacity="{0.9 if zwaar else 0.35}"/>'
                     f'<text x="{L - 5}" y="{y(t) + 3.5:.1f}" text-anchor="end" font-size="10" fill="var(--mute)">{t}</text>')
    toon = set(range(n)) if n <= 10 else {0, n - 1}
    for k, naam in enumerate(namen):
        kleur, streep = JONG_KLEUREN.get(naam, ("var(--red)", ""))
        punten_ = [(i, e["teams"][naam]["gap"]) for i, e in enumerate(rondes) if naam in e["teams"]]
        poly = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in punten_)
        dash = f' stroke-dasharray="{streep}"' if streep else ""
        delen.append(f'<polyline points="{poly}" fill="none" stroke="{kleur}" stroke-width="2"{dash}/>')
        for i, v in punten_:
            # het team met de hoogste waarde in die ronde krijgt het label boven de stip, de ander eronder (gelijk:
            # het eerste team boven), zodat de labels elkaar en de lijnen niet overlappen
            anderen = [rondes[i]["teams"][m]["gap"] for m in namen if m != naam and m in rondes[i]["teams"]]
            boven = all(v > a or (v == a and k == 0) for a in anderen)
            ry = y(v) - 7 if boven else y(v) + 15
            delen.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="3.2" fill="{kleur}"><title>Ronde {rondes[i]["ronde"]}: '
                         f'{esc(naam)} {v} punten</title></circle>'
                         + (f'<text x="{x(i):.1f}" y="{ry:.1f}" text-anchor="middle" font-size="10" font-weight="700" '
                            f'fill="{kleur}">{v}</text>' if i in toon or i == punten_[-1][0] else ""))
    stappen = 1 if n <= 8 else 2
    for i, e in enumerate(rondes):
        if i % stappen == 0 or i == n - 1:
            delen.append(f'<text x="{x(i):.1f}" y="{H - 16}" text-anchor="middle" font-size="10" fill="var(--mute)">{e["ronde"]}</text>')
    delen.append(f'<text x="{(L + W - R) / 2:.1f}" y="{H - 4}" text-anchor="middle" font-size="9" fill="var(--mute)">speelronde</text>')
    legenda = "".join(
        f'<span style="display:inline-flex;align-items:center;gap:6px;margin-right:16px"><svg width="26" height="8" aria-hidden="true">'
        f'<line x1="0" y1="4" x2="26" y2="4" stroke="{JONG_KLEUREN.get(nm, ("var(--red)", ""))[0]}" stroke-width="2"'
        + (f' stroke-dasharray="{JONG_KLEUREN.get(nm, ("", ""))[1]}"' if JONG_KLEUREN.get(nm, ("", ""))[1] else "")
        + f'/></svg>{esc(nm)}</span>' for nm in namen)
    return (f'<div style="font-size:13px;margin-bottom:6px">{legenda}</div>'
            f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Punten achter de nummer 8 of 9 per speelronde, per Jong-team" '
            f'style="width:100%;max-width:560px;height:auto">' + "".join(delen) + "</svg>"
            + cijfers_tabel(["Ronde"] + namen, [[e["ronde"]] + [e["teams"][m]["gap"] if m in e["teams"] else "-" for m in namen]
                                                for e in rondes]))


def verloop_svg(hist):
    W, H, P = 300, 96, 16
    ys = [e["gap"] for e in hist]
    lo, hi = min(ys), max(ys)
    span = max(hi - lo, 1)
    n = len(hist)
    pts = [(P + (W - 2 * P) * i / (n - 1), P + (H - 2 * P - 8) * (1 - (e["gap"] - lo) / span))
           for i, e in enumerate(hist)]
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    toon = set(range(n)) if n <= 12 else {0, n - 1, ys.index(lo), ys.index(hi)}
    dots = "".join(
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="var(--red)"><title>Ronde {e["ronde"]}: '
        f'{e["gap"]} punten</title></circle>'
        + (f'<text x="{x:.1f}" y="{y - 7:.1f}" text-anchor="middle" font-size="10" fill="var(--ink)">{e["gap"]}</text>'
           if i in toon else "")
        for i, ((x, y), e) in enumerate(zip(pts, hist)))
    return (f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Punten tot het linkerrijtje per speelronde" '
            f'style="width:100%;max-width:520px;height:auto;margin-top:12px">'
            f'<polyline points="{poly}" fill="none" stroke="var(--red)" stroke-width="2"/>{dots}'
            f'<text x="{P}" y="{H - 2}" font-size="10" fill="var(--mute)">ronde {hist[0]["ronde"]}</text>'
            f'<text x="{W - P}" y="{H - 2}" text-anchor="end" font-size="10" fill="var(--mute)">'
            f'ronde {hist[-1]["ronde"]}</text></svg>'
            + cijfers_tabel(["Ronde", "Punten tot het linkerrijtje"], [[e["ronde"], e["gap"]] for e in hist]))


def jong_afstand_tekst(td, row):
    """Afstand van een Jong-team tot het linkerrijtje, als korte tekst (gerekend tot jong_referentie)."""
    ref = jong_referentie(td)
    nr10 = next((r for r in td if r["pos"] == 10), None)
    if row["pos"] > 9 and ref:
        gap = max(ref["pt"] - row["pt"], 0)
        naam = esc(SHORT_NAMES.get(ref["team"], ref["team"]))
        if gap == 0:
            return f"gelijk met het linkerrijtje (nr. {ref['pos']}: {naam})"
        return f"{punten(gap)} van het linkerrijtje (nr. {ref['pos']}: {naam})"
    if nr10:
        return f"in het linkerrijtje, {punten(max(row['pt'] - nr10['pt'], 0))} boven het rechterrijtje"
    return "in het linkerrijtje"


def volgende_regel(info, focus):
    """Eén regel met de eerstvolgende wedstrijd, voor op het overzicht."""
    nxt = (info or {}).get("next") or []
    if not nxt:
        return ""
    m = nxt[0]
    d = dt.date.fromisoformat(m["date"])
    wanneer = f"{WEEKDAYS[d.weekday()]} {d.day} {MONTHS_NL[d.month - 1]}" + (f" {m['time']}" if m.get("time") else "")
    thuis = m["home"] == focus
    tegen = (m["away"] if thuis else m["home"]).removesuffix(" O21")
    return f'<p class="nx">Volgende: {esc(wanneer)} \u00b7 {esc(tegen)} ({"thuis" if thuis else "uit"})</p>'


def overzicht_html(data):
    """Korte samenvatting voor het tabblad Overzicht: Feyenoord O21 en de twee Jong-teams."""
    o21, td = o21_najaar(data), data["td"]["table"]
    kaarten = []
    voorjaar = dt.date.today().isoformat() >= VOORJAAR_START
    if voorjaar:
        o21 = data["o21"]["table"]
    competitie = "voorjaarscompetitie" if voorjaar else "najaarscompetitie"

    fey = next((r for r in o21 if r["team"] == "Feyenoord O21"), None)
    if fey:
        pill = ' <span class="pill">\U0001F3C6 Najaarskampioen</span>' if kampioen_dagen(data) is not None else ""
        anderen = sorted((r for r in o21 if r is not fey), key=lambda r: r["pos"])
        # zolang er geen voorjaarsstand is (iedereen 0 gespeeld) tonen we geen plaats of punten
        gestart = any(r["gs"] for r in o21)
        if not gestart:
            gap = ""
        elif fey["pos"] == 1 and anderen:
            tweede = anderen[0]
            gap = f'{punten(fey["pt"] - tweede["pt"])} voor op nr. 2 ({esc(SHORT_NAMES.get(tweede["team"], tweede["team"]).removesuffix(" O21"))})'
        elif anderen:
            kop = min(o21, key=lambda r: r["pos"])
            gap = f'{punten(kop["pt"] - fey["pt"])} achter op nr. 1'
        else:
            gap = ""
        kaarten.append(
            f'<div class="card sum"><h3>Feyenoord O21{pill}</h3>'
            f'<div class="big">{str(fey["pos"]) + "e" if gestart else "\u2013"}<small>{competitie}</small></div>'
            + (f'<p class="kv">{punten(fey["pt"])} uit {fey["gs"]} wedstrijden</p>' if gestart
               else '<p class="kv">Stand nog niet beschikbaar</p>')
            + (f'<p class="gap">{gap}</p>' if gap else "")
            + volgende_regel(data["o21"]["matches"].get("Feyenoord O21"), "Feyenoord O21")
            + '<a class="more" href="#o21">Volledige stand \u2192</a></div>')

    jong = [r for r in td if r["team"] in SECTIONS["td"]["highlight"]]
    laagste = max(jong, key=lambda r: r["pos"])["team"] if jong else None
    for naam in SECTIONS["td"]["focus"]:
        row = next((r for r in td if r["team"] == naam), None)
        if not row:
            continue
        pill = ' <span class="pill">laagst geklasseerd</span>' if naam == laagste else ""
        kaarten.append(
            f'<div class="card sum"><h3>{esc(naam)}{pill}</h3>'
            f'<div class="big">{row["pos"]}e<small>Tweede Divisie</small></div>'
            f'<p class="kv">{punten(row["pt"])} uit {row["gs"]} wedstrijden</p>'
            f'<p class="gap">{jong_afstand_tekst(td, row)}</p>'
            + volgende_regel(data["td"]["matches"].get(naam), naam)
            + '<a class="more" href="#tweede-divisie">Volledige stand \u2192</a></div>')
    return '<h2 class="vh">Stand van zaken</h2><div class="sums">' + "".join(kaarten) + "</div>"


def historie_html(data):
    hist = sorted(data.get("historie", {}).values(), key=lambda e: e["ronde"])
    if not hist:
        return ""
    rows, prev = [], None
    for e in hist:
        if prev is None:
            delta = "\u2013"
        else:
            d = e["gap"] - prev["gap"]
            delta = ("0" if d == 0 else f'<span class="up">+{d}</span>' if d > 0
                     else f'<span class="down">\u2212{-d}</span>')
        afstand = "links" if e["pos"] <= 9 else str(e["gap"])
        wie = f' title="Tot nr. {e["ref_pos"]}: {esc(e["referentie"])} ({e["ref_pt"]} pt)"' if e.get("referentie") else ""
        rows.append(f'<tr><td>{e["ronde"]}</td><td title="{esc(e["team"])}">{esc(e["team"])}</td>'
                    f'<td>{e["pos"]}</td><td>{e["pt"]}</td><td class="pt"{wie}>{afstand}</td><td>{delta}</td></tr>')
        prev = e
    tabel = ("<table><thead><tr><th>Ronde</th><th>Laagste Jong-team</th><th>Pos</th><th>Pt</th>"
             "<th title='Punten tot het linkerrijtje'>Afst.</th><th title='Verandering t.o.v. vorige ronde'>\u0394</th>"
             "</tr></thead><tbody>" + "".join(reversed(rows)) + "</tbody></table>")
    grafiek = verloop_svg(hist) if len(hist) >= 3 else ""
    uitleg = ('<p class="uitleg">Afst. = punten van het laagste Jong-team tot de 8e club zonder Jong-team (de nummer 8, '
              'of de nummer 9 als een Jong-team al in de top 8 staat), want beide Jong-teams moeten in het linkerrijtje '
              'eindigen om Feyenoord tegen te houden; &Delta; = verandering ten opzichte van de vorige ronde. Een grotere afstand (groen) is gunstig voor Feyenoord, een kleinere (rood) niet. '
              'Per speelronde wordt de laatst bekende stand bewaard.</p>')
    jong_grafiek = verloop_jong_svg(hist)
    kaart = ('<h2 class="j">Afstand per Jong-team</h2><div class="grid"><div class="card">' + jong_grafiek
             + '<p class="uitleg">Punten achter de nummer 8 (of de nummer 9 als een Jong-team al in de top 8 staat); '
               'hoger is gunstiger voor Feyenoord. De dikke lijn bij 0 is de nummer 8/9 zelf: onder die lijn staat een '
               'Jong-team boven de referentie.</p></div></div>') if jong_grafiek else ""
    return (kaart + '<h2 class="j">Jong-teams: verloop per speelronde</h2><div class="grid"><div class="card scroll">'
            + tabel + grafiek + uitleg + '</div></div>')


def feest_html(data, today=None):
    """Feestelijke extra's (gouden banner, confetti, trofee bij de naam) zodra Feyenoord najaarskampioen is."""
    dagen = kampioen_dagen(data, today)
    if dagen is None:
        return ""
    if dagen >= FEEST_DAGEN:  # subtiel: alleen een kleine badge, geen confetti
        return '<div class="badge">\U0001F3C6 Najaarskampioen O21</div>'
    kleuren = ["#d4111c", "#f5c518", "#9e0c14", "#ffe27a", "var(--ink)"]
    stukjes = []
    for i in range(40):  # vaste waarden (geen random), zodat de pagina niet elke run verandert
        breed = 6 + (i % 4) * 3
        stukjes.append(
            f'<i style="left:{(i * 37) % 100}%;width:{breed}px;height:{breed + 4}px;'
            f'background:{kleuren[i % len(kleuren)]};animation-duration:{4 + (i % 5) * 0.7:.1f}s;'
            f'animation-delay:{(i % 10) * 0.35:.2f}s"></i>')
    return ('<div class="feest">\U0001F3C6 Feyenoord O21 is najaarskampioen!</div>'
            '<style>tr.me td:nth-child(2)::after{content:" \U0001F3C6"}</style>'
            '<div class="confetti" aria-hidden="true">' + "".join(stukjes) + '</div>')


def promotie_html(data):
    """Uitlegblok over promotie, met de actuele rangschikking van Feyenoord O21 en de Jong-teams."""
    o21 = o21_najaar(data)
    td = data["td"]["table"]
    feyenoord = next((r for r in o21 if r["team"] == "Feyenoord O21"), None)
    pos_fey = f'op de <b>{feyenoord["pos"]}e</b> plek' if feyenoord else "<b>onbekend</b>"
    kampioen = ("<b>Feyenoord is niet meer te achterhalen in de najaarscompetitie en is dus "
                "najaarskampioen! Op naar de voorjaarscompetitie.</b> "
                if kampioen_dagen(data) is not None else "")

    jong = [r for r in td if r["team"] in SECTIONS["td"]["highlight"]]
    if jong:
        low = max(jong, key=lambda r: r["pos"])
        ref = jong_referentie(td)
        nr10 = next((r for r in td if r["pos"] == 10), None)
        if low["pos"] > 9 and ref:
            gap = max(ref["pt"] - low["pt"], 0)
            naam = esc(SHORT_NAMES.get(ref["team"], ref["team"]))
            afstand = (f'op gelijke stand met het linkerrijtje (nr. {ref["pos"]}: {naam})' if gap == 0
                       else f'op <b>{punten(gap)}</b> van het linkerrijtje (nr. {ref["pos"]}: {naam})')
        elif nr10:
            afstand = f'nog in het linkerrijtje, <b>{punten(low["pt"] - nr10["pt"])}</b> boven het rechterrijtje'
        else:
            afstand = "in het linkerrijtje"
        tweede = (f'Op dit moment is <b>{esc(low["team"])}</b> het laagst geklasseerde Jong-team in de '
                  f'Tweede Divisie, op de <b>{low["pos"]}e</b> plek, {afstand}. Omdat Feyenoord maar \u00e9\u00e9n Jong-team in het '
                  'rechterrijtje nodig heeft, telt de afstand tot de 8e club zonder Jong-team (de nummer 8, of de '
                  'nummer 9 als een Jong-team al in de top 8 staat).')
    else:
        tweede = "De positie van de Jong-teams is op dit moment niet bekend."

    return ('<div class="card info">'
            "<p>Om te kunnen promoveren moet er aan twee voorwaarden worden voldaan.</p>"
            "<p>Ten eerste moet Feyenoord algeheel kampioen worden van de O21-competitie. Deze competitie is "
            "gesplitst in een najaarscompetitie en een voorjaarscompetitie. In de najaarscompetitie staat "
            f"Feyenoord {pos_fey}. {kampioen}Als een club beide competities wint is zij automatisch algeheel kampioen. "
            "Anders volgt een beslissingswedstrijd.</p>"
            "<p>Ten tweede moet \u00e9\u00e9n van de twee Jong-ploegen in de Tweede Divisie minimaal in het "
            f"rechterrijtje eindigen. {tweede}</p>"
            "<p>Als dat zo is, dan volgt een play off over twee wedstrijden. Wat ook nog kan is dat een Jong "
            "team 17e of 18e eindigt. Indien dat het geval is hoeft de algeheel kampioen van de O21-competitie "
            "geen beslissingswedstrijd te spelen.</p></div>")


def site_url():
    """Absolute basis-URL van de site, met slash aan het eind. WhatsApp e.d. willen een volledige link voor het
    deelplaatje. Lokaal draaien zonder SITE_URL geeft een lege tekst (dan is de link relatief)."""
    if SITE_URL:
        return SITE_URL.rstrip("/") + "/"
    repo = os.environ.get("GITHUB_REPOSITORY", "")  # "gebruiker/repo", wordt door GitHub Actions gezet
    if "/" in repo:
        gebruiker, naam = repo.split("/", 1)
        pagina = f"{gebruiker.lower()}.github.io"
        return f"https://{pagina}/" + ("" if naam.lower() == pagina else f"{naam}/")
    return ""


# ---------------------------------------------------------------- toegankelijkheid
AFKORTINGEN = {"#": "Positie", "GS": "Gespeeld", "DV": "Doelpunten voor", "DT": "Doelpunten tegen",
               "DS": "Doelsaldo", "Pt": "Punten", "Pos": "Positie", "Afst.": "Punten tot het linkerrijtje",
               "\u0394": "Verandering t.o.v. vorige ronde"}


def cijfers_tabel(koppen, rijen):
    """De waarden van een grafiek als uitklapbare tabel, voor wie de grafiek niet kan zien of lezen."""
    kop = "".join(f"<th>{esc(k)}</th>" for k in koppen)
    body = "".join("<tr>" + "".join(f"<td>{esc(str(c))}</td>" for c in r) + "</tr>" for r in rijen)
    return (f'<details class="cijfers"><summary>Cijfers van de grafiek als tabel</summary><div class="scroll">'
            f"<table><thead><tr>{kop}</tr></thead><tbody>{body}</tbody></table></div></details>")


def toegankelijk(html):
    """Geeft elke tabel een onderschrift, kolomkoppen met uitgeschreven namen en een zichtbare legenda."""
    def kop(m):
        tekst = m.group(1)
        if tekst in AFKORTINGEN:
            tekst = f'<span aria-hidden="true">{tekst}</span><span class="vh">{AFKORTINGEN[tekst]}</span>'
        return f'<th scope="col">{tekst}</th>'

    def tabel(m):
        eerder = re.findall(r'<(?:h2|h3|summary|div class="lab")[^>]*>(.*?)</(?:h2|h3|summary|div)>', html[:m.start()], re.S)
        naam = re.sub(r"<[^>]+>", "", eerder[-1]).strip() if eerder else "Stand"
        blok = m.group(0)
        uitleg = [f"{k} = {v.lower()}" for k, v in AFKORTINGEN.items() if k != "#" and re.search(rf"<th[^>]*>{re.escape(k)}</th>", blok)]
        blok = re.sub(r"<th(?: [^>]*)?>([^<]*)</th>", kop, blok)
        blok = blok.replace("<table>", f'<table><caption class="vh">{naam}</caption>', 1)
        return blok + (f'<p class="uitleg">{" · ".join(uitleg)}</p>' if uitleg else "")

    return re.sub(r"<table>.*?</table>", tabel, html, flags=re.S)


def build_html(data, warnings):
    t = TEMPLATE.read_text(encoding="utf-8")
    o, d = data["o21"], data["td"]
    voorjaar, najaar = o21_tabellen_html(data)
    if "{{O21_NAJAAR}}" in t:  # staat in template.html een eigen plek voor de najaarstabel? Dan komt hij daar
        t = t.replace("{{O21_NAJAAR}}", najaar)
    else:  # anders direct onder de voorjaarstabel
        voorjaar += najaar
    cards = "".join(
        f'<div class="card"><h3>{esc(f)}</h3>{match_block(d["matches"].get(f, {}), f, invert=True)}</div>'
        for f in SECTIONS["td"]["focus"])
    warn = "".join(f'<div class="warn">{esc(w)}</div>' for w in warnings)
    now = dt.datetime.now(dt.timezone.utc).astimezone().strftime("%d-%m-%Y %H:%M")
    return toegankelijk(t.replace("{{SITE}}", esc(site_url()))
            .replace("{{UPDATED}}", esc(now))
            .replace("{{WARNINGS}}", warn)
            .replace("{{FEEST}}", feest_html(data))
            .replace("{{OVERZICHT}}", overzicht_html(data))
            .replace("{{PROMOTIE}}", promotie_html(data))
            .replace("{{O21_TABLE}}", voorjaar)
            .replace("{{O21_MATCHES}}", match_block(o["matches"]["Feyenoord O21"], "Feyenoord O21"))
            .replace("{{TD_TABLE}}", table_html(d["table"], SECTIONS["td"]["highlight"], "jong"))
            .replace("{{TD_CARDS}}", cards)
            .replace("{{HISTORIE}}", historie_html(data) or '<div class="card">Nog geen historie beschikbaar.</div>'))


# ---------------------------------------------------------------- hoofdprogramma
def handmatige_wedstrijden(focus):
    """Wedstrijden uit handmatig.json voor dit team. Alleen regels met een echte score (bijv. "1-2") tellen mee."""
    if not HANDMATIG.exists():
        return []
    try:
        alles = json.loads(HANDMATIG.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"WAARSCHUWING: handmatig.json is niet te lezen: {e}")
        return []
    out = []
    for m in alles.get(focus, []):
        score = str(m.get("score") or "").replace(" ", "")
        if not re.fullmatch(r"\d{1,2}-\d{1,2}", score):
            print(f"Handmatig overgeslagen (nog geen geldige score): {focus} {m.get('date')} {m.get('home')} - {m.get('away')}")
            continue
        out.append({"date": m["date"], "time": m.get("time", ""), "home": m["home"], "away": m["away"], "score": score})
    return out


RE_SCORE_HANDMATIG = re.compile(r"^\s*(\d{1,2})\s*[-:]\s*(\d{1,2})")


def waarschuw_ontbrekend(wedstrijden, focus, bestand, today):
    """Gele waarschuwing (GitHub Actions) voor wedstrijden van de laatste 2 weken zonder score."""
    for m in wedstrijden:
        if (m["score"] is None and m["date"] < today
                and (dt.date.fromisoformat(today) - dt.date.fromisoformat(m["date"])).days <= 14):
            print(f"::warning::{bestand}: uitslag ontbreekt voor {m['date']} {m['home']} - {m['away']}")


def programma_wedstrijden(pad, focus, namen, today, waarschuw=True):
    """Leest het handmatige programma (bijv. o21.json) en geeft de wedstrijden in dezelfde vorm als parse_matches.

    Per wedstrijd: datum, tijd (mag leeg), thuis, uit en score (thuis-uit, null = nog niet gespeeld).
    Een fout in het bestand geeft een ValueError: scrape.py laat dan de oude gegevens staan en toont een waarschuwing."""
    try:
        rijen = json.loads(pad.read_text(encoding="utf-8"))["wedstrijden"]
        if isinstance(rijen, dict):  # één bestand voor meerdere teams: {"Team": [wedstrijden], ...}
            rijen = rijen.get(focus, [])
    except Exception as e:
        raise ValueError(f"{pad.name} is niet te lezen ({e}). Let op komma's en aanhalingstekens.")
    out = []
    for i, r in enumerate(rijen, 1):
        try:
            datum = dt.date.fromisoformat(r["datum"]).isoformat()
            home, away = str(r["thuis"]), str(r["uit"])
        except Exception as e:
            raise ValueError(f"{pad.name}: wedstrijd {i} klopt niet ({e!r}).")
        if focus not in (home, away):
            raise ValueError(f"{pad.name}: bij wedstrijd {i} ({datum}) komt '{focus}' niet voor als thuis of uit.")
        for naam in (home, away):
            if naam not in namen:
                print(f"WAARSCHUWING {pad.name}: '{naam}' staat niet in de stand (andere schrijfwijze?)")
        score = r.get("score")
        if score in (None, ""):
            sc = None
        else:
            m = RE_SCORE_HANDMATIG.match(str(score))
            if not m:
                raise ValueError(f"{pad.name}: score '{score}' bij {datum} {home} - {away} klopt niet (gebruik bijvoorbeeld 3-2).")
            sc = f"{int(m[1])}-{int(m[2])}"
        out.append({"date": datum, "time": r.get("tijd") or "", "home": home, "away": away, "score": sc})
    if waarschuw:
        waarschuw_ontbrekend(out, focus, pad.name, today)
    return out


def nulstand(clubs):
    """Stand waarin alle clubs op 0 punten uit 0 wedstrijden staan (in de opgegeven volgorde)."""
    return [{"pos": i, "team": t, "gs": 0, "dv": 0, "dt": 0, "ds": 0, "pt": 0} for i, t in enumerate(clubs, 1)]


def haal_stand(cfg, today):
    """Stand ophalen: eerst teletekst (als ingesteld), dan de stand_url. Zonder stand_url: een nulstand van voorjaar_clubs.
    Geeft (rijen, bron)."""
    if cfg.get("stand_teletekst"):
        try:
            return haal_teletekst_stand(cfg["stand_teletekst"], today)
        except Exception as e:
            print(f"WAARSCHUWING teletekst-stand niet bruikbaar ({e}); terugval op {cfg.get('stand_url')}")
    if not cfg.get("stand_url"):
        return nulstand(cfg["voorjaar_clubs"]), "nog niet gestart"
    return parse_standings(fetch(cfg["stand_url"])), "site"


def scrape_section(key, today, extra_namen=()):
    cfg = SECTIONS[key]
    table, bron = haal_stand(cfg, today)
    names = list(dict.fromkeys([r["team"] for r in table] + list(extra_namen)))
    if cfg.get("programma"):  # wedstrijden uit eigen bestand in plaats van van de site
        pad = ROOT / cfg["programma"]
        lijsten = {focus: programma_wedstrijden(pad, focus, names, today, waarschuw=not cfg.get("teletekst"))
                   for focus in cfg["focus"]}
        resultaat = {"table": table, "stand_bron": bron}
        if cfg.get("teletekst"):
            resultaat["teletekst"] = teletekst_toepassen(lijsten, cfg, names, today)
            for focus, lijst in lijsten.items():
                waarschuw_ontbrekend(lijst, focus, pad.name, today)
        resultaat["matches"] = {focus: pick(lijst, today) for focus, lijst in lijsten.items()}
        return resultaat
    matches = {}
    for focus, urls in cfg["focus"].items():
        found = []
        for url in urls:
            try:
                found += parse_matches(fetch(url), names, focus)
            except Exception as e:  # een club-pagina mag falen zonder de rest te breken
                print(f"WAARSCHUWING {focus}: {url}: {e}")
        merged = {}
        for m in found:
            k = (m["date"], m["home"], m["away"])
            old = merged.get(k)
            if old is None or (m["score"] and not old["score"]) or (m["time"] and not old["time"] and not old["score"]):
                merged[k] = m
        for m in handmatige_wedstrijden(focus):  # jouw invoer wint van wat de site laat zien
            merged[(m["date"], m["home"], m["away"])] = m
        found = list(merged.values())
        matches[focus] = pick(found, today)
        if DEBUG:
            print(f"\n{focus}: {len(found)} wedstrijden gevonden")
            for m in sorted(found, key=lambda m: m["date"]):
                print("  ", m)
    return {"table": table, "stand_bron": bron, "matches": matches}


def main():
    today = dt.date.today().isoformat()
    old = json.loads(DATA.read_text()) if DATA.exists() else {}
    data, warnings, fresh = dict(old), [], set()
    if "o21_najaar" not in data and old.get("o21"):  # eenmalig: de laatste najaarsstand vastleggen, nooit meer overschrijven
        data["o21_najaar"] = old["o21"]["table"]
    for key in SECTIONS:
        try:
            extra = [r["team"] for r in data.get("o21_najaar", [])] if key == "o21" else []
            data[key] = scrape_section(key, today, extra)
            fresh.add(key)
            print(f"{key}: OK ({len(data[key]['table'])} teams, stand via {data[key]['stand_bron']})")
        except Exception as e:
            print(f"FOUT bij {key}: {e}")
            if key in old:
                warnings.append(f"Kon '{key}' niet verversen; oude gegevens worden getoond.")
            else:
                sys.exit(f"Geen gegevens voor '{key}' en geen eerdere versie. Draai: python scrape.py --debug")
    markeer_kampioen(data, today, KAMPIOEN_HANDMATIG)
    if "td" in fresh:
        update_historie(data, today)
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(build_html(data, warnings), encoding="utf-8")
    print(f"Geschreven: {OUT}")


if __name__ == "__main__":
    main()
