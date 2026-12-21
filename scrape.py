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
    "barendrecht": "Barendrecht", "ijss'vogels":