#!/usr/bin/env python3
"""MeritHUD: a Powerplay and combat HUD overlay for Elite Dangerous.

Reads the game journal plus Status.json / NavRoute.json and draws a translucent,
click-through panel in the top-right corner. Runs on Windows and Linux
(Steam/Proton). Needs PySide6 (`pip install PySide6`).

The game must run in borderless windowed mode: no overlay can draw above
exclusive fullscreen.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import struct
import sys
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

__version__ = "1.7.3"  # the release build replaces this with the git tag
REPO = "flosolcher/merit-hud"
PRICES = None  # Prices(), created when online lookups are on
POLL_MS = 1000
RATE_WINDOW_S = 3600
HISTORY_H = 8  # hours shown in the merits-per-hour graph
TICK_HOUR = 7  # weekly Powerplay tick: Thursday 07:00 UTC (override with --tick-hour)
ALERT_S = 20  # how long attack/interdiction alerts stay visible
# Cumulative merits needed for ranks 1..5; above 5 every rank costs 8,000.
LOW_RANKS = [0, 0, 2000, 5000, 9000, 15000]
STEP = 8000

SECTIONS = ["rank", "week", "system", "combat", "target", "fighter", "materials", "route",
            "construction", "trade", "mining", "ppcargo", "activity", "missions", "explore",
            "carrier", "pilot"]
SECTION_HELP = {
    "rank": "Powerplay rank and progress bar to the next rank",
    "week": "merits since the weekly tick, countdown, merits-per-hour graph",
    "system": "Powerplay status of the current system",
    "combat": "unpaid bounties, kills, shields, hull, pips, warnings",
    "target": "locked target: ship, pilot rank, wanted status, bounty, shield/hull",
    "fighter": "ship-launched fighter and its crew",
    "materials": "materials collected this session, storage-full warnings",
    "route": "plotted route: jumps left, destination, fuel",
    "construction": "colonisation site: progress, missing commodities, cargo, where to buy",
    "trade": "trade profit, cargo with purchase price, sell price here or nearby",
    "mining": "refined tonnes, last prospector result, motherlodes, limpets",
    "ppcargo": "Powerplay goods: units per pickup at your rank, aboard, pickups to fill the hold",
    "activity": "merits by activity (combat, deliveries, trade …) and merits per hour of each",
    "missions": "active missions, massacre stacks: kills left, next expiry",
    "explore": "exobiology samples and distance, bio signals, unsold samples and data",
    "carrier": "your fleet carrier: tritium, balance, jump countdown and cooldown",
    "pilot": "pilot ranks and progress: combat, trade, exploration, mercenary, exobiology, navies",
}
# Modes switch the HUD between activities; "custom" uses the sections chosen in the settings.
MODES = {
    "custom": None,
    "powerplay": ["rank", "week", "activity", "system", "ppcargo", "combat", "missions",
                  "target", "route"],
    "architect": ["construction", "route", "carrier"],
    "trading": ["trade", "route"],
    "mining": ["mining", "route"],
    "exploration": ["explore", "route", "carrier"],
}
MODE_NAMES = {"custom": "My sections", "powerplay": "Powerplay", "architect": "Architect",
              "trading": "Trading", "mining": "Mining", "exploration": "Exploration"}
# The activity behind a merit gain: the journal does not name it, but the event right before
# PowerplayMerits (at most MERIT_LINK_S earlier) is what earned it. Checked on the journals of
# two commanders: about 90 % of all merits follow one of these events.
MERIT_LINK_S = 20
ACTIVITY_EVENTS = {
    "Bounty": "combat", "FactionKillBond": "combat", "CapShipBond": "combat",
    "CommitCrime": "combat", "CrimeVictim": "combat", "Interdiction": "combat",
    "PowerplayDeliver": "delivery", "PowerplayCollect": "delivery",
    "MarketSell": "trade", "MarketBuy": "trade",
    "MiningRefined": "mining", "LaunchDrone": "mining", "ProspectedAsteroid": "mining",
    "AsteroidCracked": "mining",
    "MaterialCollected": "salvage", "CollectCargo": "salvage", "SearchAndRescue": "salvage",
    "MultiSellExplorationData": "exploration", "SellExplorationData": "exploration",
    "SellOrganicData": "exploration", "ScanBaryCentre": "exploration",
    "SAASignalsFound": "exploration", "NavBeaconScan": "exploration",
    "ScanOrganic": "exploration", "CodexEntry": "exploration",
    "HoloscreenHacked": "on foot", "SellMicroResources": "on foot", "CollectItems": "on foot",
    "MissionCompleted": "missions", "MissionRedirected": "missions",
}
ACTIVITY_NAMES = {"combat": "Combat", "delivery": "Deliveries", "trade": "Trade",
                  "mining": "Mining", "salvage": "Salvage", "exploration": "Exploration",
                  "on foot": "On foot", "missions": "Missions", "other": "Other"}
# Exobiology: the distance a new sample must be from the earlier ones of the same species (m),
# by genus (codex key without "$" and "_Name;"); the rest (Horizons organics) need 100 m.
GENUS_RANGE = {
    "codex_ent_aleoids_genus": 150, "codex_ent_bacterial_genus": 500,
    "codex_ent_cactoid_genus": 300, "codex_ent_clypeus_genus": 150,
    "codex_ent_conchas_genus": 150, "codex_ent_electricae_genus": 1000,
    "codex_ent_fonticulus_genus": 500, "codex_ent_shrubs_genus": 150,
    "codex_ent_fumerolas_genus": 100, "codex_ent_fungoids_genus": 300,
    "codex_ent_osseus_genus": 800, "codex_ent_recepta_genus": 150,
    "codex_ent_stratum_genus": 500, "codex_ent_tubus_genus": 800,
    "codex_ent_tussocks_genus": 200,
}
CARRIER_COOLDOWN_S = 5 * 60  # after a carrier jump, until the next one can be planned (about)
_ELITE = ["Elite", "Elite I", "Elite II", "Elite III", "Elite IV", "Elite V"]
PILOT_RANKS = {
    "Combat": ["Harmless", "Mostly Harmless", "Novice", "Competent", "Expert", "Master",
               "Dangerous", "Deadly"] + _ELITE,
    "Trade": ["Penniless", "Mostly Penniless", "Peddler", "Dealer", "Merchant", "Broker",
              "Entrepreneur", "Tycoon"] + _ELITE,
    "Explore": ["Aimless", "Mostly Aimless", "Scout", "Surveyor", "Trailblazer", "Pathfinder",
                "Ranger", "Pioneer"] + _ELITE,
    "Soldier": ["Defenceless", "Mostly Defenceless", "Rookie", "Soldier", "Gunslinger",
                "Warrior", "Gladiator", "Deadeye"] + _ELITE,
    "Exobiologist": ["Directionless", "Mostly Directionless", "Compiler", "Collector",
                     "Cataloguer", "Taxonomist", "Ecologist", "Geneticist"] + _ELITE,
    "Federation": ["None", "Recruit", "Cadet", "Midshipman", "Petty Officer",
                   "Chief Petty Officer", "Warrant Officer", "Ensign", "Lieutenant",
                   "Lt. Commander", "Post Commander", "Post Captain", "Rear Admiral",
                   "Vice Admiral", "Admiral"],
    "Empire": ["None", "Outsider", "Serf", "Master", "Squire", "Knight", "Lord", "Baron",
               "Viscount", "Count", "Earl", "Marquis", "Duke", "Prince", "King"],
}
PILOT_LABELS = {"Combat": "COMBAT", "Trade": "TRADE", "Explore": "EXPLORE",
                "Soldier": "MERC", "Exobiologist": "EXOBIO", "Federation": "FED",
                "Empire": "EMP"}
# Landing pad a ship needs (journal ship names); every other ship needs a medium pad.
LARGE_SHIPS = {"anaconda", "anacondamkii", "federation_corvette", "cutter", "type7", "type9",
               "type9_military", "belugaliner", "panthermkii"}
SMALL_SHIPS = {"sidewinder", "eagle", "empire_eagle", "hauler", "adder", "viper", "viper_mkiv",
               "cobramkiii", "cobramkiv", "cobramkv", "diamondback", "diamondbackxl", "dolphin",
               "empire_courier", "vulture"}

COMBAT_RANKS = ["Harmless", "Mostly Harmless", "Novice", "Competent", "Expert",
                "Master", "Dangerous", "Deadly", "Elite"]
MAT_CAP = {1: 300, 2: 250, 3: 200, 4: 150, 5: 100}
# Grade per material (journal name), raw/manufactured/encoded.
MAT_GRADE = {
    "adaptiveencryptors": 5, "antimony": 4, "archivedemissiondata": 2, "arsenic": 2,
    "basicconductors": 1, "biotechconductors": 5, "boron": 3, "bulkscandata": 1, "cadmium": 3,
    "carbon": 1, "chemicaldistillery": 3, "chemicalmanipulators": 4, "chemicalprocessors": 2,
    "chemicalstorageunits": 1, "chromium": 2, "classifiedscandata": 5, "compactcomposites": 1,
    "compactemissionsdata": 5, "compoundshielding": 4, "conductiveceramics": 3,
    "conductivecomponents": 2, "conductivepolymers": 4, "configurablecomponents": 4,
    "consumerfirmware": 2, "crystalshards": 1, "dataminedwake": 5, "decodedemissiondata": 4,
    "disruptedwakeechoes": 1, "electrochemicalarrays": 3, "embeddedfirmware": 5,
    "emissiondata": 3, "encodedscandata": 4, "encryptedfiles": 1, "encryptionarchives": 4,
    "encryptioncodes": 2, "exquisitefocuscrystals": 5, "fedcorecomposites": 5,
    "fedproprietarycomposites": 4, "filamentcomposites": 2, "focuscrystals": 3,
    "fsdtelemetry": 2, "galvanisingalloys": 2, "germanium": 2, "gridresistors": 1,
    "heatconductionwiring": 1, "heatdispersionplate": 2, "heatexchangers": 3,
    "heatresistantceramics": 2, "heatvanes": 4, "highdensitycomposites": 3,
    "hybridcapacitors": 2, "hyperspacetrajectories": 4, "imperialshielding": 5,
    "improvisedcomponents": 5, "industrialfirmware": 3, "iron": 1, "lead": 1,
    "legacyfirmware": 1, "manganese": 2, "mechanicalcomponents": 3, "mechanicalequipment": 2,
    "mechanicalscrap": 1, "mercury": 3, "militarygradealloys": 5, "militarysupercapacitors": 5,
    "molybdenum": 3, "nickel": 1, "niobium": 3, "pharmaceuticalisolators": 5, "phasealloys": 3,
    "phosphorus": 1, "polonium": 4, "polymercapacitors": 4, "precipitatedalloys": 3,
    "protoheatradiators": 5, "protolightalloys": 4, "protoradiolicalloys": 5,
    "refinedfocuscrystals": 4, "rhenium": 1, "ruthenium": 4, "salvagedalloys": 1,
    "scanarchives": 2, "scandatabanks": 3, "scrambledemissiondata": 1, "securityfirmware": 4,
    "selenium": 4, "shieldcyclerecordings": 1, "shielddensityreports": 3, "shieldemitters": 2,
    "shieldfrequencydata": 5, "shieldingsensors": 3, "shieldpatternanalysis": 4,
    "shieldsoakanalysis": 2, "sulphur": 1, "symmetrickeys": 3, "technetium": 4, "tellurium": 4,
    "temperedalloys": 1, "thermicalloys": 4, "tin": 3, "tungsten": 3, "uncutfocuscrystals": 2,
    "vanadium": 2, "wakesolutions": 3, "wornshieldemitters": 1, "yttrium": 4, "zinc": 2,
    "zirconium": 2,
}

EVENTS = {
    "Commander", "PowerplayMerits", "Powerplay", "PowerplayJoin", "PowerplayDefect", "PowerplayLeave",
    "LoadGame", "Shutdown", "FSDJump", "Location", "CarrierJump", "SupercruiseEntry",
    "Bounty", "FactionKillBond", "RedeemVoucher", "Died", "ShipTargeted",
    "LaunchFighter", "DockFighter", "FighterDestroyed", "FighterRebuilt", "CrewLaunchFighter",
    "NpcCrewRank", "CrewHire", "NpcCrewPaidWage", "HullDamage", "Loadout", "RepairAll",
    "Repair", "Materials", "MaterialCollected", "MaterialDiscarded", "MaterialTrade",
    "EngineerCraft", "Synthesis", "TechnologyBroker", "MissionCompleted",
    "EngineerContribution", "NavRouteClear", "UnderAttack", "Interdicted", "PowerplayRank",
    "PowerplayCollect", "PowerplayDeliver",
    "Docked", "Undocked", "ColonisationConstructionDepot", "ColonisationContribution",
    "MarketBuy", "MarketSell", "ProspectedAsteroid", "MiningRefined", "AsteroidCracked",
    "LaunchDrone", "CarrierStats",
    "MissionAccepted", "MissionFailed", "MissionAbandoned", "MissionRedirected", "Missions",
    "ScanOrganic", "SellOrganicData", "SAASignalsFound", "FSSBodySignals",
    "MultiSellExplorationData", "SellExplorationData", "CarrierLocation", "CarrierJumpRequest",
    "CarrierJumpCancelled", "CarrierDepositFuel", "Rank", "Progress", "Promotion",
} | set(ACTIVITY_EVENTS)
EVENT_RE = re.compile(r'"event"\s*:\s*"(\w+)"')

# Status.json flag bits
FLAG_DOCKED = 1 << 0
FLAG_SHIELDS = 1 << 3
FLAG_HARDPOINTS = 1 << 6
FLAG_DANGER = 1 << 22
FLAG_MAINSHIP = 1 << 24
WARNINGS = [(1 << 20, "OVERHEATING"), (1 << 23, "INTERDICTION"), (1 << 22, "DANGER"),
            (1 << 10, "SILENT RUNNING"), (1 << 19, "LOW FUEL")]


GAME_EXE = "EliteDangerous64.exe"
# Saved options and their defaults (command-line values are stored in the config file).
DEFAULTS = {"sections": list(SECTIONS), "bg_alpha": 0.45, "alpha": 1.0, "scale": 1.0,
            "corner": "top-right", "margin_x": 20, "margin_y": 20, "screen": None,
            "hotkey": "ctrl+shift+h", "auto_hide": True, "sound": True, "volume": 0.6,
            "bounty_limit": 50.0, "goal": "", "wait": True, "tick_hour": 7, "journal_dir": "",
            "goals": {}, "check_updates": True, "tray": True, "language": "auto",
            "mode": "custom", "mode_hotkey": "ctrl+shift+m", "online": False, "max_distance": 40,
            "web": False, "web_port": 8765, "web_lan": False, "window": True,
            "ingame": True, "game_dir": ""}
# Values kept separately for each commander (several accounts on one PC).
CMDR_FIELDS = ["power", "merits", "session_start", "gains", "bounties", "hull", "crew",
               "crew_rank", "has_fighter_bay", "mats", "mat_names", "fuel_cap", "system",
               "depots", "active_depot", "carrier_id", "carrier_stock", "cost",
               "pp_seen", "pp_collected", "pp_delivered", "last_pp", "act_gains", "pp_mt",
               "missions", "rebuy", "bio_current", "bio_unsold", "bio_done", "expl_unsold",
               "carrier", "sys_seen", "pilot", "pilot_progress"]


def ckey(name: str | None) -> str:
    """Commodity key from journal names: '$Steel_name;', 'steel' -> 'steel'."""
    n = (name or "").strip().lower()
    if n.startswith("$"):
        n = n[1:]
    if n.endswith("_name;"):
        n = n[:-6]
    return n


def mode_sections(opt) -> list[str]:
    """The sections the HUD shows in the current mode, in order."""
    fixed = MODES.get(getattr(opt, "mode", "custom") or "custom")
    return list(fixed) if fixed else list(opt.sections)
CORNERS = ["top-right", "top-left", "bottom-right", "bottom-left"]

# German texts of the windows (launcher, settings, statistics, tray). The HUD panel itself
# stays in English, like the in-game abbreviations.
DE = {
    "MeritHUD – Settings": "MeritHUD – Einstellungen",
    "Sections": "Bereiche",
    "Position && look": "Position && Aussehen",
    "Behaviour": "Verhalten",
    "Journal": "Journal",
    "Save": "Speichern",
    "Cancel": "Abbrechen",
    "Defaults": "Standardwerte",
    "The preview on your screen shows every chosen section with live data. Drag it with the "
    "mouse to place it. Saved changes reach a running overlay within a second.":
        "Die Vorschau auf dem Bildschirm zeigt alle gewählten Bereiche mit echten Daten. Zum "
        "Platzieren mit der Maus ziehen. Gespeicherte Änderungen erreichen ein laufendes HUD "
        "innerhalb einer Sekunde.",
    "▲ Up": "▲ Hoch",
    "▼ Down": "▼ Runter",
    "Tick the sections to show; drag them (or use the buttons) to change the order.":
        "Anzuzeigende Bereiche anhaken; zum Umsortieren ziehen (oder die Knöpfe nutzen).",
    "Primary screen": "Hauptbildschirm",
    "Corner": "Ecke",
    "Top right": "Oben rechts",
    "Top left": "Oben links",
    "Bottom right": "Unten rechts",
    "Bottom left": "Unten links",
    "Screen": "Bildschirm",
    "Distance from the side": "Abstand zur Seite",
    "Distance from top/bottom": "Abstand oben/unten",
    "Size": "Größe",
    "Background opacity": "Deckkraft Hintergrund",
    "Overall opacity": "Deckkraft gesamt",
    "e.g. ctrl+shift+h, F9, pause (empty = off)": "z. B. ctrl+shift+h, F9, pause (leer = aus)",
    "Stay hidden until Elite is running": "Versteckt bleiben, bis Elite läuft",
    "Show combat / materials / fighter only when they matter":
        "Kampf / Materialien / Jäger nur zeigen, wenn relevant",
    "Sound alerts": "Warntöne",
    "Test": "Test",
    "No goal": "Kein Ziel",
    "Total merits": "Merits gesamt",
    "Merits this week": "Merits diese Woche",
    ":00 UTC (Thursday)": ":00 UTC (Donnerstag)",
    "System language": "Systemsprache",
    "Tray icon while the HUD runs": "Symbol im Infobereich, solange das HUD läuft",
    "Check GitHub for new versions (in the launcher)":
        "Auf GitHub nach neuen Versionen suchen (im Starter)",
    "Show/hide key": "Taste ein/aus",
    "A new key applies when the overlay is started again.":
        "Eine neue Taste gilt nach dem nächsten Start des HUD.",
    "Volume": "Lautstärke",
    "Bounty warning above": "Kopfgeld-Warnung ab",
    "Merit goal": "Merit-Ziel",
    "Weekly tick": "Wochen-Tick",
    "Language": "Sprache",
    "Language, tray icon: apply when MeritHUD is started again.":
        "Sprache und Infobereich-Symbol gelten nach dem nächsten Start.",
    "empty = detect automatically": "leer = automatisch erkennen",
    "Browse…": "Durchsuchen…",
    "Detect": "Erkennen",
    "Journal folder": "Journal-Ordner",
    "Folder with the Journal.*.log files:": "Ordner mit den Journal.*.log-Dateien:",
    "A changed folder applies when the overlay is started again.":
        "Ein geänderter Ordner gilt nach dem nächsten Start des HUD.",
    "Powerplay rank and progress bar to the next rank":
        "Powerplay-Rang und Fortschrittsbalken zum nächsten Rang",
    "merits since the weekly tick, countdown, merits-per-hour graph":
        "Merits seit dem Wochen-Tick, Countdown, Merits pro Stunde",
    "Powerplay status of the current system": "Powerplay-Status des aktuellen Systems",
    "unpaid bounties, kills, shields, hull, pips, warnings":
        "offene Kopfgelder, Abschüsse, Schilde, Hülle, Pips, Warnungen",
    "locked target: ship, pilot rank, wanted status, bounty, shield/hull":
        "aufgeschaltetes Ziel: Schiff, Pilotenrang, Gesucht-Status, Kopfgeld, Schild/Hülle",
    "ship-launched fighter and its crew": "Jäger und seine Crew",
    "materials collected this session, storage-full warnings":
        "gesammelte Materialien dieser Sitzung, Warnung bei vollem Lager",
    "plotted route: jumps left, destination, fuel": "geplante Route: Sprünge, Ziel, Treibstoff",
    "Show / hide HUD": "HUD ein-/ausblenden",
    "Settings…": "Einstellungen…",
    "Statistics…": "Statistik…",
    "Quit HUD": "HUD beenden",
    "Rank": "Rang",
    "to go": "fehlen",
    "unpaid": "offen",
    "MeritHUD – Statistics": "MeritHUD – Statistik",
    "Last {n} days": "Letzte {n} Tage",
    "Merits": "Merits",
    "Kills": "Abschüsse",
    "Credits": "Credits",
    "Hours played": "Spielstunden",
    "Session": "Sitzung",
    "Duration": "Dauer",
    "Merits / h": "Merits / h",
    "Recent sessions": "Letzte Sitzungen",
    "No journal data found.": "Keine Journal-Daten gefunden.",
    "Merits this Powerplay week": "Merits diese Powerplay-Woche",
    "Merits last week": "Merits letzte Woche",
    "Merits per hour played": "Merits pro Spielstunde",
    "Kills in this period": "Abschüsse im Zeitraum",
    "Credits earned": "Verdiente Credits",
    "Best day": "Bester Tag",
    "MeritHUD": "MeritHUD",
    "Powerplay and combat HUD overlay for Elite Dangerous":
        "Powerplay- und Kampf-HUD für Elite Dangerous",
    "Commander": "Commander",
    "⚙  Settings": "⚙  Einstellungen",
    "Add to Start menu": "Zum Startmenü hinzufügen",
    "Add to app menu": "Zum Anwendungsmenü hinzufügen",
    "📊  Statistics": "📊  Statistik",
    "Start the HUD when I log in (it waits for Elite)":
        "HUD bei der Anmeldung starten (es wartet auf Elite)",
    "Close": "Schließen",
    "Show/hide in game: {key}": "Ein/aus im Spiel: {key}",
    "off": "aus",
    "● running": "● läuft",
    "○ not running – the HUD appears when the game starts":
        "○ läuft nicht – das HUD erscheint, sobald das Spiel startet",
    "○ stopped": "○ gestoppt",
    "■  Stop HUD": "■  HUD stoppen",
    "▶  Start HUD": "▶  HUD starten",
    "{n} journal files": "{n} Journal-Dateien",
    "⚠ not found – choose it in Settings → Journal":
        "⚠ nicht gefunden – in Einstellungen → Journal wählen",
    "⬆ Version {v} is available.": "⬆ Version {v} ist verfügbar.",
    "Download": "Herunterladen",
    "MeritHUD is now in your Start menu.": "MeritHUD ist jetzt im Startmenü.",
    "MeritHUD is now in your app menu.": "MeritHUD ist jetzt im Anwendungsmenü.",
    "colonisation site: progress, missing commodities, cargo, where to buy":
        "Kolonie-Baustelle: Fortschritt, fehlende Waren, Fracht, wo kaufen",
    "trade profit, cargo with purchase price, sell price here or nearby":
        "Handelsgewinn, Fracht mit Einkaufspreis, Verkaufspreis hier oder in der Nähe",
    "refined tonnes, last prospector result, motherlodes, limpets":
        "raffinierte Tonnen, letzte Prospektor-Analyse, Kernvorkommen, Drohnen",
    "Modes": "Modi",
    "Mode": "Modus",
    "My sections": "Meine Bereiche",
    "Powerplay": "Powerplay",
    "Architect": "Architekt",
    "Trading": "Handel",
    "Mining": "Bergbau",
    "e.g. ctrl+shift+m (empty = off)": "z. B. ctrl+shift+m (leer = aus)",
    "Look up prices online (Spansh)": "Preise online abfragen (Spansh)",
    "Search radius": "Suchradius",
    "Browser view": "Browser-Ansicht",
    "Show the HUD as a web page": "HUD als Webseite anzeigen",
    "Also for other devices in the network (phone, tablet)":
        "Auch für andere Geräte im Netzwerk (Handy, Tablet)",
    "Overlay window on the desktop": "Overlay-Fenster auf dem Bildschirm",
    "Address": "Adresse",
    "Powerplay goods: units per pickup at your rank, aboard, pickups to fill the hold":
        "Powerplay-Waren: Einheiten pro Abholung bei deinem Rang, an Bord, Abholungen bis "
        "der Frachtraum voll ist",
    "Copy diagnostic info": "Diagnose kopieren",
    "merits by activity (combat, deliveries, trade …) and merits per hour of each":
        "Verdienste nach Tätigkeit (Kampf, Lieferungen, Handel …) und Verdienste pro Stunde",
    "active missions, massacre stacks: kills left, next expiry":
        "aktive Missionen, Massaker-Stapel: offene Abschüsse, nächster Ablauf",
    "exobiology samples and distance, bio signals, unsold samples and data":
        "Exobiologie-Proben und Abstand, Bio-Signale, unverkaufte Proben und Daten",
    "your fleet carrier: tritium, balance, jump countdown and cooldown":
        "dein Flottenträger: Tritium, Kontostand, Sprung-Countdown und Abklingzeit",
    "pilot ranks and progress: combat, trade, exploration, mercenary, exobiology, navies":
        "Pilotenränge und Fortschritt: Kampf, Handel, Erkundung, Söldner, Exobiologie, Marine",
    "Exploration": "Erkundung",
    "Activity": "Tätigkeit",
    "Share": "Anteil",
    "≈ Merits / h": "≈ Verdienste / h",
    "Merits by activity in this period": "Verdienste nach Tätigkeit in diesem Zeitraum",
    "The activity is the game event right before each merit gain; merits per hour count the time since the previous gain (breaks over 30 min count 5 min).":
        "Die Tätigkeit ist das Spielereignis direkt vor jedem Verdienstgewinn; Verdienste pro "
        "Stunde zählen die Zeit seit dem vorigen Gewinn (Pausen über 30 Min. zählen 5 Min.).",
    "Combat": "Kampf",
    "Deliveries": "Lieferungen",
    "Salvage": "Bergung",
    "On foot": "Zu Fuß",
    "Missions": "Missionen",
    "Other": "Sonstiges",
    "● running, but an older version ({v}): restart it to get the new features and settings":
        "● läuft, aber eine ältere Version ({v}): neu starten, um die neuen Funktionen und "
        "Einstellungen zu bekommen",
    "before 1.6.1": "vor 1.6.1",
    "↻  Restart HUD": "↻  HUD neu starten",
    "Saved to {path}": "Gespeichert in {path}",
    "The running HUD is an older version and does not know all settings: restart it (launcher → Restart HUD).":
        "Das laufende HUD ist eine ältere Version und kennt nicht alle Einstellungen: neu "
        "starten (Starter → HUD neu starten).",
    "The in-game overlay in the game folder is from an older MeritHUD.":
        "Das Im-Spiel-Overlay im Spielordner stammt von einem älteren MeritHUD.",
    "Update in-game overlay": "Im-Spiel-Overlay aktualisieren",
    "Close Elite first: the game keeps the add-on open while it runs.":
        "Erst Elite schließen: Das Spiel hält das Add-on offen, solange es läuft.",
    "A file in the game folder is in use (is Elite or its launcher still running?). Close it, then try again.":
        "Eine Datei im Spielordner ist in Benutzung (läuft Elite oder sein Launcher noch?). "
        "Schließen und nochmal versuchen.",
    "Copies what MeritHUD sees (game folder, display mode, ReShade, HUD) to paste in a chat or bug report.":
        "Kopiert, was MeritHUD sieht (Spielordner, Anzeigemodus, ReShade, HUD), zum Einfügen in "
        "einen Chat oder Fehlerbericht.",
    "Copied. Paste it (Ctrl+V) into a chat or a bug report. It contains your game folder path and the end of ReShade.log, nothing else.":
        "Kopiert. Mit Strg+V in einen Chat oder Fehlerbericht einfügen. Enthalten sind der Pfad "
        "zum Spielordner und das Ende von ReShade.log, sonst nichts.",
    'The in-game overlay was removed from the game folder.':
        'Das Im-Spiel-Overlay wurde aus dem Spielordner entfernt.',
    'Linux/Proton: add WINEDLLOVERRIDES="dxgi=n,b" in front of %command% in Elite\'s Steam launch options, so the game loads ReShade.':
        'Linux/Proton: in Elites Steam-Startoptionen WINEDLLOVERRIDES="dxgi=n,b" vor %command% setzen, damit das Spiel ReShade lädt.',
    'Another mod already uses dxgi.dll in the game folder, so ReShade cannot be added. Use the browser view instead (Settings → Browser view).':
        'Ein anderer Mod nutzt bereits dxgi.dll im Spielordner, daher kann ReShade nicht hinzugefügt werden. Nutze stattdessen die Browser-Ansicht (Einstellungen → Browser-Ansicht).',
    'ReShade was switched to the edition with add-on support (your effects and settings stay) and the MeritHUD add-on was added.':
        'ReShade wurde auf die Ausgabe mit Add-on-Unterstützung umgestellt (deine Effekte und Einstellungen bleiben) und das MeritHUD-Add-on hinzugefügt.',
    'The MeritHUD add-on was added to your ReShade.':
        'Das MeritHUD-Add-on wurde zu deinem ReShade hinzugefügt.',
    'Could not get {file} (no internet connection?)':
        '{file} konnte nicht geladen werden (keine Internetverbindung?)',
    'The ReShade download did not match the expected file.':
        'Der ReShade-Download passt nicht zur erwarteten Datei.',
    'Feed the in-game overlay (ReShade add-on)':
        'Im-Spiel-Overlay versorgen (ReShade-Add-on)',
    'Port':
        'Port',
    'The in-game overlay draws the HUD inside the game, also in exclusive fullscreen. Set it up with one click in the launcher ("In game"). While it draws, the desktop window hides by itself.':
        'Das Im-Spiel-Overlay zeichnet das HUD im Spiel selbst, auch im exklusiven Vollbild. Einrichten mit einem Klick im Starter („Im Spiel“). Solange es zeichnet, blendet sich das Fenster auf dem Bildschirm von selbst aus.',
    'Choose game folder…':
        'Spielordner wählen…',
    'Please wait…':
        'Bitte warten…',
    'ReShade {v} and the MeritHUD add-on were installed.':
        'ReShade {v} und das MeritHUD-Add-on wurden installiert.',
    'Done (with admin rights).':
        'Fertig (mit Administratorrechten).',
    'Admin rights were declined, nothing was changed.':
        'Administratorrechte wurden abgelehnt, nichts wurde geändert.',
    'Game folder not found.':
        'Spielordner nicht gefunden.',
    '✓ In-game overlay installed: the HUD shows in every display mode.':
        '✓ Im-Spiel-Overlay installiert: Das HUD erscheint in jedem Anzeigemodus.',
    'Where is EliteDangerous64.exe?':
        'Wo ist EliteDangerous64.exe?',
    'ReShade is already there; only the MeritHUD add-on is added.':
        'ReShade ist schon da; nur das MeritHUD-Add-on wird hinzugefügt.',
    'Elite then shows the HUD inside the game, in every display mode. You can remove it here at any time.':
        'Elite zeigt das HUD dann im Spiel, in jedem Anzeigemodus. Du kannst es hier jederzeit wieder entfernen.',
    'The setup with admin rights failed (code {code}).':
        'Die Einrichtung mit Administratorrechten ist fehlgeschlagen (Code {code}).',
    'In game':
        'Im Spiel',
    'Remove in-game overlay':
        'Im-Spiel-Overlay entfernen',
    'Another mod uses dxgi.dll, so the in-game overlay cannot be added. In exclusive fullscreen use the browser view (Settings → Browser view).':
        'Ein anderer Mod nutzt dxgi.dll, daher kann das Im-Spiel-Overlay nicht hinzugefügt werden. Im exklusiven Vollbild die Browser-Ansicht nutzen (Einstellungen → Browser-Ansicht).',
    'Remove ReShade and the MeritHUD add-on from the game folder?\n\n{folder}':
        'ReShade und das MeritHUD-Add-on aus dem Spielordner entfernen?\n\n{folder}',
    'MeritHUD will put the in-game overlay into the game folder:\n\n{folder}\n\n':
        'MeritHUD legt das Im-Spiel-Overlay in den Spielordner:\n\n{folder}\n\n',
    'Windows may ask for admin rights.':
        'Windows fragt eventuell nach Administratorrechten.',
    'Could not download ReShade from reshade.me ({err})':
        'ReShade konnte nicht von reshade.me geladen werden ({err})',
    'No permission to write to {folder}.':
        'Keine Schreibrechte für {folder}.',
    '{mods} found: works alongside.':
        '{mods} gefunden: funktioniert nebeneinander.',
    'Set up in-game overlay':
        'Im-Spiel-Overlay einrichten',
    '⚠ Elite runs in exclusive fullscreen: no window can show over it. One click sets up the in-game overlay.':
        '⚠ Elite läuft im exklusiven Vollbild: Kein Fenster kann darüber erscheinen. Ein Klick richtet das Im-Spiel-Overlay ein.',
    'It downloads ReShade {v} from reshade.me (a free, widely used graphics add-on host; no effects are turned on) and adds the MeritHUD add-on.':
        'Es lädt ReShade {v} von reshade.me (ein kostenloser, weit verbreiteter Grafik-Add-on-Host; keine Effekte werden eingeschaltet) und fügt das MeritHUD-Add-on hinzu.',
    'Start the HUD and (re)start Elite: the HUD then appears inside the game.':
        'HUD starten und Elite (neu) starten: Das HUD erscheint dann im Spiel.',
    '✓ Elite runs borderless: the HUD shows as it is.':
        '✓ Elite läuft randlos: Das HUD erscheint so, wie es ist.',
    'Borderless works as it is. For exclusive fullscreen set up the in-game overlay.':
        'Randlos funktioniert so, wie es ist. Für exklusives Vollbild das Im-Spiel-Overlay einrichten.',
    'Set up for fullscreen':
        'Für Vollbild einrichten',
    "Open browser view": "Browser-Ansicht öffnen",
    "For exclusive fullscreen, where no window can draw over the game: start the HUD, then in the game press Shift+Tab (Steam overlay), open the web browser, enter the address above and pin the window (pin icon, opacity slider). It then stays visible while you play. Or open the address on a phone or tablet: tick the network option, and allow MeritHUD in the Windows firewall when asked. Without the overlay window nothing is drawn over the desktop.":
        "Für exklusives Vollbild, in dem kein Fenster über das Spiel zeichnen kann: HUD "
        "starten, dann im Spiel Umschalt+Tab drücken (Steam-Overlay), den Webbrowser öffnen, "
        "die Adresse oben eingeben und das Fenster anheften (Pin-Symbol, Deckkraft-Regler). "
        "Es bleibt dann beim Spielen sichtbar. Oder die Adresse auf Handy oder Tablet öffnen: "
        "die Netzwerk-Option anhaken und MeritHUD in der Windows-Firewall erlauben, wenn "
        "gefragt. Ohne Overlay-Fenster wird nichts über den Bildschirm gezeichnet.",
    "Next mode key": "Taste nächster Modus",
    "My sections: the sections ticked under Sections. Powerplay, Architect, Trading and Mining "
    "show a fixed set for that activity, even when auto-hide would hide them.":
        "Meine Bereiche: die unter Bereiche angehakten. Powerplay, Architekt, Handel und Bergbau "
        "zeigen eine feste Auswahl für diese Tätigkeit, auch wenn Auto-Ausblenden sie "
        "verstecken würde.",
    "Online prices show the nearest station that sells what a construction site still needs, "
    "and the best station nearby to sell your cargo. MeritHUD then sends your current system "
    "and the commodity to spansh.co.uk (market data collected from players), and loads "
    "commodity names from GitHub once.":
        "Online-Preise zeigen die nächste Station, die verkauft, was einer Baustelle noch fehlt, "
        "und die beste Station in der Nähe für deine Fracht. MeritHUD sendet dafür dein "
        "aktuelles System und die Ware an spansh.co.uk (von Spielern gesammelte Marktdaten) und "
        "lädt einmalig die Warennamen von GitHub.",
    "Tonnes delivered": "Gelieferte Tonnen",
    "Trade profit": "Handelsgewinn",
    "Tonnes mined": "Abgebaute Tonnen",
    "Delivered": "Geliefert",
    "Trade": "Handel",
}
SESSION_LOG_HEADER = "start,end,minutes,merits,kills,credits,materials\n"


def rank_threshold(rank: int) -> int:
    """Total merits at which `rank` is reached (Powerplay 2.0)."""
    if rank <= 5:
        return LOW_RANKS[max(rank, 1)]
    return LOW_RANKS[5] + (rank - 5) * STEP


PP2_START = "2024-10-29"


def pp_per_pickup(rank: int) -> int:
    """Powerplay goods one pickup gives at a rank (Powerplay 2.0), fitted to 345 pickups of
    two commanders, ranks 0-75: +5 per 5 ranks up to rank 20, +10 up to 60, +15 above.
    Ranks 25-34 are not observed yet; tools/pp_pickups.py recalculates it from journals."""
    b = max(rank, 0) // 5
    if rank < 20:
        return 20 + 5 * b
    if rank < 60:
        return 10 * b
    return 15 * b - 60


def system_progress(ev: dict, power: str | None) -> tuple[str, float] | None:
    """('acq', own acquisition progress) or ('ctl', control progress) of a system event."""
    conflict = ev.get("PowerplayConflictProgress") or []
    if conflict:
        prog = {c.get("Power"): c.get("ConflictProgress", 0.0) for c in conflict}
        return ("acq", prog.get(power, 0.0)) if power else None
    if ev.get("ControllingPower"):
        return "ctl", ev.get("PowerplayStateControlProgress", 0.0)
    return None


def surface_distance(a: tuple[float, float], b: tuple[float, float], radius: float) -> float:
    """Metres between two latitude/longitude points on a body of this radius (m)."""
    import math
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * \
        math.sin((lo2 - lo1) / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(h)))


def fmt_left(sec: float) -> str:
    sec = max(int(sec), 0)
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {rem // 60:02d}m"
    return f"{rem // 60}:{rem % 60:02d}"


def fmt_age(sec: float) -> str:
    if sec < 3600:
        return f"{int(sec // 60)} MIN"
    if sec < 86400:
        return f"{int(sec // 3600)}H"
    return f"{int(sec // 86400)}D"


def rank_for_merits(merits: int) -> int:
    rank = 1
    while rank_threshold(rank + 1) <= merits:
        rank += 1
    return rank


# ---------------------------------------------------------------- journal dir

JOURNAL_TAIL = "Saved Games/Frontier Developments/Elite Dangerous"


def journal_candidates() -> list[Path]:
    """Every folder on this machine that looks like an Elite journal folder."""
    found: list[Path] = []
    if sys.platform == "win32":
        found.append(_windows_saved_games() / "Frontier Developments" / "Elite Dangerous")
    else:
        home = Path.home()
        steam_tail = "steamapps/compatdata/359320/pfx/drive_c/users/steamuser/" + JOURNAL_TAIL
        for steam in (home / ".local/share/Steam", home / ".steam/steam",
                      home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
                      home / "snap/steam/common/.local/share/Steam"):
            found.append(steam / steam_tail)
            # Extra Steam libraries listed in libraryfolders.vdf
            vdf = steam / "steamapps/libraryfolders.vdf"
            if vdf.is_file():
                for line in vdf.read_text(errors="ignore").splitlines():
                    line = line.strip()
                    if line.startswith('"path"'):
                        found.append(Path(line.split('"')[3]) / steam_tail)
        # Wine prefixes of Lutris, Heroic, Bottles (Epic / Frontier store installs)
        patterns = [
            "Games/*/drive_c/users/*/", "Games/*/*/drive_c/users/*/",
            "Games/Heroic/Prefixes/*/*/drive_c/users/*/",
            ".local/share/bottles/bottles/*/drive_c/users/*/",
            ".var/app/com.usebottles.bottles/data/bottles/bottles/*/drive_c/users/*/",
            ".var/app/com.heroicgameslauncher.hgl/data/*/*/drive_c/users/*/",
            ".wine/drive_c/users/*/",
        ]
        for pat in patterns:
            found.extend(Path(x) for x in glob.glob(str(home / pat) + JOURNAL_TAIL))
    out: list[Path] = []
    for c in found:
        if c.is_dir() and c.resolve() not in [o.resolve() for o in out]:
            out.append(c)
    return out


def newest_journal(folder: Path) -> float:
    files = glob.glob(str(folder / "Journal.*.log"))
    return max((os.path.getmtime(f) for f in files), default=0.0)


def default_journal_dir() -> Path | None:
    """The detected journal folder with the most recent journal file."""
    cands = journal_candidates()
    return max(cands, key=newest_journal) if cands else None


def _windows_saved_games() -> Path:
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD),
                        ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

        # FOLDERID_SavedGames {4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4}
        guid = GUID(0x4C5C32FF, 0xBB9D, 0x43B0,
                    (ctypes.c_ubyte * 8)(0xB5, 0xB4, 0x2D, 0x72, 0xE5, 0x4E, 0xAA, 0xA4))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None,
                                                      ctypes.byref(out)) == 0:
            path = out.value
            ctypes.windll.ole32.CoTaskMemFree(out)
            return Path(path)
    except Exception:
        pass
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Saved Games"


# ---------------------------------------------------------------- state

def parse_ts(ts: str) -> float:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def _ts(ev: dict) -> float:
    try:
        return parse_ts(ev["timestamp"])
    except (KeyError, ValueError):
        return 0.0


def last_tick(now: float | None = None) -> float:
    """Unix time of the most recent weekly Powerplay tick (Thursday, TICK_HOUR UTC)."""
    dt = datetime.fromtimestamp(now if now is not None else time.time(), tz=timezone.utc)
    tick = dt.replace(hour=TICK_HOUR, minute=0, second=0, microsecond=0)
    tick -= timedelta(days=(dt.weekday() - 3) % 7)  # Monday=0, Thursday=3
    if tick > dt:
        tick -= timedelta(days=7)
    return tick.timestamp()


class State:
    def __init__(self) -> None:
        self.commander: str | None = None
        # docking, colonisation, trade, mining
        self.station: dict | None = None          # where we are docked
        self.station_names: dict[int, tuple[str, str]] = {}  # MarketID -> (system, station)
        self.depots: dict[int, dict] = {}         # construction sites by MarketID
        self.active_depot: int | None = None
        self.delivered: deque[tuple[float, int]] = deque()   # (time, tonnes) this session
        self.cargo: dict[str, dict] = {}          # from Cargo.json: key -> {label, count}
        self.cargo_cap = 0
        self.ship = ""
        self.cost: dict[str, list[float]] = {}    # key -> [tonnes, total paid]
        self.trades: deque[tuple[float, int]] = deque()      # (time, profit) this session
        self.market: dict | None = None           # last opened market (Market.json)
        self.carrier_id: int | None = None
        self.carrier_stock: dict[str, int] = {}
        self.prospect: dict | None = None
        self.refined: dict[str, int] = {}
        self.refined_names: dict[str, str] = {}
        self.refined_t: deque[float] = deque()
        self.cracked = 0
        self.last_mining = 0.0
        # Powerplay goods (PowerplayCollect/Deliver)
        self.pp_types: dict[str, str] = {}          # commodity key -> name
        self.pp_seen: dict[int, int] = {}           # rank // 5 -> largest pickup seen
        self.pp_collected = 0                       # this session
        self.pp_delivered = 0
        self.last_pp = 0.0
        # merits by activity
        self.last_act: tuple[float, str] | None = None   # (time, activity) of the last event
        self.act_gains: deque[tuple[float, str, int]] = deque()  # (time, activity, merits)
        self.pp_mt: deque[tuple[int, int]] = deque(maxlen=200)    # deliveries: (merits, tons)
        self._pp_deliver = 0                        # tons of the last delivery, until paid
        # missions (MissionID -> dict), rebuy
        self.missions: dict[int, dict] = {}
        self.rebuy = 0
        # exobiology and exploration
        self.bio_current: dict | None = None        # species being sampled
        self.bio_unsold: list[dict] = []            # analysed samples not sold yet
        self.bio_done: dict[str, set] = {}          # body name -> species analysed there
        self.bio_values: dict[str, int] = {}        # species -> value seen when selling
        self.bio_bodies: dict[str, dict] = {}       # body name -> {count, genuses}
        self.last_bio = 0.0
        self.expl_unsold: set[str] = set()          # systems visited since data was sold
        self.expl_learn = [0, 0]                    # credits, systems of past data sales
        # fleet carrier (own), system progress at earlier visits, route timing, pilot ranks
        self.carrier: dict = {}
        self.sys_seen: dict[int, tuple[float, str, float]] = {}  # addr -> (time, kind, value)
        self.sys_prev: tuple[float, str, float] | None = None
        self.jump_gaps: deque[float] = deque(maxlen=20)
        self.last_jump_t = 0.0
        self.pilot: dict[str, int] = {}
        self.pilot_progress: dict[str, int] = {}
        self.last_promotion = 0.0
        self.loaded_at = 0.0
        self.goal_spec = ""  # merit goal of the current commander (text summary)
        self._saved: dict[str, dict] = {}  # other commanders' values
        # Powerplay
        self.power: str | None = None
        self.merits: int | None = None
        self.session_start: int | None = None
        self.gains: deque[tuple[float, int]] = deque()  # (unix time, merits gained)
        self.system: dict | None = None  # last FSDJump/Location/CarrierJump
        # combat
        self.session_kills = 0
        self.bounties: dict[str, int] = {}  # unpaid bounty vouchers per faction
        self.hull = 1.0
        self.target: dict | None = None
        self.alerts: deque[tuple[float, str]] = deque(maxlen=5)
        # fighter
        self.crew: str | None = None
        self.crew_rank: int | None = None
        self.fighter = "READY"
        self.fighter_hull: float | None = None
        self.fighter_lost = 0
        self.has_fighter_bay = False
        # materials
        self.mats: dict[str, int] = {}
        self.mat_names: dict[str, str] = {}
        self.session_mats = 0
        self.recent_mats: deque[str] = deque(maxlen=3)
        # route
        self.fuel_cap: float | None = None
        self.route_cleared = False
        self.shutdown = False
        # session summary and auto-hide
        self.session_t0: float | None = None
        self.session_cr = 0
        self.session_open = False
        self.last_kill = 0.0
        self.last_mat = 0.0
        self.sounds: list[str] = []  # sound cues raised by live events

    # -- event handling
    def apply(self, ev: dict, live: bool) -> None:
        name = ev.get("event")
        if name in ACTIVITY_EVENTS:
            self.last_act = (_ts(ev), ACTIVITY_EVENTS[name])
        fn = getattr(self, "_on_" + name, None) if name else None
        if fn:
            fn(ev, live)

    def _on_PowerplayMerits(self, ev, live):
        self.power = ev.get("Power", self.power)
        total = ev.get("TotalMerits", self.merits)
        gained = ev.get("MeritsGained", 0)
        if self.session_start is None and total is not None:
            self.session_start = total - gained
        self.merits = total
        if gained > 0 and "timestamp" in ev:
            t = parse_ts(ev["timestamp"])
            self.gains.append((t, gained))
            act = "other"
            if self.last_act and 0 <= t - self.last_act[0] <= MERIT_LINK_S:
                act = self.last_act[1]
            self.act_gains.append((t, act, gained))
            if act == "delivery" and self._pp_deliver:
                self.pp_mt.append((gained, self._pp_deliver))
                self._pp_deliver = 0

    def _on_Powerplay(self, ev, live):
        self.power = ev.get("Power", self.power)
        self.merits = ev.get("Merits", self.merits)
        if self.session_start is None:
            self.session_start = self.merits

    def _on_PowerplayJoin(self, ev, live):
        self.power = ev.get("Power", self.power)

    def _on_PowerplayDefect(self, ev, live):
        self.power = ev.get("ToPower", self.power)

    def _on_PowerplayLeave(self, ev, live):
        self.power, self.merits = None, None

    def _switch_commander(self, name: str | None) -> None:
        if not name or name == self.commander:
            return
        if self.commander is not None:
            self._saved[self.commander] = {f: getattr(self, f) for f in CMDR_FIELDS}
            vals = self._saved.pop(name, None)
            if vals is None:
                fresh = State()
                vals = {f: getattr(fresh, f) for f in CMDR_FIELDS}
            for f, v in vals.items():
                setattr(self, f, v)
        self.commander = name

    def _on_Commander(self, ev, live):
        self._switch_commander(ev.get("Name"))

    def _on_LoadGame(self, ev, live):
        self._switch_commander(ev.get("Commander"))
        # A new game session: session counters start again.
        self.session_start, self.session_kills = None, 0
        self.session_mats, self.fighter_lost = 0, 0
        self.recent_mats.clear()
        self.target = None
        self.fighter, self.fighter_hull = "READY", None
        self.shutdown = False
        self.session_t0 = _ts(ev)
        self.session_cr = 0
        self.session_open = True
        self.delivered.clear()
        self.trades.clear()
        self.refined.clear()
        self.refined_t.clear()
        self.cracked = 0
        self.pp_collected = self.pp_delivered = 0
        self.station = None
        self.loaded_at = _ts(ev)

    def _on_Shutdown(self, ev, live):
        self.target = None
        self.fighter, self.fighter_hull = "READY", None
        if live:
            self.shutdown = True  # the overlay writes the session summary
        else:
            self.session_open = False

    def _on_PowerplayCollect(self, ev, live):
        key = ckey(ev.get("Type"))
        self.pp_types[key] = ev.get("Type_Localised") or key
        n = int(ev.get("Count", 0))
        self.pp_collected += n
        self.last_pp = _ts(ev)
        # Powerplay 2.0 started 2024-10-29; older pickups followed other rules
        if self.merits is not None and n and ev.get("timestamp", "") >= PP2_START:
            band = rank_for_merits(self.merits) // 5
            self.pp_seen[band] = max(self.pp_seen.get(band, 0), n)

    def _on_PowerplayDeliver(self, ev, live):
        key = ckey(ev.get("Type"))
        self.pp_types[key] = ev.get("Type_Localised") or key
        self.pp_delivered += int(ev.get("Count", 0))
        self._pp_deliver = int(ev.get("Count", 0))
        self.last_pp = _ts(ev)

    def pp_rank(self) -> int | None:
        return rank_for_merits(self.merits) if self.merits is not None else None

    def pp_pickup(self, rank: int) -> tuple[int, bool]:
        """(units per pickup at this rank, measured in your own journal?)"""
        seen = self.pp_seen.get(rank // 5)
        return (seen, True) if seen else (pp_per_pickup(rank), False)

    def pp_aboard(self) -> list[tuple[str, int]]:
        """Powerplay goods in the hold: (name, units), largest first."""
        out = [(self.pp_types[k], v["count"]) for k, v in self.cargo.items()
               if k in self.pp_types and v["count"] > 0]
        return sorted(out, key=lambda x: -x[1])

    def _on_PowerplayRank(self, ev, live):
        if live:
            self.sounds.append("rank")

    def _on_FSDJump(self, ev, live):
        self.system = ev
        self.target = None
        t = _ts(ev)
        if ev.get("event") == "FSDJump":
            if self.last_jump_t and 0 < t - self.last_jump_t < 300:
                self.jump_gaps.append(t - self.last_jump_t)
            self.last_jump_t = t
            if ev.get("StarSystem"):
                self.expl_unsold.add(ev["StarSystem"])
        if ev.get("event") == "CarrierJump" and self.carrier.get("jump"):
            self.carrier["system"] = ev.get("StarSystem", self.carrier.get("system"))
        # control progress at the last visit, to show how much it moved since
        addr, now_p = ev.get("SystemAddress"), system_progress(ev, self.power)
        self.sys_prev = None
        if addr and now_p:
            prev = self.sys_seen.get(addr)
            if prev and prev[1] == now_p[0] and t - prev[0] > 600:
                self.sys_prev = prev
            if not prev or t - prev[0] > 600:
                self.sys_seen[addr] = (t, now_p[0], now_p[1])

    _on_Location = _on_FSDJump
    _on_CarrierJump = _on_FSDJump

    def _on_SupercruiseEntry(self, ev, live):
        self.target = None

    def _on_NavRouteClear(self, ev, live):
        self.route_cleared = True

    def _on_Bounty(self, ev, live):
        self._massacre_kill(ev.get("VictimFaction"))
        self.session_kills += 1
        self.session_cr += int(ev.get("TotalReward", 0))
        self.last_kill = _ts(ev) or self.last_kill
        for r in ev.get("Rewards") or []:
            f = r.get("Faction", "")
            self.bounties[f] = self.bounties.get(f, 0) + int(r.get("Reward", 0))

    def _on_FactionKillBond(self, ev, live):
        self._massacre_kill(ev.get("VictimFaction"))
        self.session_kills += 1
        self.session_cr += int(ev.get("Reward", 0))
        self.last_kill = _ts(ev) or self.last_kill

    def _on_RedeemVoucher(self, ev, live):
        if ev.get("Type") != "bounty":
            return
        paid = ev.get("Factions") or [{"Faction": ev.get("Faction", ""),
                                       "Amount": ev.get("Amount", 0)}]
        for r in paid:
            f = r.get("Faction", "")
            if f in self.bounties:
                self.bounties[f] = max(self.bounties[f] - int(r.get("Amount", 0)), 0)
                if self.bounties[f] == 0:
                    del self.bounties[f]
        if not ev.get("Factions") and not ev.get("Faction"):
            self.bounties.clear()  # paid everything in one go

    def _on_Died(self, ev, live):
        self.bounties.clear()
        self.target = None
        self.bio_unsold.clear()  # samples and exploration data are lost with the ship
        self.expl_unsold.clear()
        self.bio_current = None

    def _on_ShipTargeted(self, ev, live):
        if not ev.get("TargetLocked"):
            self.target = None
            return
        same = self.target and self.target.get("Ship") == ev.get("Ship") and \
            self.target.get("PilotName") == ev.get("PilotName", self.target.get("PilotName"))
        # Later scan stages add fields; keep what earlier stages found.
        self.target = {**self.target, **ev} if same else dict(ev)

    def _on_HullDamage(self, ev, live):
        if ev.get("Fighter"):
            self.fighter_hull = ev.get("Health", self.fighter_hull)
        elif ev.get("PlayerPilot", True):
            new = ev.get("Health", self.hull)
            if live and self.hull >= 0.5 > new:
                self.sounds.append("hull")
            self.hull = new

    def _on_Loadout(self, ev, live):
        self.ship = (ev.get("Ship") or "").lower()
        self.rebuy = int(ev.get("Rebuy", self.rebuy) or 0)
        self.cargo_cap = ev.get("CargoCapacity", self.cargo_cap) or 0
        self.hull = ev.get("HullHealth", self.hull)
        cap = ev.get("FuelCapacity") or {}
        self.fuel_cap = cap.get("Main", self.fuel_cap)
        self.has_fighter_bay = any("fighterbay" in (m.get("Item") or "").lower()
                                   for m in ev.get("Modules") or [])

    def _on_RepairAll(self, ev, live):
        self.hull = 1.0

    def _on_Repair(self, ev, live):
        items = ev.get("Items") or [ev.get("Item", "")]
        if any("hull" in (i or "").lower() or i == "All" for i in items):
            self.hull = 1.0

    def _on_UnderAttack(self, ev, live):
        who = ev.get("Target", "You")
        self._alert(ev, "FIGHTER UNDER ATTACK" if who == "Fighter" else "UNDER ATTACK")

    def _on_Interdicted(self, ev, live):
        by = ev.get("Interdictor_Localised") or ev.get("Interdictor") or "?"
        self._alert(ev, f"INTERDICTED BY {by.upper()}")
        if live:
            self.sounds.append("alert")

    def _alert(self, ev, text):
        if "timestamp" in ev:
            self.alerts.append((parse_ts(ev["timestamp"]), text))

    # fighter and crew
    def _on_CrewHire(self, ev, live):
        self.crew = ev.get("Name", self.crew)
        self.crew_rank = ev.get("CombatRank", self.crew_rank)

    def _on_NpcCrewPaidWage(self, ev, live):
        self.crew = ev.get("NpcCrewName", self.crew)

    def _on_NpcCrewRank(self, ev, live):
        self.crew = ev.get("NpcCrewName", self.crew)
        self.crew_rank = ev.get("RankCombat", self.crew_rank)

    def _on_LaunchFighter(self, ev, live):
        self.fighter = "YOU FLY IT" if ev.get("PlayerControlled") else "DEPLOYED"
        self.fighter_hull = 1.0

    def _on_CrewLaunchFighter(self, ev, live):
        self.fighter, self.fighter_hull = "DEPLOYED", 1.0

    def _on_DockFighter(self, ev, live):
        self.fighter = "DOCKED"

    def _on_FighterDestroyed(self, ev, live):
        self.fighter, self.fighter_hull = "DESTROYED", 0.0
        self.fighter_lost += 1
        if live:
            self.sounds.append("fighter")

    def _on_FighterRebuilt(self, ev, live):
        self.fighter, self.fighter_hull = "READY", None

    # materials
    def _mat(self, name: str, qty: int, localised: str | None = None) -> None:
        key = name.lower()
        self.mats[key] = max(self.mats.get(key, 0) + qty, 0)
        if localised:
            self.mat_names[key] = localised

    def _on_Materials(self, ev, live):
        self.mats.clear()
        for cat in ("Raw", "Manufactured", "Encoded"):
            for m in ev.get(cat) or []:
                self._mat(m["Name"], m.get("Count", 0), m.get("Name_Localised"))

    def _on_MaterialCollected(self, ev, live):
        n, c = ev.get("Name", ""), ev.get("Count", 0)
        self._mat(n, c, ev.get("Name_Localised"))
        self.session_mats += c
        self.last_mat = _ts(ev) or self.last_mat
        key = n.lower()
        if key in self.recent_mats:
            self.recent_mats.remove(key)
        self.recent_mats.appendleft(key)

    def _on_MaterialDiscarded(self, ev, live):
        self._mat(ev.get("Name", ""), -ev.get("Count", 0))

    def _on_MaterialTrade(self, ev, live):
        p, r = ev.get("Paid") or {}, ev.get("Received") or {}
        self._mat(p.get("Material", ""), -p.get("Quantity", 0), p.get("Material_Localised"))
        self._mat(r.get("Material", ""), r.get("Quantity", 0), r.get("Material_Localised"))

    def _on_EngineerCraft(self, ev, live):
        for m in ev.get("Ingredients") or []:
            self._mat(m.get("Name", ""), -m.get("Count", 0), m.get("Name_Localised"))

    def _on_Synthesis(self, ev, live):
        for m in ev.get("Materials") or []:
            self._mat(m.get("Name", ""), -m.get("Count", 0))

    def _on_TechnologyBroker(self, ev, live):
        for m in ev.get("Materials") or []:
            self._mat(m.get("Name", ""), -m.get("Count", 0), m.get("Name_Localised"))

    def _on_MissionCompleted(self, ev, live):
        self.missions.pop(ev.get("MissionID"), None)
        for m in ev.get("MaterialsReward") or []:
            self._mat(m.get("Name", ""), m.get("Count", 0), m.get("Name_Localised"))

    def _on_EngineerContribution(self, ev, live):
        if ev.get("Type") == "Materials":
            self._mat(ev.get("Material", ""), -ev.get("Quantity", 0),
                      ev.get("Material_Localised"))

    # docking and colonisation
    def _on_Docked(self, ev, live):
        mid = ev.get("MarketID")
        self.station = {"MarketID": mid, "StationName": ev.get("StationName") or "",
                        "StarSystem": ev.get("StarSystem") or "",
                        "StationType": ev.get("StationType") or ""}
        if mid:
            self.station_names[mid] = (self.station["StarSystem"], self.station["StationName"])

    def _on_Undocked(self, ev, live):
        self.station = None

    def _on_CarrierStats(self, ev, live):
        self.carrier_id = ev.get("CarrierID") or self.carrier_id
        if ev.get("CarrierType", "FleetCarrier") != "FleetCarrier":
            return  # a squadron carrier is not the player's own
        fin = ev.get("Finance") or {}
        self.carrier.update(id=ev.get("CarrierID"), callsign=ev.get("Callsign") or "",
                            name=ev.get("Name") or "", fuel=int(ev.get("FuelLevel", 0)),
                            balance=int(fin.get("CarrierBalance", 0)), t=_ts(ev))

    def _own_carrier(self, ev) -> bool:
        if ev.get("CarrierType", "FleetCarrier") != "FleetCarrier":
            return False
        return not self.carrier.get("id") or ev.get("CarrierID") in (None, self.carrier["id"])

    def _on_CarrierLocation(self, ev, live):
        if self._own_carrier(ev):
            self.carrier.setdefault("id", ev.get("CarrierID"))
            self.carrier["system"] = ev.get("StarSystem", "")

    def _on_CarrierJumpRequest(self, ev, live):
        if not self._own_carrier(ev):
            return
        t = _ts(ev)
        try:
            depart = parse_ts(ev["DepartureTime"])
        except (KeyError, ValueError):
            depart = t + 15 * 60
        self.carrier.setdefault("id", ev.get("CarrierID"))
        self.carrier["jump"] = {"system": ev.get("SystemName", ""), "body": ev.get("Body", ""),
                                "depart": depart}

    def _on_CarrierJumpCancelled(self, ev, live):
        if self._own_carrier(ev):
            self.carrier.pop("jump", None)

    def _on_CarrierDepositFuel(self, ev, live):
        if self._own_carrier(ev):
            self.carrier["fuel"] = int(ev.get("Total", self.carrier.get("fuel", 0)))

    def carrier_state(self, now: float | None = None) -> tuple[str, float]:
        """('jump', seconds to departure) / ('jumping', 0) / ('cooldown', seconds left) /
        ('ready', 0). A finished jump moves the carrier to its target."""
        now = now or time.time()
        j = self.carrier.get("jump")
        if not j:
            return "ready", 0.0
        if now < j["depart"]:
            return "jump", j["depart"] - now
        if now < j["depart"] + 60:
            return "jumping", 0.0
        self.carrier["system"] = j["system"]
        left = j["depart"] + 60 + CARRIER_COOLDOWN_S - now
        if left > 0:
            return "cooldown", left
        self.carrier.pop("jump", None)
        return "ready", 0.0

    # missions
    def _on_MissionAccepted(self, ev, live):
        mid = ev.get("MissionID")
        if not mid:
            return
        try:
            expiry = parse_ts(ev["Expiry"])
        except (KeyError, ValueError):
            expiry = 0.0
        m = {"name": ev.get("LocalisedName") or ev.get("Name") or "", "kind": ev.get("Name") or "",
             "faction": ev.get("Faction") or "", "expiry": expiry,
             "reward": int(ev.get("Reward", 0) or 0), "t": _ts(ev)}
        if "massacre" in m["kind"].lower() and ev.get("KillCount"):
            m.update(target=ev.get("TargetFaction") or "", kills=int(ev["KillCount"]), done=0)
        self.missions[mid] = m

    def _mission_gone(self, ev, live):
        self.missions.pop(ev.get("MissionID"), None)

    _on_MissionFailed = _mission_gone
    _on_MissionAbandoned = _mission_gone

    def _on_MissionRedirected(self, ev, live):
        m = self.missions.get(ev.get("MissionID"))
        if m:
            m["redirected"] = True
            if "kills" in m:
                m["done"] = m["kills"]

    def _on_Missions(self, ev, live):
        """The game lists the active missions at login: drop all others."""
        active = {a.get("MissionID") for a in ev.get("Active") or []}
        for mid in list(self.missions):
            if mid not in active:
                del self.missions[mid]

    def _massacre_kill(self, victim: str | None) -> None:
        """A kill counts for one massacre mission of every giving faction (its oldest)."""
        if not victim:
            return
        seen = set()
        for m in sorted(self.missions.values(), key=lambda m: m["t"]):
            if m.get("target") == victim and m["faction"] not in seen and \
                    m["done"] < m["kills"] and not m.get("redirected"):
                m["done"] += 1
                seen.add(m["faction"])

    def active_missions(self) -> list[dict]:
        now = time.time()
        return sorted((m for m in self.missions.values() if not m["expiry"] or m["expiry"] > now),
                      key=lambda m: m["expiry"] or 9e12)

    def massacre_stacks(self) -> list[dict]:
        """Per target faction: kills left (the largest stack of one giver decides), kills
        done, missions, givers and reward, the stack with most kills left first."""
        by: dict[str, dict] = {}
        for m in self.active_missions():
            if "kills" not in m:
                continue
            st = by.setdefault(m["target"], {"target": m["target"], "givers": {}, "missions": 0,
                                             "reward": 0})
            g = st["givers"].setdefault(m["faction"], [0, 0])  # kills needed, done
            g[0] += m["kills"]
            g[1] += m["done"]
            st["missions"] += 1
            st["reward"] += m["reward"]
        out = []
        for st in by.values():
            need, done = max(st["givers"].values(), key=lambda g: g[0] - g[1])
            st.update(left=max(need - done, 0), need=need, done=done)
            out.append(st)
        return sorted(out, key=lambda st: -st["left"])

    # exobiology and exploration
    def _on_ScanOrganic(self, ev, live):
        species = ckey(ev.get("Species"))
        kind = ev.get("ScanType")
        cur = self.bio_current
        if kind == "Log" or not cur or cur["species"] != species:
            cur = self.bio_current = {
                "species": species, "label": ev.get("Species_Localised") or species,
                "genus": ckey(ev.get("Genus")), "n": 0, "pos": [], "body": ev.get("Body")}
        cur["n"] = {"Log": 1, "Sample": 2, "Analyse": 3}.get(kind, cur["n"] + 1)
        self.last_bio = _ts(ev)
        if kind == "Analyse":
            self.bio_unsold.append({"species": species, "label": cur["label"]})
            body = self.bio_body_name(ev.get("SystemAddress"), ev.get("Body"))
            if body:
                self.bio_done.setdefault(body, set()).add(species)

    def bio_mark(self, status: dict) -> None:
        """Remember where a sample was taken (live only: the position is in Status.json)."""
        cur = self.bio_current
        if cur and status.get("Latitude") is not None and cur["n"] < 3:
            cur["pos"].append((status["Latitude"], status["Longitude"]))
            cur["radius"] = status.get("PlanetRadius") or cur.get("radius")

    def bio_body_name(self, addr, body_id) -> str | None:
        for name, b in self.bio_bodies.items():
            if b.get("addr") == addr and b.get("id") == body_id:
                return name
        return None

    def _on_SAASignalsFound(self, ev, live):
        n = sum(int(x.get("Count", 0)) for x in ev.get("Signals") or []
                if "Biological" in (x.get("Type") or ""))
        name = ev.get("BodyName")
        if not name or (not n and name not in self.bio_bodies):
            return
        b = self.bio_bodies.setdefault(name, {})
        b.update(count=n, addr=ev.get("SystemAddress"), id=ev.get("BodyID"))
        gen = [g.get("Genus_Localised") or ckey(g.get("Genus")) for g in ev.get("Genuses") or []]
        if gen:
            b["genuses"] = gen
        while len(self.bio_bodies) > 200:
            self.bio_bodies.pop(next(iter(self.bio_bodies)))

    _on_FSSBodySignals = _on_SAASignalsFound

    def _on_SellOrganicData(self, ev, live):
        for x in ev.get("BioData") or []:
            sp = ckey(x.get("Species"))
            if x.get("Value"):
                self.bio_values[sp] = int(x["Value"])
            for i, u in enumerate(self.bio_unsold):
                if u["species"] == sp:
                    del self.bio_unsold[i]
                    break

    def _on_MultiSellExplorationData(self, ev, live):
        names = [d.get("SystemName") for d in ev.get("Discovered") or []]
        names += ev.get("Systems") or []  # SellExplorationData
        if names:
            self.expl_learn[0] += int(ev.get("TotalEarnings", 0) or 0)
            self.expl_learn[1] += len(names)
        for n in names:
            self.expl_unsold.discard(n)

    _on_SellExplorationData = _on_MultiSellExplorationData

    def bio_unsold_value(self) -> tuple[int, int]:
        """(credits of the unsold samples with a known value, samples without one)"""
        known = [self.bio_values.get(u["species"]) for u in self.bio_unsold]
        return sum(v for v in known if v), sum(1 for v in known if not v)

    def expl_estimate(self) -> int | None:
        cr, n = self.expl_learn
        return int(cr / n * len(self.expl_unsold)) if n >= 5 else None

    # pilot ranks
    def _on_Rank(self, ev, live):
        self.pilot.update({k: int(v) for k, v in ev.items() if k in PILOT_RANKS})

    def _on_Progress(self, ev, live):
        self.pilot_progress.update({k: int(v) for k, v in ev.items() if k in PILOT_RANKS})

    def _on_Promotion(self, ev, live):
        for k, v in ev.items():
            if k in PILOT_RANKS:
                self.pilot[k] = int(v)
                self.pilot_progress[k] = 0
        self.last_promotion = _ts(ev)

    # merits by activity
    def activity(self, since: float) -> list[tuple[str, int, float | None]]:
        """(activity, merits, merits per hour or None) since a time, most merits first.
        The time since the previous merit gain counts for the activity of the later one (a
        delivery is paid after the haul); a gap over 30 min is a break and counts 5 min. A
        rate needs at least 10 minutes of an activity."""
        merits: dict[str, int] = {}
        secs: dict[str, float] = {}
        prev = None
        for t, act, g in self.act_gains:
            if t < since:
                continue
            merits[act] = merits.get(act, 0) + g
            gap = t - prev if prev is not None else 0
            secs[act] = secs.get(act, 0.0) + (gap if 0 < gap <= 1800 else 300.0)
            prev = t
        return sorted(((a, m, m * 3600 / secs[a] if secs[a] >= 600 else None)
                       for a, m in merits.items()), key=lambda x: -x[1])

    def merits_per_ton(self) -> float | None:
        m = sum(g for g, _n in self.pp_mt)
        n = sum(n for _g, n in self.pp_mt)
        return m / n if n else None

    def jump_time(self) -> float | None:
        """Typical seconds per jump on a route (median of the recent ones)."""
        if len(self.jump_gaps) < 3:
            return None
        g = sorted(self.jump_gaps)
        return g[len(g) // 2]

    def _on_ColonisationConstructionDepot(self, ev, live):
        mid = ev.get("MarketID")
        if not mid:
            return
        system, name = self.station_names.get(mid, ("", ""))
        name = name.replace("$EXT_PANEL_ColonisationShip; ", "Colonisation ship: ")
        for prefix in ("Orbital Construction Site: ", "Planetary Construction Site: "):
            name = name.replace(prefix, "")
        res = {}
        for r in ev.get("ResourcesRequired") or []:
            res[ckey(r.get("Name"))] = {"label": r.get("Name_Localised") or ckey(r.get("Name")),
                                        "req": int(r.get("RequiredAmount", 0)),
                                        "prov": int(r.get("ProvidedAmount", 0))}
        self.depots[mid] = {"name": name or f"Site {mid}", "system": system, "t": _ts(ev),
                            "progress": float(ev.get("ConstructionProgress", 0.0)),
                            "complete": bool(ev.get("ConstructionComplete")),
                            "failed": bool(ev.get("ConstructionFailed")), "res": res}
        self.active_depot = mid

    def _on_ColonisationContribution(self, ev, live):
        mid = ev.get("MarketID")
        d = self.depots.get(mid)
        total = 0
        for c in ev.get("Contributions") or []:
            k, n = ckey(c.get("Name")), int(c.get("Amount", 0))
            total += n
            self._spend(k, n)
            if d and k in d["res"]:
                d["res"][k]["prov"] = min(d["res"][k]["prov"] + n, d["res"][k]["req"])
        if d:
            d["t"] = _ts(ev)
            self.active_depot = mid
        self.delivered.append((_ts(ev), total))

    # trade
    def _spend(self, k: str, n: int) -> None:
        """n tonnes of k left the hold: keep the average purchase price of the rest."""
        c = self.cost.get(k)
        if not c:
            return
        avg = c[1] / c[0] if c[0] else 0
        c[0] = max(c[0] - n, 0)
        c[1] = avg * c[0]
        if not c[0]:
            del self.cost[k]

    def _on_MarketBuy(self, ev, live):
        k, n = ckey(ev.get("Type")), int(ev.get("Count", 0))
        c = self.cost.setdefault(k, [0, 0.0])
        c[0] += n
        c[1] += float(ev.get("TotalCost", n * ev.get("BuyPrice", 0)))

    def _on_MarketSell(self, ev, live):
        k, n = ckey(ev.get("Type")), int(ev.get("Count", 0))
        sale = int(ev.get("TotalSale", 0))
        profit = sale - int(ev.get("AvgPricePaid", 0)) * n
        self.trades.append((_ts(ev), profit))
        self._spend(k, n)

    def avg_paid(self, k: str) -> float | None:
        c = self.cost.get(k)
        return c[1] / c[0] if c and c[0] else None

    def trade_profit(self) -> int:
        return sum(p for _, p in self.trades)

    def trade_rate(self) -> float:
        """Profit per hour over this session's trading time."""
        if not self.trades:
            return 0.0
        span = max(time.time() - (self.session_t0 or self.trades[0][0]), 900.0)
        return self.trade_profit() * 3600.0 / span

    def cargo_used(self) -> int:
        return sum(v["count"] for v in self.cargo.values())

    def set_cargo(self, inventory: list[dict]) -> None:
        self.cargo = {}
        for it in inventory:
            k = ckey(it.get("Name"))
            self.cargo[k] = {"label": it.get("Name_Localised") or k.capitalize(),
                             "count": int(it.get("Count", 0))}
        for k in list(self.cost):  # sold, delivered or jettisoned meanwhile
            have = self.cargo.get(k, {}).get("count", 0)
            if have < self.cost[k][0]:
                self._spend(k, self.cost[k][0] - have)

    def set_market(self, m: dict) -> None:
        items = {}
        for it in m.get("Items") or []:
            items[ckey(it.get("Name"))] = {
                "label": it.get("Name_Localised") or ckey(it.get("Name")),
                "buy": int(it.get("BuyPrice", 0)), "sell": int(it.get("SellPrice", 0)),
                "stock": int(it.get("Stock", 0)), "demand": int(it.get("Demand", 0))}
        self.market = {"MarketID": m.get("MarketID"), "StationName": m.get("StationName") or "",
                       "StarSystem": m.get("StarSystem") or "", "t": _ts(m), "items": items}
        if m.get("MarketID") and m.get("MarketID") == self.carrier_id:
            self.carrier_stock = {k: v["stock"] for k, v in items.items() if v["stock"] > 0}

    def market_here(self, docked: bool) -> dict:
        """Items of the market of the station we are docked at, else {}."""
        if docked and self.market and self.station and \
                self.market["MarketID"] == self.station.get("MarketID"):
            return self.market["items"]
        return {}

    def depot(self) -> dict | None:
        """The construction site to show: the one worked on last, else the newest open one."""
        d = self.depots.get(self.active_depot) if self.active_depot else None
        if d and (not (d["complete"] or d["failed"]) or time.time() - d["t"] < 3600):
            return d
        open_ = [x for x in self.depots.values() if not (x["complete"] or x["failed"])
                 and time.time() - x["t"] < 30 * 86400]
        return max(open_, key=lambda x: x["t"]) if open_ else None

    def open_depots(self) -> int:
        return sum(1 for x in self.depots.values() if not (x["complete"] or x["failed"])
                   and time.time() - x["t"] < 30 * 86400)

    @staticmethod
    def missing(d: dict) -> list[tuple[str, dict, int]]:
        """(key, resource, tonnes missing), most missing first."""
        out = [(k, r, r["req"] - r["prov"]) for k, r in d["res"].items() if r["req"] > r["prov"]]
        return sorted(out, key=lambda x: -x[2])

    def delivered_total(self) -> int:
        return sum(n for _, n in self.delivered)

    def delivered_rate(self) -> float:
        if not self.delivered:
            return 0.0
        span = max(time.time() - self.delivered[0][0], 900.0)
        return self.delivered_total() * 3600.0 / span

    def pad(self) -> str:
        return "L" if self.ship in LARGE_SHIPS else ("S" if self.ship in SMALL_SHIPS else "M")

    # mining
    def _on_ProspectedAsteroid(self, ev, live):
        mats = sorted(({"label": m.get("Name_Localised") or m.get("Name", ""),
                        "pct": float(m.get("Proportion", 0))} for m in ev.get("Materials") or []),
                      key=lambda m: -m["pct"])
        self.prospect = {"t": _ts(ev), "mats": mats,
                         "content": (ev.get("Content_Localised") or ev.get("Content") or ""),
                         "motherlode": ev.get("MotherlodeMaterial_Localised")
                         or ev.get("MotherlodeMaterial") or "",
                         "remaining": float(ev.get("Remaining", 100))}
        self.last_mining = _ts(ev)

    def _on_MiningRefined(self, ev, live):
        k = ckey(ev.get("Type"))
        self.refined[k] = self.refined.get(k, 0) + 1
        self.refined_names[k] = ev.get("Type_Localised") or k.capitalize()
        self.refined_t.append(_ts(ev))
        self.last_mining = _ts(ev)

    def _on_AsteroidCracked(self, ev, live):
        self.cracked += 1
        self.last_mining = _ts(ev)

    def _on_LaunchDrone(self, ev, live):
        if ev.get("Type") in ("Prospector", "Collection"):
            self.last_mining = _ts(ev)

    def refined_total(self) -> int:
        return sum(self.refined.values())

    def refined_rate(self) -> float:
        if not self.refined_t:
            return 0.0
        span = max(time.time() - self.refined_t[0], 900.0)
        return len(self.refined_t) * 3600.0 / span

    # -- derived values
    def _prune(self) -> None:
        keep_from = min(last_tick(), time.time() - HISTORY_H * 3600)
        while self.gains and self.gains[0][0] < keep_from:
            self.gains.popleft()
        while self.act_gains and self.act_gains[0][0] < keep_from:
            self.act_gains.popleft()

    def rate_per_hour(self) -> float:
        self._prune()
        now = time.time()
        recent = [(t, g) for t, g in self.gains if now - t <= RATE_WINDOW_S]
        if not recent:
            return 0.0
        total = sum(g for _, g in recent)
        # Scale by the real span while the window is not yet full.
        span = max(now - recent[0][0], 600.0)
        return total * 3600.0 / min(span, RATE_WINDOW_S)

    def week_merits(self) -> int:
        self._prune()
        tick = last_tick()
        return sum(g for t, g in self.gains if t >= tick)

    def hourly(self) -> list[int]:
        """Merits per hour for the last HISTORY_H hours, oldest first."""
        now = time.time()
        buckets = [0] * HISTORY_H
        for t, g in self.gains:
            i = int((now - t) // 3600)
            if 0 <= i < HISTORY_H:
                buckets[HISTORY_H - 1 - i] += g
        return buckets

    def unpaid(self) -> int:
        return sum(self.bounties.values())

    def active_alerts(self) -> list[str]:
        now = time.time()
        return [t for ts, t in self.alerts if now - ts <= ALERT_S]

    def mat_cap(self, key: str) -> int | None:
        g = MAT_GRADE.get(key)
        return MAT_CAP[g] if g else None

    def full_mats(self) -> list[str]:
        out = []
        for k, v in self.mats.items():
            cap = self.mat_cap(k)
            if cap and v >= cap:
                out.append(k)
        return out

    def mat_label(self, key: str) -> str:
        return self.mat_names.get(key, key)


class JournalReader:
    def __init__(self, folder: Path, state: State) -> None:
        self.folder = folder
        self.state = state
        self.path: str | None = None
        self.pos = 0
        self.buf = ""
        self.status: dict = {}
        self.route: list[dict] = []
        self._route_mtime = 0.0
        self._mtimes: dict[str, float] = {}

    def _journals(self) -> list[str]:
        files = glob.glob(str(self.folder / "Journal.*.log"))
        files.sort(key=os.path.getmtime)
        return files

    def bootstrap(self) -> None:
        """Replay every journal (only relevant lines), then follow the newest.

        Unpaid bounties need the history back to the last payout, so all files
        are read once; the event-name filter keeps this to a second or two.
        """
        files = self._journals()
        for f in files:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    self._handle(line, live=False)
                if f == files[-1]:
                    self.path, self.pos = f, fh.tell()
        self._read_side_files()

    def poll(self) -> None:
        self._read_side_files()
        files = self._journals()
        if not files:
            return
        newest = files[-1]
        if newest != self.path:
            if self.path:
                self._read_new()  # finish the old file
            self.path, self.pos, self.buf = newest, 0, ""
        self._read_new()

    def _read_json(self, name: str) -> dict | None:
        try:
            data = (self.folder / name).read_text(encoding="utf-8")
            return json.loads(data) if data.strip() else None
        except (OSError, ValueError):
            return None  # the game rewrites these constantly; keep the last good copy

    def _read_side_files(self) -> None:
        st = self._read_json("Status.json")
        if st:
            self.status = st
        try:
            mtime = (self.folder / "NavRoute.json").stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime != self._route_mtime:
            nr = self._read_json("NavRoute.json")
            if nr is not None:
                self.route = nr.get("Route") or []
                self._route_mtime = mtime
                self.state.route_cleared = False
        if self.state.route_cleared:
            self.route = []
        cargo = self._changed("Cargo.json")
        if cargo and cargo.get("Vessel", "Ship") == "Ship" and "Inventory" in cargo:
            self.state.set_cargo(cargo["Inventory"])
        market = self._changed("Market.json")
        if market and market.get("Items") is not None:
            self.state.set_market(market)

    def _changed(self, name: str) -> dict | None:
        """The side file's content if it changed since the last read."""
        try:
            mtime = (self.folder / name).stat().st_mtime
        except OSError:
            return None
        if mtime == self._mtimes.get(name):
            return None
        data = self._read_json(name)
        if data is not None:
            self._mtimes[name] = mtime
        return data

    def _read_new(self) -> None:
        if not self.path:
            return
        try:
            with open(self.path, encoding="utf-8", errors="replace") as fh:
                fh.seek(self.pos)
                data = fh.read()
                self.pos = fh.tell()
        except OSError:
            return
        self.buf += data
        *lines, self.buf = self.buf.split("\n")
        for line in lines:
            self._handle(line, live=True)

    def _handle(self, line: str, live: bool) -> None:
        m = EVENT_RE.search(line, 0, 90)
        if not m or m.group(1) not in EVENTS:
            return
        try:
            ev = json.loads(line)
        except ValueError:
            return
        self.state.apply(ev, live)
        if live and ev.get("event") == "ScanOrganic":
            self.state.bio_mark(self.status)

    def route_left(self) -> list[dict]:
        """Route entries still ahead of the current system."""
        cur = (self.state.system or {}).get("StarSystem")
        names = [r.get("StarSystem") for r in self.route]
        if cur in names:
            return self.route[names.index(cur) + 1:]
        return self.route[1:] if self.route else []


# ---------------------------------------------------------------- formatting

def fmt(n: float) -> str:
    return f"{int(round(n)):,}"


def fmt_eta(hours: float) -> str:
    if hours <= 0 or hours > 999:
        return "–"
    m = int(round(hours * 60))
    return f"{m // 60}h{m % 60:02d}" if m >= 60 else f"{m} min"


def fmt_tick() -> str:
    left = last_tick() + 7 * 86400 - time.time()
    d, rem = divmod(int(left), 86400)
    h, rem = divmod(rem, 3600)
    return f"{d}d {h}h" if d else f"{h}h {rem // 60:02d}m"


def fmt_cr(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1000:
        return f"{n / 1000:.0f}k"
    return str(n)


def text_summary(state: State, reader: JournalReader) -> list[str]:
    out = []
    if state.merits is not None:
        m = state.merits
        rank = rank_for_merits(m)
        hi = rank_threshold(rank + 1)
        out.append(f"{state.power} rank {rank}: {fmt(m)} merits, {fmt(hi - m)} to rank {rank + 1}"
                   f" ({fmt(hi)}), {fmt(state.rate_per_hour())}/h")
    out.append(f"week {fmt(state.week_merits())} merits, tick in {fmt_tick()}; last {HISTORY_H} h: "
               + " ".join(fmt(v) for v in state.hourly()))
    if state.system:
        out.append(f"system {state.system.get('StarSystem')}: {state.system.get('PowerplayState')}")
    rank = state.pp_rank()
    if rank is not None:
        per, measured = state.pp_pickup(rank)
        aboard = state.pp_aboard()
        out.append(f"powerplay cargo: {per} per pickup at rank {rank} "
                   f"({'your journal' if measured else 'formula'}), aboard "
                   + (", ".join(f"{n} {lab}" for lab, n in aboard) or "none")
                   + f"; session +{state.pp_collected} collected, {state.pp_delivered} delivered")
    acts = state.activity(last_tick())
    if acts:
        out.append("merits by activity this week: " + ", ".join(
            f"{ACTIVITY_NAMES[a].lower()} {fmt(m)}" + (f" ({fmt(r)}/h)" if r else "")
            for a, m, r in acts))
    mpt = state.merits_per_ton()
    if mpt:
        out.append(f"powerplay deliveries: {mpt:.1f} merits per ton ({len(state.pp_mt)} deliveries)")
    ms = state.active_missions()
    if ms:
        line = f"missions: {len(ms)} active"
        for st in state.massacre_stacks():
            line += (f"; massacre {st['target']}: {st['left']} kills left "
                     f"({st['missions']} missions, {fmt_cr(st['reward'])} CR)")
        out.append(line)
    bal = reader.status.get("Balance")
    if state.rebuy:
        out.append(f"rebuy {fmt(state.rebuy)} CR" + (
            f", balance {fmt(bal)} CR" + (" - CANNOT AFFORD REBUY" if bal < state.rebuy else "")
            if bal is not None else ""))
    if state.bio_unsold or state.expl_unsold:
        val, unknown = state.bio_unsold_value()
        est = state.expl_estimate()
        out.append(f"unsold: {len(state.bio_unsold)} organic samples ({fmt_cr(val)} CR known"
                   + (f", {unknown} without a known value" if unknown else "") + "), "
                   f"exploration data of {len(state.expl_unsold)} systems"
                   + (f" (about {fmt_cr(est)} CR)" if est is not None else ""))
    if state.carrier.get("callsign"):
        c = state.carrier
        kind, left = state.carrier_state()
        out.append(f"carrier {c['callsign']}: {c.get('fuel', 0)} t tritium, balance "
                   f"{fmt_cr(c.get('balance', 0))} CR, at {c.get('system') or '?'}, {kind}"
                   + (f" {fmt_left(left)}" if left else ""))
    jt = state.jump_time()
    if jt:
        out.append(f"route: {jt:.0f} s per jump")
    if state.pilot:
        out.append("pilot ranks: " + ", ".join(
            f"{k.lower()} {PILOT_RANKS[k][min(v, len(PILOT_RANKS[k]) - 1)]}"
            f" {state.pilot_progress.get(k, 0)}%" for k, v in state.pilot.items()))
    out.append(f"unpaid bounties {fmt(state.unpaid())} CR, session kills {state.session_kills},"
               f" hull {state.hull * 100:.0f}%")
    crank = COMBAT_RANKS[state.crew_rank] if state.crew_rank is not None else "?"
    out.append(f"crew {state.crew} ({crank}), fighter {state.fighter}")
    full = state.full_mats()
    out.append(f"materials: {state.session_mats} collected this session, {len(full)} full: "
               + ", ".join(state.mat_label(k) for k in full[:8]))
    goal = parse_goal(getattr(state, "goal_spec", ""), state)
    out.insert(0, f"commander: {state.commander or '?'}")
    if goal:
        out.append(f"{goal[0].lower()} {fmt(goal[1])}: {fmt(max(goal[1] - goal[2], 0))} left")
    out.append("this session (csv): " + session_line(state).strip())
    left = reader.route_left()
    out.append(f"route: {len(left)} jumps left" + (f" to {left[-1].get('StarSystem')}" if left else ""))
    d = state.depot()
    if d:
        miss = state.missing(d)
        out.append(f"construction: {d['name']} ({d['system']}) {d['progress'] * 100:.1f}%, "
                   f"{fmt(sum(n for _k, _r, n in miss))} t missing: "
                   + ", ".join(f"{r['label']} {fmt(n)}" for _k, r, n in miss[:6])
                   + f"; {state.open_depots()} open site(s)")
    out.append(f"trade: cargo {state.cargo_used()}/{state.cargo_cap} t, profit this session "
               f"{fmt(state.trade_profit())} CR in {len(state.trades)} sales")
    if state.refined or state.prospect:
        out.append(f"mining: {state.refined_total()} t refined this session, "
                   f"{state.cracked} cracked")
    return out


def goal_for(opt, state: State) -> str:
    """The merit goal of the current commander, else the general one."""
    goals = getattr(opt, "goals", None) or {}
    return goals.get(state.commander or "", getattr(opt, "goal", "")) or ""


def parse_goal(spec: str, state: State) -> tuple[str, int, int] | None:
    """'167000' = total merits, 'week:20000' = merits this week. Returns (label, target, have)."""
    spec = (spec or "").strip().lower().replace(",", "").replace("_", "")
    if not spec:
        return None
    try:
        if spec.startswith("week:"):
            return "WEEK GOAL", int(spec[5:]), state.week_merits()
        return "GOAL", int(spec), state.merits or 0
    except ValueError:
        return None


def data_dir() -> Path:
    base = os.environ.get("APPDATA") if sys.platform == "win32" else \
        os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))
    return Path(base) / "merithud"


