# -*- coding: utf-8 -*-
"""UI 冒烟：模拟演示模式喂示例帧，逐页截图到 docs/（全部为演示数据）。

截图走 Windows GDI+（ctypes），不依赖 Pillow；输出固定文件名：
ui_switch.png / ui_info.png / ui_live.png / ui_log.png / ui_conn.png，另附 ui_send.png。
"""
import ctypes
import os
import sys
import time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from can_host.app import App
from can_host import drivers

DOCS = os.path.join(ROOT, "docs")
os.makedirs(DOCS, exist_ok=True)

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
gdiplus = ctypes.windll.gdiplus


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_uint8 * 8)]


_PNG_ENCODER = _GUID(0x557CF401, 0x1A04, 0x11D3,
                     (ctypes.c_uint8 * 8)(0x9A, 0x73, 0x00, 0x00, 0xF8, 0x1E, 0xF3, 0x2E))


class _GdiplusInput(ctypes.Structure):
    _fields_ = [("GdiplusVersion", ctypes.c_uint32),
                ("DebugEventCallback", ctypes.c_void_p),
                ("SuppressBackgroundThread", ctypes.c_int),
                ("SuppressExternalCodecs", ctypes.c_int)]


_gp_token = ctypes.c_ulong(0)
gdiplus.GdiplusStartup(ctypes.byref(_gp_token),
                        ctypes.byref(_GdiplusInput(1, None, 0, 0)), None)


def _save_window_png(hwnd, path):
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w <= 0 or h <= 0:
        raise RuntimeError("窗口尺寸为 0，无法截图")
    hdc_screen = user32.GetDC(0)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
    gdi32.SelectObject(hdc_mem, hbmp)
    # PW_RENDERFULLCONTENT = 3：尽量完整抓出窗口内容
    ok = user32.PrintWindow(hwnd, hdc_mem, 3)
    if not ok:
        gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, rect.left, rect.top, 0x00CC0020)

    bitmap = ctypes.c_void_p()
    gdiplus.GdipCreateBitmapFromHBITMAP(hbmp, None, ctypes.byref(bitmap))
    gdiplus.GdipSaveImageToFile(bitmap, path, ctypes.byref(_PNG_ENCODER), None)
    gdiplus.GdipDisposeImage(bitmap)

    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(0, hdc_screen)


app = App()
app.deiconify()
app.lift()
app.update()

for f in drivers.demo_frames()[:60]:
    app.rx_queue.put(f)
for _ in range(40):
    app.update()
    time.sleep(0.02)

pages = [
    ("switch", "ui_switch.png"),
    ("info", "ui_info.png"),
    ("live", "ui_live.png"),
    ("log", "ui_log.png"),
    ("conn", "ui_conn.png"),
    ("send", "ui_send.png"),
]
for page, name in pages:
    app.select(page)
    app.update()
    time.sleep(0.3)
    app.update_idletasks()
    app.update()
    path = os.path.join(DOCS, name)
    _save_window_png(app.winfo_id(), path)
    print("  ✓", path)

app.destroy()
gdiplus.GdiplusShutdown(_gp_token)
print("UI 冒烟完成，截图目录：", DOCS)
