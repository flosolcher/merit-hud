#!/usr/bin/env python3
"""Render the README screenshots from a generated demo journal (no real player data).

Usage: python3 tools/make_screenshots.py   ->   docs/*.png
Needs PySide6. Runs headless (Qt offscreen platform).
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
POWER = "Aisling Duval"
SYSTEM = "Nanomam"


def ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def demo_journal(folder: Path) -> None:
    """Write a believable journal, Status.json and NavRoute.json for a demo commander."""
    rnd = random.Random(7)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    start = now - timedelta(hours=7, minutes=20)
    ev: list[dict] = []

    def add(t: datetime, name: str, **kw) -> None:
        ev.append({"timestamp": ts(t), "event": name, **kw})

    add(start, "Materials",
        Raw=[{"Name": "germanium", "Count": 247}, {"Name": "iron", "Count": 120}],
        Manufactured=[{"Name": "heatconductionwiring", "Name_Localised": "Heat Conduction Wiring",
                       "Count": 188}],
        Encoded=[{"Name": "shieldcyclerecordings", "Name_Localised": "Distorted Shield Cycle Recordings",
                  "Count": 141}])
    for i, sysname in enumerate(["Lalande 4141", "Wolf 406", "LP 98-132", "Ross 128"]):
        add(start - timedelta(minutes=5) + timedelta(seconds=50 * i), "FSDJump", StarSystem=sysname,
            SystemAddress=1000 + i)
    add(start, "LoadGame", Commander="Demo", Ship="anaconda")
    add(start, "Rank", Combat=7, Trade=8, Explore=6, Soldier=2, Exobiologist=3, Empire=7,
        Federation=4, CQC=0)
    add(start, "Progress", Combat=64, Trade=12, Explore=38, Soldier=55, Exobiologist=71,
        Empire=100, Federation=27, CQC=0)
    # a massacre stack: three missions from two factions against the pirates we hunt
    for i, (giver, kills, reward) in enumerate([("Wolf 406 Group", 70, 14_200_000),
                                                ("Wolf 406 Group", 60, 9_800_000),
                                                ("Lalande Union", 90, 17_500_000)]):
        add(start, "MissionAccepted", Faction=giver, Name="Mission_MassacreWing",
            LocalisedName="Kill Nanomam Free Alliance pirates", TargetFaction="Nanomam Free Alliance",
            KillCount=kills, Reward=reward, MissionID=500 + i,
            Expiry=ts(now + timedelta(hours=30 + 10 * i)))
    # own fleet carrier, a jump planned
    add(start, "CarrierStats", CarrierID=77, CarrierType="FleetCarrier", Callsign="DEM-01",
        Name="DEMO", FuelLevel=742, Finance={"CarrierBalance": 1_250_000_000})
    add(start, "CarrierLocation", CarrierType="FleetCarrier", CarrierID=77, StarSystem=SYSTEM)
    add(now - timedelta(minutes=3), "CarrierJumpRequest", CarrierType="FleetCarrier", CarrierID=77,
        SystemName="Wolf 406", Body="Wolf 406 A", DepartureTime=ts(now + timedelta(minutes=12)))
    # exobiology: a species sold before (its value is known), one sample taken on this body
    add(start, "SellOrganicData", BioData=[{"Species": "$Codex_Ent_Bacterial_05_Name;",
                                            "Species_Localised": "Bacterium Vesicula", "Value": 1_000_000}])
    add(start, "SAASignalsFound", BodyName=f"{SYSTEM} 3 a", SystemAddress=1, BodyID=9,
        Signals=[{"Type": "$SAA_SignalType_Biological;", "Count": 3}],
        Genuses=[{"Genus": "$Codex_Ent_Bacterial_Genus_Name;", "Genus_Localised": "Bacterium"},
                 {"Genus": "$Codex_Ent_Stratum_Genus_Name;", "Genus_Localised": "Stratum"},
                 {"Genus": "$Codex_Ent_Osseus_Genus_Name;", "Genus_Localised": "Osseus"}])
    for kind in ("Log", "Sample", "Analyse"):
        add(start, "ScanOrganic", ScanType=kind, Genus="$Codex_Ent_Bacterial_Genus_Name;",
            Species="$Codex_Ent_Bacterial_05_Name;", Species_Localised="Bacterium Vesicula",
            SystemAddress=1, Body=9)
    for kind in ("Log", "Sample"):
        add(start, "ScanOrganic", ScanType=kind, Genus="$Codex_Ent_Stratum_Genus_Name;",
            Species="$Codex_Ent_Stratum_07_Name;", Species_Localised="Stratum Tectonicas",
            SystemAddress=1, Body=9)
    add(start, "Loadout", Ship="anaconda", HullHealth=1.0, CargoCapacity=384, FuelCapacity={"Main": 64.0, "Reserve": 1.07},
        Modules=[{"Slot": "Slot03_Size5", "Item": "int_fighterbay_size5_class1"}])
    merits = 152_500
    add(start, "Powerplay", Power=POWER, Rank=22, Merits=merits, TimePledged=40_000_000)
    add(start, "NpcCrewRank", NpcCrewName="Kai Morrow", NpcCrewId=1, RankCombat=5)
    add(start, "Location", StarSystem=SYSTEM, Powers=[POWER, "Zemina Torval"],
        PowerplayState="Unoccupied",
        PowerplayConflictProgress=[{"Power": POWER, "ConflictProgress": 0.9124},
                                   {"Power": "Zemina Torval", "ConflictProgress": 0.3410}])
    add(start + timedelta(minutes=3), "CrewLaunchFighter", Crew="Kai Morrow")
    # a colonisation site, some trading and a bit of mining
    depot = 3_900_000_001
    add(start + timedelta(minutes=4), "Docked", StationName="Orbital Construction Site: Kepler Relay",
        StarSystem=SYSTEM, MarketID=depot, StationType="SpaceConstructionDepot")
    add(start + timedelta(minutes=5), "ColonisationConstructionDepot", MarketID=depot,
        ConstructionProgress=0.4211, ConstructionComplete=False, ConstructionFailed=False,
        ResourcesRequired=[
            {"Name": "$steel_name;", "Name_Localised": "Steel", "RequiredAmount": 6200, "ProvidedAmount": 2450},
            {"Name": "$titanium_name;", "Name_Localised": "Titanium", "RequiredAmount": 4100, "ProvidedAmount": 1980},
            {"Name": "$liquidoxygen_name;", "Name_Localised": "Liquid oxygen", "RequiredAmount": 1900, "ProvidedAmount": 950},
            {"Name": "$aluminium_name;", "Name_Localised": "Aluminium", "RequiredAmount": 1500, "ProvidedAmount": 1120},
            {"Name": "$polymers_name;", "Name_Localised": "Polymers", "RequiredAmount": 520, "ProvidedAmount": 520}])
    for i in range(6):
        add(start + timedelta(minutes=20 + 25 * i), "ColonisationContribution", MarketID=depot,
            Contributions=[{"Name": "$steel_name;", "Name_Localised": "Steel", "Amount": 384}])
    add(start + timedelta(minutes=6), "Undocked", StationName="Kepler Relay", MarketID=depot)
    for i, (price, sale) in enumerate([(9_420, 11_380), (9_510, 11_240), (9_300, 11_610)]):
        t0 = start + timedelta(hours=1, minutes=40 * i)
        add(t0, "MarketBuy", Type="gold", Type_Localised="Gold", Count=384, BuyPrice=price,
            TotalCost=384 * price)
        add(t0 + timedelta(minutes=18), "MarketSell", Type="gold", Type_Localised="Gold", Count=384,
            SellPrice=sale, TotalSale=384 * sale, AvgPricePaid=price)
    add(now - timedelta(minutes=9), "MarketBuy", Type="gold", Type_Localised="Gold", Count=96,
        BuyPrice=9_380, TotalCost=96 * 9_380)
    for i in range(14):
        add(now - timedelta(minutes=60 - 3 * i), "MiningRefined", Type="$Platinum_Name;",
            Type_Localised="Platinum")
    add(now - timedelta(minutes=12), "AsteroidCracked", Body="Nanomam 3 A Ring")
    add(now - timedelta(minutes=11), "ProspectedAsteroid", Content="$AsteroidMaterialContent_High;",
        Content_Localised="High", Remaining=100.0, MotherlodeMaterial="Monazite",
        Materials=[{"Name": "Platinum", "Proportion": 31.4}, {"Name": "Osmium", "Proportion": 12.2},
                   {"Name": "Praseodymium", "Proportion": 6.8}])
    t = start + timedelta(minutes=10)
    kills = 0
    while t < now - timedelta(minutes=2):
        # quieter hour in the middle, like a break
        if not (start + timedelta(hours=3) < t < start + timedelta(hours=4)):
            reward = rnd.choice([180_000, 260_000, 410_000, 650_000, 1_100_000])
            add(t, "Bounty", Target="python", TotalReward=reward, VictimFaction="Nanomam Free Alliance",
                Rewards=[{"Faction": "Nanomam Free Alliance", "Reward": reward}])
            gained = rnd.randint(70, 260)
            merits += gained
            add(t, "PowerplayMerits", Power=POWER, MeritsGained=gained, TotalMerits=merits)
            kills += 1
        t += timedelta(minutes=rnd.randint(3, 7))
    for i in range(3):  # Powerplay deliveries
        t = now - timedelta(minutes=40 - 12 * i)
        add(t, "PowerplayDeliver", Power=POWER, Type="restrictedintel",
            Type_Localised="Restricted Intel", Count=120)
        merits += 760
        add(t, "PowerplayMerits", Power=POWER, MeritsGained=760, TotalMerits=merits)
    for i, (name, loc) in enumerate([("iron", "Iron"), ("heatconductionwiring", "Heat Conduction Wiring"),
                                     ("germanium", "Germanium")]):
        add(now - timedelta(minutes=6 - i), "MaterialCollected", Category="Raw", Name=name,
            Name_Localised=loc, Count=3)
    add(now - timedelta(seconds=20), "ShipTargeted", TargetLocked=True, Ship="anaconda",
        Ship_Localised="Anaconda", ScanStage=3, PilotName_Localised="Vex Harrow", PilotRank="Deadly",
        ShieldHealth=37.5, HullHealth=81.0, Faction="Nanomam Crimson Gang", LegalStatus="Wanted",
        Bounty=412_000)
    add(now - timedelta(minutes=6), "PowerplayCollect", Power=POWER, Type="restrictedintel",
        Type_Localised="Restricted Intel", Count=40)
    add(now - timedelta(minutes=5), "PowerplayCollect", Power=POWER, Type="restrictedintel",
        Type_Localised="Restricted Intel", Count=40)
    name = f"Journal.{now.strftime('%Y-%m-%dT%H%M%S')}.01.log"
    (folder / name).write_text("\n".join(json.dumps(e) for e in ev) + "\n", encoding="utf-8")

    flags = (1 << 24) | (1 << 3) | (1 << 6)  # in main ship, shields up, hardpoints out
    (folder / "Status.json").write_text(json.dumps(
        {"timestamp": ts(now), "event": "Status", "Flags": flags, "Pips": [4, 2, 6],
         "Fuel": {"FuelMain": 51.2, "FuelReservoir": 0.6}, "LegalState": "Clean"}))
    (folder / "Cargo.json").write_text(json.dumps(
        {"timestamp": ts(now), "event": "Cargo", "Vessel": "Ship", "Count": 232, "Inventory": [
            {"Name": "gold", "Name_Localised": "Gold", "Count": 96},
            {"Name": "restrictedintel", "Name_Localised": "Restricted Intel", "Count": 80},
            {"Name": "titanium", "Name_Localised": "Titanium", "Count": 32},
            {"Name": "drones", "Name_Localised": "Limpet", "Count": 24}]}))
    (folder / "NavRoute.json").write_text(json.dumps({"timestamp": ts(now), "event": "NavRoute", "Route": [
        {"StarSystem": SYSTEM, "StarClass": "K"}, {"StarSystem": "Lalande 4141", "StarClass": "M"},
        {"StarSystem": "Wolf 406", "StarClass": "G"}]}))


def demo_history(folder: Path, days: int = 30) -> None:
    """Older journal files, one game session on most days, for the statistics window."""
    rnd = random.Random(11)
    today = datetime.now(timezone.utc).replace(hour=18, minute=0, second=0, microsecond=0)
    merits = 120_000
    for d in range(days, 0, -1):
        if rnd.random() < 0.3:  # days off
            continue
        start = today - timedelta(days=d, minutes=rnd.randint(0, 240))
        hours = rnd.uniform(0.7, 3.5)
        ev = [{"timestamp": ts(start), "event": "LoadGame", "Commander": "Demo"}]
        t = start + timedelta(minutes=5)
        while t < start + timedelta(hours=hours):
            reward = rnd.choice([180_000, 260_000, 410_000, 650_000])
            ev.append({"timestamp": ts(t), "event": "Bounty", "TotalReward": reward})
            gained = rnd.randint(60, 240)
            merits += gained
            ev.append({"timestamp": ts(t), "event": "PowerplayMerits", "MeritsGained": gained,
                       "TotalMerits": merits})
            t += timedelta(minutes=rnd.randint(3, 8))
        f = folder / f"Journal.{start.strftime('%Y-%m-%dT%H%M%S')}.01.log"
        f.write_text("\n".join(json.dumps(e) for e in ev) + "\n", encoding="utf-8")
        end = (start + timedelta(hours=hours)).timestamp()
        os.utime(f, (end, end))  # the session's end is read from the file time


def shoot(journal: Path, cfg: Path, out: Path, *extra: str) -> None:
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", XDG_CONFIG_HOME=str(cfg),
               XDG_DATA_HOME=str(cfg), APPDATA=str(cfg))
    cmd = [sys.executable, str(ROOT / "merithud.py"), "--journal-dir", str(journal),
           "--no-wait", "--no-sound", "--language", "en", "--mode-hotkey", "", "--no-tray", "--no-ingame",
           "--screenshot", str(out), *extra]
    subprocess.run(cmd, env=env, check=True, timeout=60)


def space_background(w: int, h: int):
    """A dark starfield with a planet rim, standing in for the game."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QRadialGradient
    rnd = random.Random(3)
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(4, 6, 14))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    neb = QRadialGradient(QPointF(w * 0.3, h * 0.35), w * 0.5)
    neb.setColorAt(0, QColor(60, 30, 90, 120))
    neb.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillRect(img.rect(), neb)
    for _ in range(700):
        c = rnd.randint(120, 255)
        p.setPen(QColor(c, c, min(255, c + 20), rnd.randint(80, 255)))
        p.drawPoint(rnd.randint(0, w), rnd.randint(0, h))
    planet = QRadialGradient(QPointF(w * 0.18, h * 1.25), h * 0.75)
    planet.setColorAt(0.0, QColor(196, 120, 60))
    planet.setColorAt(0.85, QColor(120, 60, 30))
    planet.setColorAt(0.97, QColor(255, 190, 120))
    planet.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(planet)
    p.drawEllipse(QPointF(w * 0.18, h * 1.25), h * 0.75, h * 0.75)
    p.end()
    return img


