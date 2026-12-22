/*
 * MeritHUD in-game overlay: a ReShade add-on that draws the MeritHUD panel inside the game,
 * so it also shows in exclusive fullscreen, where no desktop window can draw over the game.
 *
 * MeritHUD itself (running on the same PC) renders the panel; this add-on fetches the
 * finished picture once a second from http://127.0.0.1:<web_port>/panel.rgba and draws it
 * with ReShade's Dear ImGui on every frame. The port comes from MeritHUD's config file
 * (%APPDATA%\merithud.json, "web_port", default 8765).
 *
 * /panel.rgba layout (little endian): "MHUD", u32 version (1), u32 image width, u32 image
 * height, u32 width and u32 height to draw at, i32 corner (0 top-right, 1 top-left,
 * 2 bottom-right, 3 bottom-left), i32 margin x, i32 margin y, f32 opacity, u32 visible,
 * then image width * height straight-alpha RGBA8 pixels.
 *
 * SPDX-License-Identifier: MIT
 */

#define ImTextureID ImU64
#include <imgui.h>
#include <reshade.hpp>

#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>

#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

using namespace reshade::api;

extern "C" {
__declspec(dllexport) extern const char *NAME;
__declspec(dllexport) extern const char *DESCRIPTION;
}
const char *NAME = "MeritHUD";
const char *DESCRIPTION =
    "Shows the MeritHUD panel in the game, also in exclusive fullscreen. MeritHUD must be running.";

namespace
{
struct Frame
{
    uint32_t img_w = 0, img_h = 0, draw_w = 0, draw_h = 0;
    int32_t corner = 0, margin_x = 20, margin_y = 20;
    float alpha = 1.0f;
    bool visible = false;
    std::vector<uint8_t> pixels;
};

constexpr int DEFAULT_PORT = 8765;
constexpr size_t HEADER_SIZE = 44;

std::mutex g_mutex;
Frame g_frame;               // latest picture from MeritHUD (guarded by g_mutex)
uint64_t g_frame_serial = 0; // bumped for every new picture (guarded by g_mutex)
std::chrono::steady_clock::time_point g_last_ok;
std::atomic<int> g_port{DEFAULT_PORT}; // for the in-game note

void log_info(const std::string &text)
{
    reshade::log::message(reshade::log::level::info, text.c_str());
}
void log_warn(const std::string &text)
{
    reshade::log::message(reshade::log::level::warning, text.c_str());
}
std::atomic<bool> g_running{false};
std::thread g_worker;

// GPU side, only touched on the render thread inside the overlay callback
struct Gpu
{
    device *dev = nullptr;
    resource tex = {};
    resource_view srv = {};
    uint32_t w = 0, h = 0;
    uint64_t serial = 0;
};
Gpu g_gpu;
struct Retired
{
    resource tex;
    resource_view srv;
    int frames_left;
};
std::vector<Retired> g_retired; // textures still referenced by frames in flight

int read_port()
{
    char appdata[MAX_PATH] = {};
    if (!GetEnvironmentVariableA("APPDATA", appdata, MAX_PATH))
        return DEFAULT_PORT;
    std::ifstream file(std::string(appdata) + "\\merithud.json");
    if (!file)
        return DEFAULT_PORT;
    std::stringstream ss;
    ss << file.rdbuf();
    const std::string text = ss.str();
    const size_t key = text.find("\"web_port\"");
    if (key == std::string::npos)
        return DEFAULT_PORT;
    const size_t colon = text.find(':', key);
    if (colon == std::string::npos)
        return DEFAULT_PORT;
    const int port = std::atoi(text.c_str() + colon + 1);
    return port >= 1024 && port <= 65535 ? port : DEFAULT_PORT;
}

// One HTTP/1.0 GET to MeritHUD on this PC; returns the body, or an empty string.
std::string http_get(int port, const char *path)
{
    SOCKET s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (s == INVALID_SOCKET)
        return {};
    DWORD timeout = 1500;
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char *>(&timeout), sizeof(timeout));
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, reinterpret_cast<const char *>(&timeout), sizeof(timeout));
    sockaddr_in addr = {};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(static_cast<u_short>(port));
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    std::string data;
    if (connect(s, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) == 0)
    {
        const std::string req = std::string("GET ") + path + " HTTP/1.0\r\nHost: localhost\r\n\r\n";
        if (send(s, req.data(), static_cast<int>(req.size()), 0) == static_cast<int>(req.size()))
        {
            char buf[65536];
            int n;
            while ((n = recv(s, buf, sizeof(buf), 0)) > 0)
                data.append(buf, n);
        }
    }
    closesocket(s);
    const size_t end = data.find("\r\n\r\n");
    const bool ok = data.compare(0, 12, "HTTP/1.0 200") == 0 || data.compare(0, 12, "HTTP/1.1 200") == 0;
    if (end == std::string::npos || !ok)
        return {};
    return data.substr(end + 4);
}

