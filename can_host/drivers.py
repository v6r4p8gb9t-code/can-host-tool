# -*- coding: utf-8 -*-
"""CAN 盒子驱动。

只依赖 ctypes，不需要装第三方 CAN 库。支持两类常见 USB-CAN 盒子：
  1) ZLGCan.dll    —— USBCAN-E-U / 2E-U / 4E-U / 200U / CANFD 系列
  2) ControlCAN.dll —— USBCAN-I / USBCAN-II（老 VCI 接口）

没有盒子时可以先用「模拟回放」模式验证界面与解码。
"""
import ctypes
import os
import threading
import time

from .decoder import Frame

# ---------------------------------------------------------------------------
# 波特率 -> (timing0, timing1)   常见 CAN 控制器标准表
# ---------------------------------------------------------------------------
BAUD_TIMING = {
    100000: (0x04, 0x1C),
    125000: (0x03, 0x1C),
    250000: (0x01, 0x1C),
    500000: (0x00, 0x1C),
    1000000: (0x00, 0x14),
    800000: (0x00, 0x16),
}

ZLG_DEV_TYPES = [
    ("USBCAN-II / CANalyst-II (类型4)", 4),
    ("USBCAN-I (类型3)", 3),
    ("USBCAN-E-U (类型5)", 5),
    ("USBCAN-2E-U (类型21)", 21),
    ("USBCAN-4E-U (类型33)", 33),
    ("USBCANFD-200U (类型41)", 41),
    ("USBCANFD-400U (类型42)", 42),
    ("USBCANFD-100U (类型40)", 40),
]

VCI_DEV_TYPES = [
    ("CANalyst-II 至尊版 / USBCAN-II (类型4)", 4),
    ("USBCAN-2A / 2C (类型4)", 4),
    ("USBCAN-I (类型3)", 3),
    ("USBCAN-E-U (类型20)", 20),
    ("USBCAN-2E-U (类型21)", 21),
]

SEARCH_DIRS = [
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dll"),
    r"C:\Program Files (x86)\ZLG",
    r"C:\Program Files\ZLG",
    r"C:\Program Files (x86)\USB_CAN TOOL",
    r"C:\Program Files\USB_CAN TOOL",
    r"C:\Program Files (x86)\CANTest",
    r"C:\Program Files\CANTest",
    r"C:\Windows\System32",
    r"C:\Windows\SysWOW64",
]


def py_bits():
    """当前解释器位宽：32 / 64。"""
    import struct
    return struct.calcsize("P") * 8


def dll_bits(path):
    """读 PE 头判断 DLL 位宽，返回 32 / 64 / None。"""
    try:
        with open(path, "rb") as f:
            head = f.read(0x40)
            if len(head) < 0x40:
                return None
            pe = int.from_bytes(head[0x3C:0x40], "little")
            f.seek(pe + 4)
            machine = int.from_bytes(f.read(2), "little")
    except Exception:
        return None
    if machine == 0x8664:
        return 64
    if machine == 0x014C:
        return 32
    return None


def compat_text(dll_path):
    """给界面看的位宽兼容性一句话。"""
    b = dll_bits(dll_path)
    p = py_bits()
    if b is None:
        return "DLL 位宽未知 · Python %d 位" % p
    if b == p:
        return "DLL %d 位 · Python %d 位 ✓ 兼容" % (b, p)
    return "DLL %d 位 · Python %d 位 ✗ 不兼容（WinError 193）" % (b, p)


def load_win_dll(path):
    """加载 DLL；位宽不匹配时给出能看懂的话（原始 WinError 193 没人看得懂）。"""
    try:
        return ctypes.WinDLL(path)
    except OSError as e:
        b, p = dll_bits(path), py_bits()
        msg = str(e)
        if getattr(e, "winerror", None) == 193 or "不是有效的 Win32" in msg:
            hint = "%s 是 %s 位 DLL，当前 Python 是 %s 位 —— Windows 不允许跨位宽加载。" % (
                os.path.basename(path), b or "?", p)
            if b == 32 and p == 64:
                hint += ("\n解决：① 装 32 位 Python 跑本程序（run.bat 会自动优先用它）；"
                         "② 或使用 64 位版本的 ControlCAN.dll。")
            raise BackendError(hint)
        raise BackendError("加载 %s 失败：%s" % (path, msg))


