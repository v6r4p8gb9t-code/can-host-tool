# -*- coding: utf-8 -*-
"""演示密钥自检：广播帧 0x0EFF2203、清零帧 0x0EFF2201，7 字节演示密钥。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from can_host import app as appmod
from can_host.app import App

app = App()
app.update()
# 自动确认弹窗，避免自检被模态框挡住
appmod.messagebox.askyesno = lambda *a, **k: True

DEMOKEY = [0x44, 0x45, 0x4D, 0x4F, 0x4B, 0x45, 0x59]   # ASCII "DEMOKEY"
for v, b in zip(app.key_vars, DEMOKEY):
    v.set("%02X" % b)

app.send_key_broadcast()
app.send_key_clear()
app.update()

tx = [d.frame for d in app.decoded_log if d.frame.direction == "TX"]
print("TX 帧：", [(f.id_str, f.data_str) for f in tx])
assert len(tx) >= 2, "应至少有广播与清零两帧"
assert tx[-2].can_id == 0x0EFF2203, "广播帧 ID 应为 0x0EFF2203"
assert tx[-1].can_id == 0x0EFF2201, "清零帧 ID 应为 0x0EFF2201"
assert list(tx[-2].data[1:]) == DEMOKEY, "广播帧应携带 7 字节演示密钥"
assert list(tx[-1].data) == [0] * 8, "清零帧数据应全 00"
print("密钥卡显示：", app.lbl_key_tx.cget("text"))
app.destroy()
print("演示密钥自检通过")