template <typename T>
T read_le(const std::string &b, size_t off)
{
    T v;
    std::memcpy(&v, b.data() + off, sizeof(T));
    return v;
}

bool parse(const std::string &body, Frame &f)
{
    if (body.size() < HEADER_SIZE || body.compare(0, 4, "MHUD") != 0 || read_le<uint32_t>(body, 4) != 1)
        return false;
    f.img_w = read_le<uint32_t>(body, 8);
    f.img_h = read_le<uint32_t>(body, 12);
    f.draw_w = read_le<uint32_t>(body, 16);
    f.draw_h = read_le<uint32_t>(body, 20);
    f.corner = read_le<int32_t>(body, 24);
    f.margin_x = read_le<int32_t>(body, 28);
    f.margin_y = read_le<int32_t>(body, 32);
    f.alpha = read_le<float>(body, 36);
    f.visible = read_le<uint32_t>(body, 40) != 0;
    if (f.img_w == 0 || f.img_h == 0 || f.img_w > 8192 || f.img_h > 8192)
        return false;
    const size_t size = size_t(f.img_w) * f.img_h * 4;
    if (body.size() < HEADER_SIZE + size)
        return false;
    f.pixels.assign(body.begin() + HEADER_SIZE, body.begin() + HEADER_SIZE + size);
    return true;
}

