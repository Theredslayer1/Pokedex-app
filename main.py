import base64
import io
import json
import os
import ssl
import threading
import urllib.error
import urllib.request

from kivy.app import App
from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.graphics import Color, Line, Rectangle
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.image import Image as KivyImage
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

try:
    import certifi
except ImportError:
    certifi = None

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_VISION_MODEL = "qwen/qwen3.8-27b"
DEFAULT_GROQ_API_KEY = "Gsk_fgJnE5tJ7p7TPkJ94y8nWGdyb3FYhX6MMysOqwQKrsbxYYqnZ9Ls"
SCAN_TIMEOUT_SECONDS = 90


def get_groq_api_key():
    key = str(DEFAULT_GROQ_API_KEY or "").strip().strip('"').strip("'")
    return key if key else "Gsk_fgJnE5tJ7p7TPkJ94y8nWGdyb3FYhX6MMysOqwQKrsbxYYqnZ9Ls"


def _ssl_context():
    if certifi is not None:
        return ssl.create_default_context(cafile=certifi.where())
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _http_get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "PokedexApp/1.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_get_bytes(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "PokedexApp/1.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
        return resp.read()


def _http_post_json(url, payload, headers=None, timeout=SCAN_TIMEOUT_SECONDS):
    data = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "User-Agent": "PokedexApp/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(
        url,
        data=data,
        headers=req_headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code}: {e.reason} {body[:200]}".strip()) from e


def get_capture_path():
    app = App.get_running_app()
    base_dir = (
        app.user_data_dir
        if app is not None and getattr(app, "user_data_dir", None)
        else os.path.dirname(os.path.abspath(__file__))
    )
    scan_dir = os.path.join(base_dir, "_dex_scan")
    os.makedirs(scan_dir, exist_ok=True)
    return os.path.join(scan_dir, "camera_scan.jpg")


def get_poke(query):
    q = str(query).strip().lower()
    if not q:
        return None
    target = int(q) if q.isdigit() else q.replace(" ", "-")
    d = _http_get_json(f"https://pokeapi.co/api/v2/pokemon/{target}", timeout=15)
    sp = _http_get_json(d["species"]["url"], timeout=15)
    cat = next(
        (g["genus"] for g in sp.get("genera", []) if g["language"]["name"] == "en"),
        "Unknown Pokémon",
    )
    desc = next(
        (
            e["flavor_text"]
            for e in sp.get("flavor_text_entries", [])
            if e["language"]["name"] == "en"
        ),
        "No descriptive data available.",
    )
    sprites = d.get("sprites") or {}
    other = sprites.get("other") or {}
    sprite = (
        (other.get("official-artwork") or {}).get("front_default")
        or sprites.get("front_default")
    )
    return {
        "id": d["id"],
        "name": d["name"].capitalize(),
        "cat": cat,
        "types": " and ".join(t["type"]["name"].capitalize() for t in d["types"]),
        "h": d["height"] / 10.0,
        "w": d["weight"] / 10.0,
        "desc": desc.replace("\n", " ").replace("\f", " "),
        "sprite": sprite,
    }


class Panel(BoxLayout):
    def __init__(self, bg, border=None, bw=2, **kw):
        super().__init__(**kw)
        with self.canvas.before:
            Color(*bg)
            self._r = Rectangle(pos=self.pos, size=self.size)
            self._l = None
            if border:
                Color(*border)
                self._l = Line(rectangle=(self.x, self.y, self.width, self.height), width=bw)
        self.bind(pos=self._upd, size=self._upd)

    def _upd(self, *a):
        self._r.pos, self._r.size = self.pos, self.size
        if self._l:
            self._l.rectangle = (self.x, self.y, self.width, self.height)


