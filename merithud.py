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
import sys
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

__version__ = "1.2.0"  # the release build replaces this with the git tag
REPO = "flosolcher/merit-hud"
POLL_MS = 1000
RATE_WINDOW_S = 3600
HISTORY_H = 8  # hours shown in the merits-per-hour graph
TICK_HOUR = 7  # weekly Powerplay tick: Thursday 07:00 UTC (override with --tick-hour)
ALERT_S = 20  # how long attack/interdiction alerts stay visible
# Cumulative merits needed for ranks 1..5; above 5 every rank costs 8,000.
LOW_RANKS = [0, 0, 2000, 5000, 9000, 15000]
STEP = 8000

SECTIONS = ["rank", "week", "system", "combat", "target", "fighter", "materials", "route"]
SECTION_HELP = {
    "rank": "Powerplay rank and progress bar to the next rank",
    "week": "merits since the weekly tick, countdown, merits-per-hour graph",
    "system": "Powerplay status of the current system",
    "combat": "unpaid bounties, kills, shields, hull, pips, warnings",
    "target": "locked target: ship, pilot rank, wanted status, bounty, shield/hull",
    "fighter": "ship-launched fighter and its crew",
    "materials": "materials collected this session, storage-full warnings",
    "route": "plotted route: jumps left, destination, fuel",
}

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
}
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
            "goals": {}, "check_updates": True, "tray": True, "language": "auto"}
# Values kept separately for each commander (several accounts on one PC).
CMDR_FIELDS = ["power", "merits", "session_start", "gains", "bounties", "hull", "crew",
               "crew_rank", "has_fighter_bay", "mats", "mat_names", "fuel_cap", "system"]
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
}
SESSION_LOG_HEADER = "start,end,minutes,merits,kills,credits,materials\n"


def rank_threshold(rank: int) -> int:
    """Total merits at which `rank` is reached (Powerplay 2.0)."""
    if rank <= 5:
        return LOW_RANKS[max(rank, 1)]
    return LOW_RANKS[5] + (rank - 5) * STEP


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
            self.gains.append((parse_ts(ev["timestamp"]), gained))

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

    def _on_Shutdown(self, ev, live):
        self.target = None
        self.fighter, self.fighter_hull = "READY", None
        if live:
            self.shutdown = True  # the overlay writes the session summary
        else:
            self.session_open = False

    def _on_PowerplayRank(self, ev, live):
        if live:
            self.sounds.append("rank")

    def _on_FSDJump(self, ev, live):
        self.system = ev
        self.target = None

    _on_Location = _on_FSDJump
    _on_CarrierJump = _on_FSDJump

    def _on_SupercruiseEntry(self, ev, live):
        self.target = None

    def _on_NavRouteClear(self, ev, live):
        self.route_cleared = True

    def _on_Bounty(self, ev, live):
        self.session_kills += 1
        self.session_cr += int(ev.get("TotalReward", 0))
        self.last_kill = _ts(ev) or self.last_kill
        for r in ev.get("Rewards") or []:
            f = r.get("Faction", "")
            self.bounties[f] = self.bounties.get(f, 0) + int(r.get("Reward", 0))

    def _on_FactionKillBond(self, ev, live):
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
        for m in ev.get("MaterialsReward") or []:
            self._mat(m.get("Name", ""), m.get("Count", 0), m.get("Name_Localised"))

    def _on_EngineerContribution(self, ev, live):
        if ev.get("Type") == "Materials":
            self._mat(ev.get("Material", ""), -ev.get("Quantity", 0),
                      ev.get("Material_Localised"))

    # -- derived values
    def _prune(self) -> None:
        keep_from = min(last_tick(), time.time() - HISTORY_H * 3600)
        while self.gains and self.gains[0][0] < keep_from:
            self.gains.popleft()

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


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import subprocess
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True,
                             text=True, creationflags=0x08000000).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def running_instance() -> int | None:
    """PID of an overlay that is already running, if any."""
    try:
        pid = int((data_dir() / "overlay.pid").read_text().strip())
    except (OSError, ValueError):
        return None
    return pid if pid != os.getpid() and _pid_alive(pid) else None


def claim_instance() -> None:
    import atexit
    f = data_dir() / "overlay.pid"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(str(os.getpid()))
    atexit.register(lambda: f.unlink(missing_ok=True))


