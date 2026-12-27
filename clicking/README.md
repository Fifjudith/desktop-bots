# Next Clicker

A small Windows app that clicks a button you pick, either when the video's sound stops or every few seconds. It runs outside the browser and adds nothing to any page.

## Run it

```
py -m pip install -r requirements.txt
py next_clicker.py
```

## Use it

1. Press **Pick**, then move your mouse over the video so its controls show. After 4 seconds the screen freezes; click the button on the frozen picture while it is in its normal colour.
2. Choose when to click, then press **Start** and play the video.
3. If no new sound plays for the time you set, a pop-up asks whether to continue. With no answer, it carries on by itself.

Pausing a video counts as silence, so press Stop before a long break.

If the button hides with the video controls, Pick notices and ticks **Button hides with the video controls**. The app then moves the mouse over the video to bring the button back before each click.

To stop, press **Stop** or push the mouse into the top-left corner of the screen.

## Build an exe

```
py -m pip install pyinstaller
py -m PyInstaller --onefile --windowed next_clicker.py
```

The exe appears in `dist`.
