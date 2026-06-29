# External Macro Bot - Setup Guide

## 1. Install dependencies (Windows only - this will not run on macOS/Linux)

```
pip install -r requirements.txt
```

## 2. Rename your MuMu Player instances

Each MuMu window's title must start with "Evo" (e.g. `Evo1`, `Evo2`, `Evo3`).
This is usually set in MuMu Multi-Instance Manager under each instance's
settings / display name.

## 3. Create the two template images

Create a `templates/` folder next to `macro_bot.py` and add:

- **`templates/lv_template.png`**
  A tight crop of just the "Lv." text (and ideally the number next to it,
  e.g. "Lv.12") as it appears floating above a monster in the overworld.
  Crop it as small and clean as possible - no background scenery, no UI
  chrome - so matchTemplate has a stable, unique pattern to find.

- **`templates/battle_ui_template.png`**
  A crop of a unique, static battle-screen element - the "AUTO" button icon
  or the "TIME" badge are good choices since they don't move and don't
  change appearance during combat. Avoid cropping anything that includes
  animated numbers (the TIME *value* changes every frame; crop just the
  badge/icon/border around it instead).

Take these crops directly from a screenshot of your own game window at the
resolution/scale you'll actually run the bot at - matchTemplate is sensitive
to scale, so a template grabbed from a different zoom level or window size
will not match reliably.

## 4. Calibrate thresholds

Start with the defaults (`LV_MATCH_THRESHOLD = 0.75`,
`BATTLE_MATCH_THRESHOLD = 0.80`) and adjust:

- Too many false positives (bot reacts when nothing is there) -> raise the threshold.
- Bot fails to detect a real monster/battle screen -> lower the threshold.

A quick way to tune this: temporarily add a `print(match.confidence)` call
in `find_template` while pointing the bot at a known scenario, and watch
what confidence values come back.

## 5. Window arrangement - do NOT minimize

Minimizing a MuMu window to the taskbar can suspend its internal rendering
on some configurations, which breaks the `mss` screen capture for that
instance entirely (even though `GetWindowRect` may still report valid
coordinates). Instead:

- Keep every instance restored (not minimized).
- Overlap/stack the windows on top of each other on your desktop - this is
  fine, since the bot captures by window handle, not by what's visually on
  top of the screen.

## 6. Run it

```
python macro_bot.py
```

Press `Ctrl+C` in the console to stop all instances cleanly (this also
releases any keys that might otherwise be left in a "held down" state).

## Known limitation: PostMessage and game input handling

`win32api.PostMessage` delivers `WM_KEYDOWN`/`WM_KEYUP` messages to a
window's message queue without touching the real keyboard, which is what
makes this work entirely in the background. However, many modern game
engines (this includes how Roblox's client typically reads input) poll
input through DirectInput or RawInput rather than these classic window
messages - in which case PostMessage keystrokes are delivered successfully
to the window but never actually observed by the game logic.

**Test on a single instance first.** If you run the bot and the character
never moves despite the console logging "no monster found, rotating
camera," this PostMessage/RawInput mismatch is almost certainly why, and
no amount of threshold tuning will fix it - it would require a different
input injection approach.

## Safety reminder

This script does not read process memory, inject DLLs/code, or modify any
game files - it only looks at pixels (via screen capture + template
matching) and sends simulated key messages to a window handle. That said,
automating gameplay in a multiplayer title is still something most
platforms' Terms of Service prohibit, independent of *how* the automation
is implemented. Check the rules for whatever you're running this against
before leaving it running unattended.