def find_dll(name):
    """在常见目录里找 DLL，找到返回绝对路径；再退一步扫桌面 / 文档 / 下载（找配套开发包）。"""
    for d in SEARCH_DIRS:
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    base = os.path.dirname(SEARCH_DIRS[0])
    for root, _dirs, files in os.walk(base):
        if name.lower() in [f.lower() for f in files]:
            return os.path.join(root, name)
    lower = name.lower()
    for home in ("Desktop", "Documents", "Downloads"):
        top = os.path.join(os.path.expanduser("~"), home)
        if not os.path.isdir(top):
            continue
        for root, dirs, files in os.walk(top):
            depth = root[len(top):].count(os.sep)
            if depth >= 6:          # 开发包常埋在多层目录下
                dirs[:] = []
            if lower in [f.lower() for f in files]:
                return os.path.join(root, name)
    return None


class BackendError(Exception):
    pass


# ---------------------------------------------------------------------------
# ZLGCan.dll
# ---------------------------------------------------------------------------
class ZCAN_INIT(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("acc_code", ctypes.c_uint32), ("acc_mask", ctypes.c_uint32),
                ("reserved", ctypes.c_uint32), ("filter", ctypes.c_uint8),
                ("timing0", ctypes.c_uint8), ("timing1", ctypes.c_uint8), ("mode", ctypes.c_uint8)]


RECV_FRAME_SIZE = 96          # 每条接收记录留够 ZCAN_ReceiveData(CAN/CANFD union) 的空间