void worker()
{
    WSADATA wsa;
    WSAStartup(MAKEWORD(2, 2), &wsa);
    int port = read_port();
    g_port = port;
    log_info("add-on loaded, asking MeritHUD for the panel on 127.0.0.1:" + std::to_string(port));
    auto port_checked = std::chrono::steady_clock::now();
    bool connected = false;
    int failures = 0;
    while (g_running)
    {
        const auto now = std::chrono::steady_clock::now();
        if (now - port_checked > std::chrono::seconds(10))
        {
            const int p = read_port(); // follows a port changed in the settings
            if (p != port)
                log_info("port changed to " + std::to_string(p));
            port = p;
            g_port = port;
            port_checked = now;
        }
        Frame f;
        if (parse(http_get(port, "/panel.rgba"), f))
        {
            if (!connected)
                log_info("receiving the panel from MeritHUD (" + std::to_string(f.draw_w) + "x" +
                         std::to_string(f.draw_h) + ")");
            connected = true;
            failures = 0;
            std::lock_guard<std::mutex> lock(g_mutex);
            g_frame = std::move(f);
            ++g_frame_serial;
            g_last_ok = now;
        }
        else if (++failures == 5) // five seconds without a picture
        {
            log_warn(connected ? "lost the connection to MeritHUD (HUD stopped?)"
                               : "no answer from MeritHUD on port " + std::to_string(port) +
                                     " - is the HUD running, with the in-game overlay on?");
            connected = false;
        }
        for (int i = 0; i < 10 && g_running; ++i) // one picture a second, quick to stop
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
    WSACleanup();
}

void release_gpu(bool now)
{
    if (g_gpu.tex.handle != 0)
    {
        if (now)
        {
            g_gpu.dev->destroy_resource_view(g_gpu.srv);
            g_gpu.dev->destroy_resource(g_gpu.tex);
        }
        else
        {
            g_retired.push_back({g_gpu.tex, g_gpu.srv, 4});
        }
    }
    g_gpu.tex = {};
    g_gpu.srv = {};
    g_gpu.w = g_gpu.h = 0;
}

void collect_retired()
{
    for (auto it = g_retired.begin(); it != g_retired.end();)
    {
        if (--it->frames_left <= 0)
        {
            g_gpu.dev->destroy_resource_view(it->srv);
            g_gpu.dev->destroy_resource(it->tex);
            it = g_retired.erase(it);
        }
        else
        {
            ++it;
        }
    }
}

// Upload a new picture: update the texture in place, or make a new one when the size changed.
void upload(const Frame &f)
{
    subresource_data data;
    data.data = const_cast<uint8_t *>(f.pixels.data());
    data.row_pitch = f.img_w * 4;
    data.slice_pitch = f.img_w * f.img_h * 4;
    if (g_gpu.tex.handle != 0 && g_gpu.w == f.img_w && g_gpu.h == f.img_h)
    {
        g_gpu.dev->update_texture_region(data, g_gpu.tex, 0);
        return;
    }
    release_gpu(false);
    const resource_desc desc(f.img_w, f.img_h, 1, 1, format::r8g8b8a8_unorm, 1, memory_heap::default_,
                             resource_usage::shader_resource | resource_usage::copy_dest);
    if (!g_gpu.dev->create_resource(desc, &data, resource_usage::shader_resource, &g_gpu.tex))
    {
        log_warn("could not create the panel texture");
        g_gpu.tex = {};
        return;
    }
    if (!g_gpu.dev->create_resource_view(g_gpu.tex, resource_usage::shader_resource,
                                         resource_view_desc(format::r8g8b8a8_unorm), &g_gpu.srv))
    {
        log_warn("could not create the panel texture view");
        g_gpu.dev->destroy_resource(g_gpu.tex);
        g_gpu.tex = {};
        return;
    }
    g_gpu.w = f.img_w;
    g_gpu.h = f.img_h;
}

// A short note in the game while no picture arrives: for the first minute of the game, and
// for 15 s after the HUD went away. Tells the player which part is missing.
std::chrono::steady_clock::time_point g_first_frame, g_lost_at;
bool g_showing = false; // the panel was drawn on the previous frame

bool g_frame_serial_seen()
{
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_frame_serial != 0;
}

void draw_note(bool had_picture)
{
    const auto now = std::chrono::steady_clock::now();
    if (g_first_frame.time_since_epoch().count() == 0)
        g_first_frame = now;
    if (g_showing) // the picture just went stale
    {
        g_lost_at = now;
        g_showing = false;
    }
    const bool early = now - g_first_frame < std::chrono::seconds(60);
    const bool just_lost = had_picture && now - g_lost_at < std::chrono::seconds(15);
    if (!early && !just_lost)
        return;
    const std::string text = had_picture
        ? "MeritHUD: the HUD stopped - start it again in the MeritHUD launcher"
        : "MeritHUD: waiting for the HUD - start it in the MeritHUD launcher (port " +
              std::to_string(g_port.load()) + ")";
    // a real (input-transparent) window: drawing text straight onto a draw list outside
    // a window crashes in ReShade's Dear ImGui
    ImGui::SetNextWindowPos(ImVec2(20.0f, 20.0f), ImGuiCond_Always, ImVec2(0.0f, 0.0f));
    ImGui::SetNextWindowBgAlpha(0.8f);
    const ImGuiWindowFlags flags = ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoInputs |
                                   ImGuiWindowFlags_AlwaysAutoResize | ImGuiWindowFlags_NoSavedSettings |
                                   ImGuiWindowFlags_NoFocusOnAppearing | ImGuiWindowFlags_NoNav;
    if (ImGui::Begin("MeritHUD status", nullptr, flags))
        ImGui::TextColored(ImVec4(1.0f, 0.55f, 0.0f, 1.0f), "%s", text.c_str());
    ImGui::End();
}

void on_overlay(effect_runtime *runtime)
{
    device *const dev = runtime->get_device();
    if (g_gpu.dev != dev) // first frame, or the game made a new device
    {
        g_gpu = Gpu{};
        g_retired.clear();
        g_gpu.dev = dev;
    }
    collect_retired();

    Frame f;
    bool fresh = false, stale = false;
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        stale = g_frame_serial == 0 || std::chrono::steady_clock::now() - g_last_ok > std::chrono::seconds(5);
        if (g_frame_serial != g_gpu.serial)
        {
            f = g_frame;
            g_gpu.serial = g_frame_serial;
            fresh = true;
        }
        else
        {
            f.draw_w = g_frame.draw_w;
            f.draw_h = g_frame.draw_h;
            f.corner = g_frame.corner;
            f.margin_x = g_frame.margin_x;
            f.margin_y = g_frame.margin_y;
            f.alpha = g_frame.alpha;
            f.visible = g_frame.visible;
        }
    }
    if (fresh)
        upload(f);
    if (stale)
    {
        draw_note(g_frame_serial_seen());
        return;
    }
    g_showing = true;
    if (!f.visible || g_gpu.srv.handle == 0) // hidden with the hotkey
        return;

    const ImVec2 screen = ImGui::GetIO().DisplaySize;
    const float w = static_cast<float>(f.draw_w), h = static_cast<float>(f.draw_h);
    const bool left = f.corner == 1 || f.corner == 3, bottom = f.corner == 2 || f.corner == 3;
    const float x = left ? f.margin_x : screen.x - w - f.margin_x;
    const float y = bottom ? screen.y - h - f.margin_y : f.margin_y;
    const int a = static_cast<int>(f.alpha * 255.0f + 0.5f);
    ImGui::GetForegroundDrawList(nullptr)->AddImage(
        ImTextureRef(g_gpu.srv.handle), ImVec2(x, y), ImVec2(x + w, y + h), ImVec2(0, 0), ImVec2(1, 1),
        IM_COL32(255, 255, 255, a < 0 ? 0 : (a > 255 ? 255 : a)));
}

