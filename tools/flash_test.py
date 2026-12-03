# -*- coding: utf-8 -*-
"""跳字自检：同一信号值变化 → 红字闪烁；3 秒后全部恢复原色。"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from can_host.app import App
from can_host import drivers

app = App()
app.update()

# 先喂一帧 MC 实时状态（母线电压 47.4 V）
base = next(f for f in drivers.demo_frames() if f.can_id == 0x04FF2301)
app.rx_queue.put(base)
for _ in range(20):
    app.update()
    time.sleep(0.02)

# 找承载母线电压的卡片标签
target = None
for (mkey, sname), widgets in app.value_widgets.items():
    if sname == "bus_voltage":
        target = widgets[0][0]
        break
print("1) 基线母线电压标签：", target.cget("text") if target else "未找到")

# 变一帧：母线电压高字节 +1（47.4 V → 73.0 V）
data = bytearray(base.data)
data[3] = min(0xFF, data[3] + 1)
f2 = type(base)(base.can_id, bytes(data), base.dlc, base.ts, base.direction)
app.rx_queue.put(f2)
for _ in range(20):
    app.update()
    time.sleep(0.02)
print("2) 变化后：", target.cget("text") if target else "—",
      " 闪烁任务数：", len(app._flash_jobs))
assert app._flash_jobs, "值变化后应进入红字闪烁"

# 等闪烁结束（3 秒跳字 + 余量）
for _ in range(40):
    app.update()
    time.sleep(0.1)
print("3) 3.6 秒后剩余闪烁任务：", len(app._flash_jobs))
assert not app._flash_jobs, "闪烁结束后应全部恢复原色"

app.destroy()
print("跳字自检通过")