def session_line(state: State, end: float | None = None) -> str:
    end = end or time.time()
    t0 = state.session_t0 or end
    merits = (state.merits or 0) - (state.session_start if state.session_start is not None
                                    else (state.merits or 0))
    loc = lambda t: datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")  # noqa: E731
    return (f"{loc(t0)},{loc(end)},{int((end - t0) / 60)},{merits},{state.session_kills},"
            f"{state.session_cr},{state.session_mats}\n")


def write_session(state: State) -> Path | None:
    """Append this game session to sessions.csv (once per session)."""
    if not state.session_open:
        return None
    state.session_open = False
    path = data_dir() / "sessions.csv"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with open(path, "a", encoding="utf-8") as fh:
            if new:
                fh.write(SESSION_LOG_HEADER)
            fh.write(session_line(state))
        return path
    except OSError:
        return None


def _tasklist(filt: str) -> str | None:
    """Windows `tasklist /FI filt` output, or None if it cannot run. Read as bytes and decoded
    leniently: a German Windows answers "keine Aufgaben ... ausgeführt" in the OEM codepage,
    and with text=True that undecodable "ü" made .stdout None (crash in 1.5.0 to 1.7.1)."""
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FI", filt, "/NH"], capture_output=True,
                             creationflags=0x08000000).stdout  # CREATE_NO_WINDOW
    except OSError:
        return None
    return (out or b"").decode("ascii", "replace")


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = _tasklist(f"PID eq {pid}")
        return out is None or str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def running_instance() -> int | None:
    """PID of an overlay that is already running, if any."""
    try:
        pid = int((data_dir() / "overlay.pid").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return pid if pid != os.getpid() and _pid_alive(pid) else None


def running_version() -> str:
    """Version of the running overlay ('' when it is from before 1.6.1, which did not say)."""
    try:
        parts = (data_dir() / "overlay.pid").read_text().split()
    except OSError:
        return ""
    return parts[1] if len(parts) > 1 else ""


def hud_outdated() -> bool:
    """The running overlay is an older version than this program: it lacks newer features
    and settings until it is restarted."""
    if not running_instance():
        return False
    v = running_version()
    return not v or version_tuple(v) < version_tuple(__version__)


def claim_instance() -> None:
    import atexit
    f = data_dir() / "overlay.pid"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"{os.getpid()}\n{__version__}\n")  # the launcher spots an outdated HUD
    atexit.register(lambda: f.unlink(missing_ok=True))