void on_destroy_device(device *dev)
{
    if (g_gpu.dev != dev)
        return;
    for (const Retired &r : g_retired)
    {
        dev->destroy_resource_view(r.srv);
        dev->destroy_resource(r.tex);
    }
    g_retired.clear();
    release_gpu(true);
    g_gpu = Gpu{};
}
} // namespace

// ReShade calls these outside the loader lock, so the worker thread can be joined safely.
extern "C" __declspec(dllexport) bool AddonInit(HMODULE addon_module, HMODULE reshade_module)
{
    if (!reshade::register_addon(addon_module, reshade_module))
        return false;
    reshade::register_event<reshade::addon_event::reshade_overlay>(on_overlay);
    reshade::register_event<reshade::addon_event::destroy_device>(on_destroy_device);
    g_running = true;
    g_worker = std::thread(worker);
    return true;
}

extern "C" __declspec(dllexport) void AddonUninit(HMODULE addon_module, HMODULE reshade_module)
{
    g_running = false;
    if (g_worker.joinable())
        g_worker.join();
    reshade::unregister_addon(addon_module, reshade_module);
}

#ifdef MERITHUD_SELFTEST
// Test build: fetch one picture from a running MeritHUD and print what the add-on would draw.
#include <cstdio>
int main(int argc, char **argv)
{
    WSADATA wsa;
    WSAStartup(MAKEWORD(2, 2), &wsa);
    const int port = argc > 1 ? std::atoi(argv[1]) : read_port();
    Frame f;
    if (!parse(http_get(port, "/panel.rgba"), f))
    {
        std::printf("no picture from MeritHUD on port %d\n", port);
        return 1;
    }
    std::printf("port %d: image %ux%u, draw %ux%u, corner %d, margin %d/%d, alpha %.2f, visible %d, "
                "first pixel alpha %u\n",
                port, f.img_w, f.img_h, f.draw_w, f.draw_h, f.corner, f.margin_x, f.margin_y, f.alpha,
                f.visible ? 1 : 0, f.pixels[3]);
    return 0;
}
#endif
