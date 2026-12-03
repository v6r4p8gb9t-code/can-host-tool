# -*- coding: utf-8 -*-
"""解码核心：29 位 ID → 报文 → 逐位取信号 → 物理值 / 枚举解释。"""
import datetime


class Frame(object):
    """一帧原始数据（无论来自 CAN 盒子、回放文件还是模拟）。"""
    __slots__ = ("can_id", "data", "dlc", "ts", "direction", "channel", "ext", "remote")

    def __init__(self, can_id, data, dlc=None, ts=None, direction="RX", channel=0, ext=True, remote=False):
        self.can_id = can_id
        self.data = bytes(data)
        self.dlc = len(self.data) if dlc is None else dlc
        self.ts = ts if ts is not None else datetime.datetime.now()
        self.direction = direction
        self.channel = channel
        self.ext = ext
        self.remote = remote

    @property
    def id_str(self):
        return "0x%08X" % self.can_id if self.ext else "0x%03X" % self.can_id

    @property
    def data_str(self):
        return " ".join("%02X" % b for b in self.data)

    @property
    def time_str(self):
        if isinstance(self.ts, datetime.datetime):
            return self.ts.strftime("%H:%M:%S.%f")[:-3]
        try:
            t = float(self.ts)
        except (TypeError, ValueError):
            return "—"
        if t > 1e9:      # 秒级时间戳
            return datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S.%f")[:-3]
        return "%08.3f" % t

    def __repr__(self):
        return "<Frame %s [%d] %s>" % (self.id_str, self.dlc, self.data_str)


class Field(object):
    """一个信号的解码结果。"""
    __slots__ = ("sig", "raw", "phys", "text", "invalid", "note")

    def __init__(self, sig):
        self.sig = sig
        self.raw = None
        self.phys = None
        self.text = ""
        self.invalid = False
        self.note = ""

    @property
    def name(self):
        return self.sig.name

    @property
    def value_str(self):
        if self.invalid:
            return "无效"
        if self.sig.bitmap or self.sig.enum:
            return self.text if self.text else "—"
        if self.phys is None:
            return "—"
        raw = self.raw if self.raw is not None else 0
        # 字节型特殊信号：SN 是 ASCII，密钥按字节看十六进制
        if "ASCII" in (self.sig.cn or "") and 32 <= raw <= 126:
            return "%d ('%s')" % (raw, chr(raw))
        if self.sig.cn.startswith("密钥") and self.sig.length == 8:
            return "%d (0x%02X)" % (raw, raw)
        unit = self.sig.unit
        if unit:
            return "%.4g %s" % (self.phys, unit)
        if self.sig.factor == 1:
            return "%d" % int(self.phys)
        return "%.4g" % self.phys

    @property
    def raw_str(self):
        if self.raw is None:
            return ""
        if self.sig.length <= 8:
            return "%d (0x%X)" % (self.raw, self.raw)
        return "%d (0x%X)" % (self.raw, self.raw)


def _mask(n):
    return (1 << n) - 1 if n < 64 else 0xFFFFFFFFFFFFFFFF


def extract(data, start, length, signed=False, endian="motorola"):
    """按 DBC 位序取原始整数。

    * motorola（@0，演示协议全部是它）：起始位是信号的 MSB 位号，
      向低位走（bit7→bit0），跨字节后跳回下一字节 bit7。
    * intel（@1）：起始位是 LSB 位号，向高位走。
    """
    if length <= 0 or start < 0:
        return 0
    if endian == "intel":
        v = 0
        for i in range(length):
            pos = start + i
            byte = pos // 8
            if byte >= len(data):
                break
            if (data[byte] >> (pos % 8)) & 1:
                v |= (1 << i)
    else:
        v = 0
        pos = start
        for _i in range(length):
            byte = pos // 8
            if byte >= len(data):
                break
            v = (v << 1) | ((data[byte] >> (pos % 8)) & 1)
            pos = (byte + 1) * 8 + 7 if pos % 8 == 0 else pos - 1
    if signed and v & (1 << (length - 1)):
        v -= (1 << length)
    return v


