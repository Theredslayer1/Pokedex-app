import json
import os
import random
import tempfile
import threading
import traceback

from kivy.app import App
from kivy.clock import Clock
from kivy.core.audio import SoundLoader
from kivy.core.image import Image as CoreImage
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, Rectangle
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.camera import Camera
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.utils import platform

try:
    from PIL import Image as PILImage
    from PIL import ImageOps
except Exception:
    PILImage = None
    ImageOps = None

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
    try:
        with open(DEX_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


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
        try:
            entries = sorted(os.listdir(SPRITES_DIR))
        except Exception:
            entries = []
        for fn in entries:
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
        try:
            entries = sorted(os.listdir(CRIES_DIR))
        except Exception:
            entries = []
        for fn in entries:
            low = fn.lower()
            if low.endswith((".ogg", ".wav", ".mp3", ".m4a")) and (
                low.startswith(prefix4)
                or low.startswith(prefix3)
                or low.startswith(f"{prefix}.")
                or low.startswith(f"{prefix}-")
            ):
                return os.path.join(CRIES_DIR, fn)
    return None


def _dhash(gray_img, hash_size=8):
    """Difference hash: compares neighboring pixels so brightness shifts hurt less."""
    small = gray_img.resize((hash_size + 1, hash_size))
    px = small.load()
    bits = []
    for y in range(hash_size):
        for x in range(hash_size):
            bits.append(1.0 if px[x, y] > px[x + 1, y] else 0.0)
    return bits


def _trim_outer_background(img):
    """Remove flat border padding around a sprite or reticle crop when possible."""
    if ImageOps is None:
        return img
    w, h = img.size
    if w < 12 or h < 12:
        return img
    gray = ImageOps.grayscale(img)
    px = gray.load()
    corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
    bg_val = sum(corners) / 4.0
    mask = gray.point(lambda p: 255 if abs(p - bg_val) > 26 else 0)
    bbox = mask.getbbox()
    if not bbox:
        return img
    bw = bbox[2] - bbox[0]
    bh = bbox[3] - bbox[1]
    if bw < w * 0.25 or bh < h * 0.25:
        return img
    pad = 4
    return img.crop(
        (
            max(0, bbox[0] - pad),
            max(0, bbox[1] - pad),
            min(w, bbox[2] + pad),
            min(h, bbox[3] + pad),
        )
    )


def _extract_signature(path, is_camera_capture=False):
    """Color + dHash shape + 3-band contrast signature for offline matching."""
    if PILImage is None or ImageOps is None or not path or not os.path.exists(path):
        return None
    try:
        with PILImage.open(path) as im:
            if im.mode == "RGBA":
                bg = PILImage.new("RGBA", im.size, (18, 36, 23, 255))
                im = PILImage.alpha_composite(bg, im).convert("RGB")
            else:
                im = im.convert("RGB")

            w, h = im.size
            if is_camera_capture and w > 0 and h > 0:
                im = im.transpose(PILImage.FLIP_TOP_BOTTOM)
                side = max(1, int(min(w, h) * 0.62))
                left = (w - side) // 2
                top = (h - side) // 2
                im = im.crop((left, top, left + side, top + side))

            im = _trim_outer_background(im)

            hsv = im.resize((48, 48)).convert("HSV")
            hist = [0.0] * 24
            for h_val, s_val, v_val in hsv.getdata():
                if v_val < 42 or s_val < 45:
                    continue
                hb = min(11, (h_val * 12) // 256)
                sb = 0 if s_val < 150 else 1
                hist[hb * 2 + sb] += 1.0
            total = sum(hist) or 1.0
            hist = [x / total for x in hist]

            gray = ImageOps.autocontrast(ImageOps.grayscale(im)).resize((36, 36))
            dhash = _dhash(gray, hash_size=8)

            px = gray.load()
            bands = []
            for b in range(3):
                y0 = (36 * b) // 3
                y1 = (36 * (b + 1)) // 3
                vals = [px[x, y] / 255.0 for y in range(y0, y1) for x in range(36)]
                mean_v = sum(vals) / len(vals)
                var_v = sum((v - mean_v) ** 2 for v in vals) / len(vals)
                bands.extend((mean_v, var_v ** 0.5))

            cw, ch = im.size
            ratio = min(2.0, max(0.4, cw / float(ch or 1)))
            return {"hist": hist, "dhash": dhash, "bands": bands, "ratio": ratio}
    except Exception:
        return None


def _vec_dist(a, b):
    if not a or not b:
        return 1.0
    return sum(abs(x - y) for x, y in zip(a, b)) / float(len(a))


class ScanlineOverlay(FloatLayout):
    """Reticle guide + static/scanline flicker + laser sweep overlay."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.scan_y_norm = None
        self.show_reticle = False
        self._redraw_ev = None
        self.bind(pos=self._schedule_redraw, size=self._schedule_redraw)

    def _schedule_redraw(self, *_):
        if self._redraw_ev:
            self._redraw_ev.cancel()
        self._redraw_ev = Clock.schedule_once(
            lambda *_: self.redraw(intensity=0.0, scan_y_norm=self.scan_y_norm), 0
        )

    def redraw(self, intensity=0.35, scan_y_norm=None):
        self.scan_y_norm = scan_y_norm
        self.canvas.clear()
        if self.width <= 1 or self.height <= 1:
            return

        x0, y0 = self.pos
        w, h = self.size

        with self.canvas:
            if self.show_reticle:
                side = min(w, h) * 0.62
                rx = x0 + (w - side) / 2.0
                ry = y0 + (h - side) / 2.0
                Color(0.35, 0.96, 0.72, 0.85)
                Line(rectangle=(rx, ry, side, side), width=1.6)

            if intensity > 0.01:
                Color(0.02, 0.08, 0.04, min(0.65, 0.22 + intensity * 0.4))
                y = y0
                while y < y0 + h:
                    Rectangle(pos=(x0, y), size=(w, 2))
                    y += 6

                count = int(14 + intensity * 36)
                for _ in range(count):
                    bw = random.uniform(w * 0.08, w * 0.65)
                    bh = random.uniform(2, 10)
                    bx = x0 + random.uniform(0, max(1, w - bw))
                    by = y0 + random.uniform(0, max(1, h - bh))
                    shade = random.uniform(0.35, 0.95)
                    Color(shade, min(1.0, shade + 0.05), shade, intensity * 0.52)
                    Rectangle(pos=(bx, by), size=(bw, bh))

                tear_y = y0 + random.uniform(0, max(1, h - 14))
                Color(0.75, 1.0, 0.82, intensity * 0.45)
                Rectangle(pos=(x0, tear_y), size=(w, random.uniform(3, 12)))

            if scan_y_norm is not None:
                ly = y0 + max(0.0, min(1.0, scan_y_norm)) * h
                Color(0.12, 0.88, 1.0, 0.10)
                Rectangle(pos=(x0, ly), size=(w, max(0.0, (y0 + h) - ly)))
                Color(0.15, 0.92, 1.0, 0.28)
                Rectangle(pos=(x0, ly - 8), size=(w, 16))
                Color(0.72, 0.98, 1.0, 0.95)
                Rectangle(pos=(x0, ly - 2), size=(w, 4))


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
        self._scan_event = None
        self._scan_progress = 0.0
        self._freeze_timer = None
        self._cache_started = False

        self._camera = None
        self._frozen_image = None
        self._scan_mode = False
        self._scanning_in_progress = False
        self._last_capture_path = None
        self._sprite_sig_cache = {}
        self._cache_lock = threading.Lock()

        with self.canvas.before:
            Color(0.78, 0.07, 0.14, 1)
            self._bg = Rectangle(pos=self.pos, size=self.size)
            Color(0.45, 0.03, 0.07, 1)
            self._border = Line(
                rectangle=(self.x, self.y, self.width, self.height), width=2
            )
        self.bind(pos=self._update_shell, size=self._update_shell)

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
        for rgba in (
            (0.95, 0.16, 0.18, 1),
            (0.98, 0.82, 0.14, 1),
            (0.22, 0.86, 0.36, 1),
        ):
            led = FloatLayout(size_hint=(None, None), size=(15, 15))
            with led.canvas:
                Color(*rgba)
                e = Ellipse(pos=led.pos, size=led.size)
            led.bind(
                pos=lambda w, _, el=e: setattr(el, "pos", w.pos),
                size=lambda w, _, el=e: setattr(el, "size", w.size),
            )
            leds.add_widget(led)
        header.add_widget(leds)

        self.header_status = Label(
            text="National // Pokedex",
            bold=True,
            font_size="16sp",
            color=(1, 0.94, 0.94, 1),
            halign="right",
            valign="middle",
        )
        self.header_status.bind(size=lambda l, s: setattr(l, "text_size", s))
        header.add_widget(self.header_status)
        self.add_widget(header)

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
            text="SEARCH",
            bold=True,
            size_hint_x=0.22,
            background_normal="",
            background_color=(0.14, 0.44, 0.78, 1),
            color=(1, 1, 1, 1),
        )
        search_btn.bind(on_press=lambda *_: self.search_pokemon())

        scan_btn = Button(
            text="SCAN",
            bold=True,
            size_hint_x=0.18,
            background_normal="",
            background_color=(0.08, 0.66, 0.72, 1),
            color=(1, 1, 1, 1),
        )
        scan_btn.bind(on_press=lambda *_: self.start_camera_scan())

        search_bar.add_widget(self.search_input)
        search_bar.add_widget(search_btn)
        search_bar.add_widget(scan_btn)
        self.add_widget(search_bar)

        self.content_area = BoxLayout(orientation="vertical", spacing=8, size_hint_y=1)
        self.add_widget(self.content_area)

        self.screen_bezel = BoxLayout(padding=10, size_hint=(1, 0.54))
        with self.screen_bezel.canvas.before:
            Color(0.88, 0.89, 0.90, 1)
            self._bezel_bg = Rectangle(
                pos=self.screen_bezel.pos, size=self.screen_bezel.size
            )
        self.screen_bezel.bind(
            pos=lambda w, *_: setattr(self._bezel_bg, "pos", w.pos),
            size=lambda w, *_: setattr(self._bezel_bg, "size", w.size),
        )

        self.sprite_screen = FloatLayout()
        with self.sprite_screen.canvas.before:
            Color(0.07, 0.14, 0.09, 1)
            self._sbg = Rectangle(
                pos=self.sprite_screen.pos, size=self.sprite_screen.size
            )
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
        self.scanline_overlay = ScanlineOverlay(
            size_hint=(1, 1), pos_hint={"x": 0, "y": 0}
        )
        self.sprite_screen.add_widget(self.sprite_img)
        self.sprite_screen.add_widget(self.scanline_overlay)
        self.screen_bezel.add_widget(self.sprite_screen)

        self.info_box = BoxLayout(
            orientation="vertical", padding=10, spacing=4, size_hint=(1, 0.46)
        )
        with self.info_box.canvas.before:
            Color(0.11, 0.27, 0.17, 1)
            self._ibg = Rectangle(pos=self.info_box.pos, size=self.info_box.size)
            Color(0.45, 0.78, 0.52, 0.75)
            self._iborder = Line(
                rectangle=(
                    self.info_box.x,
                    self.info_box.y,
                    self.info_box.width,
                    self.info_box.height,
                ),
                width=1.2,
            )
        self.info_box.bind(pos=self._sync_info_box, size=self._sync_info_box)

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

        self._apply_orientation_layout()
        Window.bind(size=lambda *_: self._on_window_resize())

        if not self.ids_sorted:
            self.desc_lbl.text = f"Missing or empty: {DEX_JSON}"
        else:
            Clock.schedule_once(lambda *_: self._start_cache_thread(), 1.2)

    def _start_cache_thread(self):
        if self._cache_started or PILImage is None:
            return
        self._cache_started = True
        threading.Thread(target=self._precompute_sprite_cache, daemon=True).start()

    def _precompute_sprite_cache(self):
        if PILImage is None:
            return
        for pid in self.ids_sorted:
            sp = find_sprite(pid)
            if not sp:
                continue
            sig = _extract_signature(sp, is_camera_capture=False)
            if sig is not None:
                with self._cache_lock:
                    self._sprite_sig_cache[pid] = sig

    def _update_shell(self, *_):
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._border.rectangle = (
            self.x + 1,
            self.y + 1,
            max(0, self.width - 2),
            max(0, self.height - 2),
        )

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

    def _on_window_resize(self):
        self._apply_orientation_layout()
        if self._scan_mode and self._camera is not None:
            self._camera.size = self.sprite_screen.size

    def _request_camera_permission_and_open(self):
        if platform == "android":
            try:
                from android.permissions import (
                    Permission,
                    check_permission,
                    request_permissions,
                )

                if check_permission(Permission.CAMERA):
                    self._open_camera_widget()
                    return

                def _on_perm(_perms, grants):
                    granted = bool(grants) and all(grants)
                    Clock.schedule_once(
                        lambda *_: (
                            self._open_camera_widget()
                            if granted
                            else self._on_camera_denied()
                        ),
                        0,
                    )

                request_permissions([Permission.CAMERA], _on_perm)
                return
            except Exception:
                pass
        self._open_camera_widget()

    def _on_camera_denied(self):
        self._scan_mode = False
        self._scanning_in_progress = False
        self.scanline_overlay.show_reticle = False
        self.sprite_img.opacity = 1.0
        self.title_lbl.text = "CAMERA DENIED"
        self.desc_lbl.text = "Enable Camera permission in Android settings to scan Pokémon."

    def _clear_scan_widgets(self):
        if self._scan_event:
            self._scan_event.cancel()
            self._scan_event = None
        if self._freeze_timer:
            self._freeze_timer.cancel()
            self._freeze_timer = None
        if self._camera is not None:
            try:
                self._camera.play = False
            except Exception:
                pass
            if self._camera.parent:
                self.sprite_screen.remove_widget(self._camera)
            self._camera = None
        if self._frozen_image is not None:
            if self._frozen_image.parent:
                self.sprite_screen.remove_widget(self._frozen_image)
            self._frozen_image = None
        self.scanline_overlay.show_reticle = False
        self.scanline_overlay.redraw(intensity=0.0, scan_y_norm=None)

    def exit_scan_mode(self):
        self._scan_mode = False
        self._scanning_in_progress = False
        self._clear_scan_widgets()
        self.sprite_img.opacity = 1.0

    def start_camera_scan(self):
        if self._scanning_in_progress:
            return
        if self._glitch_event:
            self._glitch_event.cancel()
            self._glitch_event = None

        self._scan_mode = True
        self._scanning_in_progress = True
        self.scanline_overlay.show_reticle = True
        self.sprite_img.opacity = 0.0
        self.title_lbl.text = "SCANNING..."
        self.meta_lbl.text = "Put Pokémon inside the green box"
        self.desc_lbl.text = "Warming up camera sensor..."
        self._request_camera_permission_and_open()

    def _open_camera_widget(self):
        if not self._scan_mode:
            return
        self._clear_scan_widgets()
        self.scanline_overlay.show_reticle = True

        try:
            cam = Camera(
                index=0,
                play=True,
                size_hint=(1, 1),
                pos_hint={"x": 0, "y": 0},
            )
            cam.allow_stretch = True
            cam.keep_ratio = False
            self._camera = cam
            idx = self.sprite_screen.children.index(self.scanline_overlay)
            self.sprite_screen.add_widget(cam, index=idx + 1)
        except Exception as e:
            self._scanning_in_progress = False
            self._scan_mode = False
            self.scanline_overlay.show_reticle = False
            self.sprite_img.opacity = 1.0
            self.title_lbl.text = "CAMERA ERROR"
            self.desc_lbl.text = f"Unable to open camera: {e}"
            return

        Clock.schedule_once(lambda *_: self._begin_scanline_sweep(), 0.85)

    def _begin_scanline_sweep(self):
        if not self._scan_mode or self._camera is None:
            return
        self._scan_progress = 0.0
        self.desc_lbl.text = "Scanning color, shape & features..."

        def _tick(dt):
            if not self._scan_mode or self._camera is None:
                return False
            self._scan_progress += dt / 1.25
            y_norm = max(0.0, min(1.0, 1.0 - self._scan_progress))
            self.scanline_overlay.redraw(intensity=0.18, scan_y_norm=y_norm)
            if self._scan_progress >= 1.0:
                self._scan_event = None
                self._capture_and_freeze_frame()
                return False
            return True

        self._scan_event = Clock.schedule_interval(_tick, 0.035)

    def _capture_and_freeze_frame(self):
        if self._camera is None:
            return

        tmp_path = os.path.join(tempfile.gettempdir(), "pokedex_scan_freeze.png")
        texture = self._camera.texture
        captured = False

        try:
            self._camera.play = False
        except Exception:
            pass

        if texture is not None:
            try:
                core_img = CoreImage(texture)
                core_img.save(tmp_path)
                captured = os.path.exists(tmp_path)
            except Exception:
                captured = False

        if not captured:
            try:
                self._camera.export_to_png(tmp_path)
                captured = os.path.exists(tmp_path)
            except Exception:
                captured = False

        if self._camera.parent:
            self.sprite_screen.remove_widget(self._camera)
        self._camera = None

        if captured:
            self._last_capture_path = tmp_path
            try:
                frozen = Image(
                    source=tmp_path,
                    allow_stretch=True,
                    keep_ratio=True,
                    size_hint=(1, 1),
                    pos_hint={"x": 0, "y": 0},
                )
                frozen.reload()
                self._frozen_image = frozen
                idx = self.sprite_screen.children.index(self.scanline_overlay)
                self.sprite_screen.add_widget(frozen, index=idx + 1)
            except Exception:
                pass

        self.scanline_overlay.redraw(intensity=0.12, scan_y_norm=None)
        self.desc_lbl.text = "Frame locked. Matching Pokémon..."

        threading.Thread(
            target=self._match_worker,
            args=(tmp_path if captured else None,),
            daemon=True,
        ).start()

    def _match_worker(self, captured_path):
        if not self.ids_sorted:
            Clock.schedule_once(lambda *_: self._finish_scan_match(None), 0)
            return

        if not captured_path or PILImage is None:
            Clock.schedule_once(
                lambda *_: self._finish_scan_match(self.ids_sorted[0]), 0
            )
            return

        query_sig = _extract_signature(captured_path, is_camera_capture=True)
        if query_sig is None:
            Clock.schedule_once(
                lambda *_: self._finish_scan_match(self.ids_sorted[0]), 0
            )
            return

        scored = []
        for pid in self.ids_sorted:
            with self._cache_lock:
                cand_sig = self._sprite_sig_cache.get(pid)
            if cand_sig is None:
                sp = find_sprite(pid)
                cand_sig = _extract_signature(sp, is_camera_capture=False)
                if cand_sig is not None:
                    with self._cache_lock:
                        self._sprite_sig_cache[pid] = cand_sig
            if cand_sig is None:
                continue

            hist_d = _vec_dist(query_sig["hist"], cand_sig["hist"]) * 5.2
            hash_d = _vec_dist(query_sig["dhash"], cand_sig["dhash"]) * 2.2
            band_d = _vec_dist(query_sig["bands"], cand_sig["bands"]) * 1.4
            ratio_d = abs(query_sig["ratio"] - cand_sig["ratio"]) * 0.45
            scored.append((hist_d + hash_d + band_d + ratio_d, pid))

        if not scored:
            Clock.schedule_once(
                lambda *_: self._finish_scan_match(self.ids_sorted[0]), 0
            )
            return

        scored.sort(key=lambda item: item[0])
        best_score, best_pid = scored[0]
        runners = [f"#{pid:04d}" for _, pid in scored[1:3]]
        conf = max(5, min(99, int(100 - best_score * 20)))
        note = f"~{conf}% match" + (f" | Next: {', '.join(runners)}" if runners else "")
        Clock.schedule_once(
            lambda *_: self._finish_scan_match(best_pid, note=note), 0
        )

    def _finish_scan_match(self, matched_pid, note=""):
        def _reveal(*_):
            self._clear_scan_widgets()
            self._scan_mode = False
            self._scanning_in_progress = False
            self.sprite_img.opacity = 1.0

            if matched_pid is not None:
                self.current_idx = self.ids_sorted.index(matched_pid)
                self.current_pid = int(matched_pid)
                entry = self.dex.get(str(matched_pid), {})
                name = entry.get("name", f"Pokemon {matched_pid}")
                cat = entry.get("cat", "Pokémon")
                types = entry.get("types", "Unknown")
                h = entry.get("h", 0)
                w = entry.get("w", 0)
                desc = entry.get("desc", "Offline Pokédex entry.")

                self.title_lbl.text = f"#{int(matched_pid):04d}  {name.upper()}"
                extra = f"\n{note}" if note else ""
                self.meta_lbl.text = f"{cat}  |  Type: {types}{extra}"
                self.desc_lbl.text = desc
                self._set_sprite(find_sprite(matched_pid))
                Clock.schedule_once(
                    lambda *_: self.play_current_cry(poke_id=matched_pid, force=True),
                    0.05,
                )
            else:
                self.title_lbl.text = "SCAN FAILED"
                self.desc_lbl.text = "Could not capture or match frame."

        self._freeze_timer = Clock.schedule_once(_reveal, 0.9)

    def step(self, delta):
        if not self.ids_sorted:
            return
        self.exit_scan_mode()
        if self.current_idx < 0:
            self.current_idx = 0 if delta >= 0 else len(self.ids_sorted) - 1
        else:
            self.current_idx = (self.current_idx + delta) % len(self.ids_sorted)
        self.show_pokemon(
            self.ids_sorted[self.current_idx], animate=True, play_cry=True
        )

    def search_pokemon(self):
        if not self.ids_sorted:
            return
        self.exit_scan_mode()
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
                Clock.schedule_once(
                    lambda *_: self.play_current_cry(poke_id=poke_id, force=True), 0.05
                )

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
                self.scanline_overlay.redraw(intensity=intensity, scan_y_norm=None)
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
                self.scanline_overlay.redraw(intensity=0.0, scan_y_norm=None)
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
            self.meta_lbl.text = "Select or scan a Pokémon first."
            return

        cry_path = find_cry(poke_id)
        if not cry_path:
            self.meta_lbl.text = f"#{int(poke_id):04d} — No cry file found."
            return

        self._release_audio()

        if platform == "android" and self._play_android_mediaplayer(cry_path):
            return

        sound = SoundLoader.load(cry_path)
        if sound:
            self._sound = sound
            sound.play()
        else:
            self.meta_lbl.text = f"#{int(poke_id):04d} — Audio unsupported."


class AnimePokedexApp(App):
    def build(self):
        Window.clearcolor = (0.78, 0.07, 0.14, 1)
        return AnimePokedexRoot()


if __name__ == "__main__":
    try:
        AnimePokedexApp().run()
    except Exception:
        tb = traceback.format_exc()
        for folder in (BASE_DIR, tempfile.gettempdir()):
            try:
                with open(os.path.join(folder, "crash_log.txt"), "w", encoding="utf-8") as f:
                    f.write(tb)
            except Exception:
                pass
        print(tb)
        raise