class ZlgZcanBackend(object):
    name = "ZLGCan.dll"
    supports_send = True

    def __init__(self, dll_path, dev_type, dev_index, channel, baud):
        self.dll_path = dll_path
        self.dev_type = dev_type
        self.dev_index = dev_index
        self.channel = channel
        self.baud = baud
        self.dll = load_win_dll(dll_path)
        self.dev_handle = 0
        self.ch_handle = 0
        self._setup_api()

    def _setup_api(self):
        d = self.dll
        d.ZCAN_OpenDevice.restype = ctypes.c_uint64
        d.ZCAN_OpenDevice.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
        d.ZCAN_CloseDevice.argtypes = [ctypes.c_uint64]
        d.ZCAN_InitCAN.restype = ctypes.c_uint64
        d.ZCAN_InitCAN.argtypes = [ctypes.c_uint64, ctypes.c_uint32, ctypes.POINTER(ZCAN_INIT)]
        d.ZCAN_StartCAN.restype = ctypes.c_uint32
        d.ZCAN_StartCAN.argtypes = [ctypes.c_uint64]
        d.ZCAN_ResetCAN.restype = ctypes.c_uint32
        d.ZCAN_ResetCAN.argtypes = [ctypes.c_uint64]
        d.ZCAN_Receive.restype = ctypes.c_uint32
        d.ZCAN_Receive.argtypes = [ctypes.c_uint64, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_int]
        d.ZCAN_Transmit.restype = ctypes.c_uint32
        d.ZCAN_Transmit.argtypes = [ctypes.c_uint64, ctypes.c_char_p, ctypes.c_uint32]

    def open(self):
        self.dev_handle = self.dll.ZCAN_OpenDevice(self.dev_type, self.dev_index, 0)
        if not self.dev_handle:
            raise BackendError("打开设备失败：dev_type=%d index=%d\n"
                               "检查：盒子是否插好、驱动是否装、DLL 是否与之配套（USBCAN 用 ControlCAN.dll）"
                               % (self.dev_type, self.dev_index))
        cfg = ZCAN_INIT(0, 0xFFFFFFFF, 0, 1, BAUD_TIMING[self.baud][0], BAUD_TIMING[self.baud][1], 0)
        self.ch_handle = self.dll.ZCAN_InitCAN(self.dev_handle, self.channel, ctypes.byref(cfg))
        if not self.ch_handle:
            raise BackendError("初始化通道 %d 失败（波特率 %d）" % (self.channel, self.baud))
        if not self.dll.ZCAN_StartCAN(self.ch_handle):
            raise BackendError("启动通道失败")
        return True

    def read(self, timeout_ms=50, max_frames=200):
        buf = ctypes.create_string_buffer(RECV_FRAME_SIZE * max_frames)
        n = self.dll.ZCAN_Receive(self.ch_handle, buf, max_frames, timeout_ms)
        frames = []
        raw = buf.raw
        for i in range(n):
            base = raw[i * RECV_FRAME_SIZE:(i + 1) * RECV_FRAME_SIZE]
            can_id = int.from_bytes(base[0:4], "little")
            dlc = base[4]
            tx = bool(can_id & 0x80000000)
            can_id &= 0x1FFFFFFF
            data = base[8:8 + min(dlc, 8)]
            frames.append(Frame(can_id, data, dlc, time.time(), "TX" if tx else "RX", self.channel,
                                ext=True))
        return frames

    def send(self, can_id, data):
        payload = bytearray(RECV_FRAME_SIZE)
        payload[0:4] = int(can_id).to_bytes(4, "little")
        payload[4] = len(data)
        payload[5] = 0          # 0=数据帧
        payload[8:8 + len(data)] = bytes(data)
        buf = ctypes.create_string_buffer(bytes(payload), RECV_FRAME_SIZE)
        n = self.dll.ZCAN_Transmit(self.ch_handle, buf, 1)
        if n != 1:
            raise BackendError("发送失败（返回值 %d）" % n)

    def close(self):
        try:
            if self.ch_handle:
                self.dll.ZCAN_ResetCAN(self.ch_handle)
            if self.dev_handle:
                self.dll.ZCAN_CloseDevice(self.dev_handle)
        except Exception:
            pass
        self.ch_handle = 0
        self.dev_handle = 0


# ---------------------------------------------------------------------------
# ControlCAN.dll（老 VCI 接口）
# ---------------------------------------------------------------------------
class VCI_INIT_CONFIG(ctypes.Structure):
    _fields_ = [("AccCode", ctypes.c_uint32), ("AccMask", ctypes.c_uint32),
                ("Reserved", ctypes.c_uint32), ("Filter", ctypes.c_uint8),
                ("Timing0", ctypes.c_uint8), ("Timing1", ctypes.c_uint8), ("Mode", ctypes.c_uint8)]


class VCI_CAN_OBJ(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("ID", ctypes.c_uint32), ("TimeStamp", ctypes.c_uint32),
                ("TimeFlag", ctypes.c_uint8), ("SendType", ctypes.c_uint8),
                ("RemoteFlag", ctypes.c_uint8), ("ExternFlag", ctypes.c_uint8),
                ("DataLen", ctypes.c_uint8), ("Data", ctypes.c_uint8 * 8),
                ("Reserved", ctypes.c_uint8 * 3)]


