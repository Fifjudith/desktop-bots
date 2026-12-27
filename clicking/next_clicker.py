"""
Next Clicker - a small desktop app that clicks one button on your screen.

It runs outside the browser and works with any site or browser: no extension,
no script, nothing added to any page. It clicks the button you pick, either when
the video's sound stops or every few seconds, and tells you if that isn't working.

Install once:   py -m pip install pynput mss
Run:            py next_clicker.py

Stop at any time: press Stop, or push the mouse into the top-left screen corner.
"""
import sys
import time
import tkinter as tk
from tkinter import ttk

IS_WINDOWS = sys.platform.startswith("win")

if IS_WINDOWS:
    # Must run before any window opens, so clicks land correctly on scaled displays.
    import ctypes
    from ctypes import wintypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

import mss
from pynput.mouse import Button, Controller

LOOK_SIZE = (44, 22)   # area around the picked spot used to recognise the button
TICK_MS = 1000
PICK_SECONDS = 4       # time to point at the video before the picture is taken
HIDE_SECONDS = 4       # video controls have gone by now if the mouse has left


SOUND_LEVEL = 0.00002  # anything louder counts as sound; a finished video is at zero
LISTEN_MS = 100


class SoundMeter:
    """Reads how loud the PC's speakers are right now (Windows only). Records nothing."""

    def __init__(self):
        self.ole = ctypes.windll.ole32
        self.ole.CoInitialize(None)
        self.enum = self.create()

    @staticmethod
    def guid(text):
        g = (ctypes.c_byte * 16)()
        ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
        return g

    @staticmethod
    def call(obj, index, types, *args):
        """Call function number `index` of a Windows COM object."""
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        kind = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)
        result = kind(table[index])(obj, *args)
        if result < 0:
            raise OSError("Windows audio error 0x%08X" % (result & 0xFFFFFFFF))

    def release(self, obj):
        if obj:
            self.call(obj, 2, [])

    def create(self):
        out = ctypes.c_void_p()
        result = self.ole.CoCreateInstance(
            ctypes.byref(self.guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 23,
            ctypes.byref(self.guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), ctypes.byref(out))
        if result < 0 or not out:
            raise OSError("Windows audio isn't available")
        return out

    def peak(self):
        """0.0 is silence, 1.0 is full volume. Always asks the current default speakers."""
        device, meter, level = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_float()
        ptr = ctypes.c_void_p
        try:
            self.call(self.enum, 4, [ctypes.c_int, ctypes.c_int, ptr], 0, 1, ctypes.byref(device))
            self.call(device, 3, [ptr, wintypes.DWORD, ptr, ptr],
                      ctypes.byref(self.guid("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")),
                      23, None, ctypes.byref(meter))
            self.call(meter, 3, [ptr], ctypes.byref(level))
            return level.value
        finally:
            self.release(meter)
            self.release(device)


def looks_same(a, b):
    """True if two pictures of the same size are almost identical."""
    if len(a) != len(b):
        return False
    return sum(abs(x - y) > 30 for x, y in zip(a, b)) <= 0.03 * len(a)


def window_at(point):
    """Top-level window under a point (Windows only; None elsewhere)."""
    if not IS_WINDOWS:
        return None
    try:
        user32 = ctypes.windll.user32
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        return user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(*point)), 2)
    except Exception:
        return None