def game_running() -> bool:
    if sys.platform == "win32":
        import subprocess
        try:
            out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {GAME_EXE}", "/NH"],
                                 capture_output=True, text=True,
                                 creationflags=0x08000000).stdout  # CREATE_NO_WINDOW
        except OSError:
            return True
        return GAME_EXE.lower() in out.lower()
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
             f"Exec={run}\nIcon=merithud\nTerminal=false\nCategories=Game;\n"
             "Actions=hud;settings;quit;\n\n"
             f"[Desktop Action hud]\nName=Start HUD\nExec={cmd} --hud\n\n"
             f"[Desktop Action settings]\nName=Settings\nExec={cmd} --config\n\n"
             f"[Desktop Action quit]\nName=Stop HUD\nExec={cmd} --quit\n")
    path.write_text(entry)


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
    want = {"Commander", "LoadGame", "PowerplayMerits", "Bounty", "FactionKillBond"}
    files = sorted(glob.glob(str(folder / "Journal.*.log")), key=os.path.getmtime)

    def close(c: dict, sess: dict, end: float) -> None:
        sess["end"] = max(end, sess["start"])
        day = datetime.fromtimestamp(sess["start"]).strftime("%Y-%m-%d")
        c["days"].setdefault(day, {"merits": 0, "kills": 0, "credits": 0,
                                   "minutes": 0})["minutes"] += (sess["end"] - sess["start"]) / 60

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
                if name == "Commander":
                    cmdr = ev.get("Name") or cmdr
                    continue
                if name == "LoadGame":
                    if sess:  # back to the main menu and in again
                        close(out[sess["cmdr"]], sess, t)
                    cmdr = ev.get("Commander") or cmdr
                    sess = {"start": t, "end": t, "merits": 0, "kills": 0, "credits": 0,
                            "cmdr": cmdr or "?"}
                    out.setdefault(cmdr or "?", {"days": {}, "sessions": []})["sessions"].append(sess)
                    continue
                c = out.setdefault(cmdr or "?", {"days": {}, "sessions": []})
                day = datetime.fromtimestamp(t).strftime("%Y-%m-%d")
                d = c["days"].setdefault(day, {"merits": 0, "kills": 0, "credits": 0, "minutes": 0})
                if name == "PowerplayMerits":
                    gain = max(int(ev.get("MeritsGained", 0)), 0)
                    d["merits"] += gain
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
    lang = opt.language if opt.language in ("en", "de") else system_language()
    globals()["LANG"] = lang
    if not isinstance(opt.goals, dict):
        opt.goals = {}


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
    from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
    from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPen, QPolygonF
    from PySide6.QtWidgets import QApplication, QWidget

    orange = QColor("#ff8c00")
    orange_hi = QColor("#ffb347")
    dim = QColor("#d07400")
    green = QColor("#3fd14b")
    red = QColor("#ff4a36")
    bar_bg = QColor(255, 140, 0, 50)
    shadow = QColor(0, 0, 0, 210)

    base_heights = {"rank": 96, "week": 68, "system": 68, "combat": 66, "target": 66,
                    "fighter": 44, "materials": 66, "route": 50}
    demo_target = {"Ship": "python", "Ship_Localised": "Python", "PilotName_Localised": "Demo Pirate",
                   "PilotRank": "Deadly", "LegalStatus": "Wanted", "Bounty": 246200,
                   "ShieldHealth": 42.0, "HullHealth": 88.0}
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
            self.running = True
            self.last_game_check = 0.0
            self.prev_shields: bool | None = None
            self.bounty_warned = state.unpaid() >= self._limit()
            self.cfg_mtime = self._cfg_mtime()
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

        # -- settings
        def refresh(self) -> None:
            """Apply the current settings (size, opacity, position, sections)."""
            self.s = args.scale
            self.w = int(330 * self.s)
            self.setWindowOpacity(args.alpha)
            self._relayout(force=True)
            self.update()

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
                apply_settings(args, load_config())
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
            if self.toggle_req.is_set():
                self.toggle_req.clear()
                self.user_hidden = not self.user_hidden
                self._apply_visibility()

        def _apply_visibility(self) -> None:
            want = self.preview or ((self.running or not args.wait) and not self.user_hidden)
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
                return list(args.sections) or ["rank"]
            out = []
            now = time.time()
            flags = reader.status.get("Flags", 0)
            for name in args.sections:
                if args.auto_hide:
                    # only show what matters right now
                    if name == "combat" and not (
                            flags & (FLAG_HARDPOINTS | FLAG_DANGER) or now - state.last_kill < 900
                            or state.active_alerts() or state.unpaid() >= self._limit()):
                        continue
                    if name == "materials" and now - state.last_mat > 600:
                        continue
                    if name == "fighter" and state.fighter in ("READY", "DOCKED"):
                        continue
                if name == "target" and not state.target:
                    continue
                if name == "route" and not reader.route_left():
                    continue
                if name == "fighter" and not (state.crew or state.has_fighter_bay):
                    continue
                out.append(name)
            return out or ["rank"]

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
            s, w, h = self.s, self.w, self.height()
            p = QPainter(self)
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
            p.end()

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
            self.header(p, top, "ROUTE", f"{len(left)} JUMP{'S' if len(left) != 1 else ''}")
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
    app.setWindowIcon(draw_icon(64))
    shot = getattr(args, "screenshot", None)
    if mode in ("config", "launcher", "stats"):
        if mode == "config":
            win = make_config_window(Overlay, state)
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
            QMessageBox.information(self, "MeritHUD", f"Saved to {config_path()}")
            self.close()

        def closeEvent(self, e) -> None:
            self.preview.close()
            super().closeEvent(e)

    return ConfigWindow()


