"""Soft-UI widgets for tkinter; shadows and rounded shapes are drawn with Pillow.

Follows the soft-ui-dashboard style: one tinted material, one light source at the
top left, raised = things you read or press, inset = wells and pressed buttons.
"""
from __future__ import annotations

import tkinter as tk
from functools import lru_cache
from tkinter import font as tkfont

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageTk

PALETTES = {
    "light": dict(
        bg="#d5dbd8", surface="#e5e7e5", hi="#eceeed", ink="#121918", muted="#47514f",
        line="#cfd5d2", control="#6b7472", accent="#253d50", on_accent="#ffffff",
        ok="#1d5c43", ok_bg="#dcebe3", warn="#83430f", warn_bg="#f2e4d6",
        err="#8c2a2a", err_bg="#f3dcdc", light=(255, 255, 255, 191), shade=(40, 55, 50, 41)),
    "dark": dict(
        bg="#121212", surface="#1b1c1e", hi="#242528", ink="#eef1f2", muted="#a8b0b3",
        line="#34363a", control="#737a80", accent="#7ba5e5", on_accent="#0c1626",
        ok="#8fd3b0", ok_bg="#163327", warn="#f0bd8c", warn_bg="#3a2816",
        err="#f0a8a8", err_bg="#3d2022", light=(255, 255, 255, 14), shade=(0, 0, 0, 140)),
}


class Theme:
    def __init__(self, name: str, scale: float):
        self.name, self.scale, self.c = name, scale, PALETTES[name]

    def px(self, value: float) -> int:
        return round(value * self.scale)

    def font(self, size: int, bold: bool = False) -> tuple:
        return ("Segoe UI Semibold" if bold else "Segoe UI", -self.px(size))


# ----------------------------------------------------------------- drawing ---
def _rgb(colour: str) -> tuple:
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def mix(a: str, b: str, amount: float) -> str:
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(_rgb(a), _rgb(b)))


def _mask(size, box, radius) -> Image.Image:
    k = 4  # supersample for smooth corners
    big = Image.new("L", (size[0] * k, size[1] * k), 0)
    ImageDraw.Draw(big).rounded_rectangle([v * k for v in box], radius * k, fill=255)
    return big.resize(size, Image.LANCZOS)