class NextClicker:
    def __init__(self, root):
        self.root = root
        self.mouse = Controller()
        self.screen = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        self.point = None      # where to click
        self.picking = False
        self.look = None       # what the button looks like there
        self.running = False
        self.job = None
        self.ear = None        # timer for listening
        self.meter = None
        self.alert = None      # the "needs you" window
        self.build_ui()

    # ---------- window ----------
    def build_ui(self):
        r = self.root
        r.title("Next Clicker")
        r.attributes("-topmost", True)
        r.resizable(False, False)
        f = ttk.Frame(r, padding=14)
        f.grid()

        self.status = tk.StringVar()
        self.button = ttk.Button(f, text="Start", command=self.toggle)
        ttk.Label(f, text="Button to click").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Button(f, text="Pick", width=9, command=self.pick).grid(row=0, column=1, pady=3)

        self.mode = tk.StringVar(value="sound" if IS_WINDOWS else "timer")
        ttk.Label(f, text="When to click").grid(row=1, column=0, sticky="w", pady=(8, 0))
        for i, (value, text) in enumerate([("sound", "When the video's sound stops"),
                                           ("timer", "Every few seconds")]):
            ttk.Radiobutton(f, text=text, value=value, variable=self.mode,
                            command=self.relabel).grid(
                row=2 + i, column=0, columnspan=2, sticky="w", padx=(12, 0))

        self.interval = tk.StringVar(value="15")
        self.limit = tk.StringVar(value="10")
        self.seconds_label = ttk.Label(f)
        self.seconds_label.grid(row=4, column=0, sticky="w", pady=(8, 3))
        ttk.Entry(f, textvariable=self.interval, width=10).grid(row=4, column=1, pady=(8, 3))
        self.minutes_label = ttk.Label(f)
        self.minutes_label.grid(row=5, column=0, sticky="w", pady=3, padx=(0, 12))
        ttk.Entry(f, textvariable=self.limit, width=10).grid(row=5, column=1, pady=3)
        self.resume = tk.StringVar(value="5")
        ttk.Label(f, text="Then continue by itself after (minutes)").grid(
            row=6, column=0, sticky="w", pady=3, padx=(0, 12))
        ttk.Entry(f, textvariable=self.resume, width=10).grid(row=6, column=1, pady=3)
        self.relabel()
        self.status.set("Pick the button to begin.")

        self.hides = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Button hides with the video controls (set by Pick)",
                        variable=self.hides).grid(
            row=7, column=0, columnspan=2, sticky="w", pady=(6, 0))

        self.button.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(10, 6))
        ttk.Label(f, textvariable=self.status, wraplength=310).grid(
            row=9, column=0, columnspan=2, sticky="w")

    def relabel(self):
        sound = self.mode.get() == "sound"
        self.stop("Stopped." if self.running else "")
        self.seconds_label.config(
            text="Click after this much silence (seconds)" if sound else "Click every (seconds)")
        self.minutes_label.config(
            text="Tell me if no new sound for (minutes)" if sound
            else "Tell me if it's missing for (minutes)")

    # ---------- picking the button ----------
    def pick(self, left=PICK_SECONDS):
        """Count down so you can bring up the video controls, then freeze the screen."""
        if left == PICK_SECONDS:
            self.stop("")
            if self.picking:
                return
            self.picking = True
        if left > 0:
            self.status.set("Move your mouse over the video so its controls show, and keep "
                            "moving it. Freezing the screen in %d..." % left)
            self.root.after(1000, lambda: self.pick(left - 1))
        else:
            self.root.withdraw()
            self.root.after(300, self.choose)

    def choose(self):
        """Show a still picture of the screen. The click on it never reaches the page."""
        r = self.root
        try:
            shot = self.screen.grab(self.screen.monitors[0])
        except Exception as e:
            self.picking = False
            r.deiconify()
            self.status.set("Can't read the screen: %s" % e)
            return
        area = self.screen.monitors[0]
        o = tk.Toplevel(r)
        o.overrideredirect(True)
        o.geometry("%dx%d+%d+%d" % (area["width"], area["height"], area["left"], area["top"]))
        o.attributes("-topmost", True)
        c = tk.Canvas(o, highlightthickness=0, cursor="crosshair")
        c.pack(fill="both", expand=True)
        o.picture = tk.PhotoImage(
            data=b"P6 %d %d 255\n" % (shot.width, shot.height) + shot.rgb, format="ppm")
        c.create_image(0, 0, image=o.picture, anchor="nw")
        text = c.create_text(-area["left"] + r.winfo_screenwidth() // 2, -area["top"] + 24, fill="white",
                             text="The screen is frozen. Click the button you want.  Esc = cancel")
        x1, y1, x2, y2 = c.bbox(text)
        c.create_rectangle(x1 - 14, y1 - 8, x2 + 14, y2 + 8, fill="black", outline="white")
        c.tag_raise(text)

        def cancel(event=None):
            o.destroy()
            self.picking = False
            r.deiconify()
            self.status.set("Cancelled.")

        def chosen(event):
            point = (event.x_root, event.y_root)
            left, top = self.corner(point)
            wide, rgb = shot.width * 3, shot.rgb
            start = (left - area["left"]) * 3
            frozen = b"".join(bytes(rgb[y * wide + start:y * wide + start + LOOK_SIZE[0] * 3])
                              for y in range(top - area["top"], top - area["top"] + LOOK_SIZE[1]))
            o.destroy()
            r.deiconify()
            r.update()
            # Take the mouse off the video, then see whether the button goes away.
            self.mouse.position = (r.winfo_rootx() + r.winfo_width() // 2,
                                   r.winfo_rooty() + r.winfo_height() // 2)
            self.status.set("Checking whether the button hides. Leave the mouse here...")
            r.after(HIDE_SECONDS * 1000, lambda: self.remember(point, frozen))

        o.bind("<ButtonRelease-1>", chosen)
        o.bind("<Escape>", cancel)
        o.focus_force()

    def remember(self, point, frozen):
        self.picking = False
        try:
            self.look = self.grab(point)
        except Exception as e:
            self.status.set("Can't read the screen: %s" % e)
            return
        self.point = point
        self.hides.set(not looks_same(self.look, frozen))
        if self.covers(point):
            self.status.set("This window is covering the button. Move it, then Pick again.")
        elif self.hides.get():
            self.status.set("Button saved. It hides, so I'll move the mouse over the video to "
                            "bring it back before each click. Press Start.")
        else:
            self.status.set("Button saved. Press Start.")

    # ---------- looking at the screen ----------
    def corner(self, point):
        """Top-left corner of the small area around a point, kept on the screen."""
        a = self.screen.monitors[0]
        w, h = LOOK_SIZE
        return (min(max(point[0] - w // 2, a["left"]), a["left"] + a["width"] - w),
                min(max(point[1] - h // 2, a["top"]), a["top"] + a["height"] - h))

    def grab(self, point):
        w, h = LOOK_SIZE
        left, top = self.corner(point)
        return bytes(self.screen.grab({"left": left, "top": top, "width": w, "height": h}).rgb)

    def covers(self, point):
        r = self.root
        x, y = r.winfo_rootx(), r.winfo_rooty()
        return (x - 30 <= point[0] <= x + r.winfo_width() + 30
                and y - 50 <= point[1] <= y + r.winfo_height() + 20)

    # ---------- start / stop ----------
    def toggle(self):
        if self.running:
            self.stop("Stopped.")
        else:
            self.start()

    def start(self, heard=False, clicks=0):
        self.close_alert()
        if self.picking:
            self.status.set("Finish picking the button first.")
            return
        if not self.point:
            self.status.set("Pick the button first.")
            return
        try:
            self.every = float(self.interval.get())
            self.missing_after = float(self.limit.get()) * 60
            self.resume_after = float(self.resume.get()) * 60
            if not (1 <= self.every < 1e6 and 0 < self.missing_after < 1e7
                    and 0 < self.resume_after < 1e7):
                raise ValueError
        except ValueError:
            self.status.set("Use numbers: at least 1 second, and more than 0 minutes.")
            return
        if self.mode.get() == "sound" and self.missing_after <= self.every:
            self.status.set("Make the minutes longer than the seconds of silence.")
            return
        if self.covers(self.point):
            self.status.set("This window is covering the button. Move it, then press Start.")
            return
        self.by_sound = self.mode.get() == "sound"
        if self.by_sound and not self.meter:
            try:
                self.meter = SoundMeter()
                self.meter.peak()
            except Exception:
                self.meter = None
                self.status.set("Can't hear this PC's sound. Use 'Every few seconds' instead.")
                return
        now = time.monotonic()
        self.heard = heard     # wait for the video to play before the first click
        self.tries = 0         # clicks since the last sound
        self.last_sound = now
        self.last_peak = 0
        self.window = window_at(self.point)
        self.last_seen = now
        self.next_click = now + self.every
        self.last_mouse = self.mouse.position
        self.clicks = clicks
        self.running = True
        self.button.config(text="Stop")
        self.status.set("Running.")
        self.job = self.root.after(TICK_MS, self.tick)
        if self.by_sound:
            self.listen()

    def listen(self):
        """Check the loudness ten times a second, so short sounds aren't missed."""
        self.ear = None
        if not self.running:
            return
        try:
            if self.meter.peak() > SOUND_LEVEL:
                self.heard = True
                self.tries = 0
                self.last_sound = self.last_peak = time.monotonic()
        except Exception:
            pass   # speakers are changing (e.g. headphones unplugged): try again shortly
        self.ear = self.root.after(LISTEN_MS, self.listen)

    def stop(self, message):
        self.close_alert()
        if self.ear:
            self.root.after_cancel(self.ear)
            self.ear = None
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
            self.report("I had to stop because of an error: %s" % e)
        if self.running:
            self.job = self.root.after(TICK_MS, self.tick)

    def step(self, now):
        pos = self.mouse.position
        if abs(pos[0]) <= 2 and abs(pos[1]) <= 2:
            self.stop("Stopped: mouse moved to the top-left corner.")
            return
        using_mouse = pos != self.last_mouse
        self.last_mouse = pos

        # A resting mouse would show the button's hover colour, so move it off.
        if (not self.hides.get() and not using_mouse and abs(pos[0] - self.point[0]) < 60
                and abs(pos[1] - self.point[1]) < 40):
            self.mouse.position = (pos[0], pos[1] + (90 if self.point[1] < 200 else -90))
            self.last_mouse = self.mouse.position
            return

        if self.by_sound:
            quiet = now - self.last_sound
            if quiet >= self.missing_after:
                self.report("No new sound for %g minute(s). %s" % (
                    self.missing_after / 60,
                    "I clicked the button %d time(s), but nothing started playing."
                    % self.tries if self.tries else
                    "I couldn't see the button to click it." if self.heard else "Is the video playing?"))
                return
            if not self.heard:
                self.status.set("Waiting to hear the video. Press play.")
                return
            if quiet < self.every:
                self.next_click = max(self.next_click, self.last_sound + self.every)
                self.status.set("%s Clicks so far: %d." % (
                    "Video is playing." if now - self.last_peak < 2 else "Quiet for %d s." % quiet, self.clicks))
                return

        covered = window_at(self.point) != self.window
        showing = not covered and (self.hides.get()
                                   or looks_same(self.grab(self.point), self.look))
        if showing:
            self.last_seen = now
        elif not self.by_sound and now - self.last_seen >= self.missing_after:
            why = " Another window is covering it." if covered else ""
            self.report("The button hasn't appeared for %g minute(s).%s"
                        % (self.missing_after / 60, why))
            return

        if not showing:
            state = "Waiting for the button to appear."
        elif now < self.next_click:
            state = "Next click in %d s." % max(1, round(self.next_click - now))
        elif using_mouse:
            state = "Waiting: you're using the mouse."
        else:
            self.click(pos)
            self.next_click = now + self.every
            state = "Clicked."
        self.status.set("%s Clicks so far: %d." % (state, self.clicks))

    def click(self, back_to):
        # Glide in over the video, because hidden controls only come back when the mouse moves.
        x, y = self.point
        for dx, dy in ((0, -90), (12, -60), (0, -30), (-6, 0)):
            self.mouse.position = (x + dx, y + dy)
            time.sleep(0.15)
        self.mouse.position = self.point
        time.sleep(0.05)
        self.mouse.click(Button.left)
        time.sleep(0.05)
        self.mouse.position = back_to
        self.last_mouse = self.mouse.position
        self.clicks += 1
        self.tries += 1

    # ---------- telling you something is wrong ----------
    def report(self, message):
        """Pause and ask. Carries on when you press Continue, or by itself after a while."""
        heard = self.by_sound and self.heard
        self.stop(message)
        self.root.deiconify()
        self.root.lift()
        self.root.bell()
        w = self.alert = tk.Toplevel(self.root)
        w.title("Next Clicker needs you")
        w.attributes("-topmost", True)
        w.resizable(False, False)
        ttk.Label(w, text=message, wraplength=320).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=18, pady=(18, 6))
        countdown = ttk.Label(w)
        countdown.grid(row=1, column=0, columnspan=2, sticky="w", padx=18)
        ttk.Button(w, text="Continue", command=lambda: self.start(heard, self.clicks)).grid(
            row=2, column=0, padx=(18, 4), pady=16, sticky="ew")
        ttk.Button(w, text="Stop", command=lambda: self.stop("Stopped.")).grid(
            row=2, column=1, padx=(4, 18), pady=16, sticky="ew")
        w.protocol("WM_DELETE_WINDOW", lambda: self.stop("Stopped."))
        end = time.monotonic() + self.resume_after

        def count():
            if self.alert is not w:
                return
            left = end - time.monotonic()
            if left <= 0:
                self.start(heard, self.clicks)
                return
            countdown.config(text="Continuing by itself in %d:%02d." % divmod(int(left) + 1, 60))
            w.after(500, count)
        count()

    def close_alert(self):
        if self.alert:
            w, self.alert = self.alert, None
            w.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    NextClicker(root)
    root.mainloop()