def side_by_side(pngs: list[Path], out: Path) -> None:
    """The panels next to each other on the space background."""
    from PySide6.QtGui import QImage, QPainter
    imgs = [QImage(str(p)) for p in pngs]
    gap = 24
    w = sum(i.width() for i in imgs) + gap * (len(imgs) + 1)
    h = max(i.height() for i in imgs) + 2 * gap
    bg = space_background(w, h)
    p = QPainter(bg)
    x = gap
    for i in imgs:
        p.drawImage(x, gap, i)
        x += i.width() + gap
    p.end()
    bg.save(str(out))


def compose(overlay_png: Path, out: Path, w: int = 1280, h: int = 720) -> None:
    from PySide6.QtGui import QImage, QPainter
    bg = space_background(w, h)
    ov = QImage(str(overlay_png))
    p = QPainter(bg)
    p.drawImage(w - ov.width() - 24, 24, ov)
    p.end()
    bg.save(str(out))


def main() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication
    _app = QGuiApplication([])
    DOCS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        journal, cfg = tmp / "journal", tmp / "cfg"
        journal.mkdir()
        cfg.mkdir()
        demo_history(journal)
        demo_journal(journal)
        full = tmp / "full.png"
        shoot(journal, cfg, full, "--hud", "--hotkey", "", "--no-auto-hide", "--goal", "167000",
              "--sections", "rank,week,system,combat,target,fighter,materials,route")
        compose(full, DOCS / "overlay.png", h=760)
        compact = tmp / "compact.png"
        shoot(journal, cfg, compact, "--hud", "--hotkey", "", "--sections", "rank,system,combat",
              "--goal", "")
        compose(compact, DOCS / "overlay-compact.png", w=900, h=360)
        shoot(journal, cfg, DOCS / "settings.png", "--config",
              "--sections", "rank,week,system,combat,target,materials")
        shoot(journal, cfg, DOCS / "launcher.png", "--hotkey", "ctrl+shift+h")
        shoot(journal, cfg, DOCS / "statistics.png", "--stats")
        shoot(journal, cfg, DOCS / "settings-modes.png", "--config", "--tab", "3")
        panels = []
        for mode in ("architect", "trading", "mining"):
            out = tmp / f"{mode}.png"
            shoot(journal, cfg, out, "--hud", "--hotkey", "", "--mode-hotkey", "", "--mode", mode,
                  "--no-auto-hide")
            panels.append(out)
        out = tmp / "ppcargo.png"  # Powerplay goods (part of the Powerplay mode)
        shoot(journal, cfg, out, "--hud", "--hotkey", "", "--mode-hotkey", "", "--mode", "custom",
              "--sections", "ppcargo", "--no-auto-hide")
        panels.append(out)
        side_by_side(panels, DOCS / "modes.png")
        panels = []
        for name, sections in (("more1", "activity,missions"), ("more2", "explore,carrier"),
                               ("more3", "pilot,route")):
            out = tmp / f"{name}.png"
            shoot(journal, cfg, out, "--hud", "--hotkey", "", "--mode-hotkey", "", "--mode",
                  "custom", "--sections", sections, "--no-auto-hide")
            panels.append(out)
        side_by_side(panels, DOCS / "sections-more.png")
    print("wrote", ", ".join(str(p.relative_to(ROOT)) for p in sorted(DOCS.glob("*.png"))))


if __name__ == "__main__":
    main()