def _tint(image, rgba, mask):
    image.paste(Image.new("RGB", image.size, rgba[:3]), (0, 0), mask.point(lambda v: v * rgba[3] // 255))


@lru_cache(maxsize=512)
def shape(w, h, radius, pad, bg, top, bottom, mode, light, shade, scale, ring=None) -> Image.Image:
    """A w x h rounded rectangle with `pad` pixels of room for its shadow.

    mode: raised | inset | flat.  top/bottom give a vertical gradient.
    """
    size = (w + 2 * pad, h + 2 * pad)
    image = Image.new("RGB", size, bg)
    box = (pad, pad, pad + w, pad + h)

    def moved(d):
        return (box[0] + d, box[1] + d, box[2] + d, box[3] + d)

    body = _mask(size, box, radius)
    if mode == "raised":
        d, blur = max(1, round(3 * scale)), 3.5 * scale
        _tint(image, shade, _mask(size, moved(d), radius).filter(ImageFilter.GaussianBlur(blur)))
        _tint(image, light, _mask(size, moved(-d), radius).filter(ImageFilter.GaussianBlur(blur * 0.8)))
    if top == bottom:
        fill = Image.new("RGB", size, top)
    else:
        ramp = Image.linear_gradient("L").resize(size)
        fill = Image.composite(Image.new("RGB", size, bottom), Image.new("RGB", size, top), ramp)
    image.paste(fill, (0, 0), body)
    if mode == "inset":
        d, blur = max(1, round(2 * scale)), 2.5 * scale
        for rgba, offset in ((shade, d), (light, -d)):
            outside = ImageChops.invert(_mask(size, moved(offset), radius)).filter(ImageFilter.GaussianBlur(blur))
            _tint(image, rgba, ImageChops.multiply(outside, body))
    if ring:
        gap = max(2, round(2 * scale))
        outer = _mask(size, (box[0] - gap - 2, box[1] - gap - 2, box[2] + gap + 2, box[3] + gap + 2), radius + gap + 2)
        inner = _mask(size, (box[0] - gap, box[1] - gap, box[2] + gap, box[3] + gap), radius + gap)
        image.paste(Image.new("RGB", size, ring), (0, 0), ImageChops.subtract(outer, inner))
    return image


def panel(theme: Theme, width: int, height: int, radius: int, pad: int, bg: str, fill: str) -> Image.Image:
    """A large raised card, built by stretching a small one (fast while resizing)."""
    c = theme.c
    corner = pad + radius + theme.px(10)
    w, h = max(width, 2 * pad + 2), max(height, 2 * pad + 2)
    args = (radius, pad, bg, fill, fill, "raised", c["light"], c["shade"], theme.scale)
    if w <= 2 * corner + 8 or h <= 2 * corner + 8:
        return shape(w - 2 * pad, h - 2 * pad, *args)
    side = 2 * corner + 8
    tile = shape(side - 2 * pad, side - 2 * pad, *args)
    out = Image.new("RGB", (w, h), bg)
    xs = ((0, corner, 0, corner), (corner, side - corner, corner, w - corner), (side - corner, side, w - corner, w))
    ys = ((0, corner, 0, corner), (corner, side - corner, corner, h - corner), (side - corner, side, h - corner, h))
    for sx0, sx1, dx0, dx1 in xs:
        for sy0, sy1, dy0, dy1 in ys:
            out.paste(tile.crop((sx0, sy0, sx1, sy1)).resize((dx1 - dx0, dy1 - dy0)), (dx0, dy0))
    return out


# ----------------------------------------------------------------- widgets ---
class Card(tk.Canvas):
    """Raised card; put children in `.body`. Height follows content unless `stretch`."""

    def __init__(self, parent, theme: Theme, bg: str, fill: str, radius=12, pad=9, inner=12, stretch=False):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, width=1, height=1)
        self.theme, self.outer, self.fill, self.stretch = theme, bg, fill, stretch
        self.radius, self.pad, self.inner = theme.px(radius), theme.px(pad), theme.px(inner)
        self.body = tk.Frame(self, bg=fill)
        self._image = self.create_image(0, 0, anchor="nw")
        self._window = self.create_window(self.pad + self.inner, self.pad + self.inner, window=self.body, anchor="nw")
        self._photo = None
        self.bind("<Configure>", self._resize)
        if not stretch:
            self.body.bind("<Configure>", self._fit)

    def fit(self):
        """Size a non-stretch card to its content; call once the children exist."""
        self.body.update_idletasks()
        self._fit()

    def _fit(self, _event=None):
        height = self.body.winfo_reqheight() + 2 * (self.pad + self.inner)
        if int(self.cget("height")) != height:
            self.configure(height=height)

    def _resize(self, event):
        self._photo = ImageTk.PhotoImage(panel(self.theme, event.width, event.height, self.radius,
                                               self.pad, self.outer, self.fill))
        self.itemconfigure(self._image, image=self._photo)
        edge = 2 * (self.pad + self.inner)
        self.itemconfigure(self._window, width=max(1, event.width - edge))
        if self.stretch:
            self.itemconfigure(self._window, height=max(1, event.height - edge))


class Button(tk.Canvas):
    """variant: default | primary | ok | warn. Sinks in when pressed; Tab + Enter works."""

    def __init__(self, parent, theme: Theme, bg: str, text: str, command, variant="default",
                 height=36, padx=16, size=14):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, takefocus=1)
        self.theme, self.outer, self.command = theme, bg, command
        self.text, self.variant, self.enabled = text, variant, True
        self.height, self.padx, self.font = theme.px(height), theme.px(padx), theme.font(size, bold=True)
        self.pad = theme.px(8)
        self.hover = self.down = self.focused = False
        self._photo = None
        self.bind("<Enter>", lambda e: self._state(hover=True))
        self.bind("<Leave>", lambda e: self._state(hover=False, down=False))
        self.bind("<ButtonPress-1>", lambda e: self._state(down=True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda e: self._state(focused=True))
        self.bind("<FocusOut>", lambda e: self._state(focused=False))
        self.bind("<Return>", lambda e: self.invoke())
        self.bind("<space>", lambda e: self.invoke())
        self._draw()

    def invoke(self):
        if self.enabled:
            self.command()

    def set(self, text=None, variant=None, enabled=None):
        self.text = self.text if text is None else text
        self.variant = self.variant if variant is None else variant
        self.enabled = self.enabled if enabled is None else enabled
        self._draw()

    def _release(self, event):
        clicked = self.down and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self._state(down=False)
        if clicked:
            self.invoke()

    def _state(self, **changes):
        self.__dict__.update(changes)
        self._draw()

    def _draw(self):
        c, t = self.theme.c, self.theme
        top, bottom, fg = c["hi"], c["surface"], c["ink"]
        if self.variant == "primary":
            top = bottom = c["accent"]
            fg = c["on_accent"]
        elif self.variant in ("ok", "warn"):
            top = bottom = c[self.variant + "_bg"]
            fg = c[self.variant]
        mode = "inset" if self.down else "raised"
        if not self.enabled:
            top = bottom = self.outer
            mode, fg = "inset", c["muted"]
        elif self.hover:
            top, bottom = mix(top, "#ffffff", 0.12), mix(bottom, "#ffffff", 0.12)
        width = tkfont.Font(font=self.font).measure(self.text) + 2 * self.padx
        image = shape(width, self.height, t.px(9), self.pad, self.outer, top, bottom, mode,
                      c["light"], c["shade"], t.scale, c["accent"] if self.focused and self.enabled else None)
        self._photo = ImageTk.PhotoImage(image)
        self.delete("all")
        self.configure(width=image.width, height=image.height, cursor="hand2" if self.enabled else "arrow")
        self.create_image(0, 0, anchor="nw", image=self._photo)
        self.create_text(image.width // 2, image.height // 2, text=self.text, fill=fg, font=self.font)


class Badge(tk.Canvas):
    def __init__(self, parent, theme: Theme, bg: str, text: str, tone: str, width=108):
        c, pad = theme.c, theme.px(4)
        image = shape(theme.px(width), theme.px(24), theme.px(6), pad, bg, c[tone + "_bg"], c[tone + "_bg"],
                      "raised", c["light"], c["shade"], theme.scale * 0.5)
        super().__init__(parent, bg=bg, width=image.width, height=image.height, highlightthickness=0, bd=0)
        self._photo = ImageTk.PhotoImage(image)
        self.create_image(0, 0, anchor="nw", image=self._photo)
        self.create_text(image.width // 2, image.height // 2, text=text, fill=c[tone], font=theme.font(12, True))


class Segmented(tk.Canvas):
    """Either/or control: an inset track with the selected segment raised."""

    def __init__(self, parent, theme: Theme, bg: str, options: list[tuple[str, str]], value: str, command):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self.theme, self.outer, self.options, self.value, self.command = theme, bg, options, value, command
        self._photos: list = []
        measure = tkfont.Font(font=theme.font(13, True)).measure
        self.cell = max(measure(label) for _, label in options) + theme.px(26)
        self.pad, self.height = theme.px(8), theme.px(36)
        self.bind("<ButtonRelease-1>", self._click)
        for key in ("<Left>", "<Right>", "<space>", "<Return>"):
            self.bind(key, self._toggle)
        self.bind("<FocusIn>", lambda e: self._draw(True))
        self.bind("<FocusOut>", lambda e: self._draw(False))
        self._draw(False)

    def _click(self, event):
        index = min(len(self.options) - 1, max(0, (event.x - self.pad) // self.cell))
        self._pick(self.options[index][0])

    def _toggle(self, _event):
        keys = [k for k, _ in self.options]
        self._pick(keys[(keys.index(self.value) + 1) % len(keys)])

    def _pick(self, key):
        if key != self.value:
            self.value = key
            self.command(key)

    def _draw(self, focused):
        c, t = self.theme.c, self.theme
        width = self.cell * len(self.options)
        track = shape(width, self.height, t.px(9), self.pad, self.outer, c["surface"], c["surface"], "inset",
                      c["light"], c["shade"], t.scale, c["accent"] if focused else None)
        self.delete("all")
        self.configure(width=track.width, height=track.height)
        self._photos = [ImageTk.PhotoImage(track)]
        self.create_image(0, 0, anchor="nw", image=self._photos[0])
        for i, (key, label) in enumerate(self.options):
            x = self.pad + i * self.cell
            selected = key == self.value
            if selected:
                gap = t.px(3)
                knob = shape(self.cell - 2 * gap, self.height - 2 * gap, t.px(7), gap, c["surface"], c["hi"], c["hi"],
                             "raised", c["light"], c["shade"], t.scale * 0.6)
                self._photos.append(ImageTk.PhotoImage(knob))
                self.create_image(x, self.pad, anchor="nw", image=self._photos[-1])
            self.create_text(x + self.cell // 2, self.pad + self.height // 2, text=label,
                             fill=c["ink"] if selected else c["muted"], font=t.font(13, True))
