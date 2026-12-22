# Changelog

All notable changes to MeritHUD. Versions follow [semantic versioning](https://semver.org/).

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

[1.2.0]: https://github.com/flosolcher/merit-hud/releases/tag/v1.2.0
[1.1.0]: https://github.com/flosolcher/merit-hud/releases/tag/v1.1.0
[1.0.0]: https://github.com/flosolcher/merit-hud/releases/tag/v1.0.0
