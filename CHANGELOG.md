# Changelog

All notable changes to MeritHUD. Versions follow [semantic versioning](https://semver.org/).

## [1.7.3] – 2026-12-24

### Fixed
- Windows: "Update in-game overlay" while Elite was running kept showing "Security validation
  failure: maximum process tree depth exceeded!". The game holds the add-on file open; the copy
  started with admin rights hit the same error and started another copy, again and again. The
  copy with admin rights no longer starts another one, and the setup now says to close Elite
  first.

## [1.7.2] – 2026-12-23

### Fixed
- Windows (German and other non-English systems): the launcher crashed at start with
  "'NoneType' object has no attribute 'lower'" while Elite was not running. The answer of
  `tasklist` ("keine Aufgaben … ausgeführt") could not be decoded; it is now read leniently.
- One-off runs (`--once`, `--screenshot`) no longer save their command-line options, so a test
  with `--journal-dir` cannot move the HUD to another journal folder.

## [1.7.1] – 2026-12-23

### Fixed
- Linux: the app menu showed a generic gear instead of the MeritHUD icon when an older
  icon cache in `~/.local/share/icons/hicolor` hid it; the menu entry now names the icon file.
- Linux: docks and Alt+Tab showed a generic icon for the MeritHUD windows (app id "python3");
  MeritHUD now reports the app id `merithud`. Menu and autostart entries of older versions are
  updated at the next start.

## [1.7.0] – 2026-12-23

### Added
- `activity` section and a table in the statistics window: merits by activity (combat,
  deliveries, trade, mining, salvage, exploration, on foot, missions) with share and ≈ merits
  per hour, from the game event right before each merit gain.
- `missions` section: active missions with time left; massacre stacks with kills left per
  target faction, counted from your bounties and combat bonds.
- `explore` section and an Exploration mode: exobiology samples, distance to the last sample
  against the distance the genus needs, bio signals of the body, unsold samples and data with
  values learned from your own sales.
- `carrier` section: own fleet carrier with tritium, balance, location, jump countdown and
  ≈ cooldown.
- `pilot` section: pilot ranks and progress.
- Combat: "NO REBUY" warning when your credits do not cover the rebuy.
- System: how much the control or acquisition progress moved since your last visit.
- Route: ETA from your own time per jump. Powerplay cargo: merits per ton delivered.
- Browser view: a "Keep screen on" button for phones and tablets. It uses the browser's wake
  lock where allowed (secure pages) and otherwise a silent, invisible looping video, because
  browsers refuse the wake lock on `http://<LAN address>`. The choice is remembered.

## [1.6.1] – 2026-12-22

### Added
- The launcher notices a running HUD from an older version (for example after an update),
  says so, and its big button becomes "Restart HUD". The settings window warns on saving when
  the running HUD is too old to know all settings. Before, new features and settings (such as
  the browser view) only appeared after restarting the HUD by hand, without any hint.

### Fixed
- The launcher grows its window when wrapped status texts need more room, so its buttons no
  longer overlap.

## [1.6.0] – 2026-12-22

### Added
- `ppcargo` section (also in the Powerplay mode): how many Powerplay goods one pickup gives at
  your rank, the next step, units aboard, pickups to fill the hold, collected and delivered
  this session. Shows by itself while you carry Powerplay goods.
- Units per pickup formula, fitted to 345 pickups of two commanders (ranks 0–75): +5 per five
  ranks up to rank 20, +10 up to 60, +15 above. Values you collected yourself replace the
  formula for that rank band.
- `tools/pp_pickups.py` and `tools/pp_pickups.csv`: the stored pickups and a script that adds
  journals (folders or zip files) and checks the formula again.

## [1.5.1] – 2026-12-22

### Added
- "Copy diagnostic info" button in the launcher (and `--diagnose`): game folder, display
  mode, ReShade state, whether the HUD runs and hands out the panel, and the important lines
  of `ReShade.log`, ready to paste in a chat or bug report.
- The in-game add-on now tells what is missing: for the first minute of a game it shows
  "waiting for the HUD" in the game while MeritHUD is not running (and "the HUD stopped" when
  it goes away), and it writes what it does into `ReShade.log`.

- The launcher notices an in-game overlay from an older MeritHUD and offers "Update in-game
  overlay".

### Changed
- Shorter button labels in the launcher's "In game" line.

## [1.5.0] – 2026-12-22

### Added
- Works in every display mode without manual steps: the launcher reads Elite's display mode
  and, for exclusive fullscreen, sets up the in-game overlay with one button ("Set up in-game
  overlay"). It finds the game folder (Steam, Epic, Frontier store), downloads ReShade 6.9.1
  from reshade.me (checked against its hash), adds the MeritHUD add-on, asks for admin rights
  only when needed, and removes everything again with the same button. An existing ReShade
  keeps its effects and settings.
- The desktop window hides by itself while the in-game overlay draws the panel.
- The launcher shows ED-UP / EDHM when it finds them (they work alongside), and points to
  the browser view when another mod already uses `dxgi.dll`.
- `--setup-ingame`, `--remove-ingame`, `--overlay-status`, `--game-dir`.

### Changed
- The in-game overlay feed (`--ingame`) is on by default.
- The Windows program has the add-on built in.

## [1.4.0] – 2026-12-22

### Added
- In-game overlay for exclusive fullscreen: `merithud.addon64`, a ReShade add-on that draws the
  MeritHUD panel inside the game, in the same corner and with the same look. MeritHUD hands the
  picture over on `127.0.0.1` (`--ingame`). Source in `reshade-addon/`.
- Browser view (`--web`): the panel as a web page on `http://localhost:8765`. Pin it with the
  Steam overlay's browser (works in exclusive fullscreen too) or open it on a phone or tablet
  (`--web-lan`).
- `--no-window` hides the desktop overlay window, for when only the in-game overlay or the
  browser view is used.
- Settings tab "Browser view" with all of these, and "Open browser view" in the tray menu.

## [1.3.0] – 2026-12-22

### Added
- Modes: My sections, Powerplay, Architect, Trading, Mining. Switch them in the launcher, the
  tray menu, the settings (new "Modes" tab), with `--mode`, or with a second key
  (Ctrl+Shift+M, `--mode-hotkey`) that steps through them in the game.
- `construction` section for system architects: progress of the colonisation site you worked on
  last, tonnes missing and trips needed, the missing commodities with what you have aboard,
  on your carrier or for sale at the station you are docked at, and tonnes delivered per hour.
- `trade` section: profit and CR/h this session, cargo with average purchase price, and the
  sell price and margin at the station you are docked at.
- `mining` section: refined tonnes and t/h, last prospector result with content and
  motherlode, cracked asteroids, limpets left.
- Optional online prices (`--online`, off by default): the nearest station that sells what a
  construction site still needs, and the best station nearby to sell your cargo, from
  spansh.co.uk, within `--max-distance` ly and fitting your ship's landing pad.
- Statistics: tonnes delivered, trade profit and tonnes mined per day and per session.

## [1.2.0] – 2026-12-22

### Added
- Statistics window (launcher → Statistics, tray menu, or `--stats`): merits, kills, credits
  and hours played per day for the last 14/30/90/365 days, this and last Powerplay week,
  merits per hour, best day, and the recent game sessions. Read from the whole journal history.
- Tray icon while the HUD runs: show/hide, settings, statistics, quit; the tooltip shows rank,
  merits to go and unpaid bounties (`--no-tray` turns it off).
- German user interface for the launcher, settings, statistics and tray, chosen from the system
  language or set in Settings → Behaviour (`--language auto|en|de`).
- Several commanders on one PC: the HUD keeps each commander's values apart, the merit goal is
  saved per commander, and the statistics have a commander selector.
- Update notice in the launcher when a newer release is on GitHub (`--no-check-updates` turns
  it off).
- `--version`, and the version in the launcher.
- MIT license.

### Changed
- Release builds take their version number from the git tag.

## [1.1.0] – 2026-12-22

### Added
- Launcher window, opened by a double-click: status of Elite, the HUD and the journal; start/stop
  the HUD; settings; add to the Start menu / app menu; start the HUD at login.
- `--hud` starts the overlay directly.
- README: Steam launch options for Linux and Windows.

## [1.0.0] – 2026-12-22

### Added
- First release: overlay with the sections rank, week, system, combat, target, fighter,
  materials and route; settings window with live preview; show/hide key; waiting for the game;
  sound alerts; merit goal; session log; Windows and Linux builds.

[1.3.0]: https://github.com/flosolcher/merit-hud/releases/tag/v1.3.0
[1.2.0]: https://github.com/flosolcher/merit-hud/releases/tag/v1.2.0
[1.1.0]: https://github.com/flosolcher/merit-hud/releases/tag/v1.1.0
[1.0.0]: https://github.com/flosolcher/merit-hud/releases/tag/v1.0.0
