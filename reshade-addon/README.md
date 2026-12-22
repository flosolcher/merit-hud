# MeritHUD ReShade add-on

`merithud.addon64` draws the MeritHUD panel inside the game, so it shows in exclusive
fullscreen too. How to install it as a player: see
[Exclusive fullscreen](../README.md#exclusive-fullscreen) in the main README. This page is for
building and changing it.

## How it works

MeritHUD (`merithud.py`) draws the panel itself. With `--ingame` (or `--web`) it runs a small
HTTP server on `127.0.0.1:<web_port>` (default 8765). While a client asks for the panel, it
renders the picture once a second, at twice its size so it stays sharp.

The add-on (`merithud_addon.cpp`):

1. reads `web_port` from `%APPDATA%\merithud.json` (again every 10 s),
2. fetches `GET /panel.rgba` once a second on a worker thread (plain Winsock, HTTP/1.0),
3. uploads the pixels into a texture (`update_texture_region`; a new texture only when the
   size changes, the old one is destroyed a few frames later),
4. draws it on every frame in ReShade's `reshade_overlay` event with
   `ImGui::GetForegroundDrawList()->AddImage`. That event runs even with ReShade's menu closed.

The add-on draws nothing if no picture arrived for 5 s (MeritHUD stopped) or if the panel is
hidden (Ctrl+Shift+H). While no picture arrives it shows a short note instead, during the
first minute of the game and for 15 s after the HUD went away, drawn as an input-transparent
ImGui window. Text drawn straight onto a draw list outside a window crashes in ReShade's
Dear ImGui. It logs to `ReShade.log` (lines tagged `[MeritHUD]`): loaded with the port,
receiving the panel, no answer or connection lost, texture errors.

### `/panel.rgba`

Little endian, 44-byte header, then the pixels:

| Offset | Type | Field |
|---|---|---|
| 0 | char[4] | `MHUD` |
| 4 | u32 | format version, `1` |
| 8 | u32 | image width in pixels |
| 12 | u32 | image height in pixels |
| 16 | u32 | width to draw at, in screen pixels |
| 20 | u32 | height to draw at |
| 24 | i32 | corner: 0 top-right, 1 top-left, 2 bottom-right, 3 bottom-left |
| 28 | i32 | margin from the left/right edge |
| 32 | i32 | margin from the top/bottom edge |
| 36 | f32 | opacity of the whole panel, 0.2–1.0 |
| 40 | u32 | visible (0 when hidden with the hotkey) |
| 44 | u8[w·h·4] | RGBA8 pixels, straight (not premultiplied) alpha, rows top to bottom |

`merithud.py` writes it in `Overlay._render_web` (`struct.pack("<4sIIIIIiiifI", …)`). Change
both sides together and bump the version field when the layout changes.

## Build

With MinGW-w64 (Debian/Ubuntu: `g++-mingw-w64-x86-64-posix`):

```sh
./build.sh                     # -> dist/merithud.addon64
```

Without MinGW installed, in Docker:

```sh
docker run --rm -v "$PWD":/src -w /src debian:bookworm-slim bash -c \
  'apt-get update -qq && apt-get install -y -qq g++-mingw-w64-x86-64-posix && ./build.sh'
```

The add-on is linked statically. It only needs `KERNEL32`, `msvcrt` and `WS2_32`, which every
Windows has. GitHub Actions builds it in the `addon` job and attaches it to each release.

`mingw/Windows.h` only exists because ReShade includes `<Windows.h>` and MinGW's headers
are lowercase on a case-sensitive file system.

## Headers and ReShade versions

`include/` holds the add-on headers of **ReShade 6.9.1** and the matching `imgui.h`/`imconfig.h`
(Dear ImGui at the commit ReShade uses, `IMGUI_VERSION_NUM` 19310), with their licences.
ReShade hands add-ons a table of its own ImGui functions, so `imgui.h` must match the
ReShade release exactly; `reshade_overlay.hpp` stops the build if it does not.

To move to a newer ReShade:

```sh
git clone --depth 1 --branch v<version> https://github.com/crosire/reshade
cp reshade/include/*.hpp include/
git -C reshade ls-tree HEAD deps/imgui           # the ImGui commit
curl -fLo include/imgui.h   https://raw.githubusercontent.com/ocornut/imgui/<commit>/imgui.h
curl -fLo include/imconfig.h https://raw.githubusercontent.com/ocornut/imgui/<commit>/imconfig.h
```

Then build, and update the version in this file and in the main README.

## Test without Windows

- **Fetch and parse:** build with `-DMERITHUD_SELFTEST` into an `.exe` (the same command as in
  `build.sh`, without `-shared`, plus `-DMERITHUD_SELFTEST`). Run it with Wine against a
  running `merithud.py --hud --ingame`: `wine selftest.exe 8765` prints the size, corner and
  visibility it received.
- **Drawing:** needs a GPU. Wine's own Direct3D does not run ReShade's renderer; DXVK does.
  Copy `d3d11.dll` and `dxgi.dll` from a Proton install
  (`files/lib/wine/dxvk/x86_64-windows/`) into the prefix's `system32`. Put a small D3D11
  program in a folder with ReShade's `ReShade64.dll` renamed to `dxgi.dll` and
  `merithud.addon64`, and run it with `WINEDLLOVERRIDES="dxgi=n;d3d11=n"`. To see the result,
  have the test program read back its back buffer after `Present` (swap effect `SEQUENTIAL`,
  one buffer) and save it. Desktop screenshot tools may be blocked on Wayland.
