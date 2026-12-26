# Desktop bots

Two small Windows apps that click or scroll for you. Both run outside the browser: they look at the screen and use the mouse, and add nothing to any page. Nothing they see is sent anywhere.

Stop either one at any time with **Stop**, or by pushing the mouse into the top-left corner of the screen.

## Next Clicker

Clicks a button you pick, either when the video's sound stops or every few seconds.

```
cd next-clicker
py -m pip install -r requirements.txt
py next_clicker.py
```

1. Press **Pick** and click the button while it is in its normal colour.
2. Choose when to click, then press **Start** and play the video.
3. If no new sound plays for the time you set, a pop-up asks whether to continue. With no answer, it carries on by itself.

Pausing a video counts as silence, so press Stop before a long break.

## Scroll Bot

Scrolls the page under your mouse until a number on screen changes, then waits or stops.

```
cd scroll-bot
py -m pip install -r requirements.txt
py scroll_bot.py
```

1. Press **Draw** and drag a box around the number, just inside any border.
2. Check that **I see** shows the right number.
3. Press **Start** and point your mouse at the page.

The number must stay in the same place on screen, like a page counter. Keep `digits.onnx` in the same folder as the script.

## Build an exe

```
py -m pip install pyinstaller
py -m PyInstaller --onefile --windowed next_clicker.py
py -m PyInstaller --onefile --windowed --add-data "digits.onnx;." scroll_bot.py
```

Run each build command inside that bot's folder. The exe appears in `dist`.

## Credits

`scroll-bot/digits.onnx` is the text recognition model from [RapidOCR](https://github.com/RapidAI/RapidOCR), used under the Apache 2.0 license (`scroll-bot/digits.onnx.LICENSE`).