class ZlgVciBackend(object):
    name = "ControlCAN.dll"
    supports_send = True

    def __init__(self, dll_path, dev_type, dev_index, channel, baud):
        self.dll_path = dll_path
        self.dev_type = dev_type
        self.dev_index = dev_index
        self.channel = channel
        self.baud = baud
        self.dll = load_win_dll(dll_path)
        self.opened = False

    def open(self):
        d = self.dll
        if not d.VCI_OpenDevice(self.dev_type, self.dev_index, 0):
            raise BackendError("VCI_OpenDevice 失败：类型=%d 索引=%d\n"
                               "① CANalyst-II / USBCAN-2A / 2C 的设备类型必须是 4；\n"
                               "② 官方 USB_CAN TOOL / CANTest 是否还开着（它占着设备，先关掉）；\n"
                               "③ 盒子是否插好、驱动是否装（设备管理器里应出现 WinUSB Device）。"
                               % (self.dev_type, self.dev_index))
        cfg = VCI_INIT_CONFIG(0, 0xFFFFFFFF, 0, 0, BAUD_TIMING[self.baud][0], BAUD_TIMING[self.baud][1], 0)
        if not d.VCI_InitCAN(self.dev_type, self.dev_index, self.channel, ctypes.byref(cfg)):
            raise BackendError("VCI_InitCAN 失败（通道 %d）" % self.channel)
        if not d.VCI_StartCAN(self.dev_type, self.dev_index, self.channel):
            raise BackendError("VCI_StartCAN 失败")
        self.opened = True
        return True

    def read(self, timeout_ms=50, max_frames=200):
        arr = (VCI_CAN_OBJ * max_frames)()
        n = self.dll.VCI_Receive(self.dev_type, self.dev_index, self.channel, arr, max_frames, timeout_ms)
        frames = []
        if n <= 0:
            return frames
        for i in range(n):
            o = arr[i]
            ext = bool(o.ExternFlag)
            frames.append(Frame(o.ID, bytes(bytearray(o.Data[:min(o.DataLen, 8)])), o.DataLen,
                                time.time(), "TX" if o.SendType else "RX", self.channel, ext))
        return frames

    def send(self, can_id, data):
        arr = (VCI_CAN_OBJ * 1)()
        o = arr[0]
        o.ID = can_id
        o.ExternFlag = 1
        o.RemoteFlag = 0
        o.SendType = 0
        o.DataLen = len(data)
        for i, b in enumerate(data[:8]):
            o.Data[i] = b
        if not self.dll.VCI_Transmit(self.dev_type, self.dev_index, self.channel, arr, 1):
            raise BackendError("VCI_Transmit 失败")

    def close(self):
        try:
            if self.opened:
                self.dll.VCI_CloseDevice(self.dev_type, self.dev_index)
        except Exception:
            pass
        self.opened = False


# ---------------------------------------------------------------------------
# 模拟 / 回放（无硬件也能跑通界面与解码）
# ---------------------------------------------------------------------------
class ReplayBackend(object):
    """把一组帧按原始时间间隔“演播”出来；也可循环播。"""
    name = "模拟/回放"
    supports_send = False

    def __init__(self, frames, speed=1.0, loop=True):
        self.frames = frames
        self.speed = max(0.1, speed)
        self.loop = loop

    def open(self):
        return True

    def close(self):
        pass

    def _stamps(self):
        t0 = None
        for f in self.frames:
            ts = f.ts if isinstance(f.ts, (int, float)) else 0
            if t0 is None:
                t0 = ts
            yield max(0.0, (ts - t0) / self.speed)

    def read(self, timeout_ms=50, max_frames=200):
        # 由上层按 10Hz 轮询调用：每次最多吐一批，间隔由调用方控制
        return []


# 演示帧（全部为虚构演示数据，不对应任何真实产品）。
# 每组含 A/B 两个变体，循环播放时数值小幅漂移，用于展示红字跳动。
DEMO_FRAMES_A = [
    (0x00020101, "01 04 00 FF FF FF FF FF"),   # 版本号应答 v1.4.0
    (0x00020102, "44 45 4D 4F 30 30 30 31"),   # SN：DEMO0001
    (0x04FF2301, "30 3C 41 01 DA 04 21 00"),   # MC 实时状态
    (0x03FF2201, "56 01 E6 08 4D 47 00 80"),   # BMS 电池信息
    (0x03FF2301, "0E 42 0D FC 02 00 00 00"),   # BMS 单体数据
    (0x06FF2201, "00 F6 7F AC 04 EF 07 00"),   # HMI 显示状态
    (0x08FF2201, "84 02 00 00 00 00 00 00"),   # BCM 灯控状态
    (0x08472001, "80 00 00 00 00 00 00 00"),   # BCM 设置回读
]