def game_running() -> bool:
    if sys.platform == "win32":
        out = _tasklist(f"IMAGENAME eq {GAME_EXE}")
        return out is None or GAME_EXE.lower() in out.lower()
    needle = GAME_EXE.encode()
    if not os.path.isdir("/proc"):  # macOS (game under CrossOver/Whisky): ask ps
        import subprocess
        try:
            return needle in subprocess.run(["ps", "-A", "-o", "command"],
                                            capture_output=True).stdout
        except OSError:
            return True
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as fh:
                    if needle in fh.read():
                        return True
            except OSError:
                pass
    return False


_KEEP: list = []  # ctypes callbacks that must stay alive


def start_hotkey(spec: str, callback) -> str | None:
    """Register a global hotkey like 'ctrl+shift+h'. Returns an error text or None."""
    parts = [x.strip() for x in spec.lower().split("+") if x.strip()]
    if not parts:
        return "empty hotkey"
    mods, key = parts[:-1], parts[-1]
    try:
        if sys.platform == "win32":
            return _hotkey_windows(mods, key, callback)
        return _hotkey_x11(mods, key, callback)
    except KeyError as exc:
        return f"unknown modifier {exc}"
    except Exception as exc:  # noqa: BLE001 - the overlay still works without it
        return str(exc)


