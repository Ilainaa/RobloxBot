"""
External Macro Bot v5.2 - Non-Blocking Keyboard Camera Alignment Panel
=========================================================================
วิธีเปิดโหมดภาพดีบัคสดเพื่อเช็คกล่องใหม่: python macro_bot.py --debug
"""

import sys  
import threading
import time
import queue
from dataclasses import dataclass
from typing import Optional, List, Tuple

import cv2
import mss
import numpy as np
import win32api
import win32con
import win32gui

# Tkinter UI Imports
import tkinter as tk
from tkinter import ttk
from tkinter import scrolledtext

# ============================================================================
# CONFIGURATION & ARGUMENT DETECTION
# ============================================================================

DEBUG_MODE = "--debug" in sys.argv

WINDOW_TITLE_PREFIX = "Evo"
TEMPLATE_LV_PATH = "templates/lv_template.png"
TEMPLATE_BATTLE_PATH = "templates/battle_ui_template.png"

BATTLE_MATCH_THRESHOLD = 0.80                

# --- Stage A: ระบบคัดกรองกล่องข้อความสีขาว (หามอนสเตอร์) ---
WHITE_LOWER = np.array([245, 245, 245])      
WHITE_UPPER = np.array([255, 255, 255])      

MERGE_KERNEL_SIZE = (9, 3)    
MERGE_ITERATIONS = 2

CANDIDATE_MIN_W, CANDIDATE_MAX_W = 15, 130   
CANDIDATE_MIN_H, CANDIDATE_MAX_H = 8, 35     

# --- อัตราส่วนกล่องข้อความเพื่อสลัดชื่อ NPC ---
MIN_ASPECT_RATIO = 1.2
MAX_ASPECT_RATIO = 3.8                       

# --- ช่วงรหัสสีฟ้าของเสื้อผู้เล่นในโหมด HSV ---
BLUE_SHIRT_LOWER = np.array([90, 60, 50])    
BLUE_SHIRT_UPPER = np.array([130, 255, 255]) 

# --- ปรับแต่งกรอบสีชมพูคุมตัวผู้เล่น ---

PLAYER_BOX_W = 55                         

PLAYER_BOX_H = 60                           

PLAYER_BOX_Y_OFFSET = 40               



# --- ขอบเขตพื้นที่ห้ามดักจับอื่น ๆ ---

TOP_UI_EXCLUDE_RATIO = 0.25                  

PET_UI_IGNORE_X = 150                        



# --- Vertical Crosshair Corridor (เป้าเล็งแนวตั้ง) ---

FRONT_CORRIDOR_HALF_W = 30                              

# --- Stage B: เกณฑ์ความแม่นยำเพื่อคัดกรองอักษร Lv. ---
SUB_MATCH_THRESHOLD = 0.48                   
SUB_CROP_PADDING = 6

# --- Movement / behavior ---
LOOP_DELAY = 0.1
LOOK_AROUND_KEY_PULSE = 0.05
JUMP_INTERVAL_SECONDS = 4.0
CHARGE_HOLD_SECONDS = 0.8  

VK_RIGHT_ARROW = 0x27
VK_O = 0x4F                                  
VK_I = 0x49                                  # คีย์ลัดปุ่ม I สำหรับซูมเข้ากล้องใน Roblox
MOVE_KEYS = {"W": 0x57, "A": 0x41, "S": 0x53, "D": 0x44}
VK_SPACE = win32con.VK_SPACE
VK_CTRL = 0x11

TARGET_MACHINES = ["EvoMain", "Evo1", "Evo2", "Evo3", "Evo4", "Evo5"]
gui_log_queue = queue.Queue()

def log_to_panel(msg: str):
    gui_log_queue.put(msg)
    print(msg)


# ============================================================================
# DATA TYPES & BACKGROUND INPUT (CLEANED FROM DEAD L-DRAG MOTOR)
# ============================================================================

@dataclass
class MatchResult:
    found: bool
    center_x: int = 0
    center_y: int = 0
    confidence: float = 0.0


