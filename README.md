# MeritHUD

A Powerplay, combat, colonisation, trade and mining HUD overlay for Elite Dangerous: a
translucent panel in a corner of the screen, styled like the in-game panels. It reads the game's
journal and its side files (`Status.json`, `NavRoute.json`, `Cargo.json`, `Market.json`) and
shows your Powerplay rank progress, the weekly merits, the status of the system you are in,
unpaid bounties, your target, fighter, materials and route, what a construction site still
needs, your trade profit and your mining haul. Mouse clicks pass through it to the game.
For exclusive fullscreen it also draws inside the game (ReShade add-on) or shows as a web page
for the Steam overlay or a phone.

![MeritHUD over the game, all sections](docs/overlay.png)

| Launcher (double-click) | Statistics |
|---|---|
| ![launcher](docs/launcher.png) | ![statistics window](docs/statistics.png) |
| **Settings window with live preview** | **Compact: rank, system, combat** |
| ![settings window](docs/settings.png) | ![compact overlay](docs/overlay-compact.png) |

**Modes** for building, trading and mining (Ctrl+Shift+M steps through them in the game):

![construction, trade, mining and Powerplay cargo sections](docs/modes.png)

![merits by activity, missions, exobiology, carrier, pilot ranks and route sections](docs/sections-more.png)

*Screenshots use a generated demo journal (`python3 tools/make_screenshots.py`).*

## Download

Get the latest program from the [Releases](../../releases/latest) page:

- **Windows 10/11:** `merithud-windows.exe`
- **Linux** (Debian 12+, Ubuntu 24.04+, Arch/Manjaro, …): `merithud-linux`, then
  `chmod +x merithud-linux`