def _hotkey_x11(mods, key, callback) -> str | None:
    import ctypes
    import ctypes.util
    import threading
    c = ctypes
    x11 = c.cdll.LoadLibrary(c.util.find_library("X11") or "libX11.so.6")
    x11.XOpenDisplay.restype = c.c_void_p
    x11.XOpenDisplay.argtypes = [c.c_char_p]
    x11.XDefaultRootWindow.restype = c.c_ulong
    x11.XDefaultRootWindow.argtypes = [c.c_void_p]
    x11.XStringToKeysym.restype = c.c_ulong
    x11.XStringToKeysym.argtypes = [c.c_char_p]
    x11.XKeysymToKeycode.restype = c.c_ubyte
    x11.XKeysymToKeycode.argtypes = [c.c_void_p, c.c_ulong]
    x11.XGrabKey.argtypes = [c.c_void_p, c.c_int, c.c_uint, c.c_ulong, c.c_int, c.c_int, c.c_int]
    x11.XNextEvent.argtypes = [c.c_void_p, c.c_void_p]
    x11.XSync.argtypes = [c.c_void_p, c.c_int]
    mask = 0
    for m in mods:
        mask |= {"shift": 1, "ctrl": 4, "control": 4, "alt": 8, "super": 64, "win": 64}[m]
    dpy = x11.XOpenDisplay(None)
    if not dpy:
        return "no X display"
    sym = 0
    for k in (key, key.upper(), key.capitalize()):
        sym = x11.XStringToKeysym(k.encode())
        if sym:
            break
    code = x11.XKeysymToKeycode(dpy, sym) if sym else 0
    if not code:
        return f"unknown key '{key}'"
    errors: list[int] = []
    handler_t = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_void_p)
    handler = handler_t(lambda _d, _e: errors.append(1) or 0)
    _KEEP.append(handler)
    x11.XSetErrorHandler(handler)  # a taken key must not abort the process
    root = x11.XDefaultRootWindow(dpy)
    for extra in (0, 2, 16, 18):  # also with CapsLock / NumLock on
        x11.XGrabKey(dpy, code, mask | extra, root, 1, 1, 1)
    x11.XSync(dpy, 0)
    if errors:
        return "the key is already taken by another program"

    def loop() -> None:
        ev = c.create_string_buffer(192)
        while True:
            x11.XNextEvent(dpy, ev)
            if c.c_int.from_buffer(ev).value == 2:  # KeyPress
                callback()

    threading.Thread(target=loop, daemon=True).start()
    return None


def _hotkey_windows(mods, key, callback) -> str | None:
    import ctypes
    import threading
    from ctypes import wintypes
    mask = 0x4000  # MOD_NOREPEAT
    for m in mods:
        mask |= {"alt": 1, "ctrl": 2, "control": 2, "shift": 4, "win": 8, "super": 8}[m]
    k = key.upper()
    if len(k) == 1:
        vk = ord(k)
    elif k.startswith("F") and k[1:].isdigit():
        vk = 0x6F + int(k[1:])
    else:
        vk = {"PAUSE": 0x13, "SCROLL_LOCK": 0x91, "INSERT": 0x2D, "HOME": 0x24, "END": 0x23,
              "PRIOR": 0x21, "NEXT": 0x22}.get(k)
    if vk is None:
        return f"unknown key '{key}'"
    result: dict = {}
    ready = threading.Event()

    def loop() -> None:
        user32 = ctypes.windll.user32
        result["ok"] = user32.RegisterHotKey(None, 1, mask, vk)
        ready.set()
        if not result["ok"]:
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                callback()

    threading.Thread(target=loop, daemon=True).start()
    ready.wait(2)
    return None if result.get("ok") else "the key is already taken by another program"


SOUNDS = {
    "rank": [(660, .12), (880, .12), (1320, .3)],
    "alert": [(880, .1), (0, .05), (880, .1), (0, .05), (880, .1)],
    "shields": [(440, .15), (330, .35)],
    "hull": [(300, .2), (0, .08), (300, .2), (0, .08), (300, .2)],
    "bounty": [(990, .1), (1320, .18)],
    "fighter": [(520, .15), (390, .35)],
}


def write_sounds(folder: Path) -> None:
    """Generate the alert tones as small WAV files (no sound assets needed)."""
    import math
    import struct
    import wave
    rate = 22050
    for name, seq in SOUNDS.items():
        frames = bytearray()
        for freq, dur in seq:
            n = int(rate * dur)
            for i in range(n):
                env = min(1.0, i / 200, (n - i) / 400)
                v = int(11000 * env * math.sin(2 * math.pi * freq * i / rate)) if freq else 0
                frames += struct.pack("<h", v)
        with wave.open(str(folder / f"{name}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(frames))


def draw_icon(size: int):
    """The app icon: a chamfered HUD panel with a segmented progress bar (needs a QGuiApplication)."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 64
    k = 14 * s
    poly = QPolygonF([QPointF(k, 2 * s), QPointF(62 * s, 2 * s), QPointF(62 * s, 62 * s - k),
                      QPointF(62 * s - k, 62 * s), QPointF(2 * s, 62 * s), QPointF(2 * s, k)])
    p.setBrush(QColor(12, 10, 8))
    p.setPen(QPen(QColor("#ff8c00"), 3 * s))
    p.drawPolygon(poly)
    p.setPen(Qt.NoPen)
    for i in range(4):
        p.setBrush(QColor("#ff8c00") if i < 3 else QColor(255, 140, 0, 60))
        p.drawRect(QRectF((11 + i * 11) * s, 34 * s, 9 * s, 12 * s))
    p.setBrush(QColor("#ffb347"))
    p.drawPolygon(QPolygonF([QPointF(32 * s, 12 * s), QPointF(40 * s, 20 * s),
                             QPointF(32 * s, 28 * s), QPointF(24 * s, 20 * s)]))
    p.end()
    return pm


def write_icon(path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication
    _app = QGuiApplication.instance() or QGuiApplication([])
    path.parent.mkdir(parents=True, exist_ok=True)
    if not draw_icon(256).save(str(path)):
        sys.exit(f"could not write {path}")


def launch_command() -> tuple[str, list[str]]:
    """Program and arguments that start this overlay (frozen exe or script)."""
    if getattr(sys, "frozen", False):
        return sys.executable, []
    exe = sys.executable
    if sys.platform == "win32" and exe.lower().endswith("python.exe"):
        exe = exe[:-10] + "pythonw.exe"  # no console window
    return exe, [str(Path(__file__).resolve())]


def _shortcut_paths() -> tuple[Path, Path]:
    """(menu entry, login autostart entry) for this platform."""
    if sys.platform == "win32":
        menu = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"
        return menu / "MeritHUD.lnk", menu / "Startup" / "MeritHUD.lnk"
    home = Path.home()
    return (home / ".local/share/applications/merithud.desktop",
            home / ".config/autostart/merithud.desktop")


def _write_shortcut(path: Path, flag: str) -> None:
    """A Start menu shortcut (Windows) or .desktop entry (Linux) that runs `merithud flag`."""
    exe, extra = launch_command()
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        import subprocess
        icon = data_dir() / "merithud.ico"
        if not icon.exists():
            write_icon(icon)
        argline = " ".join([*(f'"{a}"' for a in extra), flag]).strip()
        ps = (f"$s=(New-Object -COM WScript.Shell).CreateShortcut('{path}');"
              f"$s.TargetPath='{exe}';$s.Arguments='{argline}';"
              f"$s.IconLocation='{icon}';$s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True,
                       creationflags=0x08000000)
        return
    icon = Path.home() / ".local/share/icons/hicolor/256x256/apps/merithud.png"
    if not icon.exists():
        write_icon(icon)
    cmd = " ".join(f'"{x}"' for x in [exe, *extra])
    run = f"{cmd} {flag}".strip()
    entry = ("[Desktop Entry]\nType=Application\nName=MeritHUD\n"
             "Comment=Powerplay and combat HUD overlay for Elite Dangerous\n"
             # full path: a stale icon-theme.cache in ~/.local/share/icons/hicolor (made by
             # another app) hides a themed "merithud" icon and GNOME shows a gear instead
             f"Exec={run}\nIcon={icon}\nTerminal=false\nCategories=Game;\n"
             "StartupWMClass=MeritHUD\n"
             "Actions=hud;settings;quit;\n\n"
             f"[Desktop Action hud]\nName=Start HUD\nExec={cmd} --hud\n\n"
             f"[Desktop Action settings]\nName=Settings\nExec={cmd} --config\n\n"
             f"[Desktop Action quit]\nName=Stop HUD\nExec={cmd} --quit\n")
    path.write_text(entry)


def refresh_menu_entry() -> None:
    """Rewrite menu and autostart entries from older versions (no StartupWMClass) and draw
    the icon if it is missing (Linux only)."""
    if sys.platform != "linux":
        return
    menu, auto = _shortcut_paths()
    for path, flag in ((menu, ""), (auto, "--hud")):
        try:
            text = path.read_text() if path.exists() else ""
            if text and ("StartupWMClass=" not in text or "Icon=merithud\n" in text):
                _write_shortcut(path, flag)
        except OSError:
            pass


def autostart_enabled() -> bool:
    return _shortcut_paths()[1].exists()


def set_autostart(enabled: bool) -> None:
    """Start the HUD (not the launcher) at login."""
    path = _shortcut_paths()[1]
    if enabled:
        _write_shortcut(path, "--hud")
    elif path.exists():
        path.unlink()


def install_launcher(autostart: bool) -> None:
    menu, _auto = _shortcut_paths()
    _write_shortcut(menu, "")  # the menu entry opens the launcher window
    print(f"created {menu}")
    if autostart:
        set_autostart(True)
        print(f"created {_auto}")
    if sys.platform == "win32":  # shortcut of the previous version
        old = menu.with_name("MeritHUD Settings.lnk")
        if old.exists():
            old.unlink()


def start_hud_process() -> None:
    """Start the HUD as its own process, so the launcher can close."""
    spawn_self("--hud")


def spawn_self(*flags: str) -> None:
    """Start another MeritHUD process (HUD, settings, statistics), detached."""
    import subprocess
    exe, extra = launch_command()
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL, "close_fds": True}
    if sys.platform == "win32":
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen([exe, *extra, *flags], **kw)


def stop_hud_process() -> bool:
    import signal
    pid = running_instance()
    if pid:
        os.kill(pid, signal.SIGTERM)
    return bool(pid)


# ---------------------------------------------------------------- config

def migrate_old_name() -> None:
    """Carry settings and the session log over from the tool's old name, merit-overlay."""
    try:
        old_cfg = config_path().with_name("merit-overlay.json")
        if old_cfg.exists() and not config_path().exists():
            old_cfg.rename(config_path())
        old_data = data_dir().with_name("merit-overlay")
        if old_data.is_dir() and not data_dir().exists():
            old_data.rename(data_dir())
    except OSError:
        pass


def remove_old_launchers() -> None:
    """Delete menu entries / shortcuts created under the old name."""
    if sys.platform == "win32":
        menu = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"
        old = [menu / "Merit Overlay.lnk", menu / "Merit Overlay Settings.lnk",
               menu / "Startup" / "Merit Overlay.lnk"]
    else:
        home = Path.home()
        old = [home / ".local/share/applications/merit-overlay.desktop",
               home / ".config/autostart/merit-overlay.desktop",
               home / ".local/share/icons/hicolor/256x256/apps/merit-overlay.png"]
    for f in old:
        if f.exists():
            f.unlink()
            print(f"removed old {f}")


LANG = "en"


def system_language() -> str:
    import locale
    names = [os.environ.get(k, "") for k in ("LC_ALL", "LC_MESSAGES", "LANG")]
    try:
        names.append(locale.getlocale()[0] or "")
    except ValueError:
        pass
    if sys.platform == "win32":
        try:
            import ctypes
            names.append(locale.windows_locale.get(
                ctypes.windll.kernel32.GetUserDefaultUILanguage(), ""))
        except Exception:
            pass
    return "de" if any(n.lower().startswith(("de", "german")) for n in names if n) else "en"


def tr(text: str) -> str:
    """Translate a user-interface text (launcher, settings, statistics, tray)."""
    return DE.get(text, text) if LANG == "de" else text


def version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def latest_release() -> tuple[str, str] | None:
    """(version, page URL) of the newest GitHub release, or None if offline."""
    import urllib.request
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"User-Agent": f"MeritHUD/{__version__}",
                                          "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            data = json.load(r)
        return data["tag_name"].lstrip("v"), data["html_url"]
    except Exception:  # noqa: BLE001 - no network, rate limit, ...
        return None


def journal_stats(folder: Path) -> dict[str, dict]:
    """Per commander: merits/kills/credits/minutes per day and one entry per game session."""
    out: dict[str, dict] = {}
    want = {"Commander", "LoadGame", "PowerplayMerits", "Bounty", "FactionKillBond",
            "ColonisationContribution", "MarketSell", "MiningRefined"} | set(ACTIVITY_EVENTS)
    zero = {"merits": 0, "kills": 0, "credits": 0, "minutes": 0, "delivered": 0, "trade": 0,
            "mined": 0}
    files = sorted(glob.glob(str(folder / "Journal.*.log")), key=os.path.getmtime)

    def close(c: dict, sess: dict, end: float) -> None:
        sess["end"] = max(end, sess["start"])
        day = datetime.fromtimestamp(sess["start"]).strftime("%Y-%m-%d")
        c["days"].setdefault(day, dict(zero))["minutes"] += (sess["end"] - sess["start"]) / 60

    last_act: tuple[float, str] | None = None
    last_gain: dict[str, float] = {}  # per commander: time of the previous merit gain
    for f in files:
        cmdr: str | None = None
        sess: dict | None = None
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = EVENT_RE.search(line, 0, 90)
                if not m or m.group(1) not in want:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                name, t = ev["event"], _ts(ev)
                if name in ACTIVITY_EVENTS:
                    last_act = (t, ACTIVITY_EVENTS[name])
                    if name not in want - set(ACTIVITY_EVENTS) and \
                            name not in ("Bounty", "FactionKillBond", "MarketSell",
                                         "MiningRefined"):
                        continue
                if name == "Commander":
                    cmdr = ev.get("Name") or cmdr
                    continue
                if name == "LoadGame":
                    if sess:  # back to the main menu and in again
                        close(out[sess["cmdr"]], sess, t)
                    cmdr = ev.get("Commander") or cmdr
                    sess = {"start": t, "end": t, "merits": 0, "kills": 0, "credits": 0,
                            "delivered": 0, "trade": 0, "mined": 0, "cmdr": cmdr or "?"}
                    out.setdefault(cmdr or "?", {"days": {}, "sessions": []})["sessions"].append(sess)
                    continue
                c = out.setdefault(cmdr or "?", {"days": {}, "sessions": []})
                day = datetime.fromtimestamp(t).strftime("%Y-%m-%d")
                d = c["days"].setdefault(day, dict(zero))
                extra = None
                if name == "ColonisationContribution":
                    extra = ("delivered", sum(int(x.get("Amount", 0))
                                              for x in ev.get("Contributions") or []))
                elif name == "MarketSell":
                    extra = ("trade", int(ev.get("TotalSale", 0))
                             - int(ev.get("AvgPricePaid", 0)) * int(ev.get("Count", 0)))
                elif name == "MiningRefined":
                    extra = ("mined", 1)
                if extra:
                    d[extra[0]] += extra[1]
                    if sess:
                        sess[extra[0]] += extra[1]
                    continue
                if name == "PowerplayMerits":
                    gain = max(int(ev.get("MeritsGained", 0)), 0)
                    d["merits"] += gain
                    if gain:  # see State.activity for how time and activity are assigned
                        act = last_act[1] if last_act and 0 <= t - last_act[0] <= MERIT_LINK_S \
                            else "other"
                        gap = t - last_gain.get(cmdr or "?", 0.0)
                        last_gain[cmdr or "?"] = t
                        a = d.setdefault("act", {}).setdefault(act, [0, 0.0])
                        a[0] += gain
                        a[1] += gap if 0 < gap <= 1800 else 300.0
                    if sess:
                        sess["merits"] += gain
                else:
                    cr = int(ev.get("TotalReward", ev.get("Reward", 0)))
                    d["kills"] += 1
                    d["credits"] += cr
                    if sess:
                        sess["kills"] += 1
                        sess["credits"] += cr
        if sess:
            close(out[sess["cmdr"]], sess, os.path.getmtime(f))
    return out


class Prices:
    """Optional online lookups (Spansh) for where to buy or sell a commodity nearby.

    Runs in a background thread; get() never blocks and returns the cached answer.
    """
    TTL = 900

    def __init__(self) -> None:
        import queue
        import threading
        self.cache: dict[tuple, tuple[float, dict | None]] = {}
        self.pending: set[tuple] = set()
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.names: dict[str, str] | None = None
        self.lock = threading.Lock()
        threading.Thread(target=self._work, daemon=True).start()

    def get(self, kind: str, key: str, system: str, pad: str, need: int,
            max_ly: int) -> dict | None:
        if not system or not key:
            return None
        req = (kind, key, system, pad, need // 100, max_ly)
        with self.lock:
            hit = self.cache.get(req)
            if (not hit or time.time() - hit[0] > self.TTL) and req not in self.pending:
                self.pending.add(req)
                self.q.put((req, need))
            return hit[1] if hit else None

    def _work(self) -> None:
        while True:
            req, need = self.q.get()
            try:
                res = self._lookup(*req[:4], need, req[5])
            except Exception:  # noqa: BLE001 - offline, changed API, ...
                res = None
            with self.lock:
                self.cache[req] = (time.time(), res)
                self.pending.discard(req)

    def _english(self, key: str) -> str | None:
        """English commodity name (Spansh uses those), from EDCD's public list, cached."""
        if self.names is None:
            path = data_dir() / "commodity-names.json"
            try:
                if time.time() - path.stat().st_mtime < 30 * 86400:
                    self.names = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            if self.names is None:
                import csv
                import io
                names: dict[str, str] = {}
                for f in ("commodity.csv", "rare_commodity.csv"):
                    url = f"https://raw.githubusercontent.com/EDCD/FDevIDs/master/{f}"
                    for row in csv.DictReader(io.StringIO(_http_get(url).decode("utf-8"))):
                        names[row["symbol"].lower()] = row["name"]
                self.names = names
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(names), encoding="utf-8")
        return self.names.get(key)

    def _lookup(self, kind: str, key: str, system: str, pad: str, need: int,
                max_ly: int) -> dict | None:
        name = self._english(key)
        if not name:
            return None
        since = datetime.fromtimestamp(time.time() - 7 * 86400, timezone.utc)
        until = datetime.fromtimestamp(time.time() + 86400, timezone.utc)
        field, sort = (("supply", [{"distance": {"direction": "asc"}}]) if kind == "buy" else
                       ("demand", [{"market_sell_price": [{"name": name, "direction": "desc"}]}]))
        body = {"filters": {"market": [{"name": name, field: {"value": [max(need, 1), 10 ** 9],
                                                              "comparison": "<=>"}}],
                            "distance": {"min": 0, "max": max_ly},
                            "market_updated_at": {"value": [since.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                                            until.strftime("%Y-%m-%dT%H:%M:%SZ")],
                                                  "comparison": "<=>"}},
                "sort": sort, "size": 25, "page": 0, "reference_system": system}
        data = json.loads(_http_get("https://spansh.co.uk/api/stations/search",
                                    json.dumps(body).encode()))
        for st in data.get("results") or []:
            if "carrier" in (st.get("type") or "").lower():
                continue  # carriers move and change their orders
            if pad == "L" and not st.get("large_pads"):
                continue
            if pad == "M" and not (st.get("large_pads") or st.get("medium_pads")):
                continue
            m = next((x for x in st.get("market") or [] if x.get("commodity") == name), None)
            if not m:
                continue
            return {"system": st.get("system_name", ""), "station": st.get("name", ""),
                    "ly": float(st.get("distance", 0)), "ls": float(st.get("distance_to_arrival") or 0),
                    "price": int(m.get("buy_price" if kind == "buy" else "sell_price", 0)),
                    "amount": int(m.get(field, 0))}
        return None


WEB_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>MeritHUD</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
html, body { margin: 0; height: 100%; background: #000; overflow: hidden; }
img { display: block; width: 100vw; height: 100vh; object-fit: contain;
      object-position: top center; }
p { position: fixed; top: 0; left: 0; right: 0; margin: 1em; color: #ff8c00;
    font: bold 14px sans-serif; text-align: center; display: none; }
#wake { position: fixed; right: 12px; bottom: 12px; padding: 10px 14px; border-radius: 8px;
        border: 1px solid #ff8c00; background: rgba(0,0,0,.7); color: #ff8c00;
        font: bold 14px sans-serif; transition: opacity .6s; }
#wake.on { background: #ff8c00; color: #000; }
#wake.quiet { opacity: .25; }
video { position: fixed; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
</style></head><body>
<img id="hud" alt=""><p id="msg">MeritHUD is not running</p>
<button id="wake" type="button"></button>
<video id="nosleep" muted playsinline loop>
<source src="data:video/webm;base64,GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAIPEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHWTbuMU6uEElTDZ1OsggEyTbuMU6uEHFO7a1OsggH57AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsCrXsYMPQkBNgIxMYXZmNjMuMS4xMDJXQYxMYXZmNjMuMS4xMDJEiYhAn0AAAAAAABZUrmvXrgEAAAAAAABO14EBc8WIE1bn0GzhoFecgQAitZyDdW5kiIEAhoVWX1ZQOIOBASPjg4Q7msoA4JCwgRC6gRCagQJVsIRVuYEBVe6BAOwBAAAAAAAAAgAAElTDZ/pzc59jwIBnyJlFo4dFTkNPREVSRIeMTGF2ZjYzLjEuMTAyc3PVY8CLY8WIE1bn0GzhoFdnyKBFo4dFTkNPREVSRIeTTGF2YzYzLjEuMTAyIGxpYnZweGfIoUWjiERVUkFUSU9ORIeTMDA6MDA6MDIuMDAwMDAwMDAwAB9DtnXD54EAo6OBAACAEAIAnQEqEAAQAABHCIWFiJmEiAICAAwNYAD+/6tQgKOZgQPoALEBAAEQEAAYADA/9AwAAAD+/6tQgBxTu2uRu4+zgQC3iveBAfGCAbHwgQM=" type="video/webm">
<source src="data:video/mp4;base64,AAAAIGZ0eXBpc29tAAACAGlzb21pc28yYXZjMW1wNDEAAAMqbW9vdgAAAGxtdmhkAAAAAAAAAAAAAAAAAAAD6AAAB9AAAQAAAQAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAgAAAlV0cmFrAAAAXHRraGQAAAADAAAAAAAAAAAAAAABAAAAAAAAB9AAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAABAAAAAQAAAAAAAkZWR0cwAAABxlbHN0AAAAAAAAAAEAAAfQAAAAAAABAAAAAAHNbWRpYQAAACBtZGhkAAAAAAAAAAAAAAAAAABAAAAAgABVxAAAAAAALWhkbHIAAAAAAAAAAHZpZGUAAAAAAAAAAAAAAABWaWRlb0hhbmRsZXIAAAABeG1pbmYAAAAUdm1oZAAAAAEAAAAAAAAAAAAAACRkaW5mAAAAHGRyZWYAAAAAAAAAAQAAAAx1cmwgAAAAAQAAAThzdGJsAAAAuHN0c2QAAAAAAAAAAQAAAKhhdmMxAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAABAAEABIAAAASAAAAAAAAAABFExhdmM2My4xLjEwMiBsaWJ4MjY0AAAAAAAAAAAAAAAAGP//AAAALmF2Y0MBQsAK/+EAFmdCwArZHsBEAAADAAQAAAMACDxImSABAAVoy4PLIAAAABBwYXNwAAAAAQAAAAEAAAAUYnRydAAAAAAAAApAAAAAAAAAABhzdHRzAAAAAAAAAAEAAAACAABAAAAAABRzdHNzAAAAAAAAAAEAAAABAAAAHHN0c2MAAAAAAAAAAQAAAAEAAAACAAAAAQAAABxzdHN6AAAAAAAAAAAAAAACAAAChgAAAAoAAAAUc3RjbwAAAAAAAAABAAADWgAAAGF1ZHRhAAAAWW1ldGEAAAAAAAAAIWhkbHIAAAAAAAAAAG1kaXJhcHBsAAAAAAAAAAAAAAAALGlsc3QAAAAkqXRvbwAAABxkYXRhAAAAAQAAAABMYXZmNjMuMS4xMDIAAAAIZnJlZQAAAphtZGF0AAACcAYF//9s3EXpvebZSLeWLNgg2SPu73gyNjQgLSBjb3JlIDE2NSByMzIyMiBiMzU2MDVhIC0gSC4yNjQvTVBFRy00IEFWQyBjb2RlYyAtIENvcHlsZWZ0IDIwMDMtMjAyNSAtIGh0dHA6Ly93d3cudmlkZW9sYW4ub3JnL3gyNjQuaHRtbCAtIG9wdGlvbnM6IGNhYmFjPTAgcmVmPTMgZGVibG9jaz0xOjA6MCBhbmFseXNlPTB4MToweDExMSBtZT1oZXggc3VibWU9NyBwc3k9MSBwc3lfcmQ9MS4wMDowLjAwIG1peGVkX3JlZj0xIG1lX3JhbmdlPTE2IGNocm9tYV9tZT0xIHRyZWxsaXM9MSA4eDhkY3Q9MCBjcW09MCBkZWFkem9uZT0yMSwxMSBmYXN0X3Bza2lwPTEgY2hyb21hX3FwX29mZnNldD0tMiB0aHJlYWRzPTEgbG9va2FoZWFkX3RocmVhZHM9MSBzbGljZWRfdGhyZWFkcz0wIG5yPTAgZGVjaW1hdGU9MSBpbnRlcmxhY2VkPTAgYmx1cmF5X2NvbXBhdD0wIGNvbnN0cmFpbmVkX2ludHJhPTAgYmZyYW1lcz0wIHdlaWdodHA9MCBrZXlpbnQ9MjUwIGtleWludF9taW49MSBzY2VuZWN1dD00MCBpbnRyYV9yZWZyZXNoPTAgcmNfbG9va2FoZWFkPTQwIHJjPWNyZiBtYnRyZWU9MSBjcmY9MjMuMCBxY29tcD0wLjYwIHFwbWluPTAgcXBtYXg9NjkgcXBzdGVwPTQgaXBfcmF0aW89MS40MCBhcT0xOjEuMDAAgAAAAA5liIQFv///D0UAAU9/gAAAAAZBmjgK+oA=" type="video/mp4">
</video>
<script>
// Keep the screen of a phone or tablet on. The Wake Lock API needs a secure page (https or
// localhost); over http://<LAN address> browsers refuse it, so a silent, invisible looping
// video keeps the screen on instead (the trick NoSleep.js uses).
const de = (navigator.language || "").toLowerCase().startsWith("de");
const T = de ? {off: "☀ Bildschirm anlassen", on: "☀ Bildschirm bleibt an"}
             : {off: "☀ Keep screen on", on: "☀ Screen stays on"};
const btn = document.getElementById("wake"), vid = document.getElementById("nosleep");
let wanted = localStorage.getItem("merithud-wake") === "1", lock = null, quietTimer = null;
async function wakeOn() {
  if ("wakeLock" in navigator && window.isSecureContext) {
    try {
      lock = await navigator.wakeLock.request("screen");
      lock.addEventListener("release", () => { lock = null; });
      return true;
    } catch (e) { /* fall back to the video */ }
  }
  try { vid.muted = true; await vid.play(); return true; } catch (e) { return false; }
}
function wakeOff() {
  if (lock) { lock.release(); lock = null; }
  vid.pause();
}
function show() {
  btn.textContent = wanted ? T.on : T.off;
  btn.classList.toggle("on", wanted);
  btn.classList.remove("quiet");
  clearTimeout(quietTimer);
  quietTimer = setTimeout(() => btn.classList.add("quiet"), 4000);
}
btn.addEventListener("click", async () => {
  if (btn.classList.contains("quiet")) { show(); return; }  // first tap only wakes the button
  wanted = !wanted;
  localStorage.setItem("merithud-wake", wanted ? "1" : "0");
  if (wanted) wanted = await wakeOn(); else wakeOff();
  show();
});
document.addEventListener("click", e => { if (e.target !== btn) show(); });
document.addEventListener("visibilitychange", () => {  // browsers drop both when hidden
  if (wanted && document.visibilityState === "visible") wakeOn();
});
if (wanted) wakeOn();
show();
const img = document.getElementById("hud"), msg = document.getElementById("msg");
let url = null;
async function update() {
  try {
    const r = await fetch("panel.png?" + Date.now(), {cache: "no-store"});
    if (!r.ok) throw new Error(r.status);
    const next = URL.createObjectURL(await r.blob());
    img.src = next;
    if (url) URL.revokeObjectURL(url);
    url = next;
    msg.style.display = "none";
  } catch (e) {
    msg.style.display = "block";
  }
  setTimeout(update, 1000);
}
update();
</script></body></html>
"""


def lan_ip() -> str:
    """This PC's address in the home network (no packet is sent)."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def web_urls(opt) -> list[str]:
    urls = [f"http://localhost:{opt.web_port}/"]
    if opt.web_lan:
        urls.append(f"http://{lan_ip()}:{opt.web_port}/")
    return urls


class WebView:
    """Serves the HUD panel as a picture to a browser: the Steam overlay's pinned browser
    (works in exclusive fullscreen), a phone, a tablet or a second PC."""

    def __init__(self) -> None:
        import threading
        self.lock = threading.Lock()
        self.png = b""
        self.rgba = b""  # header + raw pixels for the ReShade add-on (in-game overlay)
        self.last_request = 0.0
        self.last_ingame = 0.0  # the ReShade add-on asked for the panel
        self.server = None
        self.error = ""

    def wanted(self) -> bool:
        """A browser asked for the panel recently: worth drawing it."""
        return self.server is not None and time.time() - self.last_request < 10

    def ingame_active(self) -> bool:
        """The in-game overlay is drawing the panel (the game is running with the add-on)."""
        return self.server is not None and time.time() - self.last_ingame < 4

    def set_png(self, data: bytes, rgba: bytes = b"") -> None:
        with self.lock:
            self.png, self.rgba = data, rgba

    def start(self, port: int, lan: bool) -> str:
        """Start serving; returns an error text, or '' on success."""
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        view = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                route = self.path.split("?")[0]
                if route in ("/", "/index.html"):
                    body, ctype = WEB_PAGE.encode(), "text/html; charset=utf-8"
                elif route in ("/panel.png", "/panel.rgba"):
                    view.last_request = time.time()
                    if route == "/panel.rgba":
                        view.last_ingame = view.last_request
                    with view.lock:
                        body = view.png if route == "/panel.png" else view.rgba
                    if not body:  # the first picture is drawn within a second
                        self.send_error(503)
                        return
                    ctype = "image/png" if route == "/panel.png" else "application/octet-stream"
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_a) -> None:
                pass

        try:
            server = ThreadingHTTPServer(("0.0.0.0" if lan else "127.0.0.1", port), Handler)
        except OSError as e:
            self.error = f"browser view: port {port} not available ({e.strerror or e})"
            return self.error
        server.daemon_threads = True
        self.server = server
        self.error = ""
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return ""

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        self.set_png(b"")


def _http_get(url: str, post: bytes | None = None) -> bytes:
    import urllib.request
    req = urllib.request.Request(url, data=post, headers={
        "User-Agent": f"MeritHUD/{__version__} (+https://github.com/{REPO})",
        **({"Content-Type": "application/json"} if post else {})})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read()


# ---------------------------------------------------------------- in-game overlay setup
# Exclusive fullscreen: no window can draw over the game. MeritHUD then installs ReShade (as
# dxgi.dll, the add-on edition, pinned so its Dear ImGui matches the add-on) and its own add-on
# merithud.addon64 into the game folder; the add-on draws the panel inside the game.

RESHADE_VERSION = "6.9.1"
RESHADE_URL = f"https://reshade.me/downloads/ReShade_Setup_{RESHADE_VERSION}_Addon.exe"
RESHADE_SHA256 = "bbc176d567b1c4f68b91f1362fb24f3f607104a494f431d99427c2d819551f5a"
ADDON_FILE = "merithud.addon64"
SETUP_MARKER = "merithud-installed.txt"  # lists the files MeritHUD added, for a clean removal
DISPLAY_MODES = {0: "windowed", 1: "fullscreen", 2: "borderless"}


def _steam_roots() -> list[Path]:
    roots: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                roots.append(Path(winreg.QueryValueEx(k, "SteamPath")[0]))
        except OSError:
            pass
        roots.append(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam")
    else:
        roots += [Path.home() / ".local/share/Steam", Path.home() / ".steam/steam",
                  Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam"]
    return roots


def find_game_dirs() -> list[Path]:
    """Folders with EliteDangerous64.exe (Steam, Epic, Frontier store), live game first."""
    bases: list[Path] = []
    for root in _steam_roots():
        libs = [root]
        try:
            vdf = (root / "steamapps" / "libraryfolders.vdf").read_text(errors="replace")
            libs += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf)]
        except OSError:
            pass
        bases += [lib / "steamapps" / "common" / "Elite Dangerous" for lib in libs]
    if sys.platform == "win32":
        manifests = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / \
            "Epic/EpicGamesLauncher/Data/Manifests"
        for item in glob.glob(str(manifests / "*.item")):
            try:
                data = json.loads(Path(item).read_text(errors="replace"))
            except (OSError, ValueError):
                continue
            if "elite" in str(data.get("DisplayName", "")).lower():
                bases.append(Path(data.get("InstallLocation", "")))
        for pf in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
            if pf:
                bases += [Path(pf) / "Frontier", Path(pf) / "Frontier" / "EDLaunch",
                          Path(pf) / "Epic Games" / "EliteDangerous"]
    found: list[Path] = []
    for base in bases:
        for sub in ("elite-dangerous-odyssey-64", "elite-dangerous-64"):
            d = base / "Products" / sub
            if (d / GAME_EXE).is_file() and d.resolve() not in [f.resolve() for f in found]:
                found.append(d)
    return found


def game_dir(opt) -> Path | None:
    """The game folder: the one chosen in the settings, else the first one found."""
    chosen = getattr(opt, "game_dir", "") or ""
    if chosen and (Path(chosen) / GAME_EXE).is_file():
        return Path(chosen)
    dirs = find_game_dirs()
    return dirs[0] if dirs else None


def game_display_mode(journal: Path | None) -> str:
    """'fullscreen', 'borderless', 'windowed' or '' from Elite's own DisplaySettings.xml."""
    rel = Path("Frontier Developments/Elite Dangerous/Options/Graphics/DisplaySettings.xml")
    cands = []
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        cands.append(Path(os.environ["LOCALAPPDATA"]) / rel)
    if journal and len(journal.parents) > 2:  # Proton: …/users/steamuser/Saved Games/…
        cands.append(journal.parents[2] / "AppData" / "Local" / rel)
    for f in cands:
        try:
            m = re.search(r"<FullScreen>\s*(\d+)\s*</FullScreen>", f.read_text(errors="replace"))
        except OSError:
            continue
        if m:
            return DISPLAY_MODES.get(int(m.group(1)), "")
    return ""


def reshade_kind(folder: Path) -> str:
    """What dxgi.dll in the game folder is: '' (none), 'addon' (ReShade with add-on support),
    'standard' (ReShade without it) or 'other' (another mod)."""
    f = folder / "dxgi.dll"
    try:
        data = f.read_bytes()
    except OSError:
        return ""
    if b"ReShade" not in data and b"R\x00e\x00S\x00h\x00a\x00d\x00e" not in data:
        return "other"
    return "standard" if b"only limited add-on functionality" in data else "addon"


def other_graphics_mods(folder: Path) -> list[str]:
    """Names of known mods next to the game (they work alongside ReShade)."""
    out = []
    d3d = folder / "d3d11.dll"
    if d3d.is_file():
        try:
            data = d3d.read_bytes()
        except OSError:
            data = b""
        low = data.lower()
        if b"edup" in low or b"unofficial patch" in low or b"edvr" in low:
            out.append("ED-UP")
        elif b"3dmigoto" in low or (folder / "d3dx.ini").is_file():
            out.append("EDHM / 3DMigoto")
        else:
            out.append("d3d11.dll mod")
    return out


def ingame_outdated(folder: Path) -> bool:
    """The add-on in the game folder differs from the one in this program (older version)."""
    try:
        return (folder / ADDON_FILE).read_bytes() != bundled_addon(local_only=True)
    except (OSError, RuntimeError):
        return False  # nothing to compare with (script without a built add-on)


def ingame_installed(folder: Path | None) -> bool:
    return bool(folder) and (folder / ADDON_FILE).is_file() and reshade_kind(folder) == "addon"


def bundled_addon(local_only: bool = False) -> bytes:
    """merithud.addon64: packed into the program, built next to the script, or downloaded
    from this version's GitHub release."""
    here = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    for p in (here / ADDON_FILE, here / "reshade-addon" / "dist" / ADDON_FILE):
        if p.is_file():
            return p.read_bytes()
    if local_only:
        raise RuntimeError(f"{ADDON_FILE} is not packed into this program")
    for tag in (f"download/v{__version__}", "latest/download"):
        try:
            data = _http_get(f"https://github.com/{REPO}/releases/{tag}/{ADDON_FILE}")
        except OSError:
            continue
        if data[:2] == b"MZ":
            return data
    raise RuntimeError(tr("Could not get {file} (no internet connection?)").format(file=ADDON_FILE))


def reshade_dll() -> bytes:
    """ReShade64.dll from the official ReShade setup (cached, checked against its hash)."""
    import hashlib
    import io
    import zipfile
    cache = data_dir() / f"ReShade_Setup_{RESHADE_VERSION}_Addon.exe"
    data = cache.read_bytes() if cache.is_file() else b""
    if hashlib.sha256(data).hexdigest() != RESHADE_SHA256:
        try:
            data = _http_get(RESHADE_URL)
        except OSError as e:
            raise RuntimeError(tr("Could not download ReShade from reshade.me ({err})").format(err=e))
        if hashlib.sha256(data).hexdigest() != RESHADE_SHA256:
            raise RuntimeError(tr("The ReShade download did not match the expected file."))
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:  # the setup carries its DLLs as a zip
        return z.read("ReShade64.dll")


RESHADE_INI = """[GENERAL]
PresetPath=.\\ReShadePreset.ini
[OVERLAY]
TutorialProgress=4
"""


def install_ingame(folder: Path) -> str:
    """Put ReShade (if needed) and the MeritHUD add-on into the game folder. Returns a short
    report; raises RuntimeError with a readable message, PermissionError if admin rights are
    needed."""
    kind = reshade_kind(folder)
    if kind == "other":
        raise RuntimeError(tr(
            "Another mod already uses dxgi.dll in the game folder, so ReShade cannot be added. "
            "Use the browser view instead (Settings → Browser view)."))
    addon = bundled_addon()
    added: list[str] = []
    marker = folder / SETUP_MARKER
    if marker.is_file():
        added = [x for x in marker.read_text().split() if x]
    if kind != "addon":  # none, or ReShade without add-on support: install the add-on edition
        dll = reshade_dll()
        if kind == "standard":
            backup = folder / "dxgi.dll.before-merithud"
            if not backup.exists():
                (folder / "dxgi.dll").replace(backup)
                added.append(backup.name)
        (folder / "dxgi.dll").write_bytes(dll)
        added.append("dxgi.dll")
        ini = folder / "ReShade.ini"
        if not ini.exists():
            ini.write_text(RESHADE_INI)
            added.append("ReShade.ini")
    (folder / ADDON_FILE).write_bytes(addon)
    added.append(ADDON_FILE)
    marker.write_text("\n".join(dict.fromkeys(added)) + "\n")
    note = {"": tr("ReShade {v} and the MeritHUD add-on were installed.").format(v=RESHADE_VERSION),
            "standard": tr("ReShade was switched to the edition with add-on support (your "
                           "effects and settings stay) and the MeritHUD add-on was added."),
            "addon": tr("The MeritHUD add-on was added to your ReShade.")}[kind]
    return note


def remove_ingame(folder: Path) -> str:
    """Undo install_ingame: remove what MeritHUD added, restore an earlier ReShade."""
    marker = folder / SETUP_MARKER
    added = marker.read_text().split() if marker.is_file() else [ADDON_FILE]
    for name in added:
        if name in ("dxgi.dll.before-merithud",):
            continue
        p = folder / name
        if p.is_file():
            p.unlink()
    backup = folder / "dxgi.dll.before-merithud"
    if backup.is_file():
        backup.replace(folder / "dxgi.dll")
    for extra in ("ReShade.log", "ReShade.log1", "ReShadePreset.ini") if "dxgi.dll" in added \
            and not (folder / "dxgi.dll").exists() else ():
        (folder / extra).unlink(missing_ok=True)
    marker.unlink(missing_ok=True)
    return tr("The in-game overlay was removed from the game folder.")


def run_elevated(*flags: str) -> int:
    """Windows: run MeritHUD with admin rights (UAC prompt) and wait; returns its exit code,
    or -1 when the user declined."""
    import ctypes
    from ctypes import wintypes

    class SEI(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong),
                    ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
                    ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
                    ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE),
                    ("hProcess", wintypes.HANDLE)]
    import subprocess
    exe, extra = launch_command()
    ctypes.windll.ole32.CoInitializeEx(None, 0x2 | 0x4)  # needed on a worker thread
    sei = SEI()
    sei.cbSize = ctypes.sizeof(SEI)
    sei.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = exe
    sei.lpParameters = subprocess.list2cmdline([*extra, *flags])
    sei.nShow = 0
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
        return -1
    ctypes.windll.kernel32.WaitForSingleObject(sei.hProcess, 0xFFFFFFFF)
    code = wintypes.DWORD()
    ctypes.windll.kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(sei.hProcess)
    return code.value


