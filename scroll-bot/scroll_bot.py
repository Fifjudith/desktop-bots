"""
Scroll Bot - scrolls the page under your mouse and watches a number on screen.

You draw a box around the number. The bot keeps scrolling until the number
changes (1 becomes 2), then stops. It either carries on to the next number after a few
seconds, or stays stopped until you say so. You can also set a final number.
It runs outside the browser, and everything it reads stays on this PC.

Needs digits.onnx (the number reader) in the same folder.
Install once:   py -m pip install pynput mss onnxruntime numpy pillow
Run:            py scroll_bot.py

Stop at any time: press Stop, or push the mouse into the top-left screen corner.
"""
import os
import re
import sys
import time
import tkinter as tk
from tkinter import ttk

IS_WINDOWS = sys.platform.startswith("win")

if IS_WINDOWS:
    # Must run before any window opens, so positions are right on scaled displays.
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

import mss
import numpy as np
import onnxruntime
from PIL import Image
from pynput.mouse import Controller

TICK_MS = 80            # how often it looks at the number
SPEEDS = {"slow": 0.8, "normal": 0.35, "fast": 0.15}   # seconds between wheel clicks
UNREADABLE_AFTER = 30  # seconds without a readable number before asking for help


class NumberReader:
    """Reads the first whole number in a small picture."""

    def __init__(self):
        here = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        self.model = onnxruntime.InferenceSession(
            os.path.join(here, "digits.onnx"), options, providers=["CPUExecutionProvider"])
        self.input = self.model.get_inputs()[0].name
        letters = self.model.get_modelmeta().custom_metadata_map["character"].splitlines()
        self.letters = [""] + letters + [" "]

    @staticmethod
    def tidy(image):
        """Crop to the text and add a plain margin, so loosely drawn boxes still read well.

        If the number sits in its own outlined or coloured square, step inside it first.
        """
        a = np.asarray(image.convert("RGB")).astype(np.int16)
        for _ in range(4):
            edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
            back = np.median(edge, axis=0)
            ink = np.abs(a - back).max(axis=2) > 60
            rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
            if len(rows) == 0:
                return None
            window = slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1)
            a, ink = a[window], ink[window]
            sides = ink[0], ink[-1], ink[:, 0], ink[:, -1]
            if min(a.shape[:2]) < 8 or min(side.mean() for side in sides) < 0.6:
                break
            a = a[1:-1, 1:-1]     # a square's border: look inside it
        frame = NumberReader.frame(ink)
        if frame is not None:     # part of a border, because the drawn box cut through it
            a = a.copy()
            a[frame] = back
            rows, cols = np.flatnonzero((ink & ~frame).any(axis=1)), np.flatnonzero((ink & ~frame).any(axis=0))
            a = a[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
        pad = max(3, a.shape[0] // 4)
        out = np.empty((a.shape[0] + 2 * pad, a.shape[1] + 4 * pad, 3), np.uint8)
        out[:] = back.astype(np.uint8)
        out[pad:-pad, 2 * pad:-2 * pad] = a.astype(np.uint8)
        return Image.fromarray(out)

    @staticmethod
    def frame(ink):
        """Find a connected line that wraps around the text (None if there isn't one)."""
        height, width = ink.shape
        if ink.size > 120000:
            return None
        todo = set(zip(*(v.tolist() for v in np.nonzero(ink))))
        shapes = []
        while todo:
            stack = [todo.pop()]
            shape = []
            while stack:
                y, x = stack.pop()
                shape.append((y, x))
                for near in ((y + i, x + j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
                    if near in todo:
                        todo.remove(near)
                        stack.append(near)
            ys, xs = [q[0] for q in shape], [q[1] for q in shape]
            shapes.append((max(ys) - min(ys) + 1, max(xs) - min(xs) + 1, shape))
        for h, w, shape in shapes:
            wraps = h >= 0.7 * height and w >= 0.7 * width and len(shape) < 0.5 * h * w
            if wraps and any(o is not shape and oh >= 0.25 * height for oh, _, o in shapes):
                mask = np.zeros_like(ink)
                mask[tuple(np.array(shape).T)] = True
                # Include the soft edge pixels around the line.
                wide = mask.copy()
                wide[1:] |= mask[:-1]; wide[:-1] |= mask[1:]
                wide[:, 1:] |= mask[:, :-1]; wide[:, :-1] |= mask[:, 1:]
                rest = ink & ~wide
                return wide if rest.any() else None
        return None

    def text(self, image):
        image = self.tidy(image)
        if image is None:
            return ""
        width = max(16, min(1200, round(image.width * 48 / image.height)))
        x = np.asarray(image.resize((width, 48), Image.BICUBIC), np.float32)[:, :, ::-1]
        x = (x / 127.5 - 1).transpose(2, 0, 1)
        full = np.zeros((1, 3, 48, max(320, width)), np.float32)
        full[0, :, :, :width] = x
        best = self.model.run(None, {self.input: full})[0][0].argmax(axis=1)
        return "".join(self.letters[c] for i, c in enumerate(best)
                       if c and (i == 0 or c != best[i - 1])).strip()

    def number(self, image):
        text = re.sub(r"(?<=\d)[,\uff0c](?=\d{3}(\D|$))", "", self.text(image))
        if re.fullmatch(r"[\dOoIl|]+", text) and re.search(r"\d", text):
            text = re.sub("[Oo]", "0", re.sub("[Il|]", "1", text))
        found = re.search(r"\d+", text)
        return int(found.group()) if found else None


class ScrollBot:
    def __init__(self, root):
        self.root = root
        self.mouse = Controller()
        self.screen = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        self.reader = NumberReader()
        self.box = None          # left, top, width, height of the number
        self.running = False
        self.job = None
        self.alert = None
        self.last_pixels = self.last_read = None
        self.build_ui()
        self.preview()

    # ---------- window ----------
    def build_ui(self):
        r = self.root
        r.title("Scroll Bot")
        r.attributes("-topmost", True)
        r.resizable(False, False)
        f = ttk.Frame(r, padding=14)
        f.grid()
        ttk.Label(f, text="Box around the number").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Button(f, text="Draw", width=9, command=self.draw).grid(row=0, column=1, pady=3)
        self.seen = tk.StringVar(value="I see: nothing yet")
        ttk.Label(f, textvariable=self.seen, font=("Segoe UI", 12, "bold")).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(2, 8))

        self.after_change = tk.StringVar(value="wait")
        ttk.Label(f, text="When the number changes, stop and").grid(
            row=2, column=0, columnspan=2, sticky="w")
        for i, (value, text) in enumerate([("wait", "wait, then scroll to the next number"),
                                           ("stay", "stay stopped until I press Continue")]):
            ttk.Radiobutton(f, text=text, value=value, variable=self.after_change).grid(
                row=3 + i, column=0, columnspan=2, sticky="w", padx=(12, 0))

        self.fields = {}
        for i, (key, text, value) in enumerate([
                ("pause", "Wait for (seconds)", "10"),
                ("target", "Final number (leave empty for none)", ""),
                ("stuck", "Tell me if it doesn't change for (minutes)", "5")]):
            self.fields[key] = tk.StringVar(value=value)
            ttk.Label(f, text=text).grid(row=5 + i, column=0, sticky="w", pady=3, padx=(0, 12))
            ttk.Entry(f, textvariable=self.fields[key], width=10).grid(row=5 + i, column=1, pady=3)

        self.direction = tk.StringVar(value="down")
        d = ttk.Frame(f)
        d.grid(row=10, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Radiobutton(d, text="Scroll down", value="down", variable=self.direction).grid(row=0, column=0)
        ttk.Radiobutton(d, text="Scroll up", value="up", variable=self.direction).grid(
            row=0, column=1, padx=12)

        self.speed = tk.StringVar(value="normal")
        v = ttk.Frame(f)
        v.grid(row=9, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Label(v, text="Speed").grid(row=0, column=0, padx=(0, 10))
        for i, name in enumerate(SPEEDS):
            ttk.Radiobutton(v, text=name.capitalize(), value=name, variable=self.speed).grid(
                row=0, column=1 + i, padx=(0, 10))

        self.button = ttk.Button(f, text="Start", command=self.toggle)
        self.button.grid(row=11, column=0, columnspan=2, sticky="ew", pady=(10, 6))
        self.status = tk.StringVar(value="Draw a box around the number to begin.")
        ttk.Label(f, textvariable=self.status, wraplength=310).grid(
            row=12, column=0, columnspan=2, sticky="w")

    # ---------- drawing the box ----------
    def draw(self):
        """Dim the screen; drag a box. Nothing you do here reaches the page."""
        self.stop("Stopped.")
        self.root.withdraw()
        area = self.screen.monitors[0]
        o = tk.Toplevel(self.root)
        o.overrideredirect(True)
        o.geometry("%dx%d+%d+%d" % (area["width"], area["height"], area["left"], area["top"]))
        o.attributes("-topmost", True)
        try:
            o.attributes("-alpha", 0.35)
        except tk.TclError:
            pass
        c = tk.Canvas(o, bg="black", highlightthickness=0, cursor="crosshair")
        c.pack(fill="both", expand=True)
        start = []

        def down(e):
            start[:] = [e.x_root, e.y_root, e.x, e.y]

        def move(e):
            if start:
                c.delete("box")
                c.create_rectangle(start[2], start[3], e.x, e.y, outline="white", width=3, tags="box")

        def close(message):
            o.destroy()
            self.root.deiconify()
            self.status.set(message)

        def up(e):
            if not start:
                return
            left, right = sorted((start[0], e.x_root))
            top, bottom = sorted((start[1], e.y_root))
            if right - left < 6 or bottom - top < 6:
                close("That box was too small. Press Draw, then hold and drag.")
                return
            self.box = (left, top, right - left, bottom - top)
            self.last_pixels = None
            close("Check that \"I see\" shows the right number.")

        c.bind("<Button-1>", down)
        c.bind("<B1-Motion>", move)
        c.bind("<ButtonRelease-1>", up)
        o.bind("<Escape>", lambda e: close("Cancelled."))
        o.focus_force()

    # ---------- reading ----------
    def read(self):
        left, top, width, height = self.box
        shot = self.screen.grab({"left": left, "top": top, "width": width, "height": height})
        pixels = bytes(shot.rgb)
        if pixels != self.last_pixels:       # only think when the picture changed
            self.last_read = self.reader.number(Image.frombytes("RGB", shot.size, pixels))
            self.last_pixels = pixels
        self.seen.set("I see: %s" % ("no number" if self.last_read is None else self.last_read))
        return self.last_read

    def preview(self):
        """Keep showing what the bot sees, even before Start."""
        if self.box and not self.running and self.root.state() != "withdrawn":
            try:
                self.read()
            except Exception:
                pass
        self.root.after(500, self.preview)

    def over_me(self, x, y, w=0, h=0):
        r = self.root
        left, top = r.winfo_rootx() - 8, r.winfo_rooty() - 40
        return (x + w >= left and x <= left + r.winfo_width() + 16
                and y + h >= top and y <= top + r.winfo_height() + 48)

    # ---------- start / stop ----------
    def toggle(self):
        if self.running:
            self.stop("Stopped.")
        else:
            self.start()

    def start(self):
        self.close_alert()
        if not self.box:
            self.status.set("Draw a box around the number first.")
            return
        try:
            final = self.fields["target"].get().replace(",", "").strip()
            self.target = int(final) if final else None
        except ValueError:
            self.status.set("The final number should be a whole number, or empty.")
            return
        try:
            self.pause, self.stuck = (float(self.fields[k].get()) for k in ("pause", "stuck"))
            self.stuck *= 60
            if not (0 <= self.pause < 1e6 and 0 < self.stuck < 1e7):
                raise ValueError
        except ValueError:
            self.status.set("Check the seconds and minutes: they should be numbers.")
            return
        if self.over_me(*self.box):
            self.status.set("This window is covering the number. Move it, then press Start.")
            return
        now = time.monotonic()
        self.number = None          # last number we're sure of
        self.candidate = None       # a new reading, waiting to be confirmed
        self.candidate_since = now
        self.wait_until = now
        self.next_scroll = now + 2  # time to move the mouse onto the page
        self.last_change = self.last_readable = now
        self.running = True
        self.button.config(text="Stop")
        self.status.set("Point your mouse at the page.")
        self.job = self.root.after(TICK_MS, self.tick)

    def stop(self, message):
        self.close_alert()
        if self.job:
            self.root.after_cancel(self.job)
            self.job = None
        self.running = False
        self.button.config(text="Start")
        self.status.set(message)

    # ---------- main loop ----------
    def tick(self):
        self.job = None
        try:
            self.step(time.monotonic())
        except Exception as e:
            self.tell("I had to stop because of an error: %s" % e)
        if self.running:
            self.job = self.root.after(TICK_MS, self.tick)

    def step(self, now):
        x, y = self.mouse.position
        if abs(x) <= 2 and abs(y) <= 2:
            self.stop("Stopped: mouse moved to the top-left corner.")
            return

        value = self.read()
        if value is not None:
            self.last_readable = now
        if value != self.candidate:
            self.candidate, self.candidate_since = value, now
        elif value is not None and value != self.number and now - self.candidate_since >= 0.2:
            # Seen at least twice in a row, so it's a real change and not a half-drawn number.
            before, self.number = self.number, value
            self.last_change = now
            passed = None not in (before, self.target) and (before < self.target < value
                                             or before > self.target > value)
            if value == self.target:
                self.tell("Reached %d. I've stopped scrolling." % value)
                return
            if passed:
                self.tell("The number jumped from %d to %d, past %d. I've stopped scrolling."
                          % (before, value, self.target))
                return
            if before is not None and self.after_change.get() == "stay":
                self.tell("The number changed from %d to %d. I've stopped scrolling."
                          % (before, value), again=True)
                return
            if before is not None:
                self.wait_until = now + self.pause

        if now - self.last_readable >= UNREADABLE_AFTER:
            self.tell("I can't read a number in the box. Draw the box again, then press Start.")
        elif value is None or value != self.number:
            self.status.set("Not scrolling: reading the number.")
        elif now < self.wait_until:
            self.last_change = now
            self.status.set("Number changed to %d. Waiting %d s."
                            % (self.number, round(self.wait_until - now)))
        elif now - self.last_change >= self.stuck:
            self.tell("The number has stayed at %d for %g minute(s). Is this the end of the page?"
                      % (self.number, self.stuck / 60))
        elif self.over_me(x, y):
            self.status.set("Not scrolling: point your mouse at the page.")
        elif now >= self.next_scroll:
            # Only reached while the number is unchanged: any new reading stops the wheel at once.
            self.mouse.scroll(0, 1 if self.direction.get() == "up" else -1)
            self.next_scroll = now + SPEEDS[self.speed.get()]
            self.status.set("At %d. Scrolling until it changes." % self.number)

    # ---------- telling you ----------
    def tell(self, message, again=False):
        self.stop(message)
        self.root.deiconify()
        self.root.lift()
        self.root.bell()
        w = self.alert = tk.Toplevel(self.root)
        w.title("Scroll Bot")
        w.attributes("-topmost", True)
        w.resizable(False, False)
        ttk.Label(w, text=message, wraplength=320, padding=18).pack()
        if again:
            ttk.Button(w, text="Continue", command=self.start).pack(pady=(0, 6))
        ttk.Button(w, text="Stop" if again else "OK", command=self.close_alert).pack(pady=(0, 14))
        w.protocol("WM_DELETE_WINDOW", self.close_alert)

    def close_alert(self):
        if self.alert:
            w, self.alert = self.alert, None
            w.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    ScrollBot(root)
    root.mainloop()
