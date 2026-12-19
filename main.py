import json
import os
import random

from kivy.app import App
from kivy.clock import Clock
from kivy.core.audio import SoundLoader
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, Rectangle
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.utils import platform

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEX_JSON = os.path.join(BASE_DIR, "offline_pokedex.json")
SPRITES_DIR = os.path.join(BASE_DIR, "dex_sprites")


def resolve_cries_dir():
    for name in ("Cries", "cries"):
        candidate = os.path.join(BASE_DIR, name)
        if os.path.isdir(candidate):
            return candidate
    return os.path.join(BASE_DIR, "Cries")


CRIES_DIR = resolve_cries_dir()


def load_offline_dex():
    if not os.path.exists(DEX_JSON):
        return {}
    with open(DEX_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def find_sprite(poke_id):
    pid = int(poke_id)
    candidates = [
        os.path.join(SPRITES_DIR, f"{pid:04d}.png"),
        os.path.join(SPRITES_DIR, f"{pid:03d}.png"),
        os.path.join(SPRITES_DIR, f"{pid}.png"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    if os.path.isdir(SPRITES_DIR):
        prefix4 = f"{pid:04d}"
        prefix = str(pid)
        for fn in sorted(os.listdir(SPRITES_DIR)):
            low = fn.lower()
            if low.endswith(".png") and (
                low.startswith(prefix4)
                or low.startswith(f"{prefix}-")
                or low == f"{prefix}.png"
            ):
                return os.path.join(SPRITES_DIR, fn)
    return None


def find_cry(poke_id):
    pid = int(poke_id)
    candidates = []
    for ext in (".ogg", ".wav", ".mp3", ".m4a"):
        candidates.append(os.path.join(CRIES_DIR, f"{pid:04d}{ext}"))
        candidates.append(os.path.join(CRIES_DIR, f"{pid:03d}{ext}"))
        candidates.append(os.path.join(CRIES_DIR, f"{pid}{ext}"))
    for path in candidates:
        if os.path.exists(path):
            return path
    if os.path.isdir(CRIES_DIR):
        prefix4 = f"{pid:04d}"
        prefix3 = f"{pid:03d}"
        prefix = str(pid)
        for fn in sorted(os.listdir(CRIES_DIR)):
            low = fn.lower()
            if low.endswith((".ogg", ".wav", ".mp3", ".m4a")) and (
                low.startswith(prefix4)
                or low.startswith(prefix3)
                or low.startswith(f"{prefix}.")
                or low.startswith(f"{prefix}-")
            ):
                return os.path.join(CRIES_DIR, fn)
    return None


class ScanlineOverlay(FloatLayout):
    """Static/scanline flicker overlay for CRT Pokédex transitions."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.lines = []
        self.noise_blocks = []
        self._redraw_ev = None
        self.bind(pos=self._schedule_redraw, size=self._schedule_redraw)

    def _schedule_redraw(self, *_):
        if self._redraw_ev:
            self._redraw_ev.cancel()
        self._redraw_ev = Clock.schedule_once(lambda *_: self.redraw(intensity=0.0), 0)

    def redraw(self, intensity=0.35):
        self.canvas.clear()
        if intensity <= 0.01 or self.width <= 1 or self.height <= 1:
            return

        x0, y0 = self.pos
        w, h = self.size

        with self.canvas:
            # Scanlines
            Color(0.02, 0.08, 0.04, min(0.65, 0.25 + intensity * 0.4))
            step = 6
            y = y0
            while y < y0 + h:
                Rectangle(pos=(x0, y), size=(w, 2))
                y += step

            # Static blocks
            count = int(18 + intensity * 45)
            for _ in range(count):
                bw = random.uniform(w * 0.08, w * 0.65)
                bh = random.uniform(2, 10)
                bx = x0 + random.uniform(0, max(1, w - bw))
                by = y0 + random.uniform(0, max(1, h - bh))
                shade = random.uniform(0.35, 0.95)
                Color(shade, shade + 0.05 if shade < 0.9 else 1.0, shade, intensity * 0.55)
                Rectangle(pos=(bx, by), size=(bw, bh))

            # Horizontal rolling tear
            tear_y = y0 + random.uniform(0, max(1, h - 14))
            Color(0.75, 1.0, 0.82, intensity * 0.45)
            Rectangle(pos=(x0, tear_y), size=(w, random.uniform(3, 12)))


class AnimePokedexRoot(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation="vertical", padding=10, spacing=8, **kwargs)

        self.dex = load_offline_dex()
        self.ids_sorted = sorted(
            int(k) for k in self.dex.keys() if str(k).isdigit()
        )
        self.current_pid = None
        self.current_idx = -1

        self._sound = None
        self._android_player = None
        self._glitch_event = None
        self._glitch_ticks = 0
        self._pending_pid = None
        self._pending_animate = True

        # Outer anime Pokédex red shell
        with self.canvas.before:
            Color(0.78, 0.07, 0.14, 1)
            self._bg = Rectangle(pos=self.pos, size=self.size)
            Color(0.45, 0.03, 0.07, 1)
            self._border = Line(rectangle=(self.x, self.y, self.width, self.height), width=2)
        self.bind(pos=self._update_shell, size=self._update_shell)

        # Top anime header: glowing blue camera lens + 3 LEDs + title
        header = BoxLayout(size_hint_y=None, height=62, spacing=10, padding=(6, 4))
        lens_wrap = FloatLayout(size_hint_x=None, width=64)
        with lens_wrap.canvas:
            Color(0.92, 0.94, 0.98, 1)
            self._lens_ring = Ellipse(pos=(4, 5), size=(52, 52))
            Color(0.08, 0.56, 0.96, 1)
            self._lens_core = Ellipse(pos=(9, 10), size=(42, 42))
            Color(0.68, 0.92, 1.0, 0.9)
            self._lens_glint = Ellipse(pos=(17, 34), size=(14, 12))
        lens_wrap.bind(
            pos=lambda w, *_: self._sync_lens(w),
            size=lambda w, *_: self._sync_lens(w),
        )
        header.add_widget(lens_wrap)

        leds = BoxLayout(size_hint_x=None, width=64, spacing=6, padding=(0, 22))
        self._led_colors = []
        for rgba in (
            (0.95, 0.16, 0.18, 1),
            (0.98, 0.82, 0.14, 1),
            (0.22, 0.86, 0.36, 1),
        ):
            led = FloatLayout(size_hint=(None, None), size=(15, 15))
            with led.canvas:
                c = Color(*rgba)
                e = Ellipse(pos=led.pos, size=led.size)
            led.bind(
                pos=lambda w, _, el=e: setattr(el, "pos", w.pos),
                size=lambda w, _, el=e: setattr(el, "size", w.size),
            )
            self._led_colors.append(c)
            leds.add_widget(led)
        header.add_widget(leds)

        self.header_status = Label(
            text="KANTODEX MK-I  |  STANDBY",
            bold=True,
            font_size="14sp",
            color=(1, 0.94, 0.94, 1),
            halign="right",
            valign="middle",
        )
        self.header_status.bind(size=lambda l, s: setattr(l, "text_size", s))
        header.add_widget(self.header_status)
        self.add_widget(header)

        # Search row
        search_bar = BoxLayout(size_hint_y=None, height=46, spacing=8)
        self.search_input = TextInput(
            hint_text="Search ID or name (e.g. 25 or Pikachu)",
            multiline=False,
            background_color=(0.12, 0.14, 0.14, 1),
            foreground_color=(0.82, 1.0, 0.86, 1),
            hint_text_color=(0.45, 0.62, 0.50, 1),
            padding=(10, 12),
        )
        self.search_input.bind(on_text_validate=lambda *_: self.search_pokemon())
        search_btn = Button(
            text="SCAN",
            bold=True,
            size_hint_x=0.28,
            background_normal="",
            background_color=(0.14, 0.44, 0.78, 1),
            color=(1, 1, 1, 1),
        )
        search_btn.bind(on_press=lambda *_: self.search_pokemon())
        search_bar.add_widget(self.search_input)
        search_bar.add_widget(search_btn)
        self.add_widget(search_bar)

        # Responsive main viewport (vertical in portrait, horizontal in landscape)
        self.content_area = BoxLayout(orientation="vertical", spacing=8, size_hint_y=1)
        self.add_widget(self.content_area)

        # Bezel + CRT screen for sprite
        self.screen_bezel = BoxLayout(padding=10, size_hint=(1, 0.54))
        with self.screen_bezel.canvas.before:
            Color(0.88, 0.89, 0.90, 1)
            self._bezel_bg = Rectangle(pos=self.screen_bezel.pos, size=self.screen_bezel.size)
        self.screen_bezel.bind(
            pos=lambda w, *_: setattr(self._bezel_bg, "pos", w.pos),
            size=lambda w, *_: setattr(self._bezel_bg, "size", w.size),
        )

        self.sprite_screen = FloatLayout()
        with self.sprite_screen.canvas.before:
            Color(0.07, 0.14, 0.09, 1)
            self._sbg = Rectangle(pos=self.sprite_screen.pos, size=self.sprite_screen.size)
        self.sprite_screen.bind(
            pos=lambda w, *_: setattr(self._sbg, "pos", w.pos),
            size=lambda w, *_: setattr(self._sbg, "size", w.size),
        )

        self.sprite_img = Image(
            source="",
            allow_stretch=True,
            keep_ratio=True,
            size_hint=(0.86, 0.86),
            pos_hint={"center_x": 0.5, "center_y": 0.5},
        )
        self.scanline_overlay = ScanlineOverlay(size_hint=(1, 1), pos_hint={"x": 0, "y": 0})
        self.sprite_screen.add_widget(self.sprite_img)
        self.sprite_screen.add_widget(self.scanline_overlay)
        self.screen_bezel.add_widget(self.sprite_screen)

        # Retro green LCD data panel
        self.info_box = BoxLayout(orientation="vertical", padding=10, spacing=4, size_hint=(1, 0.46))
        with self.info_box.canvas.before:
            Color(0.11, 0.27, 0.17, 1)
            self._ibg = Rectangle(pos=self.info_box.pos, size=self.info_box.size)
            Color(0.45, 0.78, 0.52, 0.75)
            self._iborder = Line(
                rectangle=(self.info_box.x, self.info_box.y, self.info_box.width, self.info_box.height),
                width=1.2,
            )
        self.info_box.bind(
            pos=self._sync_info_box,
            size=self._sync_info_box,
        )

        self.title_lbl = Label(
            text="",
            bold=True,
            font_size="19sp",
            color=(0.86, 1.0, 0.88, 1),
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=32,
        )
        self.title_lbl.bind(size=lambda l, s: setattr(l, "text_size", s))

        self.meta_lbl = Label(
            text="",
            font_size="13sp",
            color=(0.68, 0.94, 0.74, 1),
            halign="left",
            valign="top",
            size_hint_y=None,
            height=44,
        )
        self.meta_lbl.bind(size=lambda l, s: setattr(l, "text_size", s))

        self.desc_lbl = Label(
            text="",
            font_size="14sp",
            color=(0.88, 1.0, 0.90, 1),
            halign="left",
            valign="top",
        )
        self.desc_lbl.bind(size=lambda l, s: setattr(l, "text_size", s))

        self.info_box.add_widget(self.title_lbl)
        self.info_box.add_widget(self.meta_lbl)
        self.info_box.add_widget(self.desc_lbl)

        self.content_area.add_widget(self.screen_bezel)
        self.content_area.add_widget(self.info_box)

        # Bottom controls
        nav_bar = BoxLayout(size_hint_y=None, height=54, spacing=8)
        prev_btn = Button(
            text="< PREV",
            bold=True,
            background_normal="",
            background_color=(0.18, 0.20, 0.22, 1),
            color=(1, 1, 1, 1),
        )
        prev_btn.bind(on_press=lambda *_: self.step(-1))

        cry_btn = Button(
            text="CRY",
            bold=True,
            background_normal="",
            background_color=(0.90, 0.62, 0.08, 1),
            color=(0.08, 0.08, 0.08, 1),
        )
        cry_btn.bind(on_press=lambda *_: self.play_current_cry(force=True))

        next_btn = Button(
            text="NEXT >",
            bold=True,
            background_normal="",
            background_color=(0.18, 0.20, 0.22, 1),
            color=(1, 1, 1, 1),
        )
        next_btn.bind(on_press=lambda *_: self.step(1))

        nav_bar.add_widget(prev_btn)
        nav_bar.add_widget(cry_btn)
        nav_bar.add_widget(next_btn)
        self.add_widget(nav_bar)

        # Start blank on launch (no sprite, no description, no auto-cry)
        self._apply_orientation_layout()
        Window.bind(size=lambda *_: self._apply_orientation_layout())

        if not self.ids_sorted:
            self.header_status.text = "NO DEX DATA"
            self.desc_lbl.text = f"Missing or empty: {DEX_JSON}"

    def _update_shell(self, *_):
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._border.rectangle = (self.x + 1, self.y + 1, max(0, self.width - 2), max(0, self.height - 2))

    def _sync_lens(self, w):
        x, y = w.pos
        self._lens_ring.pos = (x + 4, y + 5)
        self._lens_core.pos = (x + 9, y + 10)
        self._lens_glint.pos = (x + 17, y + 34)

    def _sync_info_box(self, w, *_):
        self._ibg.pos = w.pos
        self._ibg.size = w.size
        self._iborder.rectangle = (w.x, w.y, w.width, w.height)

    def _apply_orientation_layout(self):
        landscape = Window.width > Window.height
        if landscape:
            self.content_area.orientation = "horizontal"
            self.screen_bezel.size_hint = (0.52, 1)
            self.info_box.size_hint = (0.48, 1)
        else:
            self.content_area.orientation = "vertical"
            self.screen_bezel.size_hint = (1, 0.54)
            self.info_box.size_hint = (1, 0.46)

    def step(self, delta):
        if not self.ids_sorted:
            return
        if self.current_idx < 0:
            self.current_idx = 0 if delta >= 0 else len(self.ids_sorted) - 1
        else:
            self.current_idx = (self.current_idx + delta) % len(self.ids_sorted)
        self.show_pokemon(self.ids_sorted[self.current_idx], animate=True, play_cry=True)

    def search_pokemon(self):
        if not self.ids_sorted:
            return
        query = (self.search_input.text or "").strip().lower()
        if not query:
            return

        if query.isdigit():
            target_id = int(query)
            if target_id in self.ids_sorted:
                self.current_idx = self.ids_sorted.index(target_id)
                self.show_pokemon(target_id, animate=True, play_cry=True)
                return

        for idx, pid in enumerate(self.ids_sorted):
            entry = self.dex.get(str(pid), {})
            name = str(entry.get("name", "")).lower()
            if query == name or query in name:
                self.current_idx = idx
                self.show_pokemon(pid, animate=True, play_cry=True)
                return

        self.header_status.text = f"NO MATCH: {query.upper()}"
        self.meta_lbl.text = f"No entry found for '{query}'."

    def show_pokemon(self, poke_id, animate=True, play_cry=True):
        self.current_pid = int(poke_id)
        entry = self.dex.get(str(poke_id), {})
        name = entry.get("name", f"Pokemon {poke_id}")
        cat = entry.get("cat", "Pokémon")
        types = entry.get("types", "Unknown")
        h = entry.get("h", 0)
        w = entry.get("w", 0)
        desc = entry.get("desc", "Offline Pokédex entry.")

        self.header_status.text = f"#{int(poke_id):04d}  {name.upper()}"
        self.title_lbl.text = f"#{int(poke_id):04d}  {name.upper()}"
        self.meta_lbl.text = f"{cat}  |  Type: {types}\nHeight: {h} m  |  Weight: {w} kg"

        target_sprite = find_sprite(poke_id)
        if animate:
            self.desc_lbl.text = ""
            self._run_static_transition(target_sprite, desc, poke_id, play_cry)
        else:
            self.desc_lbl.text = desc
            self._set_sprite(target_sprite)
            if play_cry:
                Clock.schedule_once(lambda *_: self.play_current_cry(poke_id=poke_id, force=True), 0.05)

    def _set_sprite(self, sprite_path):
        if sprite_path and os.path.exists(sprite_path):
            self.sprite_img.source = sprite_path
            self.sprite_img.color = (1, 1, 1, 1)
            self.sprite_img.reload()
        else:
            self.sprite_img.source = ""
            self.sprite_img.color = (0.3, 0.8, 0.4, 0.2)

    def _run_static_transition(self, target_path, final_desc, poke_id, play_cry):
        if self._glitch_event:
            self._glitch_event.cancel()
        self._glitch_ticks = 0

        def _tick(_dt):
            self._glitch_ticks += 1
            if self._glitch_ticks < 7:
                intensity = random.uniform(0.45, 0.95)
                self.scanline_overlay.redraw(intensity=intensity)
                self.sprite_img.pos_hint = {
                    "center_x": 0.5 + random.uniform(-0.04, 0.04),
                    "center_y": 0.5 + random.uniform(-0.025, 0.025),
                }
                self.sprite_img.color = (
                    random.uniform(0.55, 1.0),
                    random.uniform(0.65, 1.0),
                    random.uniform(0.65, 1.0),
                    random.uniform(0.45, 0.9),
                )
                if self._glitch_ticks in (2, 4) and self.ids_sorted:
                    rand_sprite = find_sprite(random.choice(self.ids_sorted))
                    if rand_sprite:
                        self.sprite_img.source = rand_sprite
            else:
                self.scanline_overlay.redraw(intensity=0.0)
                self.sprite_img.pos_hint = {"center_x": 0.5, "center_y": 0.5}
                self.desc_lbl.text = final_desc
                self._set_sprite(target_path)
                if self._glitch_event:
                    self._glitch_event.cancel()
                    self._glitch_event = None
                if play_cry:
                    self.play_current_cry(poke_id=poke_id, force=True)

        self._glitch_event = Clock.schedule_interval(_tick, 0.045)

    def _release_audio(self):
        if self._sound is not None:
            try:
                self._sound.stop()
                self._sound.unload()
            except Exception:
                pass
            self._sound = None

        if self._android_player is not None:
            try:
                self._android_player.stop()
                self._android_player.reset()
                self._android_player.release()
            except Exception:
                pass
            self._android_player = None

    def _play_android_mediaplayer(self, cry_path):
        try:
            from jnius import autoclass

            MediaPlayer = autoclass("android.media.MediaPlayer")
            mp = MediaPlayer()
            mp.setDataSource(cry_path)
            mp.prepare()
            mp.start()
            self._android_player = mp
            return True
        except Exception:
            return False

    def play_current_cry(self, poke_id=None, force=False):
        if poke_id is None:
            poke_id = self.current_pid
        if poke_id is None:
            self.header_status.text = "SELECT A POKÉMON FIRST"
            return

        cry_path = find_cry(poke_id)
        if not cry_path:
            self.header_status.text = f"#{int(poke_id):04d}  NO CRY FILE"
            return

        self._release_audio()

        if platform == "android" and self._play_android_mediaplayer(cry_path):
            return

        sound = SoundLoader.load(cry_path)
        if sound:
            self._sound = sound
            sound.play()
        else:
            self.header_status.text = f"#{int(poke_id):04d}  AUDIO UNSUPPORTED"


class AnimePokedexApp(App):
    def build(self):
        Window.clearcolor = (0.78, 0.07, 0.14, 1)
        return AnimePokedexRoot()


if __name__ == "__main__":
    AnimePokedexApp().run()