def setup_ingame(folder: Path, remove: bool = False,
                 elevate: bool = True) -> tuple[bool, str]:
    """Install or remove, asking for admin rights on Windows when the folder needs them.
    elevate=False in the elevated copy itself: it must never start another one (a file locked
    by the running game raised PermissionError there too, and each copy started the next until
    the PyInstaller bootloader stopped at "maximum process tree depth exceeded")."""
    if game_running():
        return False, tr("Close Elite first: the game keeps the add-on open while it runs.")
    try:
        return True, (remove_ingame(folder) if remove else install_ingame(folder))
    except PermissionError as e:
        if getattr(e, "winerror", None) in (32, 33):  # sharing / lock violation: file in use
            return False, tr("A file in the game folder is in use (is Elite or its launcher "
                             "still running?). Close it, then try again.")
        if sys.platform != "win32" or not elevate:
            return False, tr("No permission to write to {folder}.").format(folder=folder)
        code = run_elevated("--remove-ingame" if remove else "--setup-ingame", str(folder))
        if code == 0:
            return True, tr("Done (with admin rights).")
        if code == -1:
            return False, tr("Admin rights were declined, nothing was changed.")
        return False, tr("The setup with admin rights failed (code {code}).").format(code=code)
    except (RuntimeError, OSError) as e:
        return False, str(e)


def proton_hint() -> str:
    return tr("Linux/Proton: add WINEDLLOVERRIDES=\"dxgi=n,b\" in front of %command% in "
              "Elite's Steam launch options, so the game loads ReShade.")


def diagnostics(opt, journal: Path | None) -> str:
    """Everything needed to find out why the HUD does not show, as text to paste in a chat."""
    import platform
    import struct as _struct
    lines = [f"MeritHUD {__version__} on {platform.system()} {platform.release()} "
             f"({'program' if getattr(sys, 'frozen', False) else 'script'})"]
    lines += overlay_status(opt, journal)
    lines.append(f"Elite running: {game_running()}")
    pid = running_instance()
    lines.append(f"HUD running: {f'yes (pid {pid})' if pid else 'no'}")
    lines.append(f"settings: ingame={opt.ingame} web={opt.web} window={opt.window} "
                 f"port={opt.web_port} corner={opt.corner} scale={opt.scale}")
    try:
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{opt.web_port}/panel.rgba", timeout=3) as r:
            head = r.read(44)
        w, h = _struct.unpack("<II", head[16:24])
        lines.append(f"feed for the add-on: OK, panel {w}x{h}")
    except Exception as e:  # noqa: BLE001 - any failure is the answer here
        lines.append(f"feed for the add-on: no answer ({e})")
    folder = game_dir(opt)
    log = folder / "ReShade.log" if folder else None
    if log and log.is_file():
        rows = log.read_text(errors="replace").splitlines()
        keep = [r for r in rows if any(k in r for k in ("MeritHUD", "ERROR", "WARN", "add-on",
                                                         "Running on", "Initializing"))]
        lines.append(f"--- ReShade.log ({len(rows)} lines; important ones and the end)")
        lines += keep[-30:] + ["..."] + rows[-10:]
    else:
        lines.append("--- no ReShade.log in the game folder (ReShade never started there)")
    return "\n".join(lines)


def overlay_status(opt, journal: Path | None) -> list[str]:
    """Plain-text lines about how the HUD reaches the game (for --overlay-status)."""
    folder = game_dir(opt)
    mode = game_display_mode(journal)
    lines = [f"display mode: {mode or 'unknown'}", f"game folder: {folder or 'not found'}"]
    if folder:
        lines.append(f"dxgi.dll: {reshade_kind(folder) or 'none'}")
        lines.append(f"in-game overlay installed: {ingame_installed(folder)}")
        mods = other_graphics_mods(folder)
        if mods:
            lines.append("other mods: " + ", ".join(mods))
    return lines


def apply_settings(opt, cfg: dict) -> None:
    """Copy the saved settings (or their defaults) onto the options object `opt`."""
    cfg = dict(cfg)
    # settings from older versions
    if "margin_x" not in cfg and "margin_right" in cfg:
        cfg["margin_x"] = cfg["margin_right"]
    if "margin_y" not in cfg and "margin_top" in cfg:
        cfg["margin_y"] = cfg["margin_top"]
    for key, default in DEFAULTS.items():
        setattr(opt, key, cfg.get(key, default))
    opt.sections = [x for x in opt.sections if x in SECTIONS]
    opt.corner = opt.corner if opt.corner in CORNERS else "top-right"
    opt.bg_alpha = min(max(float(opt.bg_alpha), 0.0), 1.0)
    opt.alpha = min(max(float(opt.alpha), 0.2), 1.0)
    opt.scale = min(max(float(opt.scale), 0.5), 3.0)
    opt.volume = min(max(float(opt.volume), 0.0), 1.0)
    opt.margin_x, opt.margin_y = int(opt.margin_x), int(opt.margin_y)
    globals()["TICK_HOUR"] = int(opt.tick_hour) % 24
    opt.mode = opt.mode if opt.mode in MODES else "custom"
    lang = opt.language if opt.language in ("en", "de") else system_language()
    globals()["LANG"] = lang
    if not isinstance(opt.goals, dict):
        opt.goals = {}
    try:
        opt.web_port = min(max(int(opt.web_port), 1024), 65535)
    except (TypeError, ValueError):
        opt.web_port = DEFAULTS["web_port"]


def settings_dict(opt) -> dict:
    return {key: getattr(opt, key) for key in DEFAULTS}


def config_path() -> Path:
    base = os.environ.get("APPDATA") if sys.platform == "win32" else \
        os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))
    return Path(base) / "merithud.json"


def load_config() -> dict:
    try:
        return json.loads(config_path().read_text())
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2))


# ---------------------------------------------------------------- UI (Qt)