- `merithud.addon64` is only needed for a manual setup of the in-game overlay; the Windows
  program has it built in (see [Exclusive fullscreen](#exclusive-fullscreen))

No installation and no Python needed. **Double-click it**: the launcher shows whether Elite
and the HUD are running and has buttons to start/stop the HUD, open the settings and the
statistics, and add MeritHUD to the Start menu / app menu, plus "start with login". It also
tells you when a newer version is out.

**Windows SmartScreen:** the first start may show "Windows protected your PC" / "Unknown
publisher", because the program is not code-signed (a certificate costs a few hundred euros a
year). Click **More info → Run anyway**. The program is built from this repository's source by
GitHub Actions; you can check the [build logs](../../actions) or build it yourself (see below).

> **Any display mode:** in **borderless** and **windowed** mode the HUD works as it is. For
> exclusive **fullscreen** click **Set up in-game overlay** in the launcher once: the launcher
> sees which mode Elite uses and tells you. See [Exclusive fullscreen](#exclusive-fullscreen).

## Sections

All sections are optional, and you choose their order (see below):

| Section | Shows |
|---|---|
| `rank` | Powerplay rank, progress bar to the next rank, merits, merits still needed, ETA |
| `week` | Merits since the weekly tick, countdown to the next tick, merits per hour for the last 8 h |
| `system` | Powerplay status of the current system: acquisition progress against the strongest rival, or state/control progress/reinforcement/undermining for controlled systems; how much it moved since your last visit (▲/▼, green when it helps your power) |
| `combat` | Unpaid bounties (all factions, since your last payout), kills this session, shields, hull, pips; red warnings for overheating, interdiction, danger, silent running, low fuel, under attack; **NO REBUY** when your credits do not cover the rebuy of your ship (the section then stays visible) |
| `target` | Locked target: ship, pilot, combat rank, wanted status, bounty, shield/hull (only while a target is locked) |
| `fighter` | Fighter status (ready, deployed, docked, destroyed), crew name and rank, fighter hull, losses |
| `materials` | Materials collected this session, the last ones with count/storage limit, how many are full |
| `route` | Plotted route: jumps left, ETA from your own time per jump, destination, fuel %, next star and whether it is scoopable (only while a route is plotted) |
| `construction` | Colonisation site you worked on last: progress, tonnes missing, trips at your cargo capacity, the missing commodities with what is aboard, on your carrier or for sale where you are docked; tonnes delivered per hour |
| `trade` | Trade profit and CR/h this session, cargo with average purchase price, sell price and margin at the station you are docked at |
| `mining` | Refined tonnes and t/h, last prospector result (materials, content, motherlode), cracked asteroids, limpets |
| `ppcargo` | Powerplay goods: how many units one pickup gives at your rank, the next step, units aboard, pickups to fill the hold, collected/delivered this session, merits per ton delivered ([how it is calculated](#powerplay-goods-per-pickup)) |
| `activity` | Merits by activity this session (this week before the first merit): combat, deliveries, trade, mining, salvage, exploration, on foot, missions; share and ≈ merits per hour of each, the best rate highlighted ([how](#merits-by-activity)) |
| `missions` | Active missions with time left; for massacre stacks the kills still needed (the biggest stack of one faction decides), kills done, missions, factions and reward (only while missions are active) |
| `explore` | Exobiology: species being sampled, samples 1–3, distance to the last sample against the distance its genus needs (green when far enough), bio signals and genera of the body you are at, unsold samples (value from your own earlier sales) and unsold exploration data (≈ value from your earlier sales) |
| `carrier` | Your fleet carrier: tritium, balance, location, jump countdown, jump, ≈ cooldown (only with a carrier of your own) |
| `pilot` | Pilot ranks and progress: combat, trade, exploration, mercenary, exobiology, Federation and Empire navy (progress as the game reports it at login) |

Rank thresholds: 2,000 / 5,000 / 9,000 / 15,000 for ranks 2–5, then 8,000 more per rank
(checked against the journal). The weekly tick is assumed to be Thursday 07:00 UTC; change it
with `--tick-hour`. The journal records system status only on a jump or at login ("AS OF").
Powerplay assignments are not in the journal, so the overlay cannot show them.

## Install and run

The downloaded program needs nothing else. To run the script itself instead, you need
Python 3.9+ and PySide6:

```sh
pip install PySide6          # Manjaro/Arch: sudo pacman -S pyside6
python3 merithud.py          # Windows: double-click start-windows.bat
```

Started without options, MeritHUD opens the **launcher**. `--hud` starts the overlay directly,
`--config` opens the settings window.

The journal folder is detected automatically: Windows' (possibly moved) "Saved Games"
folder; on Linux Steam/Proton (also Flatpak, Snap and extra Steam libraries) and the Wine
prefixes of Lutris, Heroic and Bottles. If several are found, the one with the newest journal
wins. Otherwise set it in the settings window or with `--journal-dir` (remembered).

By default the HUD **waits for the game**: it stays hidden until Elite is running and hides
again when it closes. So you can start it once (or at login) and forget about it.

### Start it together with Elite from Steam

In Steam: right-click Elite Dangerous → Properties → General → **Launch options**.

**Linux (Proton).** Replace the path with where you put `merithud-linux`:

```sh
sh -c 'env -u LD_PRELOAD "$HOME/Apps/merithud-linux" --hud --exit-with-game & exec "$@"' sh %command%
```

If you already have launch options, keep environment variables (`NAME=value`) at the front
and anything else (e.g. a launcher like min-ed-launcher) after `sh`, before `%command%`:

```sh
PROTON_USE_XALIA=0 sh -c 'env -u LD_PRELOAD "$HOME/Apps/merithud-linux" --hud --exit-with-game & exec "$@"' sh %command%
```

`sh -c '… & exec "$@"'` starts MeritHUD in the background and then runs the game command Steam
passes in; `env -u LD_PRELOAD` keeps Steam's overlay library out of MeritHUD;
`--exit-with-game` closes it when you quit Elite. With the script: replace the path with
`python3 /path/to/merithud.py`.

**Windows.** Replace the path with where you put `merithud-windows.exe`:

```bat
cmd /c start "" "C:\Tools\merithud-windows.exe" --hud --exit-with-game && %command%
```

`start ""` launches MeritHUD without waiting for it, then Steam runs the game as usual.

Alternatives: tick "Start the HUD when I log in" in the launcher (it waits for the game anyway),
or, with min-ed-launcher on Windows, add MeritHUD to its `processes` setting.

### Settings window

```sh
python3 merithud.py --config     # or: the launcher's "Settings" button
```

- **Sections:** tick which sections to show and drag them into the order you want.
- **Position & look:** corner (top/bottom, left/right), screen, distances from the edges, size,
  background and overall opacity. A live preview with your real data appears on the screen;
  drag it with the mouse to place it.
- **Behaviour:** show/hide key, waiting for the game, auto-hide, sound alerts and volume (with a
  test button), bounty warning, merit goal, weekly tick hour.
- **Modes:** the current mode, the key for the next mode, online prices and their search radius.
- **Browser view:** the web page (on/off, port, network access, its addresses), the overlay
  window on the desktop, and the in-game overlay; see [Exclusive fullscreen](#exclusive-fullscreen).
- **Journal:** shows the detected journal folder, or pick another one.

Saved changes reach a running overlay within a second, including turning the browser view
or the in-game overlay on or off. Only a new hotkey or journal folder needs a restart of the
overlay. **After updating MeritHUD**, a HUD that is still running is the old version and lacks
the new features and settings: the launcher then says so and its big button becomes
**Restart HUD**.

### Show, hide, stop

- **Ctrl+Shift+H** shows/hides it while you play (change with `--hotkey F9`, `--hotkey pause`
  etc.). On Linux the key works while the game window has focus.
- **Stop:** the launcher's "Stop HUD" button, the tray icon's menu, `merithud --quit`, Ctrl+C
  in its terminal, or (Linux) right-click the menu entry → "Stop HUD". Starting it a second
  time is refused.

### Exclusive fullscreen

In exclusive fullscreen the game takes over the screen, and no window can draw on top (the
Steam and Discord overlays only work there because they draw inside the game). MeritHUD can do
the same.

**The easy way: one button.** Open MeritHUD (the launcher). The line **In game** shows which
display mode Elite uses. Click **Set up in-game overlay** and confirm. That's all: start the
HUD and Elite, and the panel appears inside the game, in the same corner and with the same
look, in every display mode. Ctrl+Shift+H still hides it, and the desktop window steps aside
by itself while the game draws the panel, so you never see it twice.

What the button does, so you know:

- It finds the game folder (Steam, Epic or Frontier store; if not, it asks you once where
  `EliteDangerous64.exe` is).
- It downloads [ReShade](https://reshade.me) 6.9.1 from reshade.me, the free graphics add-on
  host many commanders use for shaders, checks the file, and puts it into the game folder as
  `dxgi.dll`, with no effects turned on. If you already have ReShade, it keeps your effects and
  settings and only switches it to the edition that loads add-ons.
- It adds the MeritHUD add-on `merithud.addon64`, which draws the panel. MeritHUD hands it the
  picture over `127.0.0.1` once a second; nothing leaves the PC.
- Windows may ask for admin rights when the game is in `C:\Program Files`.

**Remove it** with the same button (it then says **Remove in-game overlay**): MeritHUD deletes
what it added and puts back a ReShade you had before.

**Other mods:** ReShade uses `dxgi.dll`, so it sits next to mods that use `d3d11.dll`.
**ED-UP** (ED Unofficial Patch, upscaling) says in its own docs that it runs alongside ReShade
with no setting needed; the launcher shows when it finds ED-UP or EDHM. If the game then hangs
at start or ED-UP's F8 menu stops working, remove the in-game overlay with the button and use
the browser view instead. If another mod already uses `dxgi.dll`, the launcher says so and
points you to the browser view.

**If the panel does not show in the game:** click **Copy diagnostic info** in the launcher
and paste it to whoever helps you (or into a [bug report](../../issues/new/choose)). It shows
in one go what is missing. Things to check yourself:

- In the first minute of a game, the add-on shows a note at the top left when it cannot reach
  the HUD ("MeritHUD: waiting for the HUD"). Then start the HUD in the launcher. If you see
  neither the note nor ReShade's short banner at game start, ReShade is not loaded at all.
- The HUD must be running (launcher → Start HUD), and the launcher's **In game** line must say
  "installed". Restart Elite after the setup.
- To check that MeritHUD hands out the panel, open `http://localhost:8765/panel.png` in a
  browser while the HUD runs: it should show the panel.
- ReShade's menu opens with **Home** (German keyboards: **Pos1**); its Add-ons tab should list
  MeritHUD. `ReShade.log` in the game folder lists errors.
- Size, corner and opacity come from **Position & look** in the settings. In fullscreen the
  game may use another resolution than the desktop: if the panel looks too small or too big,
  change **Size** and save.

**Linux/Proton:** borderless works there as it is. If you want the in-game overlay anyway, the
button works too, and Elite's Steam launch options need `WINEDLLOVERRIDES="dxgi=n,b"` in front
of `%command%`.

**Manual setup** (if the button cannot write to the game folder): install ReShade **with full
add-on support** from reshade.me for `EliteDangerous64.exe` (API DirectX 10/11/12, skip the
effects), and copy `merithud.addon64` from the release next to `EliteDangerous64.exe`. On the
command line: `merithud --setup-ingame` / `--remove-ingame`, optionally with the game folder,
and `merithud --overlay-status` to see what MeritHUD detects.

**2. Browser view.** MeritHUD serves the panel as a web page. Turn it on in the settings: tab
**Browser view** → tick **Show the HUD as a web page** → Save (or `--web`). The tab shows the
address, normally `http://localhost:8765`. The HUD must be running.

- **Steam overlay:** in the game press **Shift+Tab**, open the web browser, go to
  `http://localhost:8765`, then **pin** the window (pin icon) and set its opacity. Pinned
  windows stay visible while you play, also in exclusive fullscreen.
- **Phone, tablet, second PC:** tick "Also for other devices in the network" (`--web-lan`) and
  open the address the settings show, e.g. `http://192.168.1.20:8765`. Windows asks once
  whether to allow MeritHUD through the firewall: allow it for private networks.
  Anyone in the same network can then open the page and see your panel (no password); leave
  the option off on public networks. Without it, the page is only reachable from your PC.
- **Keep the screen on:** tap **☀ Keep screen on** in the bottom right corner of the page (it
  fades after a few seconds; tap anywhere to show it again). The page remembers it. Browsers
  allow their proper "keep awake" only on secure (`https`) pages, so over the network address
  the page plays an invisible, silent video instead, which most phones treat as "video
  running". If your screen still goes dark, set it in the device instead, which always works:
  iPhone/iPad: Settings → Display & Brightness → Auto-Lock → Never; Android: Settings →
  Display → Screen timeout, or Developer options → Stay awake (while charging).

### Modes

A mode decides which sections the HUD shows:

| Mode | Sections |
|---|---|
| **My sections** (default) | The ones ticked in Settings → Sections, in your order |
| **Powerplay** | rank, week, activity, system, ppcargo, combat, missions, target, route |
| **Architect** | construction, route, carrier |
| **Trading** | trade, route |
| **Mining** | mining, route |
| **Exploration** | explore, route, carrier |

Switch modes in the launcher, the tray menu, Settings → Modes, with `--mode architect`, or in
the game with **Ctrl+Shift+M**, which steps to the next mode (change it with `--mode-hotkey`).
A fixed mode shows its sections even when auto-hide would hide them; in "My sections" the new
sections appear on their own when they matter (docked at a construction site or carrying what
it needs, cargo aboard, mining in the last 15 minutes).

**Construction sites:** the game writes a site's needs to the journal each time you dock
there, so the HUD shows the state of your last visit ("AS OF …" once it is older than six hours);
deliveries of other players since then are not included. Your carrier's stock is known once
you have opened its market.

**Online prices** (Settings → Modes or `--online`, off by default): for the top missing
commodities of a construction site, the HUD shows the nearest station that has enough in
stock; for your cargo, the station nearby that pays most. It asks
[Spansh](https://spansh.co.uk), which collects market data from players' game clients, for
stations within `--max-distance` ly (default 40) whose prices are at most a week old, that have
a landing pad your ship fits and are not fleet carriers. For this MeritHUD sends your current
system and the commodity name to spansh.co.uk, and loads the list of commodity names from
GitHub once.

![Settings → Modes](docs/settings-modes.png)

### Tray icon

While the HUD runs, MeritHUD sits in the tray (Windows notification area, KDE, Xfce, …): click
it to show/hide the HUD, right-click for settings, statistics and quit. Hover it for rank,
merits to go and unpaid bounties. With the browser view on, the menu also has "Open browser
view". GNOME shows tray icons only with the "AppIndicator and
KStatusNotifierItem Support" extension. Turn it off with `--no-tray`.

### Statistics

The launcher's **Statistics** button (or `--stats`) reads your whole journal history: merits,
kills, credits, hours played, tonnes delivered to construction sites, trade profit or tonnes
mined per day for the last 14, 30, 90 or 365 days, merits this and last
Powerplay week, merits per hour played, your best day, and a table of recent game sessions with
their merits per hour.

### Language and several commanders

The launcher, settings, statistics and tray menu are in **English or German**, following the
system language; change it in Settings → Behaviour or with `--language de`. The HUD panel
itself stays English, like the game's own abbreviations.

If several commanders play on one PC (or you have more than one account), MeritHUD keeps each
commander's values apart, the **merit goal is saved per commander**, and the statistics have a
commander selector.

## Merits by activity

The journal says how many merits you got, not for what. MeritHUD takes the game event right
before each merit gain (at most 20 seconds earlier) as its cause: a bounty, a Powerplay
delivery, a market sale, a refined fragment, a salvage hand-in, sold exploration data, a hacked
holoscreen, a finished mission. In the journals of two commanders this explains about 90 % of
all merits; the rest counts as "other".

Merits per hour count the time since the previous merit gain for the activity of the new one
(a delivery is paid after the haul); a gap over 30 minutes is a break and counts 5 minutes.
The rate is an estimate (≈), good for comparing activities. The statistics window shows the
same split for any period.

## Powerplay goods per pickup

How many Powerplay goods one pickup gives depends only on your Powerplay rank (Powerplay 2.0).
Fitted to 345 pickups of two commanders, ranks 0–75, with b = rank ÷ 5 rounded down:

| Ranks | Units per pickup |
|---|---|
| 0–19 | 20 + 5·b (20, 25, 30, 35) |
| 20–59 | 10·b (40, 50 … 110) |
| 60 and up | 15·b − 60 (120, 135, 150, 165 …) |

Every 5 ranks the amount grows by 5 up to rank 20, by 10 up to rank 60, and by 15 above.
Pickups can follow each other without waiting; only the hold limits how much you carry.
Ranks 25–34 have no data yet (the formula predicts 50 and 60), and rank 0 gave 15 in the one
pickup seen.

The `ppcargo` section marks a value from the formula with `≈`. Once you collect at a rank, it
uses the amount from your own journal instead.

**Help improve it:** the data is in [tools/pp_pickups.csv](tools/pp_pickups.csv) (commanders
as anonymous hashes). Add your journals and check the formula:

```sh
python3 tools/pp_pickups.py "<journal folder or .zip>"
```

## Features besides the sections

- **Sections only when they matter** (`--auto-hide`, on by default): combat shows with
  hardpoints out, in danger, within 15 min of a kill, or when bounties are over the limit;
  materials within 10 min of collecting; fighter while it is out or destroyed.
- **Sound alerts** (`--sound`, on by default): rank-up, shields down, hull below 50 %,
  interdiction, fighter destroyed, bounty limit reached. The tones are generated by the
  script, no sound files needed.
- **Merit goal:** `--goal 167000` (total) or `--goal week:20000` (this week) adds a line to the
  week section with what is left and how long that takes at your current rate. Goals set in
  the settings window apply to the commander who played last.
- **Bounty limit:** unpaid bounties turn red with "CASH IN!" and a beep above
  `--bounty-limit` million CR (default 50), so you don't lose them all if your ship is destroyed.
- **Session log:** when the game shuts down, one line is added to `sessions.csv`: start, end,
  minutes, merits, kills, credits earned, materials collected. Show it with `--sessions`.
  Location: `~/.local/share/merithud/` (Linux) or `%APPDATA%\merithud\` (Windows).

## Options

Everything in the settings window can also be set on the command line. Options marked "saved"
are remembered.

| Option | Effect |
|---|---|
| *(none)* | Open the launcher window |
| `--hud` | Start the HUD overlay directly |
| `--config` | Open the settings window |
| `--stats` | Open the statistics window |
| `--mode architect` | `custom`, `powerplay`, `architect`, `trading`, `mining` (saved) |
| `--mode-hotkey ctrl+shift+m` | Key that steps to the next mode; `""` turns it off (saved) |
| `--online` / `--no-online` | Look up buy/sell stations on Spansh (saved, off by default) |
| `--max-distance 40` | Search radius in ly for the online lookups (saved) |
| `--sections rank,system,combat` | Which sections to show, in this order (saved) |
| `--list-sections` | List all sections |
| `--corner top-right` | `top-right`, `top-left`, `bottom-right`, `bottom-left` (saved) |
| `--margin-x N` / `--margin-y N` | Distance from the side / from top or bottom in pixels (saved) |
| `--screen 1` | Which monitor, 0 = first (saved) |
| `--scale 1.5` | Size factor, e.g. for 1440p/4K (saved) |
| `--bg-alpha 0.45` | Background opacity, 0 = fully transparent; the text stays solid (saved) |
| `--alpha 1.0` | Opacity of the whole overlay, text included (saved) |
| `--hotkey ctrl+shift+h` | Show/hide key; `--hotkey ""` turns it off (saved) |
| `--auto-hide` / `--no-auto-hide` | Show sections only when they matter (saved) |
| `--wait` / `--no-wait` | Stay hidden until Elite runs (saved) |
| `--sound` / `--no-sound`, `--volume 0.6` | Sound alerts and their volume (saved) |
| `--goal 167000` / `--goal week:20000` | Merit goal; `--goal ""` clears it (saved) |
| `--bounty-limit 50` | Unpaid bounty warning in million CR (saved) |
| `--tick-hour 7` | UTC hour of the Thursday Powerplay tick (saved) |
| `--journal-dir PATH` | Journal folder; `--journal-dir ""` = detect again (saved) |
| `--language auto` | Language of the windows: `auto` (system), `en`, `de` (saved) |
| `--tray` / `--no-tray` | Tray icon while the HUD runs (saved) |
| `--ingame` / `--no-ingame` | Feed the in-game overlay (ReShade add-on); on by default (saved) |
| `--setup-ingame [DIR]` / `--remove-ingame [DIR]` | Install / remove the in-game overlay in the game folder |
| `--overlay-status` | Print the display mode, game folder and in-game overlay state |
| `--game-dir PATH` | Folder with `EliteDangerous64.exe`; `""` = find it (saved) |
| `--web` / `--no-web` | Browser view: the panel as a web page (saved) |
| `--web-port 8765` | Port of the browser view and the in-game overlay (saved) |
| `--web-lan` / `--no-web-lan` | Browser view for other devices in the network too (saved) |
| `--window` / `--no-window` | The overlay window on the desktop (saved) |
| `--check-updates` / `--no-check-updates` | Look for a newer release in the launcher (saved) |
| `--exit-with-game` | Quit (instead of hiding) when the game shuts down |
| `--install` / `--autostart` | Add to the app menu / Start menu (and start the HUD at login) |
| `--quit` | Stop the running overlay |
| `--sessions` | Print the session log |
| `--once` | Print the current values in the terminal and exit |
| `--version` | Print the version |

Saved settings are in `~/.config/merithud.json` (Linux) or `%APPDATA%\merithud.json`
(Windows).

On Linux the overlay uses X11 (XWayland under a Wayland session): only X11 lets it place
itself, stay above the game and catch the hotkey; the game also runs under XWayland with Proton.

## Build a standalone program

PyInstaller packs Python, Qt and the script into one program that needs no Python installed.
It cannot cross-compile by itself, so there are three ways:

| Way | Builds | Command |
|---|---|---|
| Docker (on Linux) | Linux, Windows (via Wine) | `./build-docker.sh linux`, `./build-docker.sh windows`, `./build-docker.sh all` |
| GitHub Actions | Windows and Linux; a tag `v*` publishes a Release | `git tag v1.0.0 && git push origin v1.0.0`, or Actions → build → Run workflow |
| Natively | the system you are on | `./build-linux.sh` or `build-windows.bat` |

Results land in `dist/`. Run the built program once with `--install` to get the menu entry or
Start menu shortcut for it.

- The Linux binary is built on Debian 12 (glibc 2.36): it runs on Debian 12+, Ubuntu 24.04+
  and current rolling distributions such as Manjaro and Arch.
- The release workflow starts each built program once (a smoke test) before publishing it.
- macOS is not built: Elite runs there only through CrossOver/Whisky. The script itself works
  on macOS with Python and PySide6 (`--journal-dir` needed).
- The Docker builds need about 5 GB of disk for the two build images.

The ReShade add-on (`merithud.addon64`) is C++ and built with MinGW-w64; see
[reshade-addon/README.md](reshade-addon/README.md). GitHub Actions builds it with the
programs.

## Bugs, ideas, changes

Report bugs or suggest features under [Issues](../../issues/new/choose). What changed in each
version is in the [changelog](CHANGELOG.md).

The update check asks GitHub's public API for the latest release when the launcher opens; it
sends nothing but the request itself. Turn it off with `--no-check-updates`. Online prices are
off unless you turn them on (see Modes).

## License

[MIT](LICENSE): free to use, change and share, also in your own tools, as long as the license
notice stays in.

`reshade-addon/include/` contains headers from [ReShade](https://github.com/crosire/reshade)
(BSD-3-Clause) and [Dear ImGui](https://github.com/ocornut/imgui) (MIT) under their own
licences, which are next to them. ReShade itself is not included; players install it from
reshade.me.

## Disclaimer

MeritHUD is a fan-made tool and not affiliated with or endorsed by Frontier Developments.
Elite Dangerous is a trademark of Frontier Developments plc. MeritHUD only reads the journal
files the game writes for third-party tools; it does not touch the game itself.
