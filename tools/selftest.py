# -*- coding: utf-8 -*-
"""自检：演示协议解码回归 + 写帧组帧回环（FF 填充 / 开关置位）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from can_host import decoder, protocol, write
from can_host.decoder import Frame

p = protocol.Protocol.load()
print("协议：%d 报文 / %d 信号" % (p.stats()["messages"], p.stats()["signals"]))

# 1) 演示帧解码回归（全部为虚构演示数据）
checks = [
    (0x04FF2301, "30 3C 41 01 DA 04 21 00",
     {"电机转速": 2348.0, "电机温度": 25.0, "母线电压": 47.4, "相电流": 5.7}),
    (0x03FF2201, "56 01 E6 08 4D 47 00 80",
     {"SOC（剩余电量）": 86.0, "总电压": 48.6, "电流": 12.5}),
    (0x06FF2201, "00 F6 7F AC 04 EF 07 00",
     {"显示车速": 24.6, "小计里程 TRIP": 126.3}),
]
ok = True
for cid, hx, want in checks:
    d = decoder.decode(Frame(cid, bytes(int(x, 16) for x in hx.split())), p)
    for cn, val in want.items():
        f = next((x for x in d.fields if x.sig.cn == cn), None)
        if f is None:
            print("  ! 找不到字段", cn)
            ok = False
            continue
        if val is not None and abs((f.phys or 0) - val) > 1e-6:
            print("  ! %s 期望 %s 实际 %s" % (cn, val, f.phys))
            ok = False
        else:
            print("  ✓ %s = %s %s" % (cn, f.value_str, f.sig.unit))
print("解码回归：", "通过" if ok else "失败")

# 2) 写帧回环：每个写入报文的每个开关，写 1/0 后解码应还原，未改动字段应为无效（FF）
print("\n写帧回环：")
for m in p.messages_by("write"):
    for sig in m.signals:
        if sig.length > 2 or not sig.enum:
            continue
        for v in (1, 0):
            f = write.write_frame(m, {sig.name: v})
            d = decoder.decode(f, p)
            got = next((x for x in d.fields if x.sig.name == sig.name), None)
            if got is None or got.raw != v:
                print("  ! %s/%s=%d 回读 %s" % (m.cn, sig.cn, v, got.raw if got else None))
                ok = False
            others = [x for x in d.fields if x.sig.name != sig.name and not x.invalid
                      and x.sig.length <= 2]
            if others:
                print("  ! %s 未改动字段被写成有效值：%s" % (m.cn, [x.sig.cn for x in others]))
                ok = False
    values = {s.name: 1 for s in m.signals if s.length <= 2 and s.enum}
    if values:
        f = write.write_frame(m, values)
        print("  %-24s %s  %s" % (m.cn, m.id_write, f.data_str))

print("\n组帧示例（只拨巡航使能，其余 FF）：")
m = p.by_key("0x04", "0x1F", "0x20", "0x01")
f = write.write_frame(m, {"cruise_en": 1})
print(" ", f.id_str, f.data_str)

print("\n总判定：", "全部通过" if ok else "存在失败项")
