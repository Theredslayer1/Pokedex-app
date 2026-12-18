import json
import os
import random

from kivy.app import App
from kivy.clock import Clock
from kivy.core.audio import SoundLoader
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEX_JSON = os.path.join(BASE_DIR, "offline_pokedex.json")
SPRITES_DIR = os.path.join(BASE_DIR, "dex_sprites")
CRIES_DIR = os.path.join(BASE_DIR, "cries")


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
            if low.endswith(".png") and (low.startswith(prefix4) or low.startswith(f"{prefix}-") or low == f"{prefix}.png"):
                return os.path.join(SPRITES_DIR, fn)
    return None


def find_cry(poke_id):
    pid = int(poke_id)
    candidates = []
    for ext in (".ogg", ".wav"):
        candidates.append(os.path.join(CRIES_DIR, f"{pid:04d}{ext}"))
        candidates.append(os.path.join(CRIES_DIR, f"{pid:03d}{ext}"))
        candidates.append(os.path.join(CRIES_DIR, f"{pid}{ext}"))
    for path in candidates:
        if os.path.exists(path):
            return path
    if os.path.isdir(CRIES_DIR):
        prefix4 = f"{pid:04d}"
        for fn in sorted(os.listdir(CRIES_DIR)):
            low = fn.lower()
            if low.startswith(prefix4) and low.endswith((".ogg", ".wav")):
                return os.path.join(CRIES_DIR, fn)
    return None