class Decoded(object):
    """一帧的完整解码结果：哪些字段、值是多少、怎么解释。"""
    __slots__ = ("frame", "message", "src", "dst", "ctrl", "cmd", "sub", "match",
                 "fields", "summary", "unknown")

    def __init__(self, frame):
        self.frame = frame
        self.message = None
        self.src = self.dst = self.ctrl = self.cmd = self.sub = 0
        self.match = ""
        self.fields = []
        self.summary = ""
        self.unknown = False

    @property
    def node_name(self):
        return self.message.node_name if self.message else ""

    def field(self, name):
        for f in self.fields:
            if f.sig.name == name:
                return f
        return None


def _fmt_num(x):
    if x is None:
        return "—"
    if abs(x - int(x)) < 1e-9:
        return "%d" % int(x)
    return "%.3f" % x


def decode(frame, proto):
    d = Decoded(frame)
    msg, src, dst, ctrl, cmd, sub, match = proto.lookup(frame.can_id)
    d.message, d.src, d.dst, d.ctrl = msg, src, dst, ctrl
    d.cmd, d.sub, d.match = cmd, sub, match
    if msg is None:
        d.unknown = True
        d.summary = "%s 未在协议库中（cmd=0x%02X sub=0x%02X）" % (match, cmd, sub)
        return d

    data = frame.data
    for sig in msg.signals:
        if sig.reserved:
            continue
        f = Field(sig)
        raw = extract(data, sig.start, sig.length, sig.signed, sig.endian)
        f.raw = raw
        phys = raw * sig.factor + sig.offset
        f.phys = phys

        if sig.enum:
            key = str(raw)
            if key in sig.enum:
                f.text = sig.enum[key]
                if "无效" in f.text or "保留" in f.text or "无效设置" in f.text:
                    f.invalid = True
            elif raw == (1 << sig.length) - 1:
                f.text = "无效 / 保留值"
                f.invalid = True
            elif sig.length > 8 or sig.factor != 1:
                # 多字节数值挂了枚举表但没覆盖该值：按数值显示
                f.note = "枚举表未覆盖该值，按数值显示"
            else:
                f.text = "#%d（枚举未定义该值）" % raw
                if raw == _mask(sig.length):
                    f.invalid = True
        elif sig.bitmap:
            items = [t for b, t in sig.bitmap if (raw >> b) & 1]
            f.text = "、".join(items) if items else "均未置位"
        elif sig.length >= 4 and raw == _mask(sig.length):
            # 纯数值信号：全 1 = 无效（未上报 / 传感器未装时总线就是这么发的）
            f.invalid = True
            f.text = "无效（全 1）"

        # 偏移透明化：物理值已按系数/偏移算，同时保留原始值供核对
        if sig.offset:
            f.note = "按协议换算：原始 %d %s %+g = %.4g" % (
                raw, "×%g" % sig.factor if sig.factor != 1 else "",
                sig.offset, phys)
        d.fields.append(f)

    # 一行摘要：挑前 3 个有意义的字段
    parts = []
    for f in d.fields:
        if len(parts) >= 3:
            break
        if f.invalid or f.phys is None:
            continue
        parts.append("%s=%s" % (f.sig.label, f.value_str))
    d.summary = "  ".join(parts) if parts else "（无有效字段）"
    return d


def field_rows(decoded):
    """给表格用的行：(信号, 位段, 原始, 数值/解释, 单位, 备注)"""
    rows = []
    for f in decoded.fields:
        note = f.note
        if f.sig.kind:
            note = (note + "；" if note else "") + f.sig.kind
        rows.append((f.sig.label, f.sig.byte_span + " / bit" + f.sig.bit_span, f.raw_str,
                     f.value_str, f.sig.unit, note))
    return rows