def run_overlay(args: argparse.Namespace, reader: JournalReader, state: State,
                mode: str = "hud") -> None:
    """mode: 'hud' = the overlay, 'config' = settings window, 'launcher' = start window."""
    if sys.platform.startswith("linux"):
        # XWayland: only X11 lets a window place itself and stay above the game
        # (which runs under XWayland too with Proton).
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    # The overlay paints itself; a desktop Qt theme (e.g. kvantum) is not needed and
    # only produces a warning when PySide6 does not ship it.
    os.environ.pop("QT_STYLE_OVERRIDE", None)
    import atexit
    import shutil
    import signal
    import tempfile
    import threading
    from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt, QTimer, QUrl
    from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPen, QPolygonF
    from PySide6.QtWidgets import QApplication, QWidget

    orange = QColor("#ff8c00")
    orange_hi = QColor("#ffb347")
    dim = QColor("#d07400")
    green = QColor("#3fd14b")
    red = QColor("#ff4a36")
    bar_bg = QColor(255, 140, 0, 50)
    shadow = QColor(0, 0, 0, 210)

    base_heights = {"rank": 96, "week": 68, "system": 68, "combat": 66, "target": 66,
                    "fighter": 44, "materials": 66, "route": 50,
                    "construction": 140, "trade": 96, "mining": 96,
                    "ppcargo": 74, "activity": 62, "missions": 66, "explore": 84,
                    "carrier": 62, "pilot": 64}
    demo_target = {"Ship": "python", "Ship_Localised": "Python", "PilotName_Localised": "Demo Pirate",
                   "PilotRank": "Deadly", "LegalStatus": "Wanted", "Bounty": 246200,
                   "ShieldHealth": 42.0, "HullHealth": 88.0}
    demo_depot = {"name": "Demo Orbital Hub", "system": "Demo", "t": time.time(), "progress": 0.42,
                  "complete": False, "failed": False,
                  "res": {"steel": {"label": "Steel", "req": 4200, "prov": 1800},
                          "titanium": {"label": "Titanium", "req": 2600, "prov": 1500},
                          "aluminium": {"label": "Aluminium", "req": 1500, "prov": 1100},
                          "polymers": {"label": "Polymers", "req": 500, "prov": 340}}}
    demo_route = [{"StarSystem": "Demo Next", "StarClass": "K"},
                  {"StarSystem": "Demo Destination", "StarClass": "M"}]

    class Overlay(QWidget):
        def __init__(self, preview: bool = False, on_moved=None) -> None:
            super().__init__()
            self.preview = preview  # settings window: draggable, shows every chosen section
            self.on_moved = on_moved
            flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
            if sys.platform.startswith("linux"):
                flags |= Qt.X11BypassWindowManagerHint
            if not preview:
                flags |= Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus
            self.setWindowFlags(flags)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setWindowTitle("MeritHUD")
            fams = set(QFontDatabase.families())
            self.family = next((f for f in ("Eurostile", "Orbitron", "Rajdhani", "Consolas",
                                            "DejaVu Sans Mono", "Noto Sans Mono") if f in fams),
                               "monospace")
            self.setWindowIcon(draw_icon(64))
            self.drag = None
            self.visible_sections: list[str] = []
            self.user_hidden = False
            self.toggle_req = threading.Event()
            self.tray = None       # tray icon and its menu (set by make_tray)
            self.tray_menu = None
            self.tray_mode_actions: list = []
            self.mode_req = threading.Event()
            self.mode_flash = 0.0
            self.running = True
            self.last_game_check = 0.0
            self.prev_shields: bool | None = None
            self.bounty_warned = state.unpaid() >= self._limit()
            self.cfg_mtime = self._cfg_mtime()
            self.web = WebView()
            self.web_cfg = None
            self._init_sounds()
            self.refresh()
            timer = QTimer(self)
            timer.timeout.connect(self.tick)
            timer.start(POLL_MS)
            if not preview:
                fast = QTimer(self)  # hotkey presses arrive from another thread
                fast.timeout.connect(self._check_toggle)
                fast.start(100)
                if args.hotkey:
                    err = start_hotkey(args.hotkey, self.toggle_req.set)
                    print(f"hotkey {args.hotkey}: " + (err or "show/hide"), file=sys.stderr)
                if args.mode_hotkey:
                    err = start_hotkey(args.mode_hotkey, self.mode_req.set)
                    print(f"hotkey {args.mode_hotkey}: " + (err or "next mode"), file=sys.stderr)

        # -- settings
        def refresh(self) -> None:
            """Apply the current settings (size, opacity, position, sections)."""
            self.s = args.scale
            self.w = int(330 * self.s)
            self.setWindowOpacity(args.alpha)
            self._relayout(force=True)
            if not self.preview:
                self._sync_web()
            self.update()

        def _sync_web(self) -> None:
            """Start, stop or move the browser view after a settings change."""
            want = (int(args.web_port), bool(args.web and args.web_lan)) \
                if args.web or args.ingame else None
            if want == self.web_cfg:
                return
            self.web.stop()
            self.web_cfg = want
            if want:
                err = self.web.start(*want)
                info = ("browser view: " + ", ".join(web_urls(args))) if args.web \
                    else f"in-game overlay feed on port {want[0]}"
                print(err or info, file=sys.stderr)

        def _render_web(self) -> None:
            """Draw the panel into a PNG for the browser view (twice the size: sharp on
            phones and when the browser enlarges it)."""
            ratio = 2
            h = self.height()
            img = QImage(self.w * ratio, h * ratio, QImage.Format_ARGB32_Premultiplied)
            img.setDevicePixelRatio(ratio)
            img.fill(Qt.transparent)
            p = QPainter(img)
            self.paint(p, h)
            p.end()
            buf = QBuffer()
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            # the same picture as raw pixels for the ReShade add-on, with where to draw it
            raw = img.convertToFormat(QImage.Format_RGBA8888)
            head = struct.pack("<4sIIIIIiiifI", b"MHUD", 1, raw.width(), raw.height(), self.w, h,
                               CORNERS.index(args.corner), args.margin_x, args.margin_y,
                               float(args.alpha), 0 if self.user_hidden else 1)
            self.web.set_png(bytes(buf.data()), head + bytes(raw.constBits()))

        @staticmethod
        def _cfg_mtime() -> float:
            try:
                return config_path().stat().st_mtime
            except OSError:
                return 0.0

        def _reload_if_changed(self) -> None:
            m = self._cfg_mtime()
            if m != self.cfg_mtime:
                self.cfg_mtime = m
                old = args.mode
                apply_settings(args, load_config())
                if args.mode != old:
                    self.mode_flash = time.time()
                    for act in self.tray_mode_actions:
                        act.setChecked(act.data() == args.mode)
                self.refresh()

        def _limit(self) -> int:
            return int(float(args.bounty_limit) * 1_000_000)

        def _h(self, name: str) -> int:
            extra = 12 if name == "week" and parse_goal(goal_for(args, state), state) else 0
            return base_heights[name] + extra

        def _target(self) -> dict | None:
            return state.target or (demo_target if self.preview else None)

        def _route_left(self) -> list[dict]:
            return reader.route_left() or (demo_route if self.preview else [])

        # -- sound
        def _init_sounds(self) -> None:
            self.effects = {}
            try:
                from PySide6.QtMultimedia import QSoundEffect
            except ImportError:
                return  # fall back to the system beep
            tmp = Path(tempfile.mkdtemp(prefix="merithud-"))
            atexit.register(shutil.rmtree, tmp, True)
            write_sounds(tmp)
            for name in SOUNDS:
                e = QSoundEffect(self)
                e.setSource(QUrl.fromLocalFile(str(tmp / f"{name}.wav")))
                self.effects[name] = e

        def play(self, name: str, force: bool = False) -> None:
            if not (args.sound or force):
                return
            e = self.effects.get(name)
            if e:
                e.setVolume(args.volume)
                e.play()
            else:
                QApplication.beep()

        def _sound_checks(self) -> None:
            for name in state.sounds:
                self.play(name)
            state.sounds.clear()
            flags = reader.status.get("Flags", 0)
            if reader.status and flags & FLAG_MAINSHIP and not flags & FLAG_DOCKED:
                up = bool(flags & FLAG_SHIELDS)
                if self.prev_shields and not up:
                    self.play("shields")
                self.prev_shields = up
            over = state.unpaid() >= self._limit()
            if over and not self.bounty_warned:
                self.play("bounty")
            self.bounty_warned = over

        # -- visibility: hotkey and waiting for the game
        def _check_toggle(self) -> None:
            if self.mode_req.is_set():
                self.mode_req.clear()
                self.cycle_mode()
            if self.toggle_req.is_set():
                self.toggle_req.clear()
                self.user_hidden = not self.user_hidden
                self._apply_visibility()

        def _apply_visibility(self) -> None:
            # the desktop window steps aside while the in-game overlay draws the panel
            want = self.preview or (args.window and (self.running or not args.wait)
                                    and not self.user_hidden and not self.web.ingame_active())
            if want and not self.isVisible():
                self.show()
            elif not want and self.isVisible():
                self.hide()

        def _check_game(self) -> None:
            if not args.wait or time.time() - self.last_game_check < 5:
                return
            self.last_game_check = time.time()
            was, self.running = self.running, game_running()
            if was and not self.running:
                write_session(state)  # covers crashes without a Shutdown event

        # -- layout
        def _active(self) -> list[str]:
            if self.preview:
                return mode_sections(args) or ["rank"]
            out = []
            now = time.time()
            flags = reader.status.get("Flags", 0)
            dedicated = args.mode != "custom"  # a chosen mode shows its sections anyway
            for name in mode_sections(args):
                if name == "construction" and not dedicated and not state.depot():
                    continue
                if args.auto_hide and not dedicated:
                    if name == "construction" and not self._construction_relevant(flags, now):
                        continue
                    if name == "trade" and not (self._trade_cargo() or (
                            state.trades and now - state.trades[-1][0] < 1800)):
                        continue
                    if name == "mining" and now - state.last_mining > 900:
                        continue
                    if name == "ppcargo" and not state.pp_aboard() and now - state.last_pp > 1800:
                        continue
                    # only show what matters right now
                    if name == "combat" and not (
                            flags & (FLAG_HARDPOINTS | FLAG_DANGER) or now - state.last_kill < 900
                            or state.active_alerts() or state.unpaid() >= self._limit()
                            or self._no_rebuy()):
                        continue
                    if name == "materials" and now - state.last_mat > 600:
                        continue
                    if name == "fighter" and state.fighter in ("READY", "DOCKED"):
                        continue
                    if name == "activity" and not state.activity(self._act_since()):
                        continue
                    if name == "explore" and not self._explore_relevant(now):
                        continue
                    if name == "carrier" and not self._carrier_relevant(now):
                        continue
                    if name == "pilot" and not (now - state.loaded_at < 120
                                                or now - state.last_promotion < 600):
                        continue
                if name == "combat" and self._no_rebuy() and name not in out:
                    pass  # never hidden while the rebuy is not covered (see below)
                if name == "target" and not state.target:
                    continue
                if name == "missions" and not state.active_missions():
                    continue
                if name == "carrier" and not state.carrier.get("callsign"):
                    continue
                if name == "pilot" and not state.pilot:
                    continue
                if name == "route" and not reader.route_left():
                    continue
                if name == "fighter" and not (state.crew or state.has_fighter_bay):
                    continue
                out.append(name)
            return out or ["rank"]

        def _no_rebuy(self) -> int:
            """Credits missing for the rebuy (0 when covered or unknown)."""
            bal = reader.status.get("Balance")
            if bal is None or not state.rebuy:
                return 0
            return max(state.rebuy - int(bal), 0)

        def _act_since(self) -> float:
            """Merits by activity: this session, or this week when the session has none."""
            t0 = state.session_t0 or 0
            return t0 if state.activity(t0) else last_tick()

        def _body_bio(self) -> tuple[str, dict] | None:
            name = reader.status.get("BodyName")
            b = state.bio_bodies.get(name) if name else None
            return (name, b) if b and b.get("count") else None

        def _explore_relevant(self, now: float) -> bool:
            return bool(now - state.last_bio < 1800 or self._body_bio())

        def _carrier_relevant(self, now: float) -> bool:
            c = state.carrier
            if not c.get("callsign"):
                return False
            docked = state.station and state.station.get("MarketID") == c.get("id")
            return bool(state.carrier_state(now)[0] != "ready" or docked
                        or now - c.get("t", 0) < 600)

        def _construction_relevant(self, flags: int, now: float) -> bool:
            d = state.depot()
            if not d:
                return False
            docked_here = bool(flags & FLAG_DOCKED) and state.station and \
                state.station.get("MarketID") == state.active_depot
            need = {k for k, _r, _n in state.missing(d)}
            recent = now - d["t"] < 3 * 3600 or (state.delivered and
                                                 now - state.delivered[-1][0] < 3 * 3600)
            return bool(docked_here or need & set(state.cargo) or recent)

        def _trade_cargo(self) -> list[tuple[str, dict]]:
            """Cargo without limpets and Powerplay goods (not for sale), largest first."""
            items = [(k, v) for k, v in state.cargo.items()
                     if k != "drones" and k not in state.pp_types and v["count"] > 0]
            return sorted(items, key=lambda kv: -kv[1]["count"])

        def _docked(self) -> bool:
            return bool(reader.status.get("Flags", 0) & FLAG_DOCKED)

        def _prices(self):
            global PRICES
            if not args.online or self.preview:
                return None
            if PRICES is None:
                PRICES = Prices()
            return PRICES

        def set_mode(self, mode: str) -> None:
            if mode not in MODES or mode == args.mode:
                return
            args.mode = mode
            cfg = load_config()
            cfg["mode"] = mode
            save_config(cfg)
            self.cfg_mtime = self._cfg_mtime()
            self.mode_flash = time.time()
            self._relayout(force=True)
            self.update()
            if self.tray:
                for act in self.tray_mode_actions:
                    act.setChecked(act.data() == mode)

        @staticmethod
        def args_mode() -> str:
            return args.mode

        def cycle_mode(self) -> None:
            order = list(MODES)
            self.set_mode(order[(order.index(args.mode) + 1) % len(order)])

        def _screen_geo(self):
            screens = QApplication.screens()
            idx = args.screen
            scr = screens[idx] if isinstance(idx, int) and 0 <= idx < len(screens) \
                else QApplication.primaryScreen()
            return scr.geometry()

        def _relayout(self, force: bool = False) -> None:
            act = self._active()
            if act == self.visible_sections and not force:
                return
            self.visible_sections = act
            h = int((sum(self._h(n) for n in act) + 8 + (16 if self.preview else 0)) * self.s)
            geo = self._screen_geo()
            mx, my = args.margin_x, args.margin_y
            x = geo.x() + mx if "left" in args.corner else geo.x() + geo.width() - self.w - mx
            # bottom corners grow upwards when sections appear
            y = geo.y() + my if "top" in args.corner else geo.y() + geo.height() - h - my
            self.setGeometry(x, y, self.w, h)

        def tick(self) -> None:
            reader.poll()
            if self.preview:
                self._relayout()
                self.update()
                return
            self._reload_if_changed()
            if state.shutdown:
                path = write_session(state)
                if path:
                    print(f"session saved to {path}", file=sys.stderr)
                if args.exit_with_game:
                    QApplication.quit()
                    return
            self._check_game()
            self._apply_visibility()
            self._sound_checks()
            if self.web.wanted():
                self._relayout()
                self._render_web()
            if not self.isVisible():
                return
            self._relayout()
            self.raise_()
            self.update()

        # -- drawing helpers
        def font(self, size: float, bold: bool = False) -> QFont:
            f = QFont(self.family)
            f.setPixelSize(max(6, int(size * self.s * 1.3)))
            f.setBold(bold)
            return f

        def text(self, p: QPainter, x, y, txt, size, color, align="l", bold=False) -> None:
            s = self.s
            p.setFont(self.font(size, bold))
            if align == "l":
                r = QRectF(x, y, self.w, 40 * s)
                fl = Qt.AlignLeft | Qt.AlignTop
            elif align == "r":
                r = QRectF(x - self.w, y, self.w, 40 * s)
                fl = Qt.AlignRight | Qt.AlignTop
            else:
                r = QRectF(x - self.w / 2, y, self.w, 40 * s)
                fl = Qt.AlignHCenter | Qt.AlignTop
            # dark outline keeps text readable over bright backgrounds
            o = max(1.0, s)
            p.setPen(shadow)
            for dx, dy in ((o, o), (-o, o), (o, -o), (-o, -o)):
                p.drawText(r.translated(dx, dy), fl, txt)
            p.setPen(color)
            p.drawText(r, fl, txt)

        def bar(self, p: QPainter, y, height, frac, color=orange, segments=24) -> None:
            s = self.s
            x0, x1 = 12 * s, self.w - 12 * s
            gap = max(1.0, 2 * s)
            seg = (x1 - x0 - gap * (segments - 1)) / segments
            filled = min(max(frac, 0.0), 1.0) * segments
            p.setPen(Qt.NoPen)
            for i in range(segments):
                a = x0 + i * (seg + gap)
                p.setBrush(bar_bg)
                p.drawRect(QRectF(a, y, seg, height))
                part = min(max(filled - i, 0.0), 1.0)
                if part > 0:
                    p.setBrush(orange_hi if i == int(filled) else color)
                    p.drawRect(QRectF(a, y, seg * part, height))

        def header(self, p, top, left, right=None, rcolor=None) -> None:
            s = self.s
            self.text(p, 20 * s, top, "◆ " + left, 9, dim, bold=True)
            if right:
                self.text(p, self.w - 12 * s, top - 1 * s, right, 9, rcolor or orange_hi, "r", True)

        # -- frame
        def paintEvent(self, _e) -> None:
            p = QPainter(self)
            self.paint(p, self.height())
            p.end()

        def paint(self, p: QPainter, h: int) -> None:
            """Draw the whole panel (the window, or the browser view's picture)."""
            s, w = self.s, self.w
            p.setRenderHint(QPainter.Antialiasing)
            k = 14 * s
            poly = QPolygonF([QPointF(k, 0), QPointF(w - 1, 0), QPointF(w - 1, h - 1 - k),
                              QPointF(w - 1 - k, h - 1), QPointF(0, h - 1), QPointF(0, k)])
            p.setBrush(QColor(8, 8, 10, int(255 * args.bg_alpha)))
            p.setPen(QPen(QColor(208, 116, 0, 170), max(1.0, s)))
            p.drawPolygon(poly)
            p.setPen(QPen(orange, max(2.0, 2 * s)))
            p.drawLine(QPointF(0, k), QPointF(k, 0))
            p.drawLine(QPointF(w - 1, h - 1 - k), QPointF(w - 1 - k, h - 1))
            p.drawLine(QPointF(k + 6 * s, 0), QPointF(w * 0.45, 0))
            y = 4 * s
            for i, name in enumerate(self.visible_sections):
                if i:
                    p.setPen(QPen(QColor(208, 116, 0, 130), 1))
                    p.drawLine(QPointF(10 * s, y), QPointF(w - 10 * s, y))
                getattr(self, "draw_" + name)(p, y + 5 * s)
                y += self._h(name) * s
            if self.preview:
                self.text(p, w / 2, h - 17 * s, "PREVIEW · DRAG TO PLACE", 7, orange_hi, "c", True)
            elif time.time() - self.mode_flash < 4:
                label = MODE_NAMES[args.mode].upper()
                self.text(p, w / 2, h - 15 * s, f"MODE · {label}", 7, orange_hi, "c", True)

        # -- sections
        def draw_rank(self, p, top) -> None:
            s, w = self.s, self.w
            if state.merits is None:
                self.header(p, top, "POWERPLAY")
                self.text(p, 12 * s, top + 30 * s, "WAITING FOR JOURNAL…", 11, orange, bold=True)
                return
            m = state.merits
            rank = rank_for_merits(m)
            lo, hi = rank_threshold(rank), rank_threshold(rank + 1)
            frac = (m - lo) / (hi - lo) if hi > lo else 1.0
            left, rate = hi - m, state.rate_per_hour()
            self.header(p, top, (state.power or "POWERPLAY").upper(), f"RANK {rank}")
            self.text(p, 12 * s, top + 18 * s, f"{frac * 100:4.1f}%", 18, orange, bold=True)
            self.text(p, w - 12 * s, top + 22 * s, fmt(m), 11, orange, "r", True)
            self.text(p, w - 12 * s, top + 38 * s, "MERITS", 7, dim, "r")
            self.bar(p, top + 52 * s, 14 * s, frac)
            eta = fmt_eta(left / rate) if rate else "–"
            self.text(p, 12 * s, top + 70 * s, str(rank), 7, dim)
            self.text(p, w - 12 * s, top + 70 * s, str(rank + 1), 7, dim, "r")
            self.text(p, w / 2, top + 69 * s, f"{fmt(left)} TO GO · ETA {eta}", 8, orange, "c")

        def draw_week(self, p, top) -> None:
            s, w = self.s, self.w
            cur = state.merits or 0
            session = cur - (state.session_start if state.session_start is not None else cur)
            self.header(p, top, "THIS WEEK", f"TICK IN {fmt_tick()}")
            self.text(p, 12 * s, top + 15 * s, fmt(state.week_merits()), 13, orange, bold=True)
            self.text(p, 12 * s, top + 34 * s, "MERITS", 7, dim)
            self.text(p, 12 * s, top + 46 * s,
                      f"+{fmt(session)} SESSION · {fmt(state.rate_per_hour())} / H", 7, dim)
            vals = state.hourly()
            gx0, gx1 = 165 * s, w - 12 * s
            gy0, gy1 = top + 17 * s, top + 44 * s
            peak = max(max(vals), 1)
            bw = (gx1 - gx0) / len(vals)
            p.setPen(Qt.NoPen)
            for i, v in enumerate(vals):
                a = gx0 + i * bw
                p.setBrush(bar_bg)
                p.drawRect(QRectF(a + 1, gy0, bw - 2, gy1 - gy0))
                if v:
                    hgt = (gy1 - gy0) * v / peak
                    p.setBrush(orange_hi if i == len(vals) - 1 else orange)
                    p.drawRect(QRectF(a + 1, gy1 - hgt, bw - 2, hgt))
            self.text(p, gx1, gy1 + 2 * s,
                      f"{HISTORY_H}H · PEAK {fmt(peak)}/H" if max(vals) else f"{HISTORY_H}H",
                      6, dim, "r")
            goal = parse_goal(goal_for(args, state), state)
            if goal:
                label, target, have = goal
                left = target - have
                if left <= 0:
                    self.text(p, 12 * s, top + 58 * s, f"✓ {label} {fmt(target)} REACHED", 7,
                              green, bold=True)
                else:
                    rate = state.rate_per_hour()
                    eta = fmt_eta(left / rate) if rate else "–"
                    self.text(p, 12 * s, top + 58 * s,
                              f"{label} {fmt(target)} · {fmt(left)} LEFT · {eta} OF PLAY",
                              7, orange_hi, bold=True)

        def draw_system(self, p, top) -> None:
            s, w = self.s, self.w
            ev = state.system
            if not ev:
                self.header(p, top, "NO SYSTEM DATA YET")
                return
            name = ev.get("StarSystem", "?").upper()
            mine = state.power
            bar_y, bh = top + 34 * s, 10 * s
            conflict = ev.get("PowerplayConflictProgress") or []
            if conflict:
                # Acquisition: a power takes the system at 100 % at the weekly tick
                prog = {c["Power"]: c.get("ConflictProgress", 0.0) for c in conflict}
                own = prog.get(mine, 0.0) if mine else 0.0
                rivals = sorted(((v, k) for k, v in prog.items() if k != mine), reverse=True)
                self.header(p, top, name, "ACQUISITION")
                self.text(p, 12 * s, top + 15 * s, f"{own * 100:5.1f}%", 13, orange, bold=True)
                if rivals:
                    rv, rn = rivals[0]
                    self.text(p, w - 12 * s, top + 19 * s, f"{rn.upper()} {rv * 100:.1f}%", 8,
                              red if rv >= own else dim, "r")
                self.bar(p, bar_y, bh, own, color=green if own >= 1.0 else orange)
                note = "SECURED AT TICK" if own >= 1.0 and all(v < own for v, _ in rivals) \
                    else f"{max(1.0 - own, 0) * 100:.1f}% TO 100%"
            elif ev.get("ControllingPower"):
                ctrl = ev["ControllingPower"]
                cp = ev.get("PowerplayStateControlProgress", 0.0)
                self.header(p, top, name, (ev.get("PowerplayState") or "CONTROLLED").upper(),
                            orange_hi if ctrl == mine else red)
                self.text(p, 12 * s, top + 15 * s, f"{cp * 100:5.1f}%", 13, orange, bold=True)
                self.text(p, w - 12 * s, top + 19 * s, ctrl.upper(), 8, dim, "r")
                self.bar(p, bar_y, bh, cp)
                note = (f"REINF {fmt(ev.get('PowerplayStateReinforcement', 0))} · "
                        f"UNDERM {fmt(ev.get('PowerplayStateUndermining', 0))}")
            else:
                self.header(p, top, name, (ev.get("PowerplayState") or "NO POWERPLAY").upper(),
                            dim)
                return
            try:
                seen = datetime.fromtimestamp(parse_ts(ev["timestamp"])).strftime("%H:%M")
            except (KeyError, ValueError):
                seen = "?"
            self.text(p, 12 * s, bar_y + bh + 3 * s, note, 7, orange)
            self.text(p, w - 12 * s, bar_y + bh + 3 * s, f"AS OF {seen}", 7, dim, "r")
            now_p, prev = system_progress(ev, mine), state.sys_prev
            d = now_p[1] - prev[2] if now_p and prev and prev[1] == now_p[0] else 0.0
            if abs(d) >= 0.0005:
                good = d >= 0 if (now_p[0] == "acq" or ev.get("ControllingPower") == mine) \
                    else d <= 0
                age = fmt_age(parse_ts(ev["timestamp"]) - prev[0]) if "timestamp" in ev else "?"
                self.text(p, 82 * s, top + 19 * s,
                          f"{'▲' if d >= 0 else '▼'} {abs(d) * 100:.1f}% SINCE {age}", 7,
                          green if good and d else (red if d else dim))

        def draw_combat(self, p, top) -> None:
            s, w = self.s, self.w
            st = reader.status
            flags = st.get("Flags", 0)
            hull = f"HULL {state.hull * 100:.0f}%"
            in_ship = bool(flags & FLAG_MAINSHIP)  # shields only mean something in the ship
            if in_ship:
                right = ("SHIELDS UP · " if flags & FLAG_SHIELDS else "SHIELDS DOWN · ") + hull
            else:
                right = hull
            danger = (in_ship and not flags & FLAG_SHIELDS) or state.hull < 0.5
            self.header(p, top, "COMBAT", right, red if danger else green)
            over = state.unpaid() >= self._limit()
            self.text(p, 12 * s, top + 15 * s, f"{fmt_cr(state.unpaid())} CR", 13,
                      red if over else orange, bold=True)
            self.text(p, 12 * s, top + 34 * s, "UNPAID · CASH IN!" if over else "UNPAID BOUNTIES",
                      7, red if over else dim, bold=over)
            self.text(p, w - 12 * s, top + 15 * s, str(state.session_kills), 13, orange, "r", True)
            self.text(p, w - 12 * s, top + 34 * s, "KILLS THIS SESSION", 7, dim, "r")
            warn = [t for bit, t in WARNINGS if flags & bit] + state.active_alerts()
            short = self._no_rebuy()
            if short:
                warn.insert(0, f"NO REBUY · {fmt_cr(short)} CR MISSING")
            y = top + 46 * s
            if warn:
                self.text(p, w / 2, y, "⚠ " + " · ".join(dict.fromkeys(warn)), 8, red, "c", True)
                return
            pips = st.get("Pips")
            if pips and len(pips) == 3:
                # power distributor pips (values are half-pips, 0..8)
                bw, bh, gap = 9 * s, 6 * s, max(1.0, 2 * s)
                x = 40 * s
                for label, v in zip(("SYS", "ENG", "WEP"), pips):
                    self.text(p, x, y - 1 * s, label, 7, dim, "r")
                    p.setPen(Qt.NoPen)
                    for i in range(4):
                        a = x + 5 * s + i * (bw + gap)
                        full = v - 2 * i
                        p.setBrush(bar_bg)
                        p.drawRect(QRectF(a, y + 2 * s, bw, bh))
                        if full > 0:
                            p.setBrush(orange)
                            p.drawRect(QRectF(a, y + 2 * s, bw if full >= 2 else bw / 2, bh))
                    x += 100 * s

        def draw_target(self, p, top) -> None:
            s, w = self.s, self.w
            t = self._target() or {}
            ship = (t.get("Ship_Localised") or t.get("Ship") or "?").upper()
            legal = t.get("LegalStatus")
            wanted = legal in ("Wanted", "WantedEnemy", "Enemy")
            self.header(p, top, "TARGET · " + ship[:18], (legal or "SCANNING…").upper(),
                        red if wanted else (green if legal else dim))
            pilot = t.get("PilotName_Localised") or ""
            self.text(p, 12 * s, top + 15 * s, pilot[:24], 10, orange, bold=True)
            self.text(p, w - 12 * s, top + 16 * s, (t.get("PilotRank") or "").upper(), 8,
                      orange_hi, "r", True)
            bounty = t.get("Bounty")
            info = f"BOUNTY {fmt_cr(bounty)} CR" if bounty else (t.get("Faction") or "")
            self.text(p, 12 * s, top + 31 * s, info[:40], 7, red if bounty else dim,
                      bold=bool(bounty))
            # shield and hull as two short bars
            sh, hu = t.get("ShieldHealth"), t.get("HullHealth")
            if sh is not None or hu is not None:
                half = (w - 36 * s) / 2
                y = top + 48 * s
                for i, (lbl, v) in enumerate((("SHIELD", sh), ("HULL", hu))):
                    x0 = 12 * s + i * (half + 12 * s)
                    p.setPen(Qt.NoPen)
                    p.setBrush(bar_bg)
                    p.drawRect(QRectF(x0, y, half, 7 * s))
                    if v:
                        p.setBrush(orange if lbl == "SHIELD" else red)
                        p.drawRect(QRectF(x0, y, half * min(v, 100) / 100, 7 * s))
                    self.text(p, x0 + half, y - 11 * s,
                              f"{lbl} {v:.0f}%" if v is not None else lbl, 6, dim, "r")

        def draw_fighter(self, p, top) -> None:
            s, w = self.s, self.w
            rank = COMBAT_RANKS[state.crew_rank] if state.crew_rank is not None and \
                state.crew_rank < len(COMBAT_RANKS) else ""
            color = {"DESTROYED": red, "DEPLOYED": green, "YOU FLY IT": green}.get(
                state.fighter, orange_hi)
            self.header(p, top, "FIGHTER", state.fighter, color)
            crew = (state.crew or "NO CREW").upper()
            self.text(p, 12 * s, top + 16 * s, f"{crew} · {rank.upper()}" if rank else crew,
                      8, orange)
            extra = []
            if state.fighter_hull is not None and state.fighter in ("DEPLOYED", "YOU FLY IT"):
                extra.append(f"HULL {state.fighter_hull * 100:.0f}%")
            if state.fighter_lost:
                extra.append(f"LOST {state.fighter_lost}")
            self.text(p, w - 12 * s, top + 16 * s, " · ".join(extra), 8, dim, "r")

        def draw_materials(self, p, top) -> None:
            s, w = self.s, self.w
            full = state.full_mats()
            self.header(p, top, "MATERIALS", f"{len(full)} FULL" if full else "STORAGE OK",
                        red if full else green)
            self.text(p, 12 * s, top + 15 * s, f"+{state.session_mats}", 13, orange, bold=True)
            self.text(p, 12 * s, top + 34 * s, "THIS SESSION", 7, dim)
            y = top + 15 * s
            shown = list(state.recent_mats)[:3] or full[:3]
            for key in shown:
                have, cap = state.mats.get(key, 0), state.mat_cap(key)
                at_cap = cap is not None and have >= cap
                label = state.mat_label(key)[:18]
                txt = f"{label} {have}/{cap}" if cap else f"{label} {have}"
                self.text(p, w - 12 * s, y, txt, 7, red if at_cap else orange, "r", at_cap)
                y += 11 * s

        def draw_route(self, p, top) -> None:
            s, w = self.s, self.w
            left = self._route_left()
            dest = (left[-1].get("StarSystem") or "?").upper() if left else "—"
            jt = state.jump_time()
            eta = f" · ETA {fmt_eta(len(left) * jt / 3600).upper()}" if jt and left else ""
            self.header(p, top, "ROUTE", f"{len(left)} JUMP{'S' if len(left) != 1 else ''}{eta}")
            self.text(p, 12 * s, top + 15 * s, dest[:22], 10, orange, bold=True)
            fuel = (reader.status.get("Fuel") or {}).get("FuelMain")
            if fuel is not None:
                low = bool(state.fuel_cap) and fuel / state.fuel_cap < 0.25
                txt = f"FUEL {fuel / state.fuel_cap * 100:.0f}%" if state.fuel_cap else \
                    f"FUEL {fuel:.1f} T"
                self.text(p, w - 12 * s, top + 17 * s, txt, 8, red if low else dim, "r", low)
            if left:
                nxt = left[0]
                star = nxt.get("StarClass", "?")
                scoop = star in ("O", "B", "A", "F", "G", "K", "M")
                self.text(p, 12 * s, top + 31 * s,
                          f"NEXT {(nxt.get('StarSystem') or '').upper()[:20]} · STAR {star}"
                          + (" · SCOOPABLE" if scoop else ""), 7, dim)

        def draw_construction(self, p, top) -> None:
            s, w = self.s, self.w
            d = state.depot() or (demo_depot if self.preview else None)
            if not d:
                self.header(p, top, "CONSTRUCTION")
                self.text(p, 12 * s, top + 22 * s, "NO OPEN SITE · DOCK AT A CONSTRUCTION SITE",
                          8, dim)
                return
            miss = state.missing(d)
            left = sum(n for _k, _r, n in miss)
            done = d["complete"] or not miss
            self.header(p, top, "CONSTRUCTION", "COMPLETE" if done else
                        ("FAILED" if d["failed"] else f"{d['progress'] * 100:.1f}%"),
                        green if done else (red if d["failed"] else None))
            self.text(p, 12 * s, top + 15 * s, d["name"].upper()[:34], 9, orange_hi, bold=True)
            self.text(p, 12 * s, top + 29 * s, f"{fmt(left)} T", 13, orange, bold=True)
            cap = state.cargo_cap or 0
            if cap and left:
                trips = -(-left // cap)
                self.text(p, w - 12 * s, top + 33 * s, f"{trips} TRIP{'S' if trips != 1 else ''}"
                          f" · {cap} T", 8, orange, "r")
            age = time.time() - d["t"]
            info = f"MISSING · AS OF {datetime.fromtimestamp(d['t']).strftime('%d.%m %H:%M')}" \
                if age > 6 * 3600 else "MISSING"
            self.text(p, 12 * s, top + 48 * s, info, 7, dim)
            opn = state.open_depots()
            if opn > 1:
                self.text(p, w - 12 * s, top + 48 * s, f"{opn} OPEN SITES", 7, dim, "r")
            self.bar(p, top + 60 * s, 8 * s, d["progress"] if not done else 1.0,
                     green if done else orange)
            here = state.market_here(self._docked())
            prices = self._prices()
            system = (state.system or {}).get("StarSystem", "")
            y = top + 74 * s
            for i, (k, r, n) in enumerate(miss[:4]):
                self.text(p, 12 * s, y, r["label"][:17], 8, orange)
                self.text(p, w * 0.50, y, fmt(n), 8, orange, "r", True)
                aboard = state.cargo.get(k, {}).get("count", 0)
                carrier = state.carrier_stock.get(k, 0)
                m = here.get(k)
                if aboard:
                    txt, col = f"✓ {fmt(aboard)} ABOARD", green
                elif m and m["stock"] > 0:
                    txt, col = f"HERE {fmt(m['buy'])} CR · {fmt_cr(m['stock'])}", green
                elif carrier:
                    txt, col = f"CARRIER {fmt(carrier)}", orange_hi
                elif prices and i < 2:
                    best = prices.get("buy", k, system, state.pad(), min(n, cap or n),
                                      int(args.max_distance))
                    txt = f"{best['system'][:16].upper()} {best['ly']:.0f} LY" if best else "…"
                    col = dim
                elif self.preview and i == 0:
                    txt, col = "✓ 128 ABOARD", green
                else:
                    txt, col = "", dim
                self.text(p, w - 12 * s, y, txt, 7, col, "r")
                y += 11 * s
            if state.delivered:
                self.text(p, 12 * s, top + 122 * s,
                          f"DELIVERED {fmt(state.delivered_total())} T THIS SESSION · "
                          f"{fmt(state.delivered_rate())} T/H", 7, dim)

        def draw_trade(self, p, top) -> None:
            s, w = self.s, self.w
            used, cap = state.cargo_used(), state.cargo_cap
            self.header(p, top, "TRADE", f"CARGO {used}/{cap} T" if cap else f"CARGO {used} T")
            profit = state.trade_profit()
            sales = len(state.trades)
            self.text(p, 12 * s, top + 15 * s, ("+" if profit >= 0 else "−") +
                      f"{fmt_cr(abs(profit))} CR", 13, green if profit > 0 else orange, bold=True)
            if sales:
                self.text(p, w - 12 * s, top + 19 * s, f"{fmt_cr(int(state.trade_rate()))} CR/H",
                          8, orange, "r", True)
            self.text(p, 12 * s, top + 34 * s,
                      f"PROFIT THIS SESSION · {sales} SALE{'S' if sales != 1 else ''}", 7, dim)
            items = self._trade_cargo()
            if self.preview and not items:
                items = [("gold", {"label": "Gold", "count": 96})]
            here = state.market_here(self._docked())
            prices = self._prices()
            system = (state.system or {}).get("StarSystem", "")
            y = top + 48 * s
            if not items:
                self.text(p, 12 * s, y, "HOLD EMPTY", 8, dim)
            for i, (k, v) in enumerate(items[:3]):
                paid = state.avg_paid(k)
                self.text(p, 12 * s, y, f"{v['label'][:14]} {v['count']} T", 8, orange)
                if paid:
                    self.text(p, w * 0.56, y, f"@{fmt(paid)}", 7, dim, "r")
                m = here.get(k)
                if m and m["sell"]:
                    gain = (m["sell"] - paid) if paid else None
                    txt = f"SELL {fmt(m['sell'])}" + (f" {'+' if gain >= 0 else '−'}"
                                                      f"{fmt(abs(gain))}/T" if gain is not None else "")
                    self.text(p, w - 12 * s, y, txt, 7, green if gain is None or gain >= 0 else red,
                              "r", True)
                elif prices and i < 2:
                    best = prices.get("sell", k, system, state.pad(), v["count"],
                                      int(args.max_distance))
                    txt = (f"BEST {fmt(best['price'])} {best['system'][:12].upper()} "
                           f"{best['ly']:.0f} LY") if best else "…"
                    self.text(p, w - 12 * s, y, txt, 7, dim, "r")
                y += 11 * s

        def draw_ppcargo(self, p, top) -> None:
            s, w = self.s, self.w
            rank = state.pp_rank()
            if rank is None and self.preview:
                rank = 23
            if rank is None:
                self.header(p, top, "POWERPLAY CARGO")
                self.text(p, 12 * s, top + 18 * s, "WAITING FOR JOURNAL…", 9, dim, bold=True)
                return
            per, measured = state.pp_pickup(rank)
            self.header(p, top, "POWERPLAY CARGO",
                        f"RANK {rank} · {'' if measured else '≈'}{per} PER PICKUP")
            aboard = state.pp_aboard()
            if self.preview and not aboard:
                aboard = [("Restricted Intel", 120)]
            total = sum(n for _l, n in aboard)
            cap = state.cargo_cap or (384 if self.preview else 0)
            free = max(cap - state.cargo_used(), 0) if cap else 0
            if self.preview and not state.cargo:
                free = cap - total
            self.text(p, 12 * s, top + 15 * s, f"{fmt(total)} T ABOARD", 13,
                      orange if total else dim, bold=True)
            if cap:
                pickups = -(-free // per) if per else 0
                self.text(p, w - 12 * s, top + 19 * s,
                          "HOLD FULL" if free <= 0 else
                          f"{pickups} PICKUP{'S' if pickups != 1 else ''} TO FILL", 8,
                          green if free <= 0 else orange, "r", True)
            label = aboard[0][0][:22] if aboard else "NO POWERPLAY GOODS"
            nxt = (rank // 5 + 1) * 5
            n_per, n_measured = state.pp_pickup(nxt)
            self.text(p, 12 * s, top + 34 * s, label.upper(), 7, dim)
            self.text(p, w - 12 * s, top + 34 * s,
                      f"RANK {nxt}: {'' if n_measured else '≈'}{n_per}", 7, dim, "r")
            self.text(p, 12 * s, top + 47 * s,
                      f"SESSION  +{fmt(state.pp_collected)} COLLECTED · "
                      f"{fmt(state.pp_delivered)} DELIVERED", 7, orange)
            mpt = state.merits_per_ton() or (6.3 if self.preview else None)
            if mpt:
                self.text(p, w - 12 * s, top + 47 * s, f"{mpt:.1f} MERITS/T", 7, dim, "r")

        def draw_activity(self, p, top) -> None:
            s, w = self.s, self.w
            since = self._act_since()
            rows = state.activity(since)
            if self.preview and not rows:
                rows = [("combat", 11800, 2950.0), ("delivery", 6200, 9400.0),
                        ("trade", 900, None)]
            week = since == last_tick() and not (state.session_t0 and since == state.session_t0)
            self.header(p, top, "MERITS BY ACTIVITY", "THIS WEEK" if week else "THIS SESSION")
            if not rows:
                self.text(p, 12 * s, top + 18 * s, "NO MERITS YET", 8, dim)
                return
            total = sum(m for _a, m, _r in rows) or 1
            best = max((r for _a, _m, r in rows if r), default=None)
            y = top + 15 * s
            bx0, bx1 = 96 * s, w * 0.52
            for act, m, rate in rows[:3]:
                self.text(p, 12 * s, y, ACTIVITY_NAMES[act].upper(), 8,
                          orange_hi if rate and rate == best else orange, bold=rate == best)
                p.setPen(Qt.NoPen)
                p.setBrush(bar_bg)
                p.drawRect(QRectF(bx0, y + 4 * s, bx1 - bx0, 6 * s))
                p.setBrush(orange)
                p.drawRect(QRectF(bx0, y + 4 * s, (bx1 - bx0) * m / total, 6 * s))
                self.text(p, w - 12 * s, y, f"{fmt(m)}" + (f" · ≈{fmt(rate)}/H" if rate else ""),
                          8, orange, "r")
                y += 13 * s

        def draw_missions(self, p, top) -> None:
            s, w = self.s, self.w
            ms = state.active_missions()
            stacks = state.massacre_stacks()
            if self.preview and not ms:
                now = time.time()
                ms = [{"name": "Massacre: Pirates", "expiry": now + 5 * 3600, "reward": 0}]
                stacks = [{"target": "Demo Pirates", "left": 24, "need": 40, "done": 16,
                           "missions": 6, "givers": {"A": 0, "B": 0, "C": 0},
                           "reward": 48_000_000}]
            self.header(p, top, "MISSIONS", f"{len(ms)} ACTIVE")
            y = top + 15 * s
            if stacks:
                st = stacks[0]
                self.text(p, 12 * s, y, f"{st['left']} KILLS LEFT" if st["left"] else
                          "✓ HAND IN", 13, green if not st["left"] else orange, bold=True)
                self.text(p, w - 12 * s, y + 4 * s, (st["target"].upper()[:17] + "…" if len(st["target"]) > 18
                                                   else st["target"].upper()), 8, red, "r", True)
                g = len(st["givers"])
                self.text(p, 12 * s, top + 34 * s,
                          f"{st['done']}/{st['need']} KILLS · {st['missions']} MISSIONS · {g} "
                          f"FACTION{'S' if g != 1 else ''} · {fmt_cr(st['reward'])} CR", 7, dim)
                y = top + 47 * s
                rest = ms[:1]
            else:
                rest = ms[:4]
            now = time.time()
            for m in rest:
                left = m["expiry"] - now if m["expiry"] else None
                self.text(p, 12 * s, y, ("NEXT: " if stacks else "") + m["name"][:34], 7, orange)
                if left is not None:
                    self.text(p, w - 12 * s, y, fmt_left(left), 7,
                              red if left < 3600 else dim, "r", left < 3600)
                y += 11 * s

        def draw_explore(self, p, top) -> None:
            s, w = self.s, self.w
            cur = state.bio_current
            if self.preview and not cur:
                cur = {"species": "x", "label": "Bacterium Vesicula",
                       "genus": "codex_ent_bacterial_genus", "n": 2, "pos": []}
            body = self._body_bio()
            right = f"{body[1]['count']} BIO SIGNALS" if body else ""
            self.header(p, top, "EXOBIOLOGY", right)
            y = top + 15 * s
            if cur:
                rng = GENUS_RANGE.get(cur["genus"], 100)
                n = cur["n"]
                self.text(p, 12 * s, y, cur["label"].upper()[:24], 10, orange, bold=True)
                self.text(p, w - 12 * s, y + 2 * s, "●" * n + "○" * (3 - n) + f" {n}/3", 9,
                          green if n >= 3 else orange, "r", True)
                st = reader.status
                lat, radius = st.get("Latitude"), st.get("PlanetRadius") or cur.get("radius")
                if n >= 3:
                    txt, col = "✓ ANALYSED", green
                elif cur["pos"] and lat is not None and radius:
                    d = min(surface_distance(q, (lat, st.get("Longitude", 0.0)), radius)
                            for q in cur["pos"])
                    txt, col = ((f"✓ {d:.0f} M AWAY · TAKE THE NEXT SAMPLE", green) if d >= rng
                                else (f"MOVE ON · {d:.0f} / {rng} M", red))
                else:
                    txt, col = f"NEXT SAMPLE {rng} M FROM THE LAST", dim
                self.text(p, 12 * s, top + 31 * s, txt, 7, col, bold=col != dim)
            else:
                self.text(p, 12 * s, y, "NO SAMPLE IN PROGRESS", 9, dim, bold=True)
            if body:
                done = len(state.bio_done.get(body[0], ()))
                gen = ", ".join(body[1].get("genuses", []))
                self.text(p, 12 * s, top + 44 * s,
                          f"{body[0].upper()[-14:]}: {done}/{body[1]['count']} DONE"
                          + (f" · {gen.upper()}" if gen else ""), 7, orange)
            val, unknown = state.bio_unsold_value()
            nb = len(state.bio_unsold)
            est = state.expl_estimate()
            ns = len(state.expl_unsold)
            self.text(p, 12 * s, top + 57 * s,
                      f"UNSOLD  BIO {nb}" + (f" · {fmt_cr(val)} CR" if val else "")
                      + (f" (+{unknown} ?)" if unknown else "")
                      + f"  ·  DATA {ns} SYSTEM{'S' if ns != 1 else ''}"
                      + (f" ≈ {fmt_cr(est)} CR" if est else ""), 7, dim)

        def draw_carrier(self, p, top) -> None:
            s, w = self.s, self.w
            c = state.carrier
            if self.preview and not c.get("callsign"):
                c = {"callsign": "DEM-01", "fuel": 742, "balance": 1_250_000_000,
                     "system": "Wolf 406", "t": time.time()}
            kind, left = state.carrier_state() if c is state.carrier else ("ready", 0)
            status = {"jump": f"JUMP IN {fmt_left(left)}", "jumping": "JUMPING",
                      "cooldown": f"COOLDOWN ≈{fmt_left(left)}", "ready": "READY"}[kind]
            self.header(p, top, f"CARRIER · {c.get('callsign', '')}", status,
                        orange_hi if kind != "ready" else green)
            fuel = c.get("fuel", 0)
            self.text(p, 12 * s, top + 15 * s, f"{fuel} T TRITIUM", 13,
                      red if fuel < 150 else orange, bold=True)
            self.text(p, w - 12 * s, top + 19 * s, f"{fmt_cr(c.get('balance', 0))} CR", 8,
                      orange, "r", True)
            j = c.get("jump")
            where = (f"→ {j['system'].upper()[:26]}" if j and kind in ("jump", "jumping")
                     else f"AT {(c.get('system') or '?').upper()[:26]}")
            self.text(p, 12 * s, top + 34 * s, where, 7, orange)
            if c.get("t"):
                seen = datetime.fromtimestamp(c["t"]).strftime("%d.%m %H:%M")
                self.text(p, w - 12 * s, top + 34 * s, f"BALANCE AS OF {seen}", 6, dim, "r")

        def draw_pilot(self, p, top) -> None:
            s, w = self.s, self.w
            ranks, prog = state.pilot, state.pilot_progress
            if self.preview and not ranks:
                ranks = {"Combat": 7, "Trade": 8, "Explore": 6, "Soldier": 2,
                         "Exobiologist": 3, "Federation": 4, "Empire": 7}
                prog = {k: 40 for k in ranks}
            self.header(p, top, "PILOT RANKS", "PROGRESS AS OF LOGIN")
            keys = [k for k in PILOT_LABELS if k in ranks]
            colw = (w - 24 * s) / 2
            for i, k in enumerate(keys):
                x = 12 * s + (i % 2) * colw
                y = top + 15 * s + (i // 2) * 11 * s
                names = PILOT_RANKS[k]
                name = names[min(ranks[k], len(names) - 1)]
                pct = prog.get(k, 0)
                self.text(p, x, y, PILOT_LABELS[k], 6, dim)
                self.text(p, x + 40 * s, y, name.upper()[:16], 7, orange)
                self.text(p, x + colw - 14 * s, y, f"{pct}%", 7,
                          green if pct >= 100 else dim, "r")

        def draw_mining(self, p, top) -> None:
            s, w = self.s, self.w
            limpets = state.cargo.get("drones", {}).get("count", 0)
            self.header(p, top, "MINING", f"LIMPETS {limpets}", red if limpets < 5 else None)
            tot = state.refined_total()
            self.text(p, 12 * s, top + 15 * s, f"+{tot} T", 13, orange, bold=True)
            self.text(p, w - 12 * s, top + 19 * s,
                      f"{fmt(state.refined_rate())} T/H · {state.cracked} CRACKED", 8, orange, "r")
            self.text(p, 12 * s, top + 34 * s, "REFINED THIS SESSION", 7, dim)
            pr = state.prospect or ({"t": time.time(), "content": "High", "remaining": 100,
                                     "motherlode": "Void Opal",
                                     "mats": [{"label": "Platinum", "pct": 31.4}]}
                                    if self.preview else None)
            if pr:
                mats = " · ".join(f"{m['label'][:12].upper()} {m['pct']:.0f}%" for m in pr["mats"][:3])
                ago = int(time.time() - pr["t"])
                self.text(p, 12 * s, top + 48 * s, mats or "NO MATERIALS", 8, orange, bold=True)
                self.text(p, 12 * s, top + 60 * s,
                          f"{pr['content'].upper()} · {pr['remaining']:.0f}% LEFT · "
                          + (f"{ago}s AGO" if ago < 120 else f"{ago // 60} MIN AGO"), 7, dim)
                if pr["motherlode"]:
                    self.text(p, w - 12 * s, top + 60 * s, f"MOTHERLODE {pr['motherlode'].upper()}",
                              7, green, "r", True)
            else:
                self.text(p, 12 * s, top + 48 * s, "NO PROSPECTOR RESULT YET", 8, dim)
            top3 = sorted(state.refined.items(), key=lambda kv: -kv[1])[:3]
            if top3:
                self.text(p, 12 * s, top + 74 * s, " · ".join(
                    f"{state.refined_names.get(k, k)[:12]} {n}" for k, n in top3), 7, orange)

        # -- dragging the preview
        def mousePressEvent(self, e) -> None:
            if self.preview and e.button() == Qt.LeftButton:
                self.drag = e.globalPosition().toPoint() - self.pos()

        def mouseMoveEvent(self, e) -> None:
            if self.preview and self.drag is not None:
                self.move(e.globalPosition().toPoint() - self.drag)
                self._report_margins()

        def mouseReleaseEvent(self, e) -> None:
            self.drag = None

        def _report_margins(self) -> None:
            geo = self._screen_geo()
            if "left" in args.corner:
                mx = self.x() - geo.x()
            else:
                mx = geo.x() + geo.width() - self.x() - self.w
            if "top" in args.corner:
                my = self.y() - geo.y()
            else:
                my = geo.y() + geo.height() - self.y() - self.height()
            args.margin_x, args.margin_y = max(mx, 0), max(my, 0)
            if self.on_moved:
                self.on_moved(args.margin_x, args.margin_y)

    signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl+C ends the process directly
    app = QApplication(sys.argv)
    app.setApplicationName("MeritHUD")
    # Linux: the window's app id must name the menu entry, or docks and Alt+Tab show a generic
    # icon ("python3") instead of MeritHUD's (Wayland app_id; X11 WM_CLASS via StartupWMClass)
    app.setDesktopFileName("merithud")
    refresh_menu_entry()
    app.setWindowIcon(draw_icon(64))
    shot = getattr(args, "screenshot", None)
    if mode in ("config", "launcher", "stats"):
        if mode == "config":
            win = make_config_window(Overlay, state)
            if getattr(args, "tab", None) is not None:  # documentation screenshots
                from PySide6.QtWidgets import QTabWidget
                win.findChild(QTabWidget).setCurrentIndex(args.tab)
        elif mode == "stats":
            win = make_stats_window(reader.folder)
        else:
            win = make_launcher_window(Overlay, reader, state)
        win.show()
        if shot:  # documentation screenshots
            QTimer.singleShot(1500, lambda: (win.grab().save(shot), QApplication.quit()))
        app.exec()
        return
    if hasattr(signal, "SIGTERM"):
        # --quit sends SIGTERM: save the session and clean up before leaving
        signal.signal(signal.SIGTERM, lambda *_: (write_session(state), sys.exit(0)))
    app.setQuitOnLastWindowClosed(False)  # hiding the panel must not end the program
    ov = Overlay()
    ov.tray = make_tray(ov, app, state) if args.tray else None
    if shot:  # documentation screenshots: the panel with its transparency
        QTimer.singleShot(1500, lambda: (ov.tick(), ov.grab().save(shot), QApplication.quit()))
    ov.running = game_running() if args.wait else True
    ov._apply_visibility()
    if args.wait and not ov.running:
        print("waiting for Elite Dangerous… (Ctrl+C quits)", file=sys.stderr)
    app.exec()


def make_config_window(overlay_cls, state):
    """The settings window: sections, position, look, behaviour, journal folder."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox,
                                   QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                                   QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                                   QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
                                   QApplication)
    opt = CONFIG_OPTS  # the live options object the preview draws from

    class ConfigWindow(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle(tr("MeritHUD – Settings"))
            self.setMinimumWidth(700)
            self.setStyleSheet(STYLE)
            self.preview = overlay_cls(preview=True, on_moved=self._moved)
            self.preview.show()
            tabs = QTabWidget()
            tabs.addTab(self._sections_tab(), tr("Sections"))
            tabs.addTab(self._position_tab(), tr("Position && look"))
            tabs.addTab(self._behaviour_tab(), tr("Behaviour"))
            tabs.addTab(self._modes_tab(), tr("Modes"))
            tabs.addTab(self._web_tab(), tr("Browser view"))
            tabs.addTab(self._journal_tab(), tr("Journal"))
            save, cancel, reset = QPushButton(tr("Save")), QPushButton(tr("Cancel")), \
                QPushButton(tr("Defaults"))
            save.setDefault(True)
            save.clicked.connect(self._save)
            cancel.clicked.connect(self.close)
            reset.clicked.connect(self._defaults)
            buttons = QHBoxLayout()
            buttons.addWidget(reset)
            buttons.addStretch(1)
            buttons.addWidget(cancel)
            buttons.addWidget(save)
            root = QVBoxLayout(self)
            hint = QLabel(tr("The preview on your screen shows every chosen section with live data. "
                          "Drag it with the mouse to place it. Saved changes reach a running "
                          "overlay within a second."))
            hint.setWordWrap(True)
            hint.setObjectName("hint")
            root.addWidget(hint)
            root.addWidget(tabs)
            root.addLayout(buttons)
            self._load()

        # -- tabs
        def _sections_tab(self) -> QWidget:
            w = QWidget()
            self.list = QListWidget()
            self.list.setWordWrap(True)
            self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.list.setDragDropMode(QAbstractItemView.InternalMove)
            self.list.itemChanged.connect(self._sections_changed)
            self.list.model().rowsMoved.connect(self._sections_changed)
            up, down = QPushButton(tr("▲ Up")), QPushButton(tr("▼ Down"))
            up.clicked.connect(lambda: self._move_item(-1))
            down.clicked.connect(lambda: self._move_item(1))
            side = QVBoxLayout()
            side.addWidget(up)
            side.addWidget(down)
            side.addStretch(1)
            row = QHBoxLayout()
            row.addWidget(self.list, 1)
            row.addLayout(side)
            lay = QVBoxLayout(w)
            lay.addWidget(QLabel(tr("Tick the sections to show; drag them (or use the buttons) "
                                 "to change the order.")))
            lay.addLayout(row)
            return w

        def _position_tab(self) -> QWidget:
            w = QWidget()
            f = QFormLayout(w)
            self.corner = QComboBox()
            for c in CORNERS:
                self.corner.addItem(tr(c.replace("-", " ").capitalize()), c)
            self.screen_box = QComboBox()
            self.screen_box.addItem(tr("Primary screen"), None)
            for i, scr in enumerate(QApplication.screens()):
                g = scr.geometry()
                self.screen_box.addItem(f"{i}: {scr.name()} ({g.width()}×{g.height()})", i)
            self.mx, self.my = QSpinBox(), QSpinBox()
            for sb in (self.mx, self.my):
                sb.setRange(0, 10000)
                sb.setSuffix(" px")
            self.scale = QDoubleSpinBox()
            self.scale.setRange(0.5, 3.0)
            self.scale.setSingleStep(0.1)
            self.bg = self._slider(0, 100)
            self.alpha = self._slider(20, 100)
            f.addRow(tr("Corner"), self.corner)
            f.addRow(tr("Screen"), self.screen_box)
            f.addRow(tr("Distance from the side"), self.mx)
            f.addRow(tr("Distance from top/bottom"), self.my)
            f.addRow(tr("Size"), self.scale)
            f.addRow(tr("Background opacity"), self.bg)
            f.addRow(tr("Overall opacity"), self.alpha)
            for wd in (self.corner, self.screen_box):
                wd.currentIndexChanged.connect(self._position_changed)
            for wd in (self.mx, self.my, self.scale, self.bg, self.alpha):
                wd.valueChanged.connect(self._position_changed)
            return w

        def _modes_tab(self) -> QWidget:
            w = QWidget()
            f = QFormLayout(w)
            self.mode = QComboBox()
            for key, name in MODE_NAMES.items():
                self.mode.addItem(tr(name), key)
            self.mode_key = QLineEdit()
            self.mode_key.setPlaceholderText(tr("e.g. ctrl+shift+m (empty = off)"))
            self.online = QCheckBox(tr("Look up prices online (Spansh)"))
            self.maxly = QSpinBox()
            self.maxly.setRange(5, 200)
            self.maxly.setSuffix(" ly")
            f.addRow(tr("Mode"), self.mode)
            f.addRow("", QLabel(tr(
                "My sections: the sections ticked under Sections. Powerplay, Architect, Trading "
                "and Mining show a fixed set for that activity, even when auto-hide would hide "
                "them.")))
            f.addRow(tr("Next mode key"), self.mode_key)
            f.addRow("", self.online)
            f.addRow(tr("Search radius"), self.maxly)
            hint = QLabel(tr(
                "Online prices show the nearest station that sells what a construction site "
                "still needs, and the best station nearby to sell your cargo. MeritHUD then "
                "sends your current system and the commodity to spansh.co.uk (market data "
                "collected from players), and loads commodity names from GitHub once."))
            hint.setWordWrap(True)
            hint.setObjectName("hint")
            f.addRow("", hint)
            for lab in w.findChildren(QLabel):
                lab.setWordWrap(True)
            self.mode.currentIndexChanged.connect(self._collect)
            self.online.toggled.connect(self._collect)
            self.maxly.valueChanged.connect(self._collect)
            self.mode_key.textChanged.connect(self._collect)
            return w

        def _web_tab(self) -> QWidget:
            w = QWidget()
            f = QFormLayout(w)
            self.web_cb = QCheckBox(tr("Show the HUD as a web page"))
            self.web_port = QSpinBox()
            self.web_port.setRange(1024, 65535)
            self.web_port.setGroupSeparatorShown(False)
            self.web_lan = QCheckBox(tr("Also for other devices in the network (phone, tablet)"))
            self.window_cb = QCheckBox(tr("Overlay window on the desktop"))
            self.ingame_cb = QCheckBox(tr("Feed the in-game overlay (ReShade add-on)"))
            self.web_url = QLabel()
            self.web_url.setTextInteractionFlags(Qt.TextSelectableByMouse)
            f.addRow("", self.web_cb)
            f.addRow(tr("Port"), self.web_port)
            f.addRow("", self.web_lan)
            f.addRow(tr("Address"), self.web_url)
            f.addRow("", self.window_cb)
            f.addRow("", self.ingame_cb)
            ingame_hint = QLabel(tr(
                "The in-game overlay draws the HUD inside the game, also in exclusive "
                "fullscreen. Set it up with one click in the launcher (\"In game\"). While it "
                "draws, the desktop window hides by itself."))
            ingame_hint.setWordWrap(True)
            ingame_hint.setObjectName("hint")
            f.addRow("", ingame_hint)
            hint = QLabel(tr(
                "For exclusive fullscreen, where no window can draw over the game: start the "
                "HUD, then in the game press Shift+Tab (Steam overlay), open the web browser, "
                "enter the address above and pin the window (pin icon, opacity slider). It then "
                "stays visible while you play. Or open the address on a phone or tablet: tick "
                "the network option, and allow MeritHUD in the Windows firewall when asked. "
                "Without the overlay window nothing is drawn over the desktop."))
            hint.setWordWrap(True)
            hint.setObjectName("hint")
            f.addRow("", hint)
            self.web_cb.toggled.connect(self._collect)
            self.web_port.valueChanged.connect(self._collect)
            self.web_lan.toggled.connect(self._collect)
            self.window_cb.toggled.connect(self._collect)
            self.ingame_cb.toggled.connect(self._collect)
            return w

        def _behaviour_tab(self) -> QWidget:
            w = QWidget()
            f = QFormLayout(w)
            self.hotkey = QLineEdit()
            self.hotkey.setPlaceholderText(tr("e.g. ctrl+shift+h, F9, pause (empty = off)"))
            self.wait = QCheckBox(tr("Stay hidden until Elite is running"))
            self.auto = QCheckBox(tr("Show combat / materials / fighter only when they matter"))
            self.sound = QCheckBox(tr("Sound alerts"))
            self.volume = self._slider(0, 100)
            test = QPushButton(tr("Test"))
            test.clicked.connect(lambda: (self._collect(), self.preview.play("rank", True)))
            vol = QHBoxLayout()
            vol.addWidget(self.volume, 1)
            vol.addWidget(test)
            self.bounty = QDoubleSpinBox()
            self.bounty.setRange(0, 100000)
            self.bounty.setSuffix(" M CR")
            self.goal_kind = QComboBox()
            self.goal_kind.addItems([tr("No goal"), tr("Total merits"), tr("Merits this week")])
            self.goal_val = QSpinBox()
            self.goal_val.setRange(0, 100_000_000)
            self.goal_val.setSingleStep(1000)
            self.goal_val.setGroupSeparatorShown(True)
            goal = QHBoxLayout()
            goal.addWidget(self.goal_kind)
            goal.addWidget(self.goal_val, 1)
            self.tick = QSpinBox()
            self.tick.setRange(0, 23)
            self.tick.setSuffix(tr(":00 UTC (Thursday)"))
            self.lang = QComboBox()
            for code, name in (("auto", tr("System language")), ("en", "English"),
                               ("de", "Deutsch")):
                self.lang.addItem(name, code)
            self.tray_cb = QCheckBox(tr("Tray icon while the HUD runs"))
            self.upd_cb = QCheckBox(tr("Check GitHub for new versions (in the launcher)"))
            f.addRow(tr("Show/hide key"), self.hotkey)
            f.addRow("", QLabel(tr("A new key applies when the overlay is started again.")))
            f.addRow("", self.wait)
            f.addRow("", self.auto)
            f.addRow("", self.sound)
            f.addRow(tr("Volume"), vol)
            f.addRow(tr("Bounty warning above"), self.bounty)
            f.addRow(tr("Merit goal") + (f"\nCMDR {state.commander}" if state.commander else ""),
                     goal)
            f.addRow(tr("Weekly tick"), self.tick)
            f.addRow("", self.tray_cb)
            f.addRow("", self.upd_cb)
            f.addRow(tr("Language"), self.lang)
            f.addRow("", QLabel(tr("Language, tray icon: apply when MeritHUD is started again.")))
            self.lang.currentIndexChanged.connect(self._collect)
            for wd in (self.wait, self.auto, self.sound, self.tray_cb, self.upd_cb):
                wd.toggled.connect(self._collect)
            for wd in (self.volume, self.bounty, self.goal_val, self.tick):
                wd.valueChanged.connect(self._collect)
            self.goal_kind.currentIndexChanged.connect(self._collect)
            self.hotkey.textChanged.connect(self._collect)
            return w

        def _journal_tab(self) -> QWidget:
            w = QWidget()
            lay = QVBoxLayout(w)
            self.jdir = QLineEdit()
            self.jdir.setPlaceholderText(tr("empty = detect automatically"))
            browse, detect = QPushButton(tr("Browse…")), QPushButton(tr("Detect"))
            browse.clicked.connect(self._browse)
            detect.clicked.connect(lambda: self.jdir.setText(""))
            row = QHBoxLayout()
            row.addWidget(self.jdir, 1)
            row.addWidget(browse)
            row.addWidget(detect)
            self.jinfo = QLabel()
            self.jinfo.setWordWrap(True)
            self.jdir.textChanged.connect(self._journal_changed)
            lay.addWidget(QLabel(tr("Folder with the Journal.*.log files:")))
            lay.addLayout(row)
            lay.addWidget(self.jinfo)
            lay.addWidget(QLabel(tr("A changed folder applies when the overlay is started again.")))
            lay.addStretch(1)
            return w

        @staticmethod
        def _slider(lo: int, hi: int) -> QSlider:
            sl = QSlider(Qt.Horizontal)
            sl.setRange(lo, hi)
            return sl

        # -- load / collect
        def _load(self) -> None:
            self.loading = True
            self.list.clear()
            order = list(opt.sections) + [n for n in SECTIONS if n not in opt.sections]
            for name in order:
                it = QListWidgetItem(f"{name}  –  {tr(SECTION_HELP[name])}")
                it.setData(Qt.UserRole, name)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsDragEnabled)
                it.setCheckState(Qt.Checked if name in opt.sections else Qt.Unchecked)
                self.list.addItem(it)
            self.corner.setCurrentIndex(CORNERS.index(opt.corner))
            idx = self.screen_box.findData(opt.screen)
            self.screen_box.setCurrentIndex(max(idx, 0))
            self.mx.setValue(opt.margin_x)
            self.my.setValue(opt.margin_y)
            self.scale.setValue(opt.scale)
            self.bg.setValue(int(opt.bg_alpha * 100))
            self.alpha.setValue(int(opt.alpha * 100))
            self.hotkey.setText(opt.hotkey or "")
            self.wait.setChecked(bool(opt.wait))
            self.auto.setChecked(bool(opt.auto_hide))
            self.sound.setChecked(bool(opt.sound))
            self.volume.setValue(int(opt.volume * 100))
            self.bounty.setValue(float(opt.bounty_limit))
            self.tray_cb.setChecked(bool(opt.tray))
            self.upd_cb.setChecked(bool(opt.check_updates))
            self.lang.setCurrentIndex(max(self.lang.findData(opt.language), 0))
            g = goal_for(opt, state).replace(",", "")
            kind = 2 if g.startswith("week:") else (1 if g else 0)
            self.goal_kind.setCurrentIndex(kind)
            try:
                self.goal_val.setValue(int(g.split(":")[-1]) if g else 0)
            except ValueError:
                self.goal_val.setValue(0)
            self.tick.setValue(int(opt.tick_hour))
            self.jdir.setText(opt.journal_dir or "")
            self.mode.setCurrentIndex(max(self.mode.findData(opt.mode), 0))
            self.mode_key.setText(opt.mode_hotkey or "")
            self.online.setChecked(bool(opt.online))
            self.maxly.setValue(int(opt.max_distance))
            self.web_cb.setChecked(bool(opt.web))
            self.web_port.setValue(int(opt.web_port))
            self.web_lan.setChecked(bool(opt.web_lan))
            self.window_cb.setChecked(bool(opt.window))
            self.ingame_cb.setChecked(bool(opt.ingame))
            self.loading = False
            self._journal_changed()
            self._collect()

        def _collect(self, *_a) -> None:
            if getattr(self, "loading", False):
                return
            opt.sections = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                            if self.list.item(i).checkState() == Qt.Checked]
            opt.corner = self.corner.currentData()
            opt.screen = self.screen_box.currentData()
            opt.margin_x, opt.margin_y = self.mx.value(), self.my.value()
            opt.scale = round(self.scale.value(), 2)
            opt.bg_alpha = self.bg.value() / 100
            opt.alpha = self.alpha.value() / 100
            opt.hotkey = self.hotkey.text().strip()
            opt.wait = self.wait.isChecked()
            opt.auto_hide = self.auto.isChecked()
            opt.sound = self.sound.isChecked()
            opt.volume = self.volume.value() / 100
            opt.bounty_limit = self.bounty.value()
            kind, val = self.goal_kind.currentIndex(), self.goal_val.value()
            spec = "" if kind == 0 or not val else (f"week:{val}" if kind == 2 else str(val))
            if state.commander:  # a goal for this commander only
                opt.goals = {**(opt.goals or {}), state.commander: spec}
            else:
                opt.goal = spec
            opt.tray = self.tray_cb.isChecked()
            opt.check_updates = self.upd_cb.isChecked()
            opt.language = self.lang.currentData()
            self.goal_val.setEnabled(kind != 0)
            opt.tick_hour = self.tick.value()
            globals()["TICK_HOUR"] = opt.tick_hour
            opt.journal_dir = self.jdir.text().strip()
            opt.mode = self.mode.currentData() or "custom"
            opt.mode_hotkey = self.mode_key.text().strip()
            opt.online = self.online.isChecked()
            opt.max_distance = self.maxly.value()
            opt.web = self.web_cb.isChecked()
            opt.web_port = self.web_port.value()
            opt.web_lan = self.web_lan.isChecked()
            opt.window = self.window_cb.isChecked()
            opt.ingame = self.ingame_cb.isChecked()
            for wd in (self.web_port, self.web_lan):
                wd.setEnabled(opt.web)
            self.web_url.setText("\n".join(web_urls(opt)) if opt.web else "–")
            self.preview.refresh()

        _sections_changed = _collect
        _position_changed = _collect

        def _move_item(self, step: int) -> None:
            row = self.list.currentRow()
            new = row + step
            if row < 0 or not 0 <= new < self.list.count():
                return
            it = self.list.takeItem(row)
            self.list.insertItem(new, it)
            self.list.setCurrentRow(new)
            self._collect()

        def _moved(self, mx: int, my: int) -> None:
            self.loading = True
            self.mx.setValue(mx)
            self.my.setValue(my)
            self.loading = False

        def _browse(self) -> None:
            start = self.jdir.text() or str(default_journal_dir() or Path.home())
            d = QFileDialog.getExistingDirectory(self, tr("Journal folder"), start)
            if d:
                self.jdir.setText(d)

        def _journal_changed(self, *_a) -> None:
            txt = self.jdir.text().strip()
            folder = Path(txt) if txt else default_journal_dir()
            if not folder or not folder.is_dir():
                self.jinfo.setText("⚠ no journal folder found" if not txt
                                   else "⚠ this folder does not exist")
                return
            files = glob.glob(str(folder / "Journal.*.log"))
            newest = newest_journal(folder)
            when = datetime.fromtimestamp(newest).strftime("%Y-%m-%d %H:%M") if newest else "–"
            prefix = "Detected" if not txt else "Using"
            warn = "" if files else "  ⚠ no Journal files in it"
            self.jinfo.setText(f"{prefix}: {folder}\n{len(files)} journals, newest {when}{warn}")
            self._collect()

        def _defaults(self) -> None:
            apply_settings(opt, {})
            self._load()

        def _save(self) -> None:
            self._collect()
            cfg = load_config()
            cfg.update(settings_dict(opt))
            cfg.pop("margin_right", None)
            cfg.pop("margin_top", None)
            save_config(cfg)
            msg = tr("Saved to {path}").format(path=config_path())
            if hud_outdated():
                msg += "\n\n" + tr("The running HUD is an older version and does not know all "
                                    "settings: restart it (launcher → Restart HUD).")
            QMessageBox.information(self, "MeritHUD", msg)
            self.close()

        def closeEvent(self, e) -> None:
            self.preview.close()
            super().closeEvent(e)

    return ConfigWindow()


def make_tray(ov, app, state):
    """Tray icon of the running HUD: show/hide, settings, statistics, quit."""
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtGui import QDesktopServices, QIcon
    from PySide6.QtWidgets import QMenu, QSystemTrayIcon
    if not QSystemTrayIcon.isSystemTrayAvailable():
        return None  # e.g. GNOME without an AppIndicator extension
    tray = QSystemTrayIcon(QIcon(draw_icon(64)), app)
    menu = QMenu()
    menu.addAction(tr("Show / hide HUD")).triggered.connect(ov.toggle_req.set)
    menu.addAction(tr("Settings…")).triggered.connect(lambda: spawn_self("--config"))
    menu.addAction(tr("Statistics…")).triggered.connect(lambda: spawn_self("--stats"))
    web_act = menu.addAction(tr("Open browser view"))
    web_act.triggered.connect(lambda: QDesktopServices.openUrl(
        QUrl(f"http://localhost:{ov.web_cfg[0]}/")) if ov.web_cfg else None)
    modes = menu.addMenu(tr("Mode"))
    for key, name in MODE_NAMES.items():
        act = modes.addAction(tr(name))
        act.setCheckable(True)
        act.setData(key)
        act.setChecked(key == ov.args_mode())
        act.triggered.connect(lambda _c=False, k=key: ov.set_mode(k))
        ov.tray_mode_actions.append(act)
    menu.addSeparator()
    menu.addAction(tr("Quit HUD")).triggered.connect(app.quit)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: ov.toggle_req.set()
                           if reason == QSystemTrayIcon.Trigger else None)
    ov.tray_menu = menu  # keep a reference: the tray does not own its menu

    def tip() -> None:
        web_act.setVisible(ov.web.server is not None)
        st = state
        if st.merits is not None:
            r = rank_for_merits(st.merits)
            tray.setToolTip(f"MeritHUD · {tr('Rank')} {r} · {fmt(rank_threshold(r + 1) - st.merits)} "
                            f"{tr('to go')} · {fmt_cr(st.unpaid())} CR {tr('unpaid')}")
    timer = QTimer(tray)
    timer.timeout.connect(tip)
    timer.start(5000)
    tip()
    tray.show()
    return tray


def make_stats_window(folder: Path):
    """Statistics from the whole journal history: per day, per week, per session."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QPainter
    from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                                   QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)
    data = journal_stats(folder)

    class BarChart(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.setMinimumHeight(200)
            self.items: list[tuple[str, float]] = []

        def set_items(self, items: list[tuple[str, float]]) -> None:
            self.items = items
            self.update()

        def paintEvent(self, _e) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            w, h = self.width(), self.height()
            p.fillRect(self.rect(), QColor("#161616"))
            if not self.items:
                return
            peak = max(v for _, v in self.items) or 1
            n = len(self.items)
            bw = (w - 20) / n
            base = h - 22
            for i, (label, v) in enumerate(self.items):
                x = 10 + i * bw
                bh = (base - 18) * v / peak
                p.fillRect(QRectF(x + 1, base - bh, max(bw - 2, 1), bh),
                           QColor("#ffb347") if i == n - 1 else QColor("#ff8c00"))
                p.setPen(QColor("#d07400"))
                if n <= 31 or i % max(n // 15, 1) == 0:
                    p.drawText(QRectF(x - 10, base + 3, bw + 20, 16), Qt.AlignHCenter, label)
                if v and bw > 28:
                    p.setPen(QColor("#f0d8b8"))
                    p.drawText(QRectF(x - 10, base - bh - 16, bw + 20, 14), Qt.AlignHCenter,
                               fmt_cr(int(v)) if v >= 10000 else fmt(v))
            p.end()

    class StatsWindow(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle(tr("MeritHUD – Statistics"))
            self.setStyleSheet(STYLE)
            self.resize(760, 820)
            self.cmdr = QComboBox()
            cmdrs = sorted(data, key=lambda c: -sum(d["merits"] for d in data[c]["days"].values()))
            for c in cmdrs:
                self.cmdr.addItem(f"CMDR {c}", c)
            self.period = QComboBox()
            for days in (14, 30, 90, 365):
                self.period.addItem(tr("Last {n} days").format(n=days), days)
            self.metric_box = QComboBox()
            for key, label in (("merits", "Merits"), ("kills", "Kills"),
                               ("credits", "Credits"), ("minutes", "Hours played"),
                               ("delivered", "Tonnes delivered"), ("trade", "Trade profit"),
                               ("mined", "Tonnes mined")):
                self.metric_box.addItem(tr(label), key)
            top = QHBoxLayout()
            top.addWidget(self.cmdr)
            top.addWidget(self.period)
            top.addWidget(self.metric_box)
            top.addStretch(1)
            self.cards = QGridLayout()
            self.card_labels = []
            for i in range(6):
                val, cap = QLabel(), QLabel()
                val.setObjectName("cardval")
                cap.setObjectName("hint")
                self.cards.addWidget(val, (i // 3) * 2, i % 3)
                self.cards.addWidget(cap, (i // 3) * 2 + 1, i % 3)
                self.card_labels.append((val, cap))
            self.chart = BarChart()
            self.act_table = QTableWidget(0, 4)
            self.act_table.setHorizontalHeaderLabels([tr(x) for x in (
                "Activity", "Merits", "Share", "≈ Merits / h")])
            self.act_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            self.act_table.verticalHeader().setVisible(False)
            self.act_table.setEditTriggers(QTableWidget.NoEditTriggers)
            self.act_table.setMaximumHeight(170)
            self.table = QTableWidget(0, 8)
            self.table.setHorizontalHeaderLabels([tr(x) for x in (
                "Session", "Duration", "Merits", "Kills", "Credits", "Merits / h", "Delivered",
                "Trade")])
            self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            self.table.verticalHeader().setVisible(False)
            self.table.setEditTriggers(QTableWidget.NoEditTriggers)
            lay = QVBoxLayout(self)
            lay.addLayout(top)
            lay.addLayout(self.cards)
            lay.addWidget(self.chart, 1)
            act_head = QLabel(tr("Merits by activity in this period"))
            act_head.setToolTip(tr("The activity is the game event right before each merit "
                                   "gain; merits per hour count the time since the previous "
                                   "gain (breaks over 30 min count 5 min)."))
            lay.addWidget(act_head)
            lay.addWidget(self.act_table)
            lay.addWidget(QLabel(tr("Recent sessions")))
            lay.addWidget(self.table, 1)
            for cb in (self.cmdr, self.period, self.metric_box):
                cb.currentIndexChanged.connect(self.refresh)
            if not data:
                lay.insertWidget(1, QLabel(tr("No journal data found.")))
            self.refresh()

        def refresh(self, *_a) -> None:
            c = data.get(self.cmdr.currentData())
            if not c:
                return
            days, key = self.period.currentData(), self.metric_box.currentData()
            today = datetime.now().date()
            items = []
            for i in range(days - 1, -1, -1):
                d = (today - timedelta(days=i))
                v = c["days"].get(d.strftime("%Y-%m-%d"), {}).get(key, 0)
                items.append((d.strftime("%d.%m") if days <= 31 else d.strftime("%d.%m"),
                              v / 60 if key == "minutes" else v))
            self.chart.set_items(items)
            # cards
            tick = last_tick()
            def merits_between(a: float, b: float) -> int:
                return sum(sv["merits"] for sv in c["sessions"] if a <= sv["start"] < b)
            start = datetime.combine(today - timedelta(days=days - 1), datetime.min.time())
            sel = [v for k, v in c["days"].items()
                   if datetime.strptime(k, "%Y-%m-%d") >= start]
            merits = sum(v["merits"] for v in sel)
            hours = sum(v["minutes"] for v in sel) / 60
            best = max(c["days"].items(), key=lambda kv: kv[1]["merits"], default=None)
            cards = [
                (fmt(merits_between(tick, time.time() + 1)), tr("Merits this Powerplay week")),
                (fmt(merits_between(tick - 7 * 86400, tick)), tr("Merits last week")),
                (fmt(merits / hours) if hours else "–", tr("Merits per hour played")),
                (fmt(sum(v["kills"] for v in sel)), tr("Kills in this period")),
                (fmt_cr(sum(v["credits"] for v in sel)) + " CR", tr("Credits earned")),
                ((f"{fmt(best[1]['merits'])}  ({best[0]})" if best else "–"), tr("Best day")),
            ]
            for (val, cap), (v, label) in zip(self.card_labels, cards):
                val.setText(v)
                cap.setText(label)
            acts: dict[str, list] = {}
            for v in sel:
                for a, (m, secs) in v.get("act", {}).items():
                    x = acts.setdefault(a, [0, 0.0])
                    x[0] += m
                    x[1] += secs
            total = sum(x[0] for x in acts.values()) or 1
            rows = sorted(acts.items(), key=lambda kv: -kv[1][0])
            self.act_table.setRowCount(len(rows))
            for r, (a, (m, secs)) in enumerate(rows):
                vals = [tr(ACTIVITY_NAMES.get(a, a)), fmt(m), f"{m * 100 / total:.0f}%",
                        fmt(m * 3600 / secs) if secs >= 600 else "–"]
                for col, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if col:
                        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    self.act_table.setItem(r, col, it)
            # sessions table, newest first
            sess = [x for x in reversed(c["sessions"]) if x["end"] - x["start"] > 60][:50]
            self.table.setRowCount(len(sess))
            for r, x in enumerate(sess):
                mins = (x["end"] - x["start"]) / 60
                row = [datetime.fromtimestamp(x["start"]).strftime("%Y-%m-%d %H:%M"),
                       f"{int(mins // 60)}h{int(mins % 60):02d}", fmt(x["merits"]), str(x["kills"]),
                       fmt_cr(x["credits"]), fmt(x["merits"] / (mins / 60)) if mins > 5 else "–",
                       f"{fmt(x['delivered'])} t" if x["delivered"] else "–",
                       fmt_cr(x["trade"]) if x["trade"] else "–"]
                for col, v in enumerate(row):
                    it = QTableWidgetItem(v)
                    if col:
                        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    self.table.setItem(r, col, it)

    return StatsWindow()


def make_launcher_window(overlay_cls, reader, state):
    """The start window: status, start/stop the HUD, settings, shortcuts."""
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout,
                                   QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget)

    class LauncherWindow(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle(tr("MeritHUD"))
            self.setStyleSheet(STYLE)
            self.settings = None
            logo = QLabel()
            logo.setPixmap(QPixmap(draw_icon(72)))
            title = QLabel("MeritHUD")
            title.setObjectName("title")
            sub = QLabel(tr("Powerplay and combat HUD overlay for Elite Dangerous"))
            sub.setObjectName("hint")
            head_text = QVBoxLayout()
            head_text.addWidget(title)
            head_text.addWidget(sub)
            head = QHBoxLayout()
            head.addWidget(logo)
            head.addLayout(head_text, 1)

            self.st_game, self.st_hud, self.st_journal = QLabel(), QLabel(), QLabel()
            self.st_journal.setWordWrap(True)
            self.st_hud.setWordWrap(True)
            grid = QGridLayout()
            self.st_cmdr = QLabel(f"CMDR {state.commander}" if state.commander else "–")
            self.mode_box = QComboBox()
            for key, name in MODE_NAMES.items():
                self.mode_box.addItem(tr(name), key)
            self.mode_box.setCurrentIndex(max(self.mode_box.findData(CONFIG_OPTS.mode), 0))
            self.mode_box.currentIndexChanged.connect(self._mode_changed)
            # how the HUD reaches the game: desktop window or in-game overlay
            self.st_ingame = QLabel()
            self.st_ingame.setWordWrap(True)
            self.btn_ingame = QPushButton()
            self.btn_ingame.clicked.connect(self._ingame_clicked)
            ingame_box = QVBoxLayout()
            ingame_box.setContentsMargins(0, 0, 0, 0)
            ingame_box.addWidget(self.st_ingame)
            ingame_row = QHBoxLayout()
            ingame_row.addWidget(self.btn_ingame)
            btn_diag = QPushButton(tr("Copy diagnostic info"))
            btn_diag.setToolTip(tr("Copies what MeritHUD sees (game folder, display mode, "
                                   "ReShade, HUD) to paste in a chat or bug report."))
            btn_diag.clicked.connect(self._copy_diagnostics)
            for b in (self.btn_ingame, btn_diag):  # wrapped labels must not squeeze them
                b.setMinimumHeight(b.sizeHint().height() + 6)
            ingame_row.addStretch(1)
            ingame_box.addLayout(ingame_row)
            diag_row = QHBoxLayout()
            diag_row.addWidget(btn_diag)
            diag_row.addStretch(1)
            ingame_box.addLayout(diag_row)
            self.ingame_action = ""
            self.ingame_job = None
            for row, (name, lab) in enumerate(((tr("Commander"), self.st_cmdr),
                                               ("Elite", self.st_game), ("HUD", self.st_hud),
                                               (tr("In game"), ingame_box),
                                               (tr("Journal"), self.st_journal),
                                               (tr("Mode"), self.mode_box))):
                key = QLabel(name)
                key.setObjectName("key")
                grid.addWidget(key, row, 0, Qt.AlignTop)
                if isinstance(lab, QVBoxLayout):
                    grid.addLayout(lab, row, 1)
                else:
                    grid.addWidget(lab, row, 1)
            grid.setColumnStretch(1, 1)

            self.btn_hud = QPushButton()
            self.btn_hud.setObjectName("big")
            self.btn_hud.clicked.connect(self._toggle_hud)
            btn_cfg = QPushButton(tr("⚙  Settings"))
            btn_cfg.clicked.connect(self._open_settings)
            btn_menu = QPushButton(tr("Add to Start menu") if sys.platform == "win32"
                                   else tr("Add to app menu"))
            btn_stats = QPushButton(tr("📊  Statistics"))
            btn_stats.clicked.connect(lambda: spawn_self("--stats"))
            btn_menu.clicked.connect(self._install)
            self.auto = QCheckBox(tr("Start the HUD when I log in (it waits for Elite)"))
            self.auto.setChecked(autostart_enabled())
            self.auto.toggled.connect(self._autostart)
            btn_quit = QPushButton(tr("Close"))
            btn_quit.clicked.connect(self.close)
            row = QHBoxLayout()
            row.addWidget(btn_cfg)
            row.addWidget(btn_stats)
            row.addWidget(btn_menu)
            bottom = QHBoxLayout()
            bottom.addWidget(QLabel(tr("Show/hide in game: {key}").format(
                key=CONFIG_OPTS.hotkey or tr("off")) + f"   ·   v{__version__}"))
            bottom.addStretch(1)
            bottom.addWidget(btn_quit)

            self.update_label = QLabel()
            self.update_label.setObjectName("update")
            self.update_label.setOpenExternalLinks(True)
            self.update_label.hide()
            lay = QVBoxLayout(self)
            lay.addLayout(head)
            lay.addWidget(self.update_label)
            lay.addSpacing(8)
            lay.addLayout(grid)
            lay.addSpacing(8)
            lay.addWidget(self.btn_hud)
            lay.addLayout(row)
            lay.addWidget(self.auto)
            lay.addLayout(bottom)
            self.setMinimumWidth(460)
            self._update()
            self._ingame_update()
            timer = QTimer(self)
            timer.timeout.connect(self._update)
            timer.start(2000)
            slow = QTimer(self)  # reads the game's files: not every two seconds
            slow.timeout.connect(self._ingame_update)
            slow.start(10000)
            self._release = None
            if CONFIG_OPTS.check_updates and not getattr(CONFIG_OPTS, "screenshot", None):
                import threading
                threading.Thread(target=self._check_release, daemon=True).start()

        def _fit_height(self) -> None:
            """Grow the window when wrapped status texts need more room (Qt does not count
            word-wrapped labels in a window's minimum size)."""
            lay = self.layout()
            need = lay.totalHeightForWidth(self.width()) if lay.hasHeightForWidth() else 0
            if need > self.height():
                self.resize(self.width(), need)

        def resizeEvent(self, e) -> None:
            super().resizeEvent(e)
            QTimer.singleShot(0, self._fit_height)

        def _check_release(self) -> None:
            self._release = latest_release() or ("", "")  # read by _update in the GUI thread

        def _update(self) -> None:
            game = game_running()
            self.st_game.setText(tr("● running") if game else
                                 tr("○ not running – the HUD appears when the game starts"))
            self.st_game.setProperty("ok", game)
            pid = running_instance()
            old = hud_outdated()
            if old:
                self.st_hud.setText(tr("● running, but an older version ({v}): restart it to get "
                                       "the new features and settings").format(
                    v=running_version() or tr("before 1.6.1")))
            else:
                self.st_hud.setText(tr("● running") if pid else tr("○ stopped"))
            self.btn_hud.setText(tr("↻  Restart HUD") if old else
                                 tr("■  Stop HUD") if pid else tr("▶  Start HUD"))
            QTimer.singleShot(0, self._fit_height)
            folder = reader.folder
            n = len(glob.glob(str(folder / "Journal.*.log")))
            self.st_journal.setText(f"{folder}\n" + tr("{n} journal files").format(n=n) if n else
                                    tr("⚠ not found – choose it in Settings → Journal"))
            for lab in (self.st_game, self.st_hud):
                lab.style().unpolish(lab)
                lab.style().polish(lab)
            rel = getattr(self, "_release", None)
            if rel and rel[0] and version_tuple(rel[0]) > version_tuple(__version__) \
                    and self.update_label.isHidden():
                self.update_label.setText(
                    tr("⬆ Version {v} is available.").format(v=rel[0]) +
                    f' <a href="{rel[1]}" style="color:#121212">{tr("Download")}</a>')
                self.update_label.show()
                self.adjustSize()

        # -- in-game overlay (exclusive fullscreen)
        def _ingame_update(self) -> None:
            if self.ingame_job is not None:
                return
            folder = game_dir(CONFIG_OPTS)
            mode = game_display_mode(reader.folder)
            mods = other_graphics_mods(folder) if folder else []
            extra = ("\n" + tr("{mods} found: works alongside.").format(mods=", ".join(mods))
                     if mods else "")
            self.btn_ingame.setEnabled(True)
            self.btn_ingame.setObjectName("")
            if not folder:
                text, self.ingame_action = tr("Game folder not found."), "choose"
                button = tr("Choose game folder…")
            elif ingame_installed(folder) and ingame_outdated(folder):
                text = tr("The in-game overlay in the game folder is from an older MeritHUD.")
                self.ingame_action, button = "install", tr("Update in-game overlay")
                self.btn_ingame.setObjectName("big")
            elif ingame_installed(folder):
                text = tr("✓ In-game overlay installed: the HUD shows in every display mode.")
                self.ingame_action, button = "remove", tr("Remove in-game overlay")
            elif reshade_kind(folder) == "other":
                text = tr("Another mod uses dxgi.dll, so the in-game overlay cannot be added. "
                          "In exclusive fullscreen use the browser view (Settings → Browser view).")
                self.ingame_action, button = "", tr("Set up in-game overlay")
                self.btn_ingame.setEnabled(False)
            elif mode == "fullscreen":
                text = tr("⚠ Elite runs in exclusive fullscreen: no window can show over it. "
                          "One click sets up the in-game overlay.")
                self.ingame_action, button = "install", tr("Set up in-game overlay")
                self.btn_ingame.setObjectName("big")
            else:
                text = (tr("✓ Elite runs borderless: the HUD shows as it is.") if mode
                        else tr("Borderless works as it is. For exclusive fullscreen set up the "
                                "in-game overlay."))
                self.ingame_action, button = "install", tr("Set up for fullscreen")
            self.st_ingame.setText(text + extra)
            QTimer.singleShot(0, self._fit_height)
            self.btn_ingame.setText(button)
            self.btn_ingame.style().unpolish(self.btn_ingame)
            self.btn_ingame.style().polish(self.btn_ingame)

        def _copy_diagnostics(self) -> None:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(diagnostics(CONFIG_OPTS, reader.folder))
            QMessageBox.information(self, "MeritHUD", tr(
                "Copied. Paste it (Ctrl+V) into a chat or a bug report. It contains your game "
                "folder path and the end of ReShade.log, nothing else."))

        def _ingame_clicked(self) -> None:
            if self.ingame_action == "choose":
                exe, _f = QFileDialog.getOpenFileName(
                    self, tr("Where is EliteDangerous64.exe?"), str(Path.home()),
                    f"{GAME_EXE} ({GAME_EXE})")
                if exe:
                    cfg = load_config()
                    cfg["game_dir"] = CONFIG_OPTS.game_dir = str(Path(exe).parent)
                    save_config(cfg)
                self._ingame_update()
                return
            folder = game_dir(CONFIG_OPTS)
            if not folder or not self.ingame_action:
                return
            remove = self.ingame_action == "remove"
            if remove:
                msg = tr("Remove ReShade and the MeritHUD add-on from the game folder?\n\n"
                         "{folder}").format(folder=folder)
            else:
                need = reshade_kind(folder) != "addon"
                msg = tr("MeritHUD will put the in-game overlay into the game folder:\n\n"
                         "{folder}\n\n").format(folder=folder)
                if need:
                    msg += tr("It downloads ReShade {v} from reshade.me (a free, widely used "
                              "graphics add-on host; no effects are turned on) and adds the "
                              "MeritHUD add-on.").format(v=RESHADE_VERSION)
                else:
                    msg += tr("ReShade is already there; only the MeritHUD add-on is added.")
                msg += "\n\n" + tr("Elite then shows the HUD inside the game, in every display "
                                    "mode. You can remove it here at any time.")
                if sys.platform == "win32":
                    msg += " " + tr("Windows may ask for admin rights.")
            if QMessageBox.question(self, "MeritHUD", msg) != QMessageBox.Yes:
                return
            import threading
            self.btn_ingame.setEnabled(False)
            self.btn_ingame.setText(tr("Please wait…"))
            self.ingame_job: list = [None]  # [result] once the worker thread is done
            job = self.ingame_job
            threading.Thread(target=lambda: job.__setitem__(0, setup_ingame(folder, remove)),
                             daemon=True).start()
            timer = QTimer(self)

            def poll() -> None:
                if job[0] is None:
                    return
                timer.stop()
                ok, text = job[0]
                self.ingame_job = None
                if ok and not remove:
                    cfg = load_config()  # the HUD must feed the add-on
                    cfg["ingame"] = CONFIG_OPTS.ingame = True
                    save_config(cfg)
                    text += "\n\n" + (tr("Start the HUD and (re)start Elite: the HUD then appears "
                                          "inside the game.") if sys.platform == "win32"
                                       else proton_hint())
                (QMessageBox.information if ok else QMessageBox.warning)(self, "MeritHUD", text)
                self._ingame_update()
            timer.timeout.connect(poll)
            timer.start(200)

        def _toggle_hud(self) -> None:
            if hud_outdated():  # restart: stop the old one, start this version when it is gone
                stop_hud_process()
                self.btn_hud.setEnabled(False)
                deadline = time.time() + 10
                timer = QTimer(self)

                def again() -> None:
                    if running_instance() and time.time() < deadline:
                        return
                    timer.stop()
                    start_hud_process()
                    self.btn_hud.setEnabled(True)
                    QTimer.singleShot(1200, self._update)
                timer.timeout.connect(again)
                timer.start(300)
                return
            if running_instance():
                stop_hud_process()
            else:
                start_hud_process()
            QTimer.singleShot(1200, self._update)

        def _open_settings(self) -> None:
            if self.settings is None or not self.settings.isVisible():
                self.settings = make_config_window(overlay_cls, state)
            self.settings.show()
            self.settings.raise_()

        def _install(self) -> None:
            install_launcher(False)
            QMessageBox.information(self, "MeritHUD", tr("MeritHUD is now in your Start menu.")
                                    if sys.platform == "win32" else
                                    tr("MeritHUD is now in your app menu."))


        def _mode_changed(self, _i: int) -> None:
            cfg = load_config()
            cfg["mode"] = self.mode_box.currentData()
            save_config(cfg)  # a running HUD picks it up within a second

        def _autostart(self, on: bool) -> None:
            set_autostart(on)

    return LauncherWindow()


STYLE = """
QWidget { background: #121212; color: #f0d8b8; font-size: 13px; }
QTabWidget::pane { border: 1px solid #6b3c00; }
QTabBar::tab { background: #1c1c1c; color: #d07400; padding: 6px 14px; border: 1px solid #3a2200; }
QTabBar::tab:selected { background: #2a1a00; color: #ffb347; }
QLabel#hint { color: #d07400; }
QLabel#title { color: #ff8c00; font-size: 24px; font-weight: bold; letter-spacing: 2px; }
QLabel#key { color: #d07400; font-weight: bold; padding-right: 10px; }
QLabel[ok="true"] { color: #3fd14b; }
QLabel#update { color: #121212; background: #3fd14b; padding: 6px; font-weight: bold; }
QLabel#cardval { color: #ff8c00; font-size: 20px; font-weight: bold; }
QTableWidget { background: #1c1c1c; gridline-color: #3a2200; }
QHeaderView::section { background: #2a1a00; color: #ffb347; border: 0; padding: 4px; }
QPushButton#big { font-size: 16px; font-weight: bold; padding: 10px; background: #ff8c00;
    color: #121212; }
QPushButton#big:hover { background: #ffb347; }
QPushButton { background: #2a1a00; color: #ffb347; border: 1px solid #ff8c00; padding: 5px 14px; }
QPushButton:hover { background: #3d2600; }
QPushButton:default { background: #ff8c00; color: #121212; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget {
    background: #1c1c1c; border: 1px solid #6b3c00; padding: 3px; selection-background-color: #ff8c00;
    selection-color: #121212; }
QListWidget::item { padding: 4px; }
QSlider::groove:horizontal { height: 6px; background: #3a2200; }
QSlider::handle:horizontal { background: #ff8c00; width: 14px; margin: -5px 0; }
QCheckBox::indicator, QListWidget::indicator {
    width: 14px; height: 14px; border: 1px solid #ff8c00; background: #1c1c1c; }
QCheckBox::indicator:checked, QListWidget::indicator:checked { background: #ff8c00; }
"""
CONFIG_OPTS = argparse.Namespace()


def main() -> None:
    # A windowed build (PyInstaller --windowed, pythonw) has no console: print() would fail.
    for stream in ("stdout", "stderr"):
        if getattr(sys, stream) is None:
            setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))
    ap = argparse.ArgumentParser(
        prog="merithud",
        description="MeritHUD, a Powerplay and combat HUD overlay for Elite Dangerous. Options marked (saved) are "
                    "remembered; --config opens a settings window for all of them. Without "
                    "--hud, --config or another action it opens the launcher window.")
    ap.add_argument("--version", action="version", version=f"MeritHUD {__version__}")
    ap.add_argument("--hud", action="store_true",
                    help="start the HUD overlay directly (without the launcher window)")
    ap.add_argument("--stats", action="store_true", help="open the statistics window")
    ap.add_argument("--tab", type=int, help=argparse.SUPPRESS)
    ap.add_argument("--config", "--move", action="store_true", dest="config",
                    help="open the settings window with a live, draggable preview")
    ap.add_argument("--journal-dir", help="journal folder; '' = detect automatically (saved)")
    ap.add_argument("--sections", help="comma-separated sections in display order, e.g. "
                    f"rank,system,combat (available: {','.join(SECTIONS)}) (saved)")
    ap.add_argument("--list-sections", action="store_true", help="list the sections and exit")
    ap.add_argument("--bg-alpha", type=float, help="background opacity 0.0–1.0 (saved)")
    ap.add_argument("--alpha", type=float, help="opacity of the whole overlay 0.2–1.0 (saved)")
    ap.add_argument("--scale", type=float, help="size factor 0.5–3, e.g. 1.5 for 4K (saved)")
    ap.add_argument("--corner", choices=CORNERS, help="screen corner (saved)")
    ap.add_argument("--screen", type=int, help="monitor index, 0 = first (saved)")
    ap.add_argument("--margin-x", "--margin-right", type=int, dest="margin_x",
                    help="pixels from the left/right screen edge (saved)")
    ap.add_argument("--margin-y", "--margin-top", type=int, dest="margin_y",
                    help="pixels from the top/bottom screen edge (saved)")
    ap.add_argument("--hotkey", help="global show/hide key, e.g. ctrl+shift+h, F9, pause; "
                                     "'' disables it (saved)")
    bo = argparse.BooleanOptionalAction
    ap.add_argument("--auto-hide", action=bo,
                    help="show combat/materials/fighter only when they matter (saved)")
    ap.add_argument("--wait", action=bo, help="stay hidden until Elite is running (saved)")
    ap.add_argument("--sound", action=bo, help="sound alerts (saved)")
    ap.add_argument("--volume", type=float, help="alert volume 0.0–1.0 (saved)")
    ap.add_argument("--bounty-limit", type=float,
                    help="unpaid bounties in million CR that turn red + beep (saved)")
    ap.add_argument("--goal", help="merit goal: 167000 (total) or week:20000 (this week); "
                                   "'' clears it (saved)")
    ap.add_argument("--tick-hour", type=int, help="UTC hour of the Thursday tick (saved)")
    ap.add_argument("--tray", action=bo, help="tray icon while the HUD runs (saved)")
    ap.add_argument("--mode", choices=list(MODES),
                    help="custom (your sections), powerplay, architect, trading, mining (saved)")
    ap.add_argument("--mode-hotkey", help="key that switches to the next mode (saved)")
    ap.add_argument("--online", action=bo,
                    help="look up buy/sell stations on spansh.co.uk (saved; off by default)")
    ap.add_argument("--max-distance", type=int, help="search radius in ly for --online (saved)")
    ap.add_argument("--web", action=bo,
                    help="browser view: serve the HUD as a web page, e.g. for the Steam "
                         "overlay in exclusive fullscreen or a phone (saved)")
    ap.add_argument("--web-port", type=int, help="port of the browser view, default 8765 (saved)")
    ap.add_argument("--web-lan", action=bo,
                    help="browser view for other devices in the network too (saved)")
    ap.add_argument("--window", action=bo,
                    help="the overlay window on the desktop; --no-window with --web shows "
                         "the HUD only in the browser (saved)")
    ap.add_argument("--ingame", action=bo,
                    help="feed the in-game overlay (ReShade add-on merithud.addon64), which "
                         "also works in exclusive fullscreen (saved)")
    ap.add_argument("--game-dir", help="folder with EliteDangerous64.exe; '' = find it (saved)")
    ap.add_argument("--setup-ingame", nargs="?", const="", metavar="DIR",
                    help="install the in-game overlay (ReShade + add-on) into the game folder")
    ap.add_argument("--remove-ingame", nargs="?", const="", metavar="DIR",
                    help="remove the in-game overlay from the game folder")
    ap.add_argument("--overlay-status", action="store_true",
                    help="print the display mode, game folder and in-game overlay state")
    ap.add_argument("--diagnose", action="store_true",
                    help="print everything needed to find out why the HUD does not show")
    ap.add_argument("--check-updates", action=bo,
                    help="look for a newer release on GitHub in the launcher (saved)")
    ap.add_argument("--language", choices=["auto", "en", "de"],
                    help="language of the windows: auto (system), en, de (saved)")
    ap.add_argument("--exit-with-game", action="store_true",
                    help="quit (instead of hiding) when the game shuts down")
    ap.add_argument("--install", action="store_true",
                    help="add a menu entry (Linux) / Start menu shortcuts (Windows) and exit")
    ap.add_argument("--autostart", action="store_true",
                    help="with --install: also start at login")
    ap.add_argument("--write-icon", type=Path, help="write the app icon (.png/.ico) and exit")
    ap.add_argument("--sessions", action="store_true", help="print the session log and exit")
    ap.add_argument("--quit", action="store_true", help="stop the running overlay and exit")
    ap.add_argument("--once", action="store_true", help="print the current values and exit")
    ap.add_argument("--screenshot", help=argparse.SUPPRESS)
    ap.add_argument("--write-addon", type=Path, help=argparse.SUPPRESS)  # build smoke test  # save a picture and quit (docs)
    args = ap.parse_args()
    migrate_old_name()
    if args.write_icon:
        write_icon(args.write_icon)
        return
    if args.write_addon:
        args.write_addon.write_bytes(bundled_addon(local_only=True))
        return
    if args.install:
        remove_old_launchers()
        install_launcher(args.autostart)
        return
    if args.quit:
        print("stopped the HUD" if stop_hud_process() else "the HUD is not running")
        return
    if args.sessions:
        log = data_dir() / "sessions.csv"
        print(log.read_text() if log.exists() else f"no sessions yet ({log})")
        return
    if args.list_sections:
        for n in SECTIONS:
            print(f"{n:10} {SECTION_HELP[n]}")
        return

    # Command-line values are stored; the config file is the single source of the settings.
    cfg = load_config()
    changed = False
    if args.sections is not None:
        secs = [x.strip() for x in args.sections.split(",") if x.strip()]
        bad = [x for x in secs if x not in SECTIONS]
        if bad:
            sys.exit(f"unknown section(s): {', '.join(bad)}; available: {', '.join(SECTIONS)}")
        args.sections = secs
    for key in DEFAULTS:
        val = getattr(args, key, None)
        if val is not None:
            cfg[key], changed = val, True
    # A one-off run (--once, --screenshot) uses its options without keeping them: a test
    # with --journal-dir must not move the user's HUD to that folder.
    if changed and not (args.once or getattr(args, "screenshot", None)):
        save_config(cfg)
    apply_settings(args, cfg)

    folder = Path(args.journal_dir) if args.journal_dir else default_journal_dir()
    if not folder or not folder.is_dir():
        if args.hud or args.once:
            sys.exit("Journal folder not found; set it with --config or --journal-dir")
        folder = Path.home()  # the settings window lets the user pick it
    if args.setup_ingame is not None or args.remove_ingame is not None:
        remove = args.remove_ingame is not None
        given = args.remove_ingame if remove else args.setup_ingame
        target = Path(given) if given else game_dir(args)
        if not target or not (target / GAME_EXE).is_file():
            sys.exit("game folder not found; give it: --setup-ingame \"<folder with "
                     f"{GAME_EXE}>\"")
        ok, msg = setup_ingame(target, remove, elevate=False)  # may be the elevated copy
        print(msg)
        if ok and not remove and sys.platform != "win32":
            print(proton_hint())
        sys.exit(0 if ok else 1)
    if args.overlay_status:
        print("\n".join(overlay_status(args, folder if folder.is_dir() else None)))
        return
    if args.diagnose:
        print(diagnostics(args, folder if folder.is_dir() else None))
        return
    state = State()
    reader = JournalReader(folder, state)
    reader.bootstrap()
    state.goal_spec = goal_for(args, state)

    if args.once:
        print("\n".join(text_summary(state, reader)))
        return
    if args.config or args.stats or not (args.hud or args.exit_with_game):
        # settings, statistics, or the launcher when started without --hud (double-click)
        CONFIG_OPTS.__dict__.update(vars(args))
        mode = "config" if args.config else ("stats" if args.stats else "launcher")
        run_overlay(CONFIG_OPTS, reader, state, mode)
        return
    other = running_instance()
    if other:
        sys.exit(f"the overlay is already running (pid {other}); stop it with --quit")
    claim_instance()
    run_overlay(args, reader, state)


if __name__ == "__main__":
    main()
