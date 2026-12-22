#!/usr/bin/env python3
"""Collect Powerplay 2.0 pickups from journals and check the units-per-pickup formula.

    python3 tools/pp_pickups.py JOURNAL_DIR_OR_ZIP [...]   # add journals, then report
    python3 tools/pp_pickups.py                            # report from the stored data

Every PowerplayCollect since Powerplay 2.0 (2024-10-29) is stored in tools/pp_pickups.csv
with the commander's rank at that moment, the units taken, the units of that commodity
aboard afterwards and the free hold before. Commanders are stored as a short hash, not by
name. Adding the same journals again adds nothing (rows are keyed by commander and time).

The report shows per band of five ranks the usual full pickup (the most common amount),
compares it with merithud.pp_per_pickup() and lists bands without data.
"""
from __future__ import annotations

import collections
import csv
import glob
import hashlib
import io
import json
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import merithud  # noqa: E402  (formula, rank thresholds)

DATA = Path(__file__).resolve().parent / "pp_pickups.csv"
FIELDS = ["cmdr", "timestamp", "rank", "type", "count", "held_after", "free_before"]


def journal_streams(sources: list[str]):
    """(name, text lines) of every Journal.*.log in folders and zip files, oldest first."""
    items = []
    for src in sources:
        if src.lower().endswith(".zip"):
            z = zipfile.ZipFile(src)
            for n in z.namelist():
                if os.path.basename(n).startswith("Journal.") and n.endswith(".log"):
                    items.append((os.path.basename(n), lambda z=z, n=n: io.TextIOWrapper(
                        z.open(n), encoding="utf-8", errors="replace")))
        else:
            for f in glob.glob(os.path.join(src, "Journal.*.log")):
                items.append((os.path.basename(f), lambda f=f: open(f, encoding="utf-8",
                                                                     errors="replace")))
    return sorted(items, key=lambda x: x[0])


def scan(sources: list[str]) -> list[dict]:
    rows = []
    cmdr, merits, cap = None, None, None
    inv: dict[str, int] = {}
    for _name, opener in journal_streams(sources):
        with opener() as fh:
            for line in fh:
                if '"event"' not in line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                ev, ts = e.get("event"), e.get("timestamp", "")
                if ev == "Commander":
                    cmdr = e.get("Name")
                elif ev == "PowerplayMerits":
                    merits = e.get("TotalMerits", merits)
                elif ev == "Powerplay":
                    merits = e.get("Merits", merits)
                elif ev == "PowerplayLeave":
                    merits = None
                elif ev == "Loadout":
                    cap = e.get("CargoCapacity", cap)
                elif ev == "Cargo" and e.get("Vessel", "Ship") == "Ship" and "Inventory" in e:
                    inv = {merithud.ckey(i.get("Name")): int(i.get("Count", 0))
                           for i in e["Inventory"]}
                elif ev in ("PowerplayCollect", "PowerplayDeliver"):
                    key = merithud.ckey(e.get("Type"))
                    n = int(e.get("Count", 0))
                    if ev == "PowerplayDeliver":
                        inv[key] = max(0, inv.get(key, 0) - n)
                        continue
                    free = cap - sum(inv.values()) if cap else ""
                    inv[key] = inv.get(key, 0) + n
                    if ts < merithud.PP2_START or merits is None or not cmdr:
                        continue
                    rows.append({
                        "cmdr": hashlib.sha256(cmdr.encode()).hexdigest()[:8],
                        "timestamp": ts, "rank": merithud.rank_for_merits(merits),
                        "type": key, "count": n, "held_after": inv[key],
                        "free_before": free})
    return rows


def load() -> list[dict]:
    if not DATA.is_file():
        return []
    with DATA.open(newline="") as fh:
        return list(csv.DictReader(fh))


def save(rows: list[dict]) -> None:
    rows = sorted(rows, key=lambda r: (r["cmdr"], r["timestamp"]))
    with DATA.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def report(rows: list[dict]) -> None:
    bands: dict[int, list[dict]] = collections.defaultdict(list)
    for r in rows:
        bands[int(r["rank"]) // 5].append(r)
    cmdrs = len({r["cmdr"] for r in rows})
    print(f"{len(rows)} pickups from {cmdrs} commander(s)\n")
    print(f"{'ranks':>7} {'pickups':>7} {'usual':>6} {'formula':>7}  amounts seen")
    top = max(bands) if bands else 0
    missing = []
    for b in range(0, max(top, 15) + 1):
        rs = bands.get(b)
        f = merithud.pp_per_pickup(b * 5)
        label = f"{b * 5}-{b * 5 + 4}"
        if not rs:
            missing.append(label)
            print(f"{label:>7} {0:>7} {'-':>6} {f:>7}  (no data)")
            continue
        counts = collections.Counter(int(r["count"]) for r in rs)
        usual = counts.most_common(1)[0][0]
        biggest = max(counts)
        if usual == f:
            mark = "ok"
        elif len(rs) < 3:  # one or two pickups may be partial (full hold, own choice)
            mark = "too few pickups to tell" + (" (formula too low!)" if biggest > f else "")
        else:
            mark = "formula too low" if biggest > f else "formula too high"
        print(f"{label:>7} {len(rs):>7} {usual:>6} {f:>7}  {dict(counts.most_common(5))}  {mark}")
    if missing:
        print("\nno data yet for ranks " + ", ".join(missing))


def main() -> None:
    rows = load()
    if sys.argv[1:]:
        known = {(r["cmdr"], r["timestamp"]) for r in rows}
        new = [r for r in scan(sys.argv[1:]) if (r["cmdr"], r["timestamp"]) not in known]
        rows += [{k: str(v) for k, v in r.items()} for r in new]
        save(rows)
        print(f"added {len(new)} new pickups to {DATA.relative_to(ROOT)}\n")
    report(rows)


if __name__ == "__main__":
    main()
