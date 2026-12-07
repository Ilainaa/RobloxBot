# Roblox Auto Macro Bot

A Windows background macro bot for automating monster hunting and combat across multiple MuMu Player emulator instances. It uses OpenCV template matching for state detection and `PostMessage` window messaging so emulators can run overlapped without stealing keyboard or mouse focus.

## Key Features

- **Multi-Instance GUI Control Panel**: Manage up to 6 MuMu Player windows (`Evomain`, `Evo1`–`Evo5`) from a Tkinter dashboard with individual or batch Start/Stop controls, live status labels, and an embedded log console.
- **Background Capture & Input**: Captures window frames via `mss` and sends keyboard/mouse events directly to each emulator's window handle via `win32api.PostMessage`.
- **Two-Tier Menu Detection**: Uses Canny edge detection and template matching (`menu_ui_template.png` and `shop_icon_template.png`) to switch between `OVERWORLD` and `BATTLE` states regardless of background brightness.
- **Target Scanning & Locking**: Filters white text candidates in a front corridor ROI, ignores player/UI exclusion zones, and confirms `"Lv."` tags with scale-adaptive template matching (`lv_template.png`) before charging (`W`) or rotating the camera (`Right Arrow`).
- **Auto-Escape & Camera Reset**: Detects the battle escape button using template matching (`battle_ui_template.png`) plus red-pixel HSV checks, clicks it automatically when enabled, and resets the camera angle after combat.
- **Per-Instance Toggles & Alerts**: Toggle auto-escape and Windows pop-up notifications (`plyer`) per instance or globally; alerts trigger if an instance stays in overworld for over 15 seconds.
- **Visual Debug Mode**: Launch with `--debug` to view live OpenCV overlays for ROIs, exclusion boxes, confidence scores, and state transitions.

## Tech Stack

- **Language**: Python 3 (Windows only)
- **Computer Vision**: `opencv-python`, `numpy`
- **Screen Capture**: `mss`
- **Windows API / Input**: `pywin32` (`win32api`, `win32con`, `win32gui`)
- **GUI**: `tkinter` (`ttk`, `scrolledtext`)
- **Notifications (optional)**: `plyer`

## Setup & Usage

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
   Optional, for Windows desktop notifications:
   ```bash
   pip install plyer
   ```

2. Rename your MuMu Player instances to match `TARGET_MACHINES` in `macro_bot.py` (`Evomain`, `Evo1`–`Evo5`). Keep the emulator windows restored (do not minimize them, though overlapping is fine).

3. Verify the template images in `templates/`:
   - `templates/lv_template.png`
   - `templates/battle_ui_template.png`
   - `templates/menu_ui_template.png`
   - `templates/shop_icon_template.png`

4. Run the bot:
   ```bash
   python macro_bot.py
   ```
   Or run with the live visual debug window:
   ```bash
   python macro_bot.py --debug
   ```
