# Scroll Bot

A small Windows app that scrolls the page under your mouse until a number on screen changes, then waits or stops. It runs outside the browser, and everything it reads stays on your PC.

## Run it

Keep `digits.onnx` in the same folder as the script.

```
py -m pip install -r requirements.txt
py scroll_bot.py
```

## Use it

1. Press **Draw** and drag a box around the number, just inside any border.
2. Check that **I see** shows the right number.
3. Choose what happens when the number changes: wait and carry on, or stay stopped until you press Continue.
4. Press **Start** and point your mouse at the page.

The number must stay in the same place on screen, like a page counter. If it scrolls a little past the change, set the speed to Slow.

To stop, press **Stop** or push the mouse into the top-left corner of the screen.

## Build an exe

```
py -m pip install pyinstaller
py -m PyInstaller --onefile --windowed --add-data "digits.onnx;." scroll_bot.py
```

The exe appears in `dist`.

## Credits

`digits.onnx` is the text recognition model from [RapidOCR](https://github.com/RapidAI/RapidOCR), used under the Apache 2.0 license (`digits.onnx.LICENSE`).