DEMO_FRAMES_B = [
    (0x00020101, "01 04 01 FF FF FF FF FF"),
    (0x00020102, "44 45 4D 4F 30 30 30 31"),
    (0x04FF2301, "31 10 43 01 E4 04 3A 00"),
    (0x03FF2201, "55 01 E8 08 55 48 00 80"),
    (0x03FF2301, "0E 58 0D F8 02 00 00 00"),
    (0x06FF2201, "01 19 7F AE 05 01 07 00"),
    (0x08FF2201, "84 02 18 00 00 00 00 00"),
    (0x08472001, "82 00 00 00 00 00 00 00"),
]


def demo_frames():
    """无硬件时演示用：A/B 两组变体交替，按 200ms 间隔排好时间轴。"""
    out = []
    t = time.time()
    base = DEMO_FRAMES_A + DEMO_FRAMES_B
    for i in range(len(base) * 4):
        can_id, hexstr = base[i % len(base)]
        data = bytes(int(x, 16) for x in hexstr.split())
        out.append(Frame(can_id, data, len(data), t + i * 0.2, "RX"))
    return out


def open_backend(kind, dll_path=None, dev_type=3, dev_index=0, channel=0, baud=500000):
    """kind: 'zcan' | 'vci' | 'demo'"""
    if kind == "demo":
        return ReplayBackend(demo_frames())
    if kind == "zcan":
        path = dll_path or find_dll("zlgcan.dll")
        if not path:
            raise BackendError("找不到 zlgcan.dll。请把 DLL 放到程序目录或选择「浏览 DLL」。")
        return ZlgZcanBackend(path, dev_type, dev_index, channel, baud)
    if kind == "vci":
        path = dll_path or find_dll("ControlCAN.dll")
        if not path:
            raise BackendError("找不到 ControlCAN.dll。请把 DLL 放到程序目录或选择「浏览 DLL」。")
        return ZlgVciBackend(path, dev_type, dev_index, channel, baud)
    raise BackendError("未知驱动类型 %r" % kind)


class Receiver(threading.Thread):
    """后台收帧线程：不停 read()，把帧丢进 queue，UI 线程只负责取。"""

    def __init__(self, backend, queue, on_error=None, poll_ms=15):
        threading.Thread.__init__(self, daemon=True)
        self.backend = backend
        self.queue = queue
        self.on_error = on_error
        self.poll_ms = poll_ms
        self._stop = threading.Event()

    def run(self):
        while not self._stop.is_set():
            try:
                frames = self.backend.read(timeout_ms=self.poll_ms)
                for f in frames:
                    self.queue.put(f)
            except Exception as e:              # 硬件被拔掉时不要让线程炸掉
                if self.on_error:
                    self.on_error(e)
                time.sleep(0.5)

    def stop(self):
        self._stop.set()


class ReplayPlayer(threading.Thread):
    """回放线程：按帧时间戳 sleep 后入队，可循环。"""

    def __init__(self, frames, queue, speed=1.0, loop=True, on_error=None):
        threading.Thread.__init__(self, daemon=True)
        self.frames = frames
        self.queue = queue
        self.speed = max(0.1, float(speed))
        self.loop = loop
        self.on_error = on_error
        self._stop = threading.Event()

    def run(self):
        try:
            while not self._stop.is_set():
                t0 = None
                base = time.time()
                for f in self.frames:
                    if self._stop.is_set():
                        return
                    ts = f.ts if isinstance(f.ts, (float, int)) else 0.0
                    if t0 is None:
                        t0 = ts
                    delay = (ts - t0) / self.speed
                    now = time.time() - base
                    if delay > now:
                        time.sleep(min(delay - now, 0.5))
                    self.queue.put(f)
                if not self.loop:
                    return
        except Exception as e:
            if self.on_error:
                self.on_error(e)

    def stop(self):
        self._stop.set()