class DexUI(Panel):
    def __init__(self, **kw):
        super().__init__(
            bg=(0.78, 0.08, 0.14, 1),
            border=(0.52, 0.04, 0.08, 1),
            bw=4,
            orientation="vertical",
            padding=8,
            spacing=6,
            **kw,
        )
        self.dex_id = 0
        self._active_core_img = None
        self._last_orientation = None
        self.live_cam = None

        self.top_bar = Panel(
            bg=(0.52, 0.04, 0.08, 1), size_hint_y=None, height=50, padding=[10, 5], spacing=8
        )
        lens = Button(
            size_hint=(None, None),
            size=(40, 40),
            background_normal="",
            background_color=(0.16, 0.76, 0.98, 1),
            color=(0.1, 0.1, 0.12, 1),
            bold=True,
        )
        lens.bind(on_press=self.on_toggle_viewfinder)
        leds = BoxLayout(size_hint_x=None, width=70, spacing=5, padding=[0, 12])
        for c in ((0.95, 0.15, 0.15, 1), (0.95, 0.78, 0.14, 1), (0.2, 0.85, 0.35, 1)):
            leds.add_widget(Button(background_normal="", background_color=c, disabled=True))
        self.top_bar.add_widget(lens)
        self.top_bar.add_widget(leds)
        self.top_bar.add_widget(Label(text="POKÉDEX // NATIONAL", bold=True))

        self.body = BoxLayout(orientation="vertical", spacing=6)
        self.left_pane = BoxLayout(orientation="vertical", spacing=5)

        self.bezel = Panel(
            bg=(0.12, 0.14, 0.16, 1),
            padding=4,
            orientation="vertical",
            size_hint=(1.0, 1.0),
        )
        self.viewfinder_placeholder = Label(
            text="VIEWFINDER\nTap LIVE CAM or SNAP & SCAN",
            color=(0.90, 0.96, 0.98, 1),
            halign="center",
        )
        self.bezel.add_widget(self.viewfinder_placeholder)
        self.left_pane.add_widget(self.bezel)

        srow = BoxLayout(size_hint_y=None, height=40, spacing=6)
        self.inp = TextInput(
            hint_text="Name or Dex #",
            multiline=False,
            background_color=(1, 1, 1, 1),
            foreground_color=(0.1, 0.1, 0.12, 1),
        )
        self.inp.bind(on_text_validate=self.on_search)
        sbtn = Button(
            text="SEARCH",
            size_hint_x=0.28,
            background_normal="",
            background_color=(0.12, 0.44, 0.86, 1),
            bold=True,
        )
        sbtn.bind(on_press=self.on_search)
        srow.add_widget(self.inp)
        srow.add_widget(sbtn)
        self.left_pane.add_widget(srow)

        arow = BoxLayout(size_hint_y=None, height=38, spacing=6)
        self.cam_toggle_btn = Button(
            text="LIVE CAM",
            background_normal="",
            background_color=(0.16, 0.76, 0.98, 1),
            color=(0.1, 0.1, 0.12, 1),
            bold=True,
        )
        self.cam_toggle_btn.bind(on_press=self.on_toggle_viewfinder)

        snap_btn = Button(
            text="SNAP & SCAN",
            background_normal="",
            background_color=(0.95, 0.78, 0.14, 1),
            color=(0.1, 0.1, 0.12, 1),
            bold=True,
        )
        snap_btn.bind(on_press=self.on_snap_and_scan)

        arow.add_widget(self.cam_toggle_btn)
        arow.add_widget(snap_btn)
        self.left_pane.add_widget(arow)

        self.scr = Panel(
            bg=(0.18, 0.42, 0.25, 1),
            border=(0.1, 0.24, 0.14, 1),
            bw=3,
            padding=8,
            spacing=8,
            orientation="horizontal",
        )
        self.sp_box = Panel(
            bg=(0.88, 0.96, 0.89, 1), size_hint_x=0.38, padding=4, orientation="vertical"
        )
        self.sprite = KivyImage(allow_stretch=True, keep_ratio=True)
        self.sp_box.add_widget(self.sprite)
        self.scr.add_widget(self.sp_box)

        sv = ScrollView(size_hint_x=0.62)
        self.info = Label(
            text="Ready. Search a Pokémon or tap SNAP & SCAN.",
            color=(0.9, 0.98, 0.92, 1),
            size_hint_y=None,
            halign="left",
            valign="top",
        )
        self.info.bind(
            width=lambda i, v: setattr(i, "text_size", (v, None)),
            texture_size=lambda i, v: setattr(i, "height", v[1]),
        )
        sv.add_widget(self.info)
        self.scr.add_widget(sv)

        self.body.add_widget(self.left_pane)
        self.body.add_widget(self.scr)

        self.nav = BoxLayout(size_hint_y=None, height=36, spacing=8)
        pbtn = Button(
            text="< PREV",
            background_normal="",
            background_color=(0.52, 0.04, 0.08, 1),
            bold=True,
        )
        pbtn.bind(on_press=lambda *a: self._step(-1))
        nbtn = Button(
            text="NEXT >",
            background_normal="",
            background_color=(0.52, 0.04, 0.08, 1),
            bold=True,
        )
        nbtn.bind(on_press=lambda *a: self._step(1))
        self.nav.add_widget(pbtn)
        self.nav.add_widget(nbtn)

        self.add_widget(self.top_bar)
        self.add_widget(self.body)
        self.add_widget(self.nav)

        self.bind(size=self._apply_orientation_layout)
        Clock.schedule_once(lambda dt: self._apply_orientation_layout(), 0)

    def _sync_camera_to_bezel(self, *args):
        if self.live_cam is None:
            return
        try:
            self.live_cam.size_hint = (1.0, 1.0)
            self.live_cam.pos = self.bezel.pos
            self.live_cam.size = self.bezel.size
            self.live_cam.canvas.ask_update()
        except Exception as e:
            print("[Sync Cam]:", e)

    def _apply_orientation_layout(self, *args):
        is_landscape = self.width >= self.height
        mode = "landscape" if is_landscape else "portrait"
        if mode != self._last_orientation:
            self._last_orientation = mode

            if is_landscape:
                self.body.orientation = "horizontal"
                self.left_pane.size_hint = (0.56, 1.0)
                self.bezel.size_hint = (1.0, 1.0)
                self.scr.size_hint = (0.44, 1.0)
            else:
                self.body.orientation = "vertical"
                self.left_pane.size_hint = (1.0, 0.62)
                self.bezel.size_hint = (1.0, 1.0)
                self.scr.size_hint = (1.0, 0.38)

        Clock.schedule_once(self._sync_camera_to_bezel, 0.05)

    def on_toggle_viewfinder(self, inst):
        if self.live_cam is not None:
            try:
                self.live_cam.play = False
                self.bezel.remove_widget(self.live_cam)
            except Exception as e:
                print("[Stop Cam]:", e)
            self.live_cam = None
            if self.viewfinder_placeholder.parent is None:
                self.bezel.add_widget(self.viewfinder_placeholder)
            self.cam_toggle_btn.text = "LIVE CAM"
            return

        try:
            from kivy.uix.camera import Camera

            if self.viewfinder_placeholder.parent is not None:
                self.bezel.remove_widget(self.viewfinder_placeholder)
            cam = Camera(index=0, resolution=(640, 480), play=True, size_hint=(1.0, 1.0))
            self.bezel.add_widget(cam)
            self.live_cam = cam
            self.cam_toggle_btn.text = "STOP CAM"
            Clock.schedule_once(self._sync_camera_to_bezel, 0.05)
        except Exception as e:
            print("[Live Cam]:", e)
            if self.viewfinder_placeholder.parent is None:
                self.bezel.add_widget(self.viewfinder_placeholder)
            self.viewfinder_placeholder.text = f"Camera preview error:\n{e}"

    def _step(self, d):
        self.inp.text = str(max(1, min(1025, self.dex_id + d)))
        self.on_search(None)

    def _set_info(self, txt):
        Clock.schedule_once(lambda dt: setattr(self.info, "text", txt), 0)

    def _apply_texture(self, core_img):
        self._active_core_img = core_img
        self.sprite.texture = core_img.texture
        self.sprite.canvas.ask_update()

    def _set_sprite(self, url):
        if not url:
            Clock.schedule_once(lambda dt: setattr(self.sprite, "texture", None), 0)
            return

        def run():
            try:
                raw = _http_get_bytes(url, timeout=15)
                if raw:
                    ext = "jpg" if raw.startswith(b"\xff\xd8\xff") else "png"
                    core_img = CoreImage(io.BytesIO(raw), ext=ext)
                    Clock.schedule_once(lambda dt: self._apply_texture(core_img), 0)
            except Exception as e:
                print("[Sprite]:", e)

        threading.Thread(target=run, daemon=True).start()

    def _show(self, p):
        if not p:
            self._set_info("Pokémon not found.")
            return
        self.dex_id = p["id"]
        self._set_info(
            f"#{p['id']:04d} {p['name'].upper()}\n"
            f"{p['cat']}\n"
            f"Type: {p['types']}\n"
            f"Ht: {p['h']} m | Wt: {p['w']} kg\n\n"
            f"{p['desc']}"
        )
        self._set_sprite(p["sprite"])

    def on_search(self, inst):
        q = self.inp.text.strip()
        if not q:
            return
        self._set_info(f"Searching for '{q}'...")

        def run():
            try:
                self._show(get_poke(q))
            except Exception as e:
                print("[Search]:", e)
                self._set_info(f"Search error: {e}")

        threading.Thread(target=run, daemon=True).start()

    def on_snap_and_scan(self, inst):
        capture_path = get_capture_path()
        api_key = get_groq_api_key()
        if self.live_cam is None:
            self._set_info("Turn on LIVE CAM first, then tap SNAP & SCAN.")
            return

        self._set_info(f"Scanning image with Groq (up to {SCAN_TIMEOUT_SECONDS}s)...")

        def run():
            try:
                if os.path.exists(capture_path):
                    os.remove(capture_path)
                Clock.schedule_once(lambda dt: self.live_cam.export_to_png(capture_path), 0)
                for _ in range(20):
                    if os.path.exists(capture_path) and os.path.getsize(capture_path) > 0:
                        break
                    threading.Event().wait(0.1)

                if not os.path.exists(capture_path) or os.path.getsize(capture_path) == 0:
                    self._set_info("Could not capture frame from camera.")
                    return

                with open(capture_path, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode("utf-8")

                payload = {
                    "model": GROQ_VISION_MODEL,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "text",
                                    "text": (
                                        "Identify the Pokémon in this image. Reply ONLY with the "
                                        "exact lowercase English name (e.g. pikachu, charizard). "
                                        "If none, reply NONE."
                                    ),
                                },
                                {
                                    "type": "image_url",
                                    "image_url": {"url": f"data:image/png;base64,{b64}"},
                                },
                            ],
                        }
                    ],
                }
                resp_json = _http_post_json(
                    GROQ_API_URL,
                    payload,
                    headers={"Authorization": f"Bearer {api_key}"},
                    timeout=SCAN_TIMEOUT_SECONDS,
                )
                raw_text = resp_json["choices"][0]["message"]["content"]
                name = raw_text.strip().lower().replace(".", "").replace("'", "")
                if not name or name == "none":
                    self._set_info("No Pokémon recognized.")
                    return
                self._show(get_poke(name))
            except Exception as e:
                print("[Scan]:", e)
                self._set_info(f"Scan error: {e}")
            finally:
                try:
                    if os.path.exists(capture_path):
                        os.remove(capture_path)
                except OSError:
                    pass

        threading.Thread(target=run, daemon=True).start()


class DexApp(App):
    def build(self):
        self.title = "Pokédex"
        return DexUI()


if __name__ == "__main__":
    DexApp().run()
