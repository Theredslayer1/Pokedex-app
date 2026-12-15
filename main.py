import base64
import io
import os
import threading
import time

import requests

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
from kivy.utils import platform

try:
    import secrets as local_secrets
except ImportError:
    local_secrets = None

DEFAULT_GEMINI_API_KEY = "REPLACE_WITH_YOUR_AIza_KEY"


def get_gemini_api_key():
    env_key = os.getenv("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    if local_secrets is not None:
        secret_key = str(getattr(local_secrets, "GEMINI_API_KEY", "") or "").strip()
        if secret_key:
            return secret_key
    key = DEFAULT_GEMINI_API_KEY.strip()
    return "" if key == "REPLACE_WITH_YOUR_AIza_KEY" else key


def get_work_dir():
    app = App.get_running_app()
    if app is not None and getattr(app, "user_data_dir", None):
        base_dir = app.user_data_dir
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))
    work_dir = os.path.join(base_dir, "_dex_scan")
    os.makedirs(work_dir, exist_ok=True)
    return work_dir


def get_capture_path():
    return os.path.join(get_work_dir(), "camera_scan.jpg")


GEN_RANGES = {
    "gen1": (0, 151),
    "gen2": (152, 251),
    "gen3": (252, 386),
    "gen4": (387, 493),
    "gen5": (494, 649),
    "gen6": (650, 721),
    "gen7": (722, 809),
    "gen8": (810, 905),
    "gen9": (906, 1025),
}

_tts_lock = threading.Lock()
_speech_generation = 0
_mixer_ready = False
_android_tts = None
_android_tts_ready = False
_species_index = {}
_max_dex_id = 1025


def ensure_mixer():
    global _mixer_ready
    if _mixer_ready:
        return True
    try:
        import pygame

        if not pygame.mixer.get_init():
            pygame.mixer.init()
        _mixer_ready = True
        return True
    except Exception as e:
        print("[Mixer]:", e)
        return False


def stop_speaking():
    global _speech_generation
    _speech_generation += 1
    try:
        import pygame

        if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
            pygame.mixer.music.stop()
    except Exception as e:
        print("[Stop Mixer]:", e)

    if platform == "android" and _android_tts is not None:
        try:
            _android_tts.stop()
        except Exception as e:
            print("[Stop AndroidTTS]:", e)


def _init_android_tts_main_thread(*args):
    global _android_tts, _android_tts_ready
    if platform != "android":
        return
    try:
        from jnius import autoclass

        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        AndroidTTS = autoclass("android.speech.tts.TextToSpeech")
        if _android_tts is None:
            _android_tts = AndroidTTS(PythonActivity.mActivity, None)
        _android_tts_ready = True
    except Exception as e:
        print("[Init AndroidTTS]:", e)


def _android_native_speak(text, gen_id):
    global _android_tts
    if platform != "android" or gen_id != _speech_generation:
        return False

    if _android_tts is None:
        Clock.schedule_once(_init_android_tts_main_thread, 0)
        for _ in range(15):
            if _android_tts is not None or gen_id != _speech_generation:
                break
            time.sleep(0.05)

    if _android_tts is None or gen_id != _speech_generation:
        return False

    try:
        from jnius import autoclass

        Locale = autoclass("java.util.Locale")
        AndroidTTS = autoclass("android.speech.tts.TextToSpeech")
        try:
            _android_tts.setLanguage(Locale.US)
        except Exception:
            pass
        if gen_id != _speech_generation:
            return False
        try:
            _android_tts.speak(text, AndroidTTS.QUEUE_FLUSH, None, None)
        except TypeError:
            _android_tts.speak(text, AndroidTTS.QUEUE_FLUSH, None)
        return True
    except Exception as e:
        print("[AndroidTTS]:", e)
        return False