class PokedexRoot(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation="vertical", padding=12, spacing=10, **kwargs)
        with self.canvas.before:
            Color(0.68, 0.08, 0.14, 1)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update_bg, size=self._update_bg)

        self.dex = load_offline_dex()
        self.ids_sorted = sorted(
            (int(k) for k in self.dex.keys() if str(k).isdigit())
        )
        self.current_idx = 0
        self._sound = None
        self._glitch_event = None
        self._glitch_ticks = 0

        # Search row
        search_bar = BoxLayout(size_hint_y=None, height=48, spacing=8)
        self.search_input = TextInput(
            hint_text="Search ID or name (e.g. 25 or Pikachu)",
            multiline=False,
        )
        self.search_input.bind(on_text_validate=lambda *_: self.search_pokemon())
        search_btn = Button(text="SEARCH", size_hint_x=0.32)
        search_btn.bind(on_press=lambda *_: self.search_pokemon())
        search_bar.add_widget(self.search_input)
        search_bar.add_widget(search_btn)
        self.add_widget(search_bar)

        # Sprite viewport
        sprite_box = BoxLayout(size_hint_y=0.42, padding=8)
        with sprite_box.canvas.before:
            Color(0.11, 0.16, 0.13, 1)
            self._sbg = Rectangle(pos=sprite_box.pos, size=sprite_box.size)
        sprite_box.bind(
            pos=lambda w, *_: setattr(self._sbg, "pos", w.pos),
            size=lambda w, *_: setattr(self._sbg, "size", w.size),
        )
        self.sprite_img = Image(allow_stretch=True, keep_ratio=True)
        sprite_box.add_widget(self.sprite_img)
        self.add_widget(sprite_box)

        # Info panel
        info_box = BoxLayout(orientation="vertical", padding=10, spacing=4, size_hint_y=0.40)
        with info_box.canvas.before:
            Color(0.16, 0.34, 0.22, 1)
            self._ibg = Rectangle(pos=info_box.pos, size=info_box.size)
        info_box.bind(
            pos=lambda w, *_: setattr(self._ibg, "pos", w.pos),
            size=lambda w, *_: setattr(self._ibg, "size", w.size),
        )
        self.title_lbl = Label(
            text="OFFLINE POKÉDEX",
            bold=True,
            font_size="20sp",
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=34,
        )
        self.title_lbl.bind(size=lambda l, s: setattr(l, "text_size", s))

        self.meta_lbl = Label(
            text="",
            font_size="14sp",
            halign="left",
            valign="top",
            size_hint_y=None,
            height=46,
        )
        self.meta_lbl.bind(size=lambda l, s: setattr(l, "text_size", s))

        self.desc_lbl = Label(
            text="",
            font_size="14sp",
            halign="left",
            valign="top",
        )
        self.desc_lbl.bind(size=lambda l, s: setattr(l, "text_size", s))

        info_box.add_widget(self.title_lbl)
        info_box.add_widget(self.meta_lbl)
        info_box.add_widget(self.desc_lbl)
        self.add_widget(info_box)

        # Controls row
        nav_bar = BoxLayout(size_hint_y=None, height=52, spacing=8)
        prev_btn = Button(text="< PREV")
        prev_btn.bind(on_press=lambda *_: self.step(-1))
        cry_btn = Button(text="CRY")
        cry_btn.bind(on_press=lambda *_: self.play_current_cry())
        next_btn = Button(text="NEXT >")
        next_btn.bind(on_press=lambda *_: self.step(1))
        nav_bar.add_widget(prev_btn)
        nav_bar.add_widget(cry_btn)
        nav_bar.add_widget(next_btn)
        self.add_widget(nav_bar)

        if self.ids_sorted:
            self.show_pokemon(self.ids_sorted[0], animate=False)
        else:
            self.title_lbl.text = "NO ENTRIES FOUND"
            self.desc_lbl.text = f"Missing or empty: {DEX_JSON}"

    def _update_bg(self, *_):
        self._bg.pos = self.pos
        self._bg.size = self.size

    def step(self, delta):
        if not self.ids_sorted:
            return
        self.current_idx = (self.current_idx + delta) % len(self.ids_sorted)
        self.show_pokemon(self.ids_sorted[self.current_idx], animate=True)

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
                self.show_pokemon(target_id, animate=True)
                return

        for idx, pid in enumerate(self.ids_sorted):
            entry = self.dex.get(str(pid), {})
            name = str(entry.get("name", "")).lower()
            if query == name or query in name:
                self.current_idx = idx
                self.show_pokemon(pid, animate=True)
                return

        self.meta_lbl.text = f"No match for '{query}'."

    def show_pokemon(self, poke_id, animate=True):
        entry = self.dex.get(str(poke_id), {})
        name = entry.get("name", f"Pokemon {poke_id}")
        cat = entry.get("cat", "Pokémon")
        types = entry.get("types", "Unknown")
        h = entry.get("h", 0)
        w = entry.get("w", 0)
        desc = entry.get("desc", "Offline Pokédex entry.")

        self.title_lbl.text = f"#{int(poke_id):04d}  {name.upper()}"
        self.meta_lbl.text = f"{cat}  |  Type: {types}\nHeight: {h} m  |  Weight: {w} kg"
        self.desc_lbl.text = desc

        sprite_path = find_sprite(poke_id)
        if animate:
            self._run_glitch_sprite(sprite_path)
        else:
            self._set_sprite(sprite_path)

        self.play_current_cry(poke_id=poke_id)

    def _set_sprite(self, sprite_path):
        if sprite_path and os.path.exists(sprite_path):
            self.sprite_img.source = sprite_path
            self.sprite_img.color = (1, 1, 1, 1)
            self.sprite_img.reload()
        else:
            self.sprite_img.source = ""
            self.sprite_img.color = (0.3, 0.8, 0.4, 0.4)

    def _run_glitch_sprite(self, target_path):
        if self._glitch_event:
            self._glitch_event.cancel()
        self._glitch_ticks = 0

        def _tick(_dt):
            self._glitch_ticks += 1
            if self._glitch_ticks < 5:
                self.sprite_img.pos_hint = {
                    "x": random.uniform(-0.04, 0.04),
                    "y": random.uniform(-0.03, 0.03),
                }
                self.sprite_img.color = (
                    random.uniform(0.6, 1.0),
                    random.uniform(0.6, 1.0),
                    random.uniform(0.6, 1.0),
                    1,
                )
                if self._glitch_ticks == 2 and self.ids_sorted:
                    rand_sprite = find_sprite(random.choice(self.ids_sorted))
                    if rand_sprite:
                        self.sprite_img.source = rand_sprite
            else:
                self.sprite_img.pos_hint = {"x": 0, "y": 0}
                self._set_sprite(target_path)
                if self._glitch_event:
                    self._glitch_event.cancel()
                    self._glitch_event = None

        self._glitch_event = Clock.schedule_interval(_tick, 0.045)

    def play_current_cry(self, poke_id=None):
        if poke_id is None:
            if not self.ids_sorted:
                return
            poke_id = self.ids_sorted[self.current_idx]

        cry_path = find_cry(poke_id)
        if not cry_path:
            return

        if self._sound:
            self._sound.stop()
            self._sound.unload()
            self._sound = None

        sound = SoundLoader.load(cry_path)
        if sound:
            self._sound = sound
            sound.play()


class OfflinePokedexApp(App):
    def build(self):
        Window.clearcolor = (0.68, 0.08, 0.14, 1)
        return PokedexRoot()


if __name__ == "__main__":
    OfflinePokedexApp().run()
