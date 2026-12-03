# -*- coding: utf-8 -*-
"""功能自检：勾选 → 组帧 → 日志；数值下发；读取请求；节点筛选；字段解释窗口。"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from can_host.app import App
from can_host import drivers, write

app = App()
app.update()
for f in drivers.demo_frames()[:40]:
    app.rx_queue.put(f)
for _ in range(30):
    app.update()
    time.sleep(0.02)

mc_set = app.proto.by_key("0x04", "0x1F", "0x20", "0x01")
sig_cruise = mc_set.signal("cruise_en")
key = (mc_set.key, sig_cruise.name)
print("1) 勾选巡航使能（模拟模式，未接盒子）")
app.switch_vars[key].set(True)
app.toggle(mc_set, sig_cruise)
app.update()
print("   下发栏：", app.lbl_tx.cget("text"))
print("   状态：", app.lbl_status.cget("text"))

print("2) 数值下发：限速值原始 = 30")
sig_limit = mc_set.signal("speed_limit")
print("   组帧：", write.write_frame(mc_set, {sig_limit.name: 30}).data_str)

print("3) 读取请求 ID：", app.proto.by_key("0x04", "0x20", "0x01").id_write)
app.read_all_config()
app.update()
print("   读取状态：", app.lbl_status.cget("text"))

print("4) 节点筛选：只看实时页")
app.select("live")
app.update()
print("   卡片数：", len(app.live_cards))

print("5) 字段解释窗口")
target = None
for d in app.decoded_log:
    if d.message and d.message.sub == "0x01" and d.message.node == "0x04" and d.message.cmd == "0x23":
        target = d
if target:
    app._show_detail_window(target)
    app.update()
    print("   已打开窗口，字段数：", len(target.fields))
    for w in app.winfo_children():
        if w.winfo_class() == "Toplevel":
            w.destroy()

print("6) 日志帧数：", len(app.decoded_log), " TX 行：",
      len([d for d in app.decoded_log if d.frame.direction == "TX"]))
app.destroy()
print("功能自检完成")