def speak(text):
    stop_speaking()
    gen_id = _speech_generation
    clean = (
        text.replace("\n", " ")
        .replace("\f", " ")
        .replace("POKéMON", "Pokémon")
        .strip()
    )
    if not clean:
        return

    def run():
        with _tts_lock:
            if gen_id != _speech_generation:
                return
            if platform == "android":
                _android_native_speak(clean, gen_id)
                return

            work_dir = get_work_dir()
            mp3_path = os.path.join(work_dir, f"voice_{gen_id}_{int(time.time() * 1000)}.mp3")
            try:
                from gtts import gTTS

                gTTS(text=clean, lang="en", tld="com").save(mp3_path)
                if gen_id != _speech_generation:
                    return
                if ensure_mixer():
                    import pygame

                    if pygame.mixer.music.get_busy():
                        pygame.mixer.music.stop()
                    pygame.mixer.music.load(mp3_path)
                    pygame.mixer.music.play()
                    while pygame.mixer.music.get_busy():
                        if gen_id != _speech_generation:
                            pygame.mixer.music.stop()
                            break
                        time.sleep(0.1)
                    pygame.mixer.music.unload()
            except Exception as e:
                print("[gTTS/Pygame]:", e)
            finally:
                try:
                    if os.path.exists(mp3_path):
                        os.remove(mp3_path)
                except OSError:
                    pass

    threading.Thread(target=run, daemon=True).start()


def launch_external_camera(capture_path):
    if platform != "android":
        return False
    try:
        from jnius import autoclass

        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        Intent = autoclass("android.content.Intent")
        File = autoclass("java.io.File")
        Uri = autoclass("android.net.Uri")

        if os.path.exists(capture_path):
            os.remove(capture_path)

        intent = Intent("android.media.action.IMAGE_CAPTURE")
        try:
            intent.putExtra("output", Uri.fromFile(File(capture_path)))
        except Exception:
            pass

        PythonActivity.mActivity.startActivity(intent)
        return True
    except Exception as e:
        print("[External Camera]:", e)
        return False


def load_full_species_index():
    global _species_index, _max_dex_id
    try:
        r = requests.get("https://pokeapi.co/api/v2/pokemon-species?limit=2000", timeout=15)
        r.raise_for_status()
        results = r.json().get("results", [])
        idx = {}
        highest = 0
        for item in results:
            name = item.get("name", "").strip().lower()
            url = item.get("url", "").rstrip("/")
            try:
                dex_num = int(url.split("/")[-1])
            except ValueError:
                continue
            if name and dex_num > 0:
                idx[name] = dex_num
                if dex_num > highest:
                    highest = dex_num
        if idx:
            _species_index = idx
            _max_dex_id = highest
    except Exception as e:
        print("[Species Index]:", e)


def resolve_query_target(query):
    q = str(query).strip().lower()
    if not q:
        return None
    if q.isdigit():
        return int(q)
    if q in GEN_RANGES:
        return GEN_RANGES[q][0]
    if q in _species_index:
        return _species_index[q]
    hyphen_q = q.replace(" ", "-")
    if hyphen_q in _species_index:
        return _species_index[hyphen_q]
    for name, dex_id in _species_index.items():
        if q in name:
            return dex_id
    return hyphen_q


def extract_best_image_url(sprites_dict, dex_id):
    if not isinstance(sprites_dict, dict):
        sprites_dict = {}
    other = sprites_dict.get("other") or {}
    official = (other.get("official-artwork") or {}).get("front_default")
    home = (other.get("home") or {}).get("front_default")
    front = sprites_dict.get("front_default")
    for candidate in (official, home, front):
        if candidate:
            return candidate
    if dex_id:
        return (
            "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/"
            f"pokemon/other/official-artwork/{dex_id}.png"
        )
    return None


def detect_image_ext(raw_bytes, url):
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "jpg"
    lower_url = (url or "").lower()
    if lower_url.endswith(".jpg") or lower_url.endswith(".jpeg"):
        return "jpg"
    return "png"


def detect_mime_type(path):
    try:
        with open(path, "rb") as f:
            header = f.read(12)
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if header.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
            return "image/webp"
    except OSError:
        pass
    lower_path = path.lower()
    if lower_path.endswith(".png"):
        return "image/png"
    if lower_path.endswith(".webp"):
        return "image/webp"
    return "image/jpeg"


