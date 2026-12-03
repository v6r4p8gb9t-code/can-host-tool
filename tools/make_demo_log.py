# -*- coding: utf-8 -*-
"""按演示协议重新生成示例日志 demo/示例日志_演示.csv（虚构演示数据）。"""
import datetime
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from can_host import decoder, drivers, logs, protocol

OUT = os.path.join(ROOT, "demo", "示例日志_演示.csv")

p = protocol.Protocol.load()
frames = drivers.demo_frames()

# 排好相对时间轴，便于回放
base = frames[0].ts
decoded = []
for f in frames:
    f.ts = base + frames.index(f) * 0.1
    decoded.append(decoder.decode(f, p))

os.makedirs(os.path.dirname(OUT), exist_ok=True)
logs.export_csv(OUT, decoded)
print("已生成 %d 帧 → %s" % (len(decoded), OUT))
