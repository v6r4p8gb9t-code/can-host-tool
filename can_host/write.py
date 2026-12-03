# -*- coding: utf-8 -*-
"""组帧：把「只改动的字段」写进一帧，其余位保留 0xFF（无效值）。

上位机组帧规则：
    开关：拨动即下发；选择项：选择即下发；数值：点「发送」下发；
    其余位自动填无效值（FF）。

0xFF 在协议里 = 无效设置 / 无效，控制器按「保持原值」处理，
所以只覆盖改动过的字段是安全的。
"""
from .decoder import Frame


def _mask(n):
    return (1 << n) - 1


def set_bits(buf, sig, value):
    """把 value(原始整数) 按位段写进 buf（bytearray）。"""
    length = sig.length
    value &= _mask(length)
    if sig.endian == "intel":
        pos = sig.start
        for i in range(length):
            byte = pos // 8
            bit = pos % 8
            if byte >= len(buf):
                break
            if (value >> i) & 1:
                buf[byte] |= (1 << bit)
            else:
                buf[byte] &= ~(1 << bit)
            pos += 1
        return

    # Motorola：起始位是 MSB 位号，向低位走，跨字节跳回上一行 bit7
    pos = sig.start
    for i in range(length):
        bitval = (value >> (length - 1 - i)) & 1
        byte = pos // 8
        bit = pos % 8
        if byte >= len(buf):
            break
        if bitval:
            buf[byte] |= (1 << bit)
        else:
            buf[byte] &= ~(1 << bit)
        pos = (byte + 1) * 8 + 7 if bit == 0 else pos - 1


def build_payload(msg, values, base=0xFF):
    """按报文所有信号生成 8 字节负载；values 里没有的信号保持 base。"""
    buf = bytearray([base] * 8)
    for sig in msg.signals:
        if sig.name in values:
            set_bits(buf, sig, int(values[sig.name]))
    return bytes(buf)


def to_raw(sig, physical):
    """物理值 → 原始值（物理 = 原始×系数 + 偏移）"""
    if sig.factor == 0:
        return 0
    return int(round((float(physical) - sig.offset) / sig.factor))


def to_phys(sig, raw):
    return raw * sig.factor + sig.offset


def frame_id(src, dst, ctrl, cmd, sub):
    return ((src & 0x1F) << 24) | ((dst & 0x1F) << 19) | ((ctrl & 0x7) << 16) | \
           ((cmd & 0xFF) << 8) | (sub & 0xFF)


def _target(msg):
    """写帧目标：优先报文里的 dst，否则用报文所属节点。"""
    dst = str(getattr(msg, "dst", "") or "")
    try:
        v = int(dst, 16)
    except ValueError:
        v = 0
    return v if 0 < v <= 0x1F else int(msg.node, 16)


def write_frame(msg, values, src=None):
    """点对点写帧：控制码 0。src 为空时用报文定义的发送节点。"""
    if src is None:
        src = int(getattr(msg, "src", "") or msg.node, 16)
    data = build_payload(msg, values)
    can_id = frame_id(src, _target(msg), 0, int(msg.cmd, 16), int(msg.sub, 16))
    return Frame(can_id, data, len(data), direction="TX")


def read_frame(msg, src=None):
    """点对点读帧：控制码 1，负载全 0。"""
    if src is None:
        src = int(getattr(msg, "src", "") or msg.node, 16)
    can_id = frame_id(src, _target(msg), 1, int(msg.cmd, 16), int(msg.sub, 16))
    return Frame(can_id, bytes(8), 8, direction="TX")