def get_poke(query):
    target = resolve_query_target(query)
    if target is None:
        return None
    r = requests.get(f"https://pokeapi.co/api/v2/pokemon/{target}", timeout=10)
    if r.status_code != 200:
        return None
    d = r.json()
    sp = requests.get(d["species"]["url"], timeout=10).json()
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
    return {
        "id": d["id"],
        "name": d["name"].capitalize(),
        "cat": cat,
        "types": " and ".join(t["type"]["name"].capitalize() for t in d["types"]),
        "h": d["height"] / 10.0,
        "w": d["weight"] / 10.0,
        "desc": desc.replace("\n", " ").replace("\f", " "),
        "sprite": extract_best_image_url(d.get("sprites"), d["id"]),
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
            padding=10,
            spacing=8,
            **kw,
        )
        self.dex_id = 0
        self._active_core_img = None
        self._last_orientation = None
        self._awaiting_camera_result = False
        self.live_cam = None
        self.speech = "Pokédex online. Ready to scan Pokémon."

        self.top_bar = Panel(
            bg=(0.52, 0.04, 0.08, 1), size_hint_y=None, height=54, padding=[10, 6], spacing=8
        )
        lens = Button(
            size_hint=(None, None),
            size=(42, 42),
            background_normal="",
            background_color=(0.16, 0.76, 0.98, 1),
            color=(0.1, 0.1, 0.12, 1),
            bold=True,
        )
        lens.bind(on_press=self.on_toggle_viewfinder)
        leds = BoxLayout(size_hint_x=None, width=70, spacing=5, padding=[0, 13])
        for c in ((0.95, 0.15, 0.15, 1), (0.95, 0.78, 0.14, 1), (0.2, 0.85, 0.35, 1)):
            leds.add_widget(Button(background_normal="", background_color=c, disabled=True))
        self.top_bar.add_widget(lens)
        self.top_bar.add_widget(leds)
        self.top_bar.add_widget(Label(text="POKÉDEX // NATIONAL", bold=True))

        self.body = BoxLayout(orientation="vertical", spacing=8)
        self.left_pane = BoxLayout(orientation="vertical", spacing=6)

        self.bezel = Panel(bg=(0.12, 0.14, 0.16, 1), padding=4, orientation="vertical")
        self.viewfinder_placeholder = Label(
            text="IN-APP VIEWFINDER\nTap LIVE CAM or SNAP & SCAN",
            color=(0.90, 0.96, 0.98, 1),
            halign="center",
        )
        self.bezel.add_widget(self.viewfinder_placeholder)
        self.left_pane.add_widget(self.bezel)

        srow = BoxLayout(size_hint_y=None, height=42, spacing=6)
        self.inp = TextInput(
            hint_text="Name, Dex #, or gen1..gen9",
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

        arow = BoxLayout(size_hint_y=None, height=40, spacing=6)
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

        tts_btn = Button(
            text="VOICE",
            size_hint_x=0.55,
            background_normal="",
            background_color=(0.12, 0.44, 0.86, 1),
            bold=True,
        )
        tts_btn.bind(on_press=lambda *a: speak(self.speech))

        arow.add_widget(self.cam_toggle_btn)
        arow.add_widget(snap_btn)
        arow.add_widget(tts_btn)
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
            text="Indexing full National Pokédex...",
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

        self.nav = BoxLayout(size_hint_y=None, height=38, spacing=8)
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
        Clock.schedule_once(_init_android_tts_main_thread, 0.2)
        Clock.schedule_once(
            lambda dt: threading.Thread(target=self._init_index_and_greet, daemon=True).start(),
            0.5,
        )

    def _apply_orientation_layout(self, *args):
        is_landscape = self.width >= self.height
        mode = "landscape" if is_landscape else "portrait"
        if mode == self._last_orientation:
            return
        self._last_orientation = mode

        if is_landscape:
            self.body.orientation = "horizontal"
            self.left_pane.size_hint = (0.48, 1.0)
            self.bezel.size_hint = (1.0, 1.0)
            self.scr.size_hint = (0.52, 1.0)
        else:
            self.body.orientation = "vertical"
            self.left_pane.size_hint = (1.0, 0.54)
            self.bezel.size_hint = (1.0, 1.0)
            self.scr.size_hint = (1.0, 0.46)

    def stop_viewfinder(self):
        if self.live_cam is not None:
            try:
                self.live_cam.play = False
                self.bezel.remove_widget(self.live_cam)
            except Exception as e:
                print("[Stop Viewfinder]:", e)
            self.live_cam = None
        if self.viewfinder_placeholder.parent is None:
            self.bezel.add_widget(self.viewfinder_placeholder)
        self.cam_toggle_btn.text = "LIVE CAM"

    def on_toggle_viewfinder(self, inst):
        stop_speaking()
        if self.live_cam is not None:
            self.stop_viewfinder()
            self.viewfinder_placeholder.text = "VIEWFINDER STOPPED\nTap LIVE CAM or SNAP & SCAN"
            return

        try:
            from kivy.uix.camera import Camera

            if self.viewfinder_placeholder.parent is not None:
                self.bezel.remove_widget(self.viewfinder_placeholder)
            cam = Camera(index=0, resolution=(640, 480), play=True)
            self.bezel.add_widget(cam)
            self.live_cam = cam
            self.cam_toggle_btn.text = "STOP CAM"
        except Exception as e:
            print("[Live Cam]:", e)
            self.stop_viewfinder()
            self.viewfinder_placeholder.text = (
                "DIRECT VIEWFINDER BLOCKED BY ANDROID\n"
                "Tap SNAP & SCAN to use camera capture"
            )

    def _init_index_and_greet(self):
        try:
            load_full_species_index()
            count = len(_species_index) if _species_index else _max_dex_id
            self._set_info(
                f"Ready. {count} Pokédex entries indexed.\nTap LIVE CAM or SNAP & SCAN to identify."
            )
            speak(self.speech)
        except Exception as e:
            print("[Init]:", e)
            self._set_info("Ready. Enter a Pokémon name or Dex #.")

    def _step(self, d):
        stop_speaking()
        self.inp.text = str(max(1, min(_max_dex_id, self.dex_id + d)))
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
                r = requests.get(url, timeout=12)
                if r.status_code == 200 and r.content:
                    ext = detect_image_ext(r.content, url)
                    core_img = CoreImage(io.BytesIO(r.content), ext=ext)
                    Clock.schedule_once(lambda dt: self._apply_texture(core_img), 0)
            except Exception as e:
                print("[Sprite]:", e)

        threading.Thread(target=run, daemon=True).start()

    def _show(self, p, announced_name=False):
        if not p:
            self._set_info("Pokémon not found in database.")
            self.speech = "Error. Pokémon not found in the database."
            speak(self.speech)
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
        prefix = f"{p['name']} identified! " if announced_name else ""
        self.speech = (
            f"{prefix}{p['name']}, the {p['cat']}. "
            f"A {p['types']} type Pokémon. {p['desc']}"
        )
        speak(self.speech)

    def on_search(self, inst):
        q = self.inp.text.strip()
        if not q:
            return
        stop_speaking()
        self._set_info(f"Searching for '{q}'...")

        def run():
            try:
                self._show(get_poke(q), announced_name=False)
            except Exception as e:
                print("[Search]:", e)
                self._set_info("Connection error. Check internet.")
                self.speech = "Connection error. Please check your internet connection."
                speak(self.speech)

        threading.Thread(target=run, daemon=True).start()

    def on_snap_and_scan(self, inst):
        stop_speaking()
        api_key = get_gemini_api_key()
        if not api_key:
            self._set_info("Set a valid Gemini AIza... API key in DEFAULT_GEMINI_API_KEY or secrets.py.")
            self.speech = "Camera scanner offline. API key missing."
            speak(self.speech)
            return

        capture_path = get_capture_path()

        if self.live_cam is not None:
            try:
                if os.path.exists(capture_path):
                    os.remove(capture_path)
                self.live_cam.export_to_png(capture_path)
                if os.path.exists(capture_path) and os.path.getsize(capture_path) > 0:
                    self._identify_capture_file(capture_path, mime="image/png", api_key=api_key)
                    return
            except Exception as e:
                print("[Viewfinder Capture]:", e)

        if os.path.exists(capture_path) and os.path.getsize(capture_path) > 0 and self._awaiting_camera_result:
            self._identify_capture_file(capture_path, mime=detect_mime_type(capture_path), api_key=api_key)
            self._awaiting_camera_result = False
            return

        self._awaiting_camera_result = True
        self.viewfinder_placeholder.text = "CAMERA ACTIVE\nSnap Pokémon, then return and tap SNAP & SCAN"
        if not launch_external_camera(capture_path):
            self.viewfinder_placeholder.text = "Open your Camera app, snap Pokémon, then tap SNAP & SCAN"

    def on_resume_from_camera(self):
        if not self._awaiting_camera_result:
            return
        self._awaiting_camera_result = False
        capture_path = get_capture_path()
        api_key = get_gemini_api_key()
        if os.path.exists(capture_path) and os.path.getsize(capture_path) > 0 and api_key:
            self._identify_capture_file(capture_path, mime=detect_mime_type(capture_path), api_key=api_key)
        else:
            self.viewfinder_placeholder.text = "IN-APP VIEWFINDER\nTap LIVE CAM or SNAP & SCAN"

    def _identify_capture_file(self, path, mime="image/jpeg", api_key=""):
        self.viewfinder_placeholder.text = "IDENTIFYING POKÉMON..."
        self._set_info("Analyzing camera image...")
        speak("Analyzing target.")
        prompt_text = (
            "Identify the Pokémon in this image. Reply ONLY with the exact "
            "lowercase English name (e.g. pikachu, charizard). If none, reply NONE."
        )

        def run():
            try:
                with open(path, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode("utf-8")
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    "gemini-2.5-flash:generateContent?key=" + api_key
                )
                payload = {
                    "contents": [
                        {
                            "parts": [
                                {"text": prompt_text},
                                {"inline_data": {"mime_type": mime, "data": b64}},
                            ]
                        }
                    ]
                }
                resp = requests.post(url, json=payload, timeout=15)
                resp.raise_for_status()
                raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                name = raw_text.strip().lower().replace(".", "").replace("'", "")
                Clock.schedule_once(
                    lambda dt: setattr(
                        self.viewfinder_placeholder,
                        "text",
                        "IN-APP VIEWFINDER\nTap LIVE CAM or SNAP & SCAN",
                    ),
                    0,
                )
                if not name or name == "none":
                    self._set_info("No Pokémon recognized from the camera.")
                    self.speech = "Unable to identify any Pokémon in frame."
                    speak(self.speech)
                    return
                self._show(get_poke(name), announced_name=True)
            except Exception as e:
                print("[Camera Identify]:", e)
                Clock.schedule_once(
                    lambda dt: setattr(
                        self.viewfinder_placeholder,
                        "text",
                        "IN-APP VIEWFINDER\nTap LIVE CAM or SNAP & SCAN",
                    ),
                    0,
                )
                self._set_info(f"Camera scan error: {e}")
                self.speech = "Camera scanner error."
                speak(self.speech)
            finally:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                except OSError:
                    pass

        threading.Thread(target=run, daemon=True).start()


class DexApp(App):
    def build(self):
        self.title = "Pokédex"
        self.ui = DexUI()
        return self.ui

    def on_pause(self):
        if hasattr(self, "ui") and self.ui is not None:
            self.ui.stop_viewfinder()
        return True

    def on_resume(self):
        if hasattr(self, "ui") and self.ui is not None:
            self.ui.on_resume_from_camera()
        return True


if __name__ == "__main__":
    DexApp().run()