def make_tray(ov, app, state):
    """Tray icon of the running HUD: show/hide, settings, statistics, quit."""
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QMenu, QSystemTrayIcon
    if not QSystemTrayIcon.isSystemTrayAvailable():
        return None  # e.g. GNOME without an AppIndicator extension
    tray = QSystemTrayIcon(QIcon(draw_icon(64)), app)
    menu = QMenu()
    menu.addAction(tr("Show / hide HUD")).triggered.connect(ov.toggle_req.set)
    menu.addAction(tr("Settings…")).triggered.connect(lambda: spawn_self("--config"))
    menu.addAction(tr("Statistics…")).triggered.connect(lambda: spawn_self("--stats"))
    menu.addSeparator()
    menu.addAction(tr("Quit HUD")).triggered.connect(app.quit)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: ov.toggle_req.set()
                           if reason == QSystemTrayIcon.Trigger else None)
    ov.tray_menu = menu  # keep a reference: the tray does not own its menu

    def tip() -> None:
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
            self.resize(760, 640)
            self.cmdr = QComboBox()
            cmdrs = sorted(data, key=lambda c: -sum(d["merits"] for d in data[c]["days"].values()))
            for c in cmdrs:
                self.cmdr.addItem(f"CMDR {c}", c)
            self.period = QComboBox()
            for days in (14, 30, 90, 365):
                self.period.addItem(tr("Last {n} days").format(n=days), days)
            self.metric_box = QComboBox()
            for key, label in (("merits", "Merits"), ("kills", "Kills"),
                               ("credits", "Credits"), ("minutes", "Hours played")):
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
            self.table = QTableWidget(0, 6)
            self.table.setHorizontalHeaderLabels([tr(x) for x in (
                "Session", "Duration", "Merits", "Kills", "Credits", "Merits / h")])
            self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            self.table.verticalHeader().setVisible(False)
            self.table.setEditTriggers(QTableWidget.NoEditTriggers)
            lay = QVBoxLayout(self)
            lay.addLayout(top)
            lay.addLayout(self.cards)
            lay.addWidget(self.chart, 1)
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
            # sessions table, newest first
            sess = [x for x in reversed(c["sessions"]) if x["end"] - x["start"] > 60][:50]
            self.table.setRowCount(len(sess))
            for r, x in enumerate(sess):
                mins = (x["end"] - x["start"]) / 60
                row = [datetime.fromtimestamp(x["start"]).strftime("%Y-%m-%d %H:%M"),
                       f"{int(mins // 60)}h{int(mins % 60):02d}", fmt(x["merits"]), str(x["kills"]),
                       fmt_cr(x["credits"]), fmt(x["merits"] / (mins / 60)) if mins > 5 else "–"]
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
    from PySide6.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
                                   QPushButton, QVBoxLayout, QWidget)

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
            grid = QGridLayout()
            self.st_cmdr = QLabel(f"CMDR {state.commander}" if state.commander else "–")
            for row, (name, lab) in enumerate(((tr("Commander"), self.st_cmdr),
                                               ("Elite", self.st_game), ("HUD", self.st_hud),
                                               (tr("Journal"), self.st_journal))):
                key = QLabel(name)
                key.setObjectName("key")
                grid.addWidget(key, row, 0, Qt.AlignTop)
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
            timer = QTimer(self)
            timer.timeout.connect(self._update)
            timer.start(2000)
            self._release = None
            if CONFIG_OPTS.check_updates and not getattr(CONFIG_OPTS, "screenshot", None):
                import threading
                threading.Thread(target=self._check_release, daemon=True).start()

        def _check_release(self) -> None:
            self._release = latest_release() or ("", "")  # read by _update in the GUI thread

        def _update(self) -> None:
            game = game_running()
            self.st_game.setText(tr("● running") if game else
                                 tr("○ not running – the HUD appears when the game starts"))
            self.st_game.setProperty("ok", game)
            pid = running_instance()
            self.st_hud.setText(tr("● running") if pid else tr("○ stopped"))
            self.btn_hud.setText(tr("■  Stop HUD") if pid else tr("▶  Start HUD"))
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

        def _toggle_hud(self) -> None:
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
    ap.add_argument("--screenshot", help=argparse.SUPPRESS)  # save a picture and quit (docs)
    args = ap.parse_args()
    migrate_old_name()
    if args.write_icon:
        write_icon(args.write_icon)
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
    if changed:
        save_config(cfg)
    apply_settings(args, cfg)

    folder = Path(args.journal_dir) if args.journal_dir else default_journal_dir()
    if not folder or not folder.is_dir():
        if args.hud or args.once:
            sys.exit("Journal folder not found; set it with --config or --journal-dir")
        folder = Path.home()  # the settings window lets the user pick it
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
