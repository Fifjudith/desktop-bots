# Next Clicker

A small Windows app that clicks a button you pick, either when the video's sound stops or every few seconds. It runs outside the browser and adds nothing to any page.

## Run it

```
py -m pip install -r requirements.txt
py next_clicker.py
```

## Use it

1. Press **Pick** and click the button while it is in its normal colour.
2. Choose when to click, then press **Start** and play the video.
3. If no new sound plays for the time you set, a pop-up asks whether to continue. With no answer, it carries on by itself.

Pausing a video counts as silence, so press Stop before a long break. If the button only shows when you hover over it, untick **Click only when the button is showing**.

To stop, press **Stop** or push the mouse into the top-left corner of the screen.

## Build an exe

```
py -m pip install pyinstaller
py -m PyInstaller --onefile --windowed next_clicker.py
```

The exe appears in `dist`.