class BackgroundInput:
    EXTENDED_KEYS = {VK_RIGHT_ARROW}

    def __init__(self, hwnd: int):
        self.hwnd = hwnd

    def _build_lparam(self, vk_code: int, key_up: bool) -> int:
        scan_code = win32api.MapVirtualKey(vk_code, 0)
        lparam = 1
        lparam |= (scan_code & 0xFF) << 16
        if vk_code in self.EXTENDED_KEYS:
            lparam |= 1 << 24
        if key_up:
            lparam |= 1 << 30
            lparam |= 1 << 31
        return lparam

    def key_down(self, vk_code: int):
        lparam = self._build_lparam(vk_code, key_up=False)
        win32api.PostMessage(self.hwnd, win32con.WM_KEYDOWN, vk_code, lparam)

    def key_up(self, vk_code: int):
        lparam = self._build_lparam(vk_code, key_up=True)
        win32api.PostMessage(self.hwnd, win32con.WM_KEYUP, vk_code, lparam)

    def tap_key(self, vk_code: int, hold_seconds: float = 0.05):
        self.key_down(vk_code)
        time.sleep(hold_seconds)
        self.key_up(vk_code)

    def hold_keys(self, vk_codes: List[int], hold_seconds: float):
        for vk in vk_codes: self.key_down(vk)
        time.sleep(hold_seconds)
        for vk in vk_codes: self.key_up(vk)

    def release_all_movement(self):
        for vk in MOVE_KEYS.values(): self.key_up(vk)
        self.key_up(VK_RIGHT_ARROW)
        self.key_up(VK_SPACE)
        self.key_up(VK_CTRL)


# ============================================================================
# COMPUTER VISION HELPERS & LIVE VISUAL DEBUG DRAWING
# ============================================================================

