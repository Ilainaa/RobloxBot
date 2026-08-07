"""
External Macro Bot v11 - Ultimate Edition (Two-Tier UI & Toggles)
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

import tkinter as tk
from tkinter import ttk
from tkinter import scrolledtext

# --- นำเข้าโมดูลสำหรับแจ้งเตือน Windows ---
try:
    from plyer import notification
    PLYER_AVAILABLE = True
except ImportError:
    PLYER_AVAILABLE = False
    print("⚠ ไม่พบ 'plyer' (ไม่สามารถส่งแจ้งเตือนแบบ Pop-up ได้) กรุณาพิมพ์: pip install plyer")

# ============================================================================
# CONFIGURATION & ARGUMENT DETECTION
# ============================================================================

DEBUG_MODE = "--debug" in sys.argv

WINDOW_TITLE_PREFIX = "Evo"
TEMPLATE_LV_PATH = "templates/lv_template.png"
TEMPLATE_BATTLE_PATH = "templates/battle_ui_template.png" 
TEMPLATE_MENU_PATH = "templates/menu_ui_template.png"     
TEMPLATE_SHOP_PATH = "templates/shop_icon_template.png"  # [📍 ระบบ 2 ชั้น] รูปไอคอนร้านค้าเดี่ยวๆ

BATTLE_MATCH_THRESHOLD = 0.80                
MENU_MATCH_THRESHOLD = 0.20        # [📍 ลดลง] สำหรับระบบ Edge แผงเมนูใหญ่          
SHOP_MATCH_THRESHOLD = 0.30        # [📍 เพิ่มตัวแปรใหม่] สำหรับไอคอนร้านค้า (เล็กกว่า ต้องใช้เกณฑ์สูงกว่านิดนึง)
         

# --- ปรับขนาดกรอบสีฟ้า (Menu ROI) สำหรับสแกนเมนูขวาบน ---
MENU_ROI_X_START = 0.70  
MENU_ROI_X_END = 0.99     
MENU_ROI_Y_START = 0.17   
MENU_ROI_Y_END = 0.40    

# --- Stage A: ระบบคัดกรองกล่องข้อความสีขาว (หามอนสเตอร์) ---
WHITE_LOWER = np.array([210, 210, 210])      # [📍 ปรับเพิ่ม] บีบช่วงสีขาวให้จับเฉพาะสีขาวสว่างจริงๆ
WHITE_UPPER = np.array([255, 255, 255])      

MERGE_KERNEL_SIZE = (9, 3)    
MERGE_ITERATIONS = 2
CANDIDATE_MIN_W, CANDIDATE_MAX_W = 15, 130   
CANDIDATE_MIN_H, CANDIDATE_MAX_H = 8, 35     
MIN_ASPECT_RATIO = 1.2
MAX_ASPECT_RATIO = 3.8                       

PLAYER_BOX_W = 55                         
PLAYER_BOX_H = 80                           
PLAYER_BOX_Y_OFFSET = 30             

# --- ระบบจำกัดขอบเขตสแกนปุ่มหนีด้านล่าง ---
ESCAPE_ROI_X = 585                           
ESCAPE_ROI_Y = 400                           
ESCAPE_ROI_W = 40                            
ESCAPE_ROI_H = 40                            
ESCAPE_MATCH_THRESHOLD = 0.40            
ESCAPE_MIN_RED_PIXELS = 100                  

ESCAPE_CLICK_DELAY = 0.25    

POST_BATTLE_MOUSE_DRAG_DY = 60 #ความแรงก้มหน้า 60 เล็ก 30 ใหญ่       
TOP_UI_EXCLUDE_RATIO = 0.25 # เพื่อไม่ให้สแกน UI ด้านบน (เช่น ชื่อมอนสเตอร์, แถบ HP) และป้องกันการสแกนผิดพลาด                  
PET_UI_IGNORE_X = 150                        
FRONT_CORRIDOR_HALF_W = 30 # [📍 ปรับแก้] ขยายความกว้างของกรอบสแกน
FRONT_CORRIDOR_HALF_H = 100 # [📍 เพิ่มใหม่] กำหนดความสูงของกรอบสแกน (ทำให้เป็นสี่เหลี่ยม) - ปรับค่านี้เพื่อเปลี่ยนความสูง


SUB_MATCH_THRESHOLD = 0.50  # [📍 ปรับเพิ่ม] บังคับว่าต้องเป็นอักษร Lv เท่านั้น
SUB_CROP_PADDING = 6 # [📍 ปรับเพิ่ม] ระยะขอบของพื้นที่ตัดอักษร

LOOP_DELAY = 0.1
LOOK_AROUND_KEY_PULSE = 0.08 # ปรับค่านี้เพื่อเปลี่ยนความเร็วในการหมุน (ค่ามาก = หมุนเร็วขึ้น)
JUMP_INTERVAL_SECONDS = 4.0
CHARGE_HOLD_SECONDS = 0.8  

VK_RIGHT_ARROW = 0x27
VK_O = 0x4F                                  
MOVE_KEYS = {"W": 0x57, "A": 0x41, "S": 0x53, "D": 0x44}
VK_SPACE = win32con.VK_SPACE
VK_CTRL = 0x11

TARGET_MACHINES = ["Evomain", "Evo1", "Evo2", "Evo3", "Evo4", "Evo5"]
gui_log_queue = queue.Queue()

def log_to_panel(msg: str):
    gui_log_queue.put(msg)
    print(msg)

# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def get_evo_index(name: str) -> int:
    name_lower = name.lower()
    if name_lower == "evomain": return 0
    if name_lower.startswith("evo"):
        try: return int(name_lower[3:])
        except ValueError: return -1
    return -1

def send_windows_notification(title: str, message: str):
    """ ส่งแจ้งเตือนไปยัง Windows """
    if PLYER_AVAILABLE:
        threading.Thread(target=lambda: notification.notify(
            title=title,
            message=message,
            app_name="Evo Macro Bot",
            timeout=5
        ), daemon=True).start()
    else:
        log_to_panel(f"🔔 [Plyer ไม่ได้ติดตั้ง] {title} - {message}")

# ============================================================================
# DATA TYPES & BACKGROUND INPUT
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
        if vk_code in self.EXTENDED_KEYS: lparam |= 1 << 24
        if key_up:
            lparam |= 1 << 30
            lparam |= 1 << 31
        return lparam

    def key_down(self, vk_code: int):
        win32api.PostMessage(self.hwnd, win32con.WM_KEYDOWN, vk_code, self._build_lparam(vk_code, key_up=False))

    def key_up(self, vk_code: int):
        win32api.PostMessage(self.hwnd, win32con.WM_KEYUP, vk_code, self._build_lparam(vk_code, key_up=True))

    def tap_key(self, vk_code: int, hold_seconds: float = 0.05):
        self.key_down(vk_code)
        time.sleep(hold_seconds)
        self.key_up(vk_code)

    def hold_keys(self, vk_codes: List[int], hold_seconds: float):
        for vk in vk_codes: self.key_down(vk)
        time.sleep(hold_seconds)
        for vk in vk_codes: self.key_up(vk)

    def click_mouse(self, parent_hwnd: int, x: int, y: int):
        try:
            screen_x, screen_y = win32gui.ClientToScreen(parent_hwnd, (x, y))
            cx, cy = win32gui.ScreenToClient(self.hwnd, (screen_x, screen_y))
            lparam = win32api.MAKELONG(cx, cy)
            win32api.PostMessage(self.hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lparam)
            time.sleep(0.05)
            win32api.PostMessage(self.hwnd, win32con.WM_LBUTTONUP, 0, lparam)
        except Exception: pass

    def drag_mouse_vertical(self, parent_hwnd: int, start_x: int, start_y: int, dy: int):
        try:
            screen_x, screen_y = win32gui.ClientToScreen(parent_hwnd, (start_x, start_y))
            cx, cy = win32gui.ScreenToClient(self.hwnd, (screen_x, screen_y))
            lparam_start = win32api.MAKELONG(cx, cy)
            win32api.PostMessage(self.hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lparam_start)
            time.sleep(0.02)
            
            for i in range(1, 6):
                lparam_move = win32api.MAKELONG(cx, cy + int(dy * (i / 5)))
                win32api.PostMessage(self.hwnd, win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON, lparam_move)
                time.sleep(0.01)
                
            win32api.PostMessage(self.hwnd, win32con.WM_LBUTTONUP, 0, win32api.MAKELONG(cx, cy + dy))
        except Exception: pass

    def release_all_movement(self):
        for vk in MOVE_KEYS.values(): self.key_up(vk)
        self.key_up(VK_RIGHT_ARROW)
        self.key_up(VK_SPACE)
        self.key_up(VK_CTRL)

# ============================================================================
# COMPUTER VISION HELPERS
# ============================================================================

def is_menu_visible(frame_gray: np.ndarray, menu_template: np.ndarray, shop_template: np.ndarray, debug_frame=None) -> tuple:
    """ [📍 อัปเกรดระบบ Edge Detection] ตรวจจับเมนูด้วยเส้นขอบ ตัดปัญหาพื้นหลังสว่าง/มืด """
    if menu_template is None: return False, 0.0
    h, w = frame_gray.shape[:2]
    
    x0, y0 = int(w * MENU_ROI_X_START), int(h * MENU_ROI_Y_START)
    x1, y1 = int(w * MENU_ROI_X_END), int(h * MENU_ROI_Y_END)
    crop_gray = frame_gray[y0:y1, x0:x1]
    if crop_gray.size == 0: return False, 0.0

    # แปลงภาพหน้าจอและ Template ให้กลายเป็น "เส้นขอบ" (Canny Edges)
    edges_crop = cv2.Canny(crop_gray, 50, 150)
    edges_menu = cv2.Canny(menu_template, 50, 150)

    # [Layer 1] ตรวจจับแผงเมนูใหญ่จากเส้นขอบ
    res_menu = cv2.matchTemplate(edges_crop, edges_menu, cv2.TM_CCOEFF_NORMED)
    _, max_val_menu, _, max_loc_menu = cv2.minMaxLoc(res_menu)
    is_active = max_val_menu >= MENU_MATCH_THRESHOLD
    best_val = max_val_menu
    active_type = "MenuEdge"

    # [Layer 2] ถ้าแผงเมนูใหญ่หายไป ให้ควักไอคอนร้านค้ามาเช็คด้วยเส้นขอบซ้ำ!
    if not is_active and shop_template is not None:
        edges_shop = cv2.Canny(shop_template, 50, 150)
        res_shop = cv2.matchTemplate(edges_crop, edges_shop, cv2.TM_CCOEFF_NORMED)
        _, max_val_shop, _, max_loc_shop = cv2.minMaxLoc(res_shop)
        
        # ใช้ SHOP_MATCH_THRESHOLD ที่ตั้งไว้สำหรับไอคอนเล็ก
        if max_val_shop >= SHOP_MATCH_THRESHOLD:
            is_active = True
            best_val = max_val_shop
            active_type = "ShopEdge"
            max_loc_menu = max_loc_shop # ยืมพิกัดวาดกล่อง
            menu_template = shop_template
    
    if debug_frame is not None:
        cv2.rectangle(debug_frame, (x0, y0), (x1, y1), (255, 100, 0), 1)
        if is_active:
            tx, ty = x0 + max_loc_menu[0], y0 + max_loc_menu[1]
            box_color = (0, 255, 0) if active_type == "MenuEdge" else (255, 255, 0)
            cv2.rectangle(debug_frame, (tx, ty), (tx + menu_template.shape[1], ty + menu_template.shape[0]), box_color, 2)
            cv2.putText(debug_frame, f"{active_type}:{best_val:.2f}", (tx, ty - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.4, box_color, 1)

    return is_active, best_val

def check_escape_button(frame_bgr: np.ndarray, frame_gray: np.ndarray, battle_template: np.ndarray, debug_frame=None) -> bool:
    if battle_template is None: return False
    h, w = frame_gray.shape[:2]
    
    x0, y0 = max(0, min(ESCAPE_ROI_X, w - 1)), max(0, min(ESCAPE_ROI_Y, h - 1))
    x1, y1 = max(0, min(ESCAPE_ROI_X + ESCAPE_ROI_W, w)), max(0, min(ESCAPE_ROI_Y + ESCAPE_ROI_H, h))
    
    crop_gray = frame_gray[y0:y1, x0:x1]
    if crop_gray.size == 0: return False
        
    result = cv2.matchTemplate(crop_gray, battle_template, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, _ = cv2.minMaxLoc(result)
    is_image_matched = max_val >= ESCAPE_MATCH_THRESHOLD
    
    crop_bgr = frame_bgr[y0:y1, x0:x1]
    hsv = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([0, 70, 50]), np.array([10, 255, 255])) + cv2.inRange(hsv, np.array([165, 70, 50]), np.array([180, 255, 255]))
    
    red_pixels = int(cv2.countNonZero(mask))
    is_active = is_image_matched and (red_pixels >= ESCAPE_MIN_RED_PIXELS)
                
    if debug_frame is not None:
        color = (0, 0, 255) if is_active else (0, 255, 255) if (is_image_matched or (red_pixels >= ESCAPE_MIN_RED_PIXELS)) else (0, 165, 255)
        cv2.rectangle(debug_frame, (x0, y0), (x1, y1), color, 2)
        cv2.putText(debug_frame, f"Escape cf:{max_val:.2f} Red:{red_pixels}px", (x0, max(10, y0 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.35, color, 1)
                    
    return is_active

def find_text_candidates(frame_bgr: np.ndarray) -> List[Tuple[int, int, int, int]]:
    mask = cv2.inRange(frame_bgr, WHITE_LOWER, WHITE_UPPER)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, MERGE_KERNEL_SIZE)
    merged_mask = cv2.dilate(mask, kernel, iterations=MERGE_ITERATIONS)
    contours, _ = cv2.findContours(merged_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    candidates = []
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        if CANDIDATE_MIN_W <= w <= CANDIDATE_MAX_W and CANDIDATE_MIN_H <= h <= CANDIDATE_MAX_H:
            if MIN_ASPECT_RATIO <= (w / h) <= MAX_ASPECT_RATIO:
                candidates.append((x, y, w, h))
    return candidates

def is_in_exclusion_zone(box: Tuple[int, int, int, int], frame_width: int, frame_height: int) -> Optional[str]:
    x, y, w, h = box
    cx, cy = x + w // 2, y + h // 2
    scx, scy = frame_width // 2, frame_height // 2

    # [📍 ปรับแก้] ตรวจสอบทั้งแนวกว้างและแนวสูง เพื่อสร้างกรอบสี่เหลี่ยม
    if not (scx - FRONT_CORRIDOR_HALF_W <= cx <= scx + FRONT_CORRIDOR_HALF_W and
            scy - FRONT_CORRIDOR_HALF_H <= cy <= scy + FRONT_CORRIDOR_HALF_H):
        return "OUTSIDE_CORRIDOR"
    if x < PET_UI_IGNORE_X or y < int(frame_height * TOP_UI_EXCLUDE_RATIO): return "UI_ZONE"
    
    hw, hh = PLAYER_BOX_W // 2, PLAYER_BOX_H // 2
    acy = scy + PLAYER_BOX_Y_OFFSET
    if (scx - hw <= cx <= scx + hw) and (acy - hh <= cy <= acy + hh): return "CENTER_PLAYER_BOX"
    return None

def confirm_lv_text(frame_gray: np.ndarray, box: Tuple[int, int, int, int], lv_template: np.ndarray) -> float:
    x, y, w, h = box
    x0, y0 = max(0, x - SUB_CROP_PADDING), max(0, y - SUB_CROP_PADDING)
    crop = frame_gray[y0 : min(frame_gray.shape[0], y + h + SUB_CROP_PADDING), x0 : min(frame_gray.shape[1], x + w + SUB_CROP_PADDING)]
    if crop.size == 0: return 0.0

    tmpl_h, tmpl_w = lv_template.shape[:2]
    scale = h / tmpl_h
    new_w, new_h = max(1, int(tmpl_w * scale)), max(1, int(tmpl_h * scale))

    if new_h >= crop.shape[0] or new_w >= crop.shape[1]:
        scale = min((crop.shape[0] - 1) / tmpl_h, (crop.shape[1] - 1) / tmpl_w)
        if scale <= 0: return 0.0
        new_w, new_h = max(1, int(tmpl_w * scale)), max(1, int(tmpl_h * scale))

    template = cv2.resize(lv_template, (new_w, new_h), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    return float(cv2.matchTemplate(crop, template, cv2.TM_CCOEFF_NORMED).max())

def find_locked_target(frame_bgr: np.ndarray, frame_gray: np.ndarray, lv_template: np.ndarray, update_status_cb, debug_frame=None) -> Optional[MatchResult]:
    frame_h, frame_w = frame_gray.shape[:2]
    screen_center_x, screen_center_y = frame_w // 2, frame_h // 2
    hw, hh = PLAYER_BOX_W // 2, PLAYER_BOX_H // 2
    adjusted_center_y = screen_center_y + PLAYER_BOX_Y_OFFSET

    if debug_frame is not None:
        # [📍 ปรับแก้] วาดกรอบสี่เหลี่ยมสีฟ้าสำหรับ Debug Mode
        scan_x0, scan_y0 = screen_center_x - FRONT_CORRIDOR_HALF_W, screen_center_y - FRONT_CORRIDOR_HALF_H
        scan_x1, scan_y1 = screen_center_x + FRONT_CORRIDOR_HALF_W, screen_center_y + FRONT_CORRIDOR_HALF_H
        cv2.rectangle(debug_frame, (scan_x0, scan_y0), (scan_x1, scan_y1), (255, 255, 0), 1)
        cv2.line(debug_frame, (0, int(frame_h * TOP_UI_EXCLUDE_RATIO)), (frame_w, int(frame_h * TOP_UI_EXCLUDE_RATIO)), (0, 165, 255), 1)
        cv2.rectangle(debug_frame, (screen_center_x - hw, adjusted_center_y - hh), (screen_center_x + hw, adjusted_center_y + hh), (255, 0, 255), 2)

    best_match = None
    highest_conf_seen = 0.0

    for box in find_text_candidates(frame_bgr):
        if is_in_exclusion_zone(box, frame_w, frame_h) is not None: continue
        
        confidence = confirm_lv_text(frame_gray, box, lv_template)
        if confidence > highest_conf_seen: highest_conf_seen = confidence

        if debug_frame is not None:
            color = (0, 255, 0) if confidence >= SUB_MATCH_THRESHOLD else (0, 140, 255)
            x, y, w, h = box
            cv2.rectangle(debug_frame, (x, y), (x + w, y + h), color, 1)
            cv2.putText(debug_frame, f"cf:{confidence:.2f}", (x, max(10, y - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.35, color, 1)

        if confidence < SUB_MATCH_THRESHOLD: continue
        if best_match is None or confidence > best_match.confidence:
            best_match = MatchResult(found=True, center_x=box[0] + box[2]//2, center_y=box[1] + box[3]//2, confidence=confidence)

    if best_match: update_status_cb(f"🎯 ล็อกเป้า (cf:{best_match.confidence:.2f})")
    else: update_status_cb(f"🔍 สแกนหา (max:{highest_conf_seen:.2f})")

    return best_match

# ============================================================================
# MACRO THREAD INSTANCE
# ============================================================================

class MacroInstance:
    STATE_OVERWORLD = "OVERWORLD"
    STATE_BATTLE = "BATTLE"

    def __init__(self, parent_hwnd: int, input_hwnd: int, window_title: str, nick_name: str, lv_template: np.ndarray, battle_template: np.ndarray, menu_template: np.ndarray, shop_template: np.ndarray, update_status_cb):
        self.parent_hwnd, self.input_hwnd = parent_hwnd, input_hwnd
        self.nick_name = nick_name  
        self.lv_template = lv_template
        self.battle_template = battle_template
        self.menu_template = menu_template
        self.shop_template = shop_template # [📍 รับ Template ร้านค้า]
        self.update_status_cb = update_status_cb
        self.input = BackgroundInput(self.input_hwnd)
        self.state = self.STATE_OVERWORLD
        self.running = True
        self._last_jump_time = 0.0
        self._sct = mss.MSS()
        
        self.enable_notification = True
        self.enable_auto_escape = True

    def capture_frame(self) -> Optional[np.ndarray]:
        try:
            l, t, r, b = win32gui.GetWindowRect(self.parent_hwnd)
            w, h = r - l, b - t
            if w <= 0 or h <= 0: return None
            return cv2.cvtColor(np.array(self._sct.grab({"left": l, "top": t, "width": w, "height": h})), cv2.COLOR_BGRA2BGR)
        except Exception: return None

    def stop(self): self.running = False

    def run(self):
        log_to_panel(f"[{self.nick_name}] เริ่มทำงานเบื้องหลัง...")
        self.input.key_up(VK_CTRL)
        
        escape_missing_time = 0.0
        has_seen_escape_button = False  
        
        overworld_start_time = 0.0
        notified_this_session = False

        while self.running:
            frame_bgr = self.capture_frame()
            if frame_bgr is None:
                time.sleep(0.5)
                continue

            height, width = frame_bgr.shape[:2]
            debug_frame = frame_bgr.copy() if DEBUG_MODE else None
            frame_gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
            
            # [📍 ตรวจสอบเมนู 2 ชั้น]
            menu_active, menu_cf = is_menu_visible(frame_gray, self.menu_template, self.shop_template, debug_frame=debug_frame)

            if debug_frame is not None:
                cv2.putText(debug_frame, f"MenuUI cf:{menu_cf:.2f} Active:{menu_active}", (15, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (255, 255, 0), 1)
                cv2.putText(debug_frame, f"STATE: {self.state}", (15, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)

            # ====================================================
            # 🌲 STATE: OVERWORLD (โหมดหา Monster)
            # ====================================================
            if self.state == self.STATE_OVERWORLD:
                
                # [📍 ระบบจับเวลาแจ้งเตือน]
                if overworld_start_time == 0.0:
                    overworld_start_time = time.time()
                elif time.time() - overworld_start_time > 15.0 and self.enable_notification and not notified_this_session:
                    idx = get_evo_index(self.nick_name)
                    msg = f"จอที่ {idx} ({self.nick_name}) เกิดปัญหาขึ้น"
                    send_windows_notification("Evo Macro Alert", msg)
                    log_to_panel(f"🔔 [{self.nick_name}] ส่งแจ้งเตือนปัญหาหาเกิน 10 วินาที")
                    notified_this_session = True

                if not menu_active:
                    log_to_panel(f"[{self.nick_name}] ⚔️ แผงเมนูหายไป -> เข้าสู่โหมดต่อสู้")
                    self.input.release_all_movement()
                    self.state = self.STATE_BATTLE
                    escape_missing_time = 0.0 
                    has_seen_escape_button = False  
                    overworld_start_time = 0.0
                    notified_this_session = False
                    continue

                target = find_locked_target(frame_bgr, frame_gray, self.lv_template, self.update_status_cb, debug_frame=debug_frame)
                if target is not None:
                    self.input.hold_keys([MOVE_KEYS["W"]], hold_seconds=CHARGE_HOLD_SECONDS)
                    if time.time() - self._last_jump_time >= JUMP_INTERVAL_SECONDS:
                        self._last_jump_time = time.time()
                else:
                    self.input.tap_key(VK_RIGHT_ARROW, hold_seconds=LOOK_AROUND_KEY_PULSE)

            # ====================================================
            # ⚔️ STATE: BATTLE (โหมดต่อสู้ / กดปุ่มหนี)
            # ====================================================
            elif self.state == self.STATE_BATTLE:
                self.update_status_cb("⚔️ โหมดต่อสู้")
                
                if menu_active:
                    log_to_panel(f"[{self.nick_name}] 🗺️ แผงเมนูกลับมาแล้ว -> จบศึก! ก้มหน้าจอ")
                    self.input.drag_mouse_vertical(self.parent_hwnd, width // 2, height // 2 - 40, POST_BATTLE_MOUSE_DRAG_DY)
                    self.state = self.STATE_OVERWORLD
                    overworld_start_time = 0.0
                    notified_this_session = False
                    continue

                escape_active = check_escape_button(frame_bgr, frame_gray, self.battle_template, debug_frame=debug_frame)

                if escape_active:
                    has_seen_escape_button = True  
                    escape_missing_time = 0.0
                    
                    if self.enable_auto_escape:
                        cx_click = ESCAPE_ROI_X + ESCAPE_ROI_W // 2
                        cy_click = ESCAPE_ROI_Y + ESCAPE_ROI_H // 2
                        self.input.click_mouse(self.parent_hwnd, cx_click, cy_click)
                        time.sleep(ESCAPE_CLICK_DELAY)
                    else:
                        self.update_status_cb("✋ เจอปุ่มแต่ปิดกดหนีไว้")
                else:
                    if has_seen_escape_button:
                        if escape_missing_time == 0.0:
                            escape_missing_time = time.time()
                        elif time.time() - escape_missing_time >= 3.0:
                            log_to_panel(f"[{self.nick_name}] 🗺️ ปุ่มหนีหายไปเกิน 2 วิ -> จบศึก! ก้มหน้าจอ")
                            self.input.drag_mouse_vertical(self.parent_hwnd, width // 2, height // 2 - 40, POST_BATTLE_MOUSE_DRAG_DY)
                            self.state = self.STATE_OVERWORLD
                            escape_missing_time = 0.0
                            has_seen_escape_button = False
                            overworld_start_time = 0.0
                            notified_this_session = False

            if DEBUG_MODE and debug_frame is not None:
                cv2.imshow(f"Visual Debug - {self.nick_name}", debug_frame)
                cv2.waitKey(1)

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
    # --- 🌸 พาเลตสีธีมชมพูพาสเทล ---
    COLOR_BG = "#fff0f5"          
    COLOR_PANEL = "#ffe4ec"       
    COLOR_ACCENT = "#ff8fab"      
    COLOR_ACCENT_DARK = "#e26d8d" 
    COLOR_TEXT = "#5a3d47"        
    COLOR_TEXT_SOFT = "#8a6572"
    COLOR_BORDER = "#ffc2d1"
    COLOR_LOG_BG = "#3a2b30"      
    COLOR_LOG_FG = "#ffd9e6"
    FONT_FAMILY = "Segoe UI"

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("🌸 Roblox Auto Macro Bot v10 — Ultimate Edition")
        self.root.geometry("860x700")
        self.root.minsize(760, 620)
        self.root.configure(bg=self.COLOR_BG)

        self.lv_template = cv2.imread(TEMPLATE_LV_PATH, cv2.IMREAD_GRAYSCALE)
        self.battle_template = cv2.imread(TEMPLATE_BATTLE_PATH, cv2.IMREAD_GRAYSCALE)
        self.menu_template = cv2.imread(TEMPLATE_MENU_PATH, cv2.IMREAD_GRAYSCALE)
        self.shop_template = cv2.imread(TEMPLATE_SHOP_PATH, cv2.IMREAD_GRAYSCALE) # [📍 โหลด Template ร้านค้า]
        
        self.active_bots = {}
        self.notify_vars = {}
        self.escape_vars = {}
        
        self.master_notify = True
        self.master_escape = True

        self._setup_style()
        self._create_widgets()
        self.root.after(100, self._poll_logs)

    def _setup_style(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")  
        except tk.TclError:
            pass

        base_font = (self.FONT_FAMILY, 10)
        bold_font = (self.FONT_FAMILY, 10, "bold")
        title_font = (self.FONT_FAMILY, 11, "bold")

        style.configure(".", background=self.COLOR_BG, foreground=self.COLOR_TEXT, font=base_font)

        style.configure("Pink.TLabelframe", background=self.COLOR_PANEL, borderwidth=2, relief="groove")
        style.configure("Pink.TLabelframe.Label", background=self.COLOR_PANEL, foreground=self.COLOR_ACCENT_DARK, font=title_font)
        style.configure("Pink.TFrame", background=self.COLOR_PANEL)
        style.configure("PinkRow.TFrame", background=self.COLOR_PANEL)
        style.configure("Pink.TLabel", background=self.COLOR_PANEL, foreground=self.COLOR_TEXT, font=base_font)
        style.configure("PinkStatus.TLabel", background=self.COLOR_PANEL, foreground=self.COLOR_TEXT_SOFT, font=base_font)
        style.configure("PinkName.TLabel", background=self.COLOR_PANEL, foreground=self.COLOR_TEXT, font=bold_font)

        style.configure(
            "Pink.TButton", background=self.COLOR_ACCENT, foreground="white", font=bold_font,
            borderwidth=0, focusthickness=0, padding=(10, 6),
        )
        style.map(
            "Pink.TButton",
            background=[("active", self.COLOR_ACCENT_DARK), ("pressed", self.COLOR_ACCENT_DARK)],
            foreground=[("disabled", "#f5d0da")],
        )

        style.configure(
            "PinkOutline.TButton", background=self.COLOR_PANEL, foreground=self.COLOR_ACCENT_DARK,
            font=bold_font, borderwidth=1, relief="solid", padding=(8, 5),
        )
        style.map("PinkOutline.TButton", background=[("active", self.COLOR_BORDER)])

        style.configure("Pink.TCheckbutton", background=self.COLOR_PANEL, foreground=self.COLOR_TEXT, font=base_font)
        style.map("Pink.TCheckbutton", background=[("active", self.COLOR_PANEL)])
        style.configure("Pink.TSeparator", background=self.COLOR_BORDER)

    def _create_widgets(self):
        top_frame = ttk.LabelFrame(self.root, text="  🌸 Master Control  ", padding=14, style="Pink.TLabelframe")
        top_frame.pack(fill="x", padx=16, pady=(14, 8), side="top")

        ttk.Button(top_frame, text="▶  START ALL", style="Pink.TButton", command=self._start_all_selected).pack(side="left", padx=5)
        ttk.Button(top_frame, text="🛑  STOP ALL", style="Pink.TButton", command=self._stop_all_active).pack(side="left", padx=5)

        ttk.Separator(top_frame, orient="vertical", style="Pink.TSeparator").pack(side="left", padx=14, fill="y")

        ttk.Button(top_frame, text="🔔 แจ้งเตือน (All)", style="PinkOutline.TButton", command=self._toggle_all_notify).pack(side="left", padx=5)
        ttk.Button(top_frame, text="🏃 กดหนี (All)", style="PinkOutline.TButton", command=self._toggle_all_escape).pack(side="left", padx=5)

        list_frame = ttk.LabelFrame(self.root, text="  🖥️ Emulator Instances  ", padding=12, style="Pink.TLabelframe")
        list_frame.pack(fill="both", expand=True, padx=16, pady=8)

        self.check_vars, self.status_labels, self.action_buttons = {}, {}, {}

        for i, name in enumerate(TARGET_MACHINES):
            card = tk.Frame(list_frame, bg=self.COLOR_PANEL, highlightbackground=self.COLOR_BORDER, highlightthickness=1, bd=0)
            card.pack(fill="x", pady=4, padx=2)
            row = ttk.Frame(card, padding=8, style="PinkRow.TFrame")
            row.pack(fill="x")

            v = tk.BooleanVar(value=True)
            self.check_vars[name] = v
            ttk.Checkbutton(row, variable=v, style="Pink.TCheckbutton").pack(side="left", padx=(2, 8))
            ttk.Label(row, text=f"{name}", width=9, style="PinkName.TLabel").pack(side="left")

            lbl_status = ttk.Label(row, text="⚪ Offline", width=22, style="PinkStatus.TLabel")
            lbl_status.pack(side="left", padx=10)
            self.status_labels[name] = lbl_status

            var_notify = tk.BooleanVar(value=True)
            self.notify_vars[name] = var_notify
            ttk.Checkbutton(row, text="🔔 แจ้งเตือน", variable=var_notify, style="Pink.TCheckbutton", command=lambda n=name: self._update_bot_flags(n)).pack(side="left", padx=10)

            var_escape = tk.BooleanVar(value=True)
            self.escape_vars[name] = var_escape
            ttk.Checkbutton(row, text="🏃 กดหนี", variable=var_escape, style="Pink.TCheckbutton", command=lambda n=name: self._update_bot_flags(n)).pack(side="left", padx=10)

            btn_start = ttk.Button(row, text="START", width=8, style="Pink.TButton", command=lambda n=name: self._toggle_single_bot(n))
            btn_start.pack(side="right", padx=4)
            self.action_buttons[name] = btn_start

        log_frame = ttk.LabelFrame(self.root, text="  📜 Console Log  ", padding=8, style="Pink.TLabelframe")
        log_frame.pack(fill="x", padx=16, pady=(8, 14), side="bottom")
        self.txt_log = scrolledtext.ScrolledText(
            log_frame, height=10, bg=self.COLOR_LOG_BG, fg=self.COLOR_LOG_FG,
            insertbackground=self.COLOR_LOG_FG, font=(self.FONT_FAMILY, 9),
            borderwidth=0, relief="flat",
        )
        self.txt_log.pack(fill="x", expand=True)

    def _update_bot_flags(self, name):
        if name in self.active_bots:
            self.active_bots[name].enable_notification = self.notify_vars[name].get()
            self.active_bots[name].enable_auto_escape = self.escape_vars[name].get()

    def _toggle_all_notify(self):
        self.master_notify = not self.master_notify
        for name in TARGET_MACHINES:
            self.notify_vars[name].set(self.master_notify)
            self._update_bot_flags(name)

    def _toggle_all_escape(self):
        self.master_escape = not self.master_escape
        for name in TARGET_MACHINES:
            self.escape_vars[name].set(self.master_escape)
            self._update_bot_flags(name)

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
            
            # [📍 ส่ง shop_template เข้าไปให้ MacroInstance]
            bot = MacroInstance(p_hwnd, i_hwnd, full_title, name, self.lv_template, self.battle_template, self.menu_template, self.shop_template, lambda t: self.root.after(0, lambda: self.status_labels[name].configure(text=t)))
            
            bot.enable_notification = self.notify_vars[name].get()
            bot.enable_auto_escape = self.escape_vars[name].get()
            
            self.active_bots[name] = bot
            threading.Thread(target=bot.run, daemon=True).start()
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