def find_text_candidates(frame_bgr: np.ndarray) -> List[Tuple[int, int, int, int]]:
    mask = cv2.inRange(frame_bgr, WHITE_LOWER, WHITE_UPPER)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, MERGE_KERNEL_SIZE)
    merged_mask = cv2.dilate(mask, kernel, iterations=MERGE_ITERATIONS)
    contours, _ = cv2.findContours(merged_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    candidates = []
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        if CANDIDATE_MIN_W <= w <= CANDIDATE_MAX_W and CANDIDATE_MIN_H <= h <= CANDIDATE_MAX_H:
            aspect_ratio = w / h
            if MIN_ASPECT_RATIO <= aspect_ratio <= MAX_ASPECT_RATIO:
                candidates.append((x, y, w, h))
    return candidates


def is_in_exclusion_zone(box: Tuple[int, int, int, int], frame_width: int, frame_height: int) -> Optional[str]:
    x, y, w, h = box
    center_x, center_y = x + w // 2, y + h // 2
    screen_center_x = frame_width // 2
    screen_center_y = frame_height // 2

    if not (screen_center_x - FRONT_CORRIDOR_HALF_W <= center_x <= screen_center_x + FRONT_CORRIDOR_HALF_W):
        return "OUTSIDE_CORRIDOR"
    if x < PET_UI_IGNORE_X: return "LEFT_PET_UI"
    if y < int(frame_height * TOP_UI_EXCLUDE_RATIO): return "TOP_MENU_UI"
    
    hw = PLAYER_BOX_W // 2
    hh = PLAYER_BOX_H // 2
    adjusted_center_y = screen_center_y + PLAYER_BOX_Y_OFFSET
    if (screen_center_x - hw <= center_x <= screen_center_x + hw) and \
       (adjusted_center_y - hh <= center_y <= adjusted_center_y + hh):
        return "CENTER_PLAYER_BOX"
    return None


def check_and_align_camera_by_shirt(frame_bgr: np.ndarray, debug_frame=None) -> int:
    frame_h, frame_w = frame_bgr.shape[:2]
    screen_center_x = frame_w // 2
    screen_center_y = frame_h // 2
    
    hw = PLAYER_BOX_W // 2
    hh = PLAYER_BOX_H // 2
    adjusted_center_y = screen_center_y + PLAYER_BOX_Y_OFFSET

    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, BLUE_SHIRT_LOWER, BLUE_SHIRT_UPPER)

    # บีบพื้นที่ค้นหาให้อยู่ในกรอบปลอดภัยสีเขียวรอบตัวผู้เล่น
    roi_mask = np.zeros_like(mask)
    x_start = max(0, screen_center_x - hw - 20)
    x_end = min(frame_w, screen_center_x + hw + 20)
    y_start = max(0, adjusted_center_y - hh - 30)
    y_end = min(frame_h, adjusted_center_y + hh + 40)
    roi_mask[y_start:y_end, x_start:x_end] = mask[y_start:y_end, x_start:x_end]

    if debug_frame is not None:
        # วาดกล่องจำกัดพิกัด ROI (สีเขียวบาง)
        cv2.rectangle(debug_frame, (x_start, y_start), (x_end, y_end), (0, 255, 0), 1)

    contours, _ = cv2.findContours(roi_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    best_blue_y = None
    max_area = 0
    is_too_vertical = False  

    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 250 or area > 5000: continue  

        x, y, w, h = cv2.boundingRect(cnt)
        cy = y + h // 2

        if area > max_area:
            max_area = area
            best_blue_y = cy
            is_too_vertical = (h > w) # เช็คทรงกล่องแนวตั้ง (ไหล่/ back ยืดออกตอนก้มเกินไป)

            if debug_frame is not None:
                cv2.rectangle(debug_frame, (x, y), (x + w, y + h), (255, 120, 0), 2)
                cv2.putText(debug_frame, "USER_SHIRT_HSV", (x, y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 120, 0), 1)

    if best_blue_y is None: 
        return 0  

    if is_too_vertical:
        return -1  # ก้มหน้าเกินไป

    top_bound = adjusted_center_y - hh
    bottom_bound = adjusted_center_y + hh

    if best_blue_y < top_bound:
        return -1  
    elif best_blue_y > bottom_bound:
        return 1   
    return 0


def confirm_lv_text(frame_gray: np.ndarray, box: Tuple[int, int, int, int], lv_template: np.ndarray) -> float:
    x, y, w, h = box
    frame_h, frame_w = frame_gray.shape[:2]
    x0, y0 = max(0, x - SUB_CROP_PADDING), max(0, y - SUB_CROP_PADDING)
    x1, y1 = min(frame_w, x + w + SUB_CROP_PADDING), min(frame_h, y + h + SUB_CROP_PADDING)
    crop = frame_gray[y0:y1, x0:x1]
    if crop.size == 0: return 0.0

    tmpl_h, tmpl_w = lv_template.shape[:2]
    scale = h / tmpl_h
    new_w, new_h = max(1, int(tmpl_w * scale)), max(1, int(tmpl_h * scale))

    if new_h >= crop.shape[0] or new_w >= crop.shape[1]:
        scale = min((crop.shape[0] - 1) / tmpl_h, (crop.shape[1] - 1) / tmpl_w)
        if scale <= 0: return 0.0
        new_w, new_h = max(1, int(tmpl_w * scale)), max(1, int(tmpl_h * scale))

    template = cv2.resize(lv_template, (new_w, new_h), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    result = cv2.matchTemplate(crop, template, cv2.TM_CCOEFF_NORMED)
    return float(result.max())


def find_locked_target(frame_bgr: np.ndarray, frame_gray: np.ndarray, lv_template: np.ndarray, window_title: str, update_status_cb, debug_frame=None) -> Tuple[Optional[MatchResult], int]:
    frame_h, frame_w = frame_gray.shape[:2]
    screen_center_x = frame_w // 2
    screen_center_y = frame_h // 2
    
    hw = PLAYER_BOX_W // 2
    hh = PLAYER_BOX_H // 2
    adjusted_center_y = screen_center_y + PLAYER_BOX_Y_OFFSET

    if debug_frame is not None:
        cv2.line(debug_frame, (screen_center_x - FRONT_CORRIDOR_HALF_W, 0), (screen_center_x - FRONT_CORRIDOR_HALF_W, frame_h), (255, 255, 0), 1)
        cv2.line(debug_frame, (screen_center_x + FRONT_CORRIDOR_HALF_W, 0), (screen_center_x + FRONT_CORRIDOR_HALF_W, frame_h), (255, 255, 0), 1)
        cv2.line(debug_frame, (0, int(frame_h * TOP_UI_EXCLUDE_RATIO)), (frame_w, int(frame_h * TOP_UI_EXCLUDE_RATIO)), (0, 165, 255), 1)
        
        # วาดกล่องระบุขอบเขตสีชมพู (พิมพ์ค่าขนาดจริงแบบเต็มสเกล w x h)
        cv2.rectangle(debug_frame, (screen_center_x - hw, adjusted_center_y - hh), (screen_center_x + hw, adjusted_center_y + hh), (255, 0, 255), 2)
        cv2.putText(debug_frame, f"PLAYER_BOX ({PLAYER_BOX_W}x{PLAYER_BOX_H})", (screen_center_x - hw, adjusted_center_y - hh - 5), 
                    cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 0, 255), 1)

    candidates = find_text_candidates(frame_bgr)
    camera_deviation = check_and_align_camera_by_shirt(frame_bgr, debug_frame=debug_frame)

    best_match: Optional[MatchResult] = None
    highest_conf_seen = 0.0

    for box in candidates:
        x, y, w, h = box
        if not (CANDIDATE_MIN_W <= w <= CANDIDATE_MAX_W and CANDIDATE_MIN_H <= h <= CANDIDATE_MAX_H): continue

        aspect_ratio = w / h
        if aspect_ratio > MAX_ASPECT_RATIO or aspect_ratio < MIN_ASPECT_RATIO: continue
        if x < PET_UI_IGNORE_X or y < int(frame_h * TOP_UI_EXCLUDE_RATIO): continue
        
        center_x, center_y = x + w // 2, y + h // 2
        # ล็อกหลบเศษกล่องข้อความแปลกปลอมที่วิ่งเข้ามาทับในพื้นที่กล่องสีชมพู
        if (screen_center_x - hw <= center_x <= screen_center_x + hw) and (adjusted_center_y - hh <= center_y <= adjusted_center_y + hh):
            continue

        if not (screen_center_x - FRONT_CORRIDOR_HALF_W <= center_x <= screen_center_x + FRONT_CORRIDOR_HALF_W):
            continue

        confidence = confirm_lv_text(frame_gray, (x, y, w, h), lv_template)
        if confidence > highest_conf_seen: highest_conf_seen = confidence

        if debug_frame is not None:
            color = (0, 255, 255) if confidence >= SUB_MATCH_THRESHOLD else (0, 140, 255)
            cv2.rectangle(debug_frame, (x, y), (x + w, y + h), color, 1)
            cv2.putText(debug_frame, f"cf:{confidence:.2f}", (x, max(10, y - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.35, color, 1)

        if confidence < SUB_MATCH_THRESHOLD: continue
        if best_match is None or confidence > best_match.confidence:
            best_match = MatchResult(found=True, center_x=center_x, center_y=center_y, confidence=confidence)

    if camera_deviation != 0:
        update_status_cb("🎥 ปรับมุมมองกล้องอัตโนมัติ...")
    elif best_match is not None:
        update_status_cb(f"🎯 ล็อกเป้า (cf:{best_match.confidence:.2f})")
    else:
        update_status_cb(f"🔍 สแกนหา (max:{highest_conf_seen:.2f})")

    return best_match, camera_deviation


def is_in_battle(frame_gray: np.ndarray, battle_template: np.ndarray) -> bool:
    if battle_template is None: return False
    result = cv2.matchTemplate(frame_gray, battle_template, cv2.TM_CCOEFF_NORMED)
    return float(result.max()) >= BATTLE_MATCH_THRESHOLD


# ============================================================================
# MACRO THREAD INSTANCE
# ============================================================================

class MacroInstance:
    STATE_OVERWORLD = "OVERWORLD"
    STATE_BATTLE = "BATTLE"

    def __init__(self, parent_hwnd: int, input_hwnd: int, window_title: str, nick_name: str, lv_template: np.ndarray, battle_template: np.ndarray, update_status_cb):
        self.parent_hwnd = parent_hwnd
        self.input_hwnd = input_hwnd
        self.window_title = window_title
        self.nick_name = nick_name  
        self.lv_template = lv_template
        self.battle_template = battle_template
        self.update_status_cb = update_status_cb

        self.input = BackgroundInput(self.input_hwnd)
        self.state = self.STATE_OVERWORLD
        self.running = True
        self._last_jump_time = 0.0
        self._sct = mss.mss()

    def capture_frame(self) -> Optional[np.ndarray]:
        try:
            left, top, right, bottom = win32gui.GetWindowRect(self.parent_hwnd)
            width, height = right - left, bottom - top
            if width <= 0 or height <= 0: return None
            monitor = {"left": left, "top": top, "width": width, "height": height}
            return cv2.cvtColor(np.array(self._sct.grab(monitor)), cv2.COLOR_BGRA2BGR)
        except Exception: return None

    def stop(self):
        self.running = False

    def run(self):
        log_to_panel(f"[{self.nick_name}] เริ่มทำงานเบื้องหลัง...")
        self.input.key_up(VK_CTRL)

        while self.running:
            frame_bgr = self.capture_frame()
            if frame_bgr is None:
                self.update_status_cb("❌ จอถูกพับ/ปิด")
                time.sleep(0.5)
                continue

            frame_gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
            
            if is_in_battle(frame_gray, self.battle_template):
                if self.state != self.STATE_BATTLE:
                    log_to_panel(f"[{self.nick_name}] ⚔️ เข้าสู่ฉากต่อสู้")
                    self.input.release_all_movement()
                    self.state = self.STATE_BATTLE
                self.update_status_cb("⚔️ กำลังต่อสู้")
                time.sleep(LOOP_DELAY)
                if DEBUG_MODE:
                    cv2.imshow(f"Visual Debug - {self.nick_name}", frame_bgr)
                    cv2.waitKey(1)
                continue
            else:
                if self.state != self.STATE_OVERWORLD:
                    log_to_panel(f"[{self.nick_name}] 🗺️ จบการต่อสู้ -> เริ่มเปิดเป้าค้นหา")
                    self.state = self.STATE_OVERWORLD

            debug_frame = frame_bgr.copy() if DEBUG_MODE else None

            target, camera_deviation = find_locked_target(frame_bgr, frame_gray, self.lv_template, self.nick_name, self.update_status_cb, debug_frame=debug_frame)

            if DEBUG_MODE and debug_frame is not None:
                cv2.imshow(f"Visual Debug - {self.nick_name}", debug_frame)
                cv2.waitKey(1)

            # --- [⚡ NEW NON-BLOCKING MOTOR] คุมกล้องผ่านคีย์บอร์ดลัด รันต่อเนื่องไม่ดึงลูปค้าง ---
            if camera_deviation != 0:
                if camera_deviation == -1:
                    log_to_panel(f"[{self.nick_name}] 🎥 มุมกล้องต่ำ/ก้มเกินไป -> สั่งกดคีย์ลัดดึงมุมกล้องกลับขึ้นที่สูง")
                    # ส่งคีย์ลัดซูมออกมาตรฐาน (O) รัว ๆ เพื่อดีดกล้องขึ้นมุมมองเฉลียงกว้างเบื้องหลัง
                    for _ in range(4): self.input.tap_key(VK_O, hold_seconds=0.02)
                elif camera_deviation == 1:
                    log_to_panel(f"[{self.nick_name}] 🎥 มุมกล้องลอยสูงเกินไป -> สั่งกดคีย์ลัดดึงมุมกล้องต่ำลง")
                    # ส่งคีย์ลัดซูมเข้ามาตรฐาน (I) เพื่อปรับสเกลกลับเข้าที่
                    for _ in range(2): self.input.tap_key(VK_I, hold_seconds=0.02)

            if target is not None:
                self.input.hold_keys([MOVE_KEYS["W"]], hold_seconds=CHARGE_HOLD_SECONDS)
                if time.time() - self._last_jump_time >= JUMP_INTERVAL_SECONDS:
                    self.input.tap_key(VK_SPACE, hold_seconds=0.05)
                    self._last_jump_time = time.time()
            else:
                self.input.tap_key(VK_RIGHT_ARROW, hold_seconds=LOOK_AROUND_KEY_PULSE)

            time.sleep(LOOP_DELAY)

        self.input.release_all_movement()
        if DEBUG_MODE:
            try: cv2.destroyAllWindows()
            except Exception: pass
        self.update_status_cb("🛑 หยุดทำงาน")


# ============================================================================
# WINDOW DISCOVERY & GUI ORCHESTRATION
# ============================================================================

def find_mumu_target(nick_name: str) -> Optional[Tuple[int, int, str]]:
    found_windows = []
    win32gui.EnumWindows(lambda h, _: found_windows.append((h, win32gui.GetWindowText(h))) if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h).startswith(nick_name) else True, None)
    if not found_windows: return None
    parent_hwnd, full_title = found_windows[0]
    child_windows = []
    try: win32gui.EnumChildWindows(parent_hwnd, lambda h, _: child_windows.append(h) or True, None)
    except Exception: pass
    input_hwnd = parent_hwnd
    if child_windows:
        for h in reversed(child_windows):
            if "Qt5" in win32gui.GetClassName(h) or "Render" in win32gui.GetClassName(h):
                input_hwnd = h
                break
        if input_hwnd == parent_hwnd: input_hwnd = child_windows[-1]
    return parent_hwnd, input_hwnd, full_title


class ControlPanelApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Roblox Auto Macro Bot v5.2 (Blue Shirt Tracking)")
        self.root.geometry("680x600")
        self.root.resizable(False, False)

        self.lv_template = cv2.imread(TEMPLATE_LV_PATH, cv2.IMREAD_GRAYSCALE)
        self.battle_template = cv2.imread(TEMPLATE_BATTLE_PATH, cv2.IMREAD_GRAYSCALE)
        self.active_bots, self.bot_threads = {}, {}

        self._build_styles()
        self._create_widgets()
        self.root.after(100, self._poll_logs)

    def _build_styles(self):
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('TButton', font=('Segoe UI', 10, 'bold'), padding=6)
        style.configure('Instance.TLabel', font=('Segoe UI', 11, 'bold'))
        style.configure('Status.TLabel', font=('Consolas', 10, 'bold'), foreground='#007acc')

    def _create_widgets(self):
        top_frame = ttk.LabelFrame(self.root, text=" แผงควบคุมหลัก (Master Control) ", padding=12)
        top_frame.pack(fill="x", padx=15, pady=10, side="top")
        ttk.Button(top_frame, text="▶ START ALL SELECTED", command=self._start_all_selected).pack(side="left", padx=5)
        ttk.Button(top_frame, text="🛑 STOP ALL RUNNING", command=self._stop_all_active).pack(side="left", padx=5)

        list_frame = ttk.LabelFrame(self.root, text=" จัดการแยกแต่ละเครื่อง (MuMu Emulator Instances) ", padding=10)
        list_frame.pack(fill="both", expand=True, padx=15, pady=10)

        self.check_vars, self.status_labels, self.action_buttons = {}, {}, {}

        for name in TARGET_MACHINES:
            row = ttk.Frame(list_frame, padding=4)
            row.pack(fill="x", pady=2)
            v = tk.BooleanVar(value=True)
            self.check_vars[name] = v
            ttk.Checkbutton(row, variable=v).pack(side="left", padx=5)
            ttk.Label(row, text=f"{name} : ", width=12, style='Instance.TLabel').pack(side="left")
            
            lbl_status = ttk.Label(row, text="Offline (ปิดใช้งานอยู่)", width=28, style='Status.TLabel')
            lbl_status.pack(side="left", padx=10)
            self.status_labels[name] = lbl_status

            btn_toggle = ttk.Button(row, text="START", width=10, command=lambda n=name: self._toggle_single_bot(n))
            btn_toggle.pack(side="right", padx=5)
            self.action_buttons[name] = btn_toggle

        log_frame = ttk.LabelFrame(self.root, text=" บันทึกการทำงานระบบ (Console Log Dashboard) ", padding=5)
        log_frame.pack(fill="x", padx=15, pady=10, side="bottom")
        self.txt_log = scrolledtext.ScrolledText(log_frame, height=10, font=('Consolas', 9), bg="#1e1e1e", fg="#d4d4d4", relief="flat")
        self.txt_log.pack(fill="x", expand=True)
        
        if DEBUG_MODE:
            log_to_panel("--- [MODE] เปิดใช้งานระบบโหมดดีบักภาพเคลื่อนไหวสด (Live Visual Debug) ---")
        else:
            log_to_panel("--- แผงควบคุมเวอร์ชัน v5.2 (ล้างบัคเมาส์ค้างเรียบร้อย) พร้อมใช้งาน ---")

    def _toggle_single_bot(self, name: str):
        if name in self.active_bots:
            self.active_bots[name].stop()
            del self.active_bots[name]
            self.action_buttons[name].configure(text="START")
        else:
            res = find_mumu_target(name)
            if res is None:
                self.status_labels[name].configure(text="❌ หาหน้าต่างไม่เจอ")
                return
            p_hwnd, i_hwnd, full_title = res
            bot = MacroInstance(p_hwnd, i_hwnd, full_title, name, self.lv_template, self.battle_template, lambda t: self.root.after(0, lambda: self.status_labels[name].configure(text=t)))
            self.active_bots[name] = bot
            t = threading.Thread(target=bot.run, daemon=True)
            t.start()
            self.action_buttons[name].configure(text="STOP")

    def _start_all_selected(self):
        for name in TARGET_MACHINES:
            if self.check_vars[name].get() and name not in self.active_bots: self._toggle_single_bot(name)

    def _stop_all_active(self):
        for name in list(self.active_bots.keys()): self._toggle_single_bot(name)

    def _poll_logs(self):
        while not gui_log_queue.empty():
            self.txt_log.insert(tk.END, gui_log_queue.get_nowait() + "\n")
            self.txt_log.see(tk.END)
        self.root.after(100, self._poll_logs)

def main():
    root = tk.Tk()
    app = ControlPanelApp(root)
    root.protocol("WM_DELETE_WINDOW", lambda: app._stop_all_active() or root.destroy())
    root.mainloop()

if __name__ == "__main__": 
    main()