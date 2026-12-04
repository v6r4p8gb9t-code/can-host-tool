# -*- coding: utf-8 -*-
"""CAN Host · 演示总线 —— Claude 风格界面，JSON 协议表驱动。

页面：连接 / 功能开关 / 系统信息 / 实时数据 / 报文日志 / 手工发送 / OTA
交互规则：
    功能开关 —— 方框勾选，勾选即下发
    选择项   —— 选择即下发（下拉框直接下发，另有确认按钮）
    数值项   —— 点「发送」下发
    未涉及的位自动填 FF（无效值），控制器按“保持原值”处理
"""
import ctypes
import datetime
import os
import queue
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import decoder, drivers, logs, protocol, write

# ------------------------------------------------------------------ 配色（Claude 官网）
BG = "#F7F6F2"          # 页面底色（奶油白）
SIDE = "#F0EEE6"        # 侧边栏
CARD = "#FFFFFF"        # 卡片
LINE = "#E6E2D6"        # 细边
TEXT = "#141413"        # 正文近黑
MUTED = "#78766C"       # 次级文字
FAINT = "#A5A29A"
ACCENT = "#D97757"      # Claude 橙
ACCENT_D = "#BC5B3D"
GOOD = "#3B6E4F"
BAD = "#B23B2E"
WARN = "#A8792A"
ROW_HL = "#F5F3EC"

SERIF = ("Georgia", 21)
SERIF_S = ("Georgia", 14)
UI = ("Microsoft YaHei UI", 9)
UI_S = ("Microsoft YaHei UI", 8)
UI_B = ("Microsoft YaHei UI", 9, "bold")
UI_L = ("Microsoft YaHei UI", 11, "bold")
MONO = ("Consolas", 9)
NUM = ("Georgia", 19)


def _dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


# ------------------------------------------------------------------ 基础控件
class NavItem(tk.Frame):
    """侧边栏导航项：左侧细竖条 + 文字。"""

    def __init__(self, master, text, on_click, key):
        tk.Frame.__init__(self, master, bg=SIDE, cursor="hand2")
        self.key = key
        self._on_click = on_click
        self.bar = tk.Frame(self, bg=SIDE, width=2)
        self.bar.pack(side="left", fill="y", padx=(0, 0))
        self.lbl = tk.Label(self, text=text, bg=SIDE, fg=MUTED, font=UI,
                            anchor="w", padx=14, pady=8)
        self.lbl.pack(side="left", fill="both", expand=True)
        for w in (self, self.lbl):
            w.bind("<Button-1>", self._click)
            w.bind("<Enter>", self._enter)
            w.bind("<Leave>", self._leave)

    def _click(self, _e=None):
        self._on_click(self.key)

    def _enter(self, _e=None):
        if not self.active:
            self.configure(bg=ROW_HL)
            self.lbl.configure(bg=ROW_HL)

    def _leave(self, _e=None):
        if not self.active:
            self.configure(bg=SIDE)
            self.lbl.configure(bg=SIDE)

    active = False

    def set_active(self, flag):
        self.active = flag
        bg = CARD if flag else SIDE
        self.configure(bg=bg)
        self.lbl.configure(bg=bg, fg=TEXT if flag else MUTED,
                           font=UI_B if flag else UI)
        self.bar.configure(bg=ACCENT if flag else bg)


class ScrollPage(tk.Frame):
    """可滚动页面：Canvas + 内层 Frame，滚轮只在本页生效。"""

    def __init__(self, master, bg=BG):
        tk.Frame.__init__(self, master, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vbar.pack(side="right", fill="y")

        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", self._wheel))
        self.canvas.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

    def _on_inner(self, _e=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, evt):
        self.canvas.itemconfigure(self._win, width=evt.width)

    def _wheel(self, evt):
        self.canvas.yview_scroll(int(-1 * (evt.delta / 120)), "units")


def card(master, title=None, meta=None, desc=None, pad=(20, 14)):
    """白卡：标题（衬线感）+ 副标题 + 内容区，返回内容区 Frame。"""
    outer = tk.Frame(master, bg=CARD, highlightbackground=LINE, highlightthickness=1)
    outer.pack(fill="x", padx=0, pady=(0, 14))
    head = tk.Frame(outer, bg=CARD)
    if title or meta or desc:
        head.pack(fill="x", padx=pad[0], pady=(pad[1], 0))
    if title:
        row = tk.Frame(head, bg=CARD)
        row.pack(fill="x")
        tk.Label(row, text=title, bg=CARD, fg=TEXT, font=UI_L, anchor="w").pack(side="left")
        if meta:
            tk.Label(row, text=meta, bg=CARD, fg=FAINT, font=UI_S, anchor="w").pack(
                side="left", padx=(10, 0), pady=(2, 0))
    if desc:
        tk.Label(head, text=desc, bg=CARD, fg=MUTED, font=UI_S, anchor="w",
                 justify="left", wraplength=980).pack(fill="x", pady=(4, 0))
    body = tk.Frame(outer, bg=CARD)
    body.pack(fill="x", padx=pad[0], pady=(8, pad[1]))
    body.outer = outer
    return body


def hline(master, color=LINE):
    f = tk.Frame(master, bg=color, height=1)
    f.pack(fill="x")
    return f


def flat_button(master, text, cmd, primary=False, small=False, width=None):
    bg = ACCENT if primary else CARD
    fg = "#FFFFFF" if primary else TEXT
    ab = ACCENT_D if primary else ROW_HL
    b = tk.Button(master, text=text, command=cmd, bg=bg, fg=fg,
                  activebackground=ab, activeforeground=fg,
                  font=UI_S if small else UI, bd=0, highlightthickness=1,
                  highlightbackground=ACCENT if primary else LINE,
                  highlightcolor=ACCENT, padx=10 if small else 14,
                  pady=2 if small else 5, cursor="hand2", relief="flat")
    if width:
        b.configure(width=width)
    return b


# ------------------------------------------------------------------ 主程序
class App(tk.Tk):
    def __init__(self, proto_path=None):
        tk.Tk.__init__(self)
        _dpi()
        self.proto = protocol.Protocol.load(proto_path)
        self.proto_path = proto_path or os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "protocol", "protocol.json")

        self.title("CAN Host · 演示总线")
        self.geometry("1400x920")
        self.minsize(1160, 760)
        self.configure(bg=BG)

        self.backend = None
        self.receiver = None
        self.player = None
        self.rx_queue = queue.Queue()
        self.decoded_log = []
        self.log_groups = {}       # can_id -> {"d", "count", "dir"} 按 ID 合并视图
        self.latest = {}
        self.total_frames = 0
        self.frame_times = []
        self.paused = False
        self.current_page = None
        self.log_trees = []          # 报文日志页 + 连接页两张“按 ID 合并”表
        self._loop_job = None        # 周期发送的 after 句柄
        self.var_write_src = tk.StringVar(value="")   # 写帧源地址：留空＝按报文定义的发送节点

        self.value_widgets = {}      # (msg.key, sig.name) -> [(label, sig, mode)]
        self.switch_vars = {}        # (msg.key, sig.name) -> BooleanVar
        self.switch_state_lbl = {}   # 同上 -> Label
        self.current_labels = {}     # (msg.key, sig.name) -> Label（写页“当前广播值”）
        self.counterpart = {}        # 写信号 -> (广播 msg.key, 广播 sig.name)
        self.live_cards = []         # [(node, frame)] 用于节点筛选
        self.kpi = {}                # 名称 -> Label
        self._flash_jobs = {}        # Label -> after 句柄（数值变化时红字跳 3 秒）
        self._flash_base = {}        # Label -> 跳完要恢复的颜色

        self._init_style()
        self._build_shell()
        self._build_pages()
        self.select("switch")

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(60, self.pump)

    # ---------------------------------------------------------- 样式
    def _init_style(self):
        s = ttk.Style(self)
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass
        s.configure(".", background=BG, foreground=TEXT, font=UI)
        s.configure("TFrame", background=BG)
        s.configure("TCombobox", fieldbackground=CARD, background=CARD,
                    bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, padding=3)
        s.map("TCombobox", fieldbackground=[("readonly", CARD)])
        s.configure("TSpinbox", fieldbackground=CARD, bordercolor=LINE, padding=3)
        s.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT,
                    rowheight=23, font=UI, borderwidth=0, relief="flat")
        s.configure("Treeview.Heading", background=CARD, foreground=MUTED,
                    font=UI_S, relief="flat", borderwidth=0)
        s.map("Treeview", background=[("selected", "#EFE9DC")],
              foreground=[("selected", TEXT)])
        s.configure("Vertical.TScrollbar", background=SIDE, troughcolor=BG,
                    bordercolor=BG, arrowcolor=MUTED)

    # ---------------------------------------------------------- 外壳
    def _build_shell(self):
        side = tk.Frame(self, bg=SIDE, width=238)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        brand = tk.Frame(side, bg=SIDE)
        brand.pack(fill="x", padx=22, pady=(26, 4))
        tk.Label(brand, text="CAN Host", bg=SIDE, fg=TEXT, font=("Georgia", 20)).pack(anchor="w")
        tk.Label(brand, text="演示总线 CAN 协议上位机", bg=SIDE, fg=MUTED,
                 font=UI_S).pack(anchor="w", pady=(2, 0))

        tk.Frame(side, bg=LINE, height=1).pack(fill="x", padx=22, pady=(18, 12))

        self.nav = {}
        navbox = tk.Frame(side, bg=SIDE)
        navbox.pack(fill="x")
        for key, text in [("switch", "功能开关"), ("info", "系统信息"),
                          ("live", "实时数据 / 状态"), ("log", "报文日志"),
                          ("conn", "连接与设备"), ("send", "手工发送"),
                          ("ota", "OTA 升级")]:
            item = NavItem(navbox, text, self.select, key)
            item.pack(fill="x")
            self.nav[key] = item

        foot = tk.Frame(side, bg=SIDE)
        foot.pack(side="bottom", fill="x", padx=22, pady=18)
        self.side_dot = tk.Label(foot, text="●  未连接", bg=SIDE, fg=MUTED, font=UI_S)
        self.side_dot.pack(anchor="w")
        self.side_rate = tk.Label(foot, text="0 帧/s · 累计 0", bg=SIDE, fg=FAINT, font=UI_S)
        self.side_rate.pack(anchor="w", pady=(2, 0))
        self.side_proto = tk.Label(foot, text="协议：JSON 协议表  %d 报文 / %d 信号" % (
            self.proto.stats()["messages"], self.proto.stats()["signals"]),
            bg=SIDE, fg=FAINT, font=UI_S, wraplength=190, justify="left")
        self.side_proto.pack(anchor="w", pady=(8, 0))

        main = tk.Frame(self, bg=BG)
        main.pack(side="left", fill="both", expand=True)

        header = tk.Frame(main, bg=BG)
        header.pack(fill="x", padx=28, pady=(22, 8))
        self.lbl_title = tk.Label(header, text="", bg=BG, fg=TEXT, font=SERIF, anchor="w")
        self.lbl_title.pack(anchor="w")
        self.lbl_sub = tk.Label(header, text="", bg=BG, fg=MUTED, font=UI_S, anchor="w",
                                justify="left")
        self.lbl_sub.pack(anchor="w", pady=(3, 0))

        self.chip = tk.Label(header, text="● 未连接", bg=CARD, fg=MUTED, font=UI_S,
                             padx=10, pady=3, highlightbackground=LINE, highlightthickness=1)
        self.chip.place(relx=1.0, rely=0.0, anchor="ne")

        self.pagehost = tk.Frame(main, bg=BG)
        self.pagehost.pack(fill="both", expand=True, padx=28, pady=(8, 0))

        bar = tk.Frame(main, bg=BG, height=28)
        bar.pack(fill="x", padx=28, pady=(0, 8))
        self.lbl_status = tk.Label(bar, text="就绪。可先在「连接与设备」用模拟模式验证界面与解码。",
                                   bg=BG, fg=MUTED, font=UI_S, anchor="w")
        self.lbl_status.pack(side="left")
        self.lbl_count = tk.Label(bar, text="", bg=BG, fg=FAINT, font=UI_S)
        self.lbl_count.pack(side="right")

    # ---------------------------------------------------------- 页面容器
    PAGE_TITLES = {
        "switch": ("功能开关", "勾选即下发 · 点对点写 0x20 / 0x21 · 未涉及的位自动填 FF（无效值）"),
        "info": ("系统信息", "节点自广播 0x22/0x01 与通用命令 0x01/0x01 版本号、0x01/0x02 SN、0x22/0x03 演示密钥；数值变化红字跳动 3 s；页底可广播下发密钥 / 清零"),
        "live": ("实时数据 / 状态", "控制器自广播 0x23/0x01，只读；故障与状态位实时刷新"),
        "log": ("报文日志", "按 CAN ID 合并：表内只放地址码 / 控制码 / 命令·子命令 / 最新数据 / 次数；节点名、报文名与字段解释双击行查看"),
        "conn": ("连接与设备", "支持常见 ZLG / VCI 接口 USB-CAN 盒子、DLL 位宽提示与手动组帧"),
        "send": ("手工发送", "按 29 位 ID 规则自由组帧，用于调试未收录命令"),
        "ota": ("OTA 升级", "预演页：缺 Bootloader 时序，不接真刷写"),
    }

    def select(self, key):
        if key == self.current_page:
            return
        for k, item in self.nav.items():
            item.set_active(k == key)
        for p in self.pages.values():
            p.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        title, sub = self.PAGE_TITLES[key]
        self.lbl_title.config(text=title)
        self.lbl_sub.config(text=sub)
        self.current_page = key

    # ---------------------------------------------------------- 建页
    def _build_pages(self):
        self.pages = {
            "switch": ScrollPage(self.pagehost),
            "info": ScrollPage(self.pagehost),
            "live": ScrollPage(self.pagehost),
            "log": tk.Frame(self.pagehost, bg=BG),
            "conn": ScrollPage(self.pagehost),
            "send": ScrollPage(self.pagehost),
            "ota": ScrollPage(self.pagehost),
        }
        self._page_switch(self.pages["switch"].inner)
        self._page_info(self.pages["info"].inner)
        self._page_live(self.pages["live"].inner)
        self._page_log(self.pages["log"])
        self._page_conn(self.pages["conn"].inner)
        self._page_send(self.pages["send"].inner)
        self._page_ota(self.pages["ota"].inner)

    # ======================================================= 功能开关页
    NODE_ORDER = {0x04: 0, 0x03: 1, 0x06: 2, 0x08: 3}

    def _page_switch(self, host):
        write_msgs = self.proto.messages_by("write")
        write_msgs.sort(key=lambda m: (self.NODE_ORDER.get(int(m.node, 16), 99),
                                       int(m.cmd, 16), int(m.sub, 16)))
        self._build_counterparts()

        # 顶部说明条
        tip = tk.Frame(host, bg="#FBF3EF", highlightbackground="#EFD8CD", highlightthickness=1)
        tip.pack(fill="x", pady=(0, 14))
        tk.Label(tip, text="写入规则", bg="#FBF3EF", fg=ACCENT_D, font=UI_B,
                 anchor="w").pack(anchor="w", padx=16, pady=(10, 2))
        tk.Label(tip, text="协议规定：功能开关设置（0x20/0x01）由上位机 0x0E 点对点写到目标节点；"
                           "本页按报文定义的发送节点自动组帧。方框勾选 = 立即下发；未涉及的位填 FF（无效），"
                           "目标节点按“保持原值”处理。只有“开 / 关 / 无效”这类信号才做成勾选框，"
                           "多档枚举用下拉、连续量用输入框。",
                 bg="#FBF3EF", fg=MUTED, font=UI_S, justify="left", wraplength=1000,
                 anchor="w").pack(anchor="w", padx=16, pady=(0, 10))

        bar = tk.Frame(host, bg=BG)
        bar.pack(fill="x", pady=(0, 12))
        tk.Label(bar, text="源地址", bg=BG, fg=MUTED, font=UI_S).pack(side="left", padx=(0, 6))
        ent = ttk.Entry(bar, textvariable=self.var_write_src, width=7)
        ent.pack(side="left")
        tk.Label(bar, text="留空＝按报文定义的发送节点；填 0x0E 可当诊断身份发",
                 bg=BG, fg=FAINT, font=UI_S).pack(side="left", padx=8)
        flat_button(bar, "读取当前配置", self.read_all_config, primary=False).pack(side="left", padx=(16, 0))
        self.lbl_tx = tk.Label(bar, text="尚未下发任何帧", bg=BG, fg=FAINT, font=MONO, anchor="w")
        self.lbl_tx.pack(side="left", padx=12)

        cur_node = None
        for m in write_msgs:
            if m.node != cur_node:
                cur_node = m.node
                self._node_head(host, cur_node, [x for x in write_msgs if x.node == cur_node])
            self._switch_card(host, m)

    def _node_head(self, host, node, msgs):
        row = tk.Frame(host, bg=BG)
        row.pack(fill="x", pady=(8, 8))
        n = int(node, 16)
        tk.Label(row, text=self.proto.node_label(node), bg=BG, fg=TEXT,
                 font=UI_B).pack(side="left")
        cmds = "、".join(sorted({"0x%s/0x%s" % (m.cmd[2:].upper(), m.sub[2:].upper())
                                for m in msgs}))
        tgts = sorted({m.dst for m in msgs})
        tgt_txt = "、".join(self.proto.node_label(t).split(" ")[0] + " (" + t + ")" for t in tgts)
        tk.Label(row, text="%s   写入 ID 源 %s → 目标 %s" % (
            cmds, self.var_write_src.get() or "按报文", tgt_txt),
            bg=BG, fg=FAINT, font=UI_S).pack(side="left", padx=10)
        tk.Frame(row, bg=LINE, height=1).pack(side="left", fill="x", expand=True, padx=(10, 0))

    def _build_counterparts(self):
        """写报文的每个信号 → 对应 0x22 广播里的同名信号（用于回读勾选状态）。"""
        self.counterpart = {}
        info_msgs = self.proto.messages_by("info")
        for wm in self.proto.messages_by("write"):
            for sig in wm.signals:
                hit = None
                for im in info_msgs:
                    if im.node != wm.node:
                        continue
                    for s in im.signals:
                        if s.cn and s.cn == sig.cn and s.length == sig.length:
                            hit = (im.key, s.name)
                            break
                    if hit:
                        break
                if not hit:
                    base = sig.name.lower()
                    for im in info_msgs:
                        if im.node != wm.node:
                            continue
                        for s in im.signals:
                            if s.name.lower().startswith(base) and s.length == sig.length:
                                hit = (im.key, s.name)
                                break
                        if hit:
                            break
                if not hit:
                    # 最后按位位置兜底：同节点 0x22 报文里起始位/长度一致的信号
                    for im in info_msgs:
                        if im.node != wm.node:
                            continue
                        for s in im.signals:
                            if s.start == sig.start and s.length == sig.length:
                                hit = (im.key, s.name)
                                break
                        if hit:
                            break
                if hit:
                    self.counterpart[(wm.key, sig.name)] = hit

    def _switch_card(self, host, m):
        src = self._write_src(m)
        wid = "0x%08X" % write.frame_id(src, int(m.dst, 16), 0, int(m.cmd, 16), int(m.sub, 16))
        desc = "写入 ID %s · 点对点写（控制码 0） · 源 0x%02X → 目标 %s · 其余位填 FF" % (
            wid, src, self.proto.node_label(m.dst))
        body = card(host, m.cn, meta="0x%s/0x%s · %s" % (
            m.cmd[2:].upper(), m.sub[2:].upper(), self.proto.node_label(m.node)),
                    desc=desc)

        switches = [s for s in m.signals if not self._is_reserved(s) and s.is_switch]
        others = [s for s in m.signals if not self._is_reserved(s) and not s.is_switch]

        grid = tk.Frame(body, bg=CARD)
        grid.pack(fill="x")
        for i, sig in enumerate(switches):
            r, c = i // 3, (i % 3) * 3
            self._switch_row(grid, m, sig, r, c)
        for c in range(3):
            grid.grid_columnconfigure(c * 3 + 1, weight=1)

        if others:
            hline(body).pack(fill="x", pady=(12, 2))
            for sig in others:
                self._param_row(body, m, sig)

    @staticmethod
    def _is_reserved(sig):
        """“预留 / 保留位”这类占位信号不放进可写控件（写帧里本来就是 FF）。"""
        if sig.reserved:
            return True
        cn = (sig.cn or "") + (sig.en or "")
        if cn.startswith(("预留", "保留", "Reserved", "reserved", "RSV")):
            return True
        return cn in ("预留位", "保留位")

    def _switch_row(self, grid, m, sig, r, c):
        var = tk.BooleanVar(value=False)
        key = (m.key, sig.name)
        self.switch_vars[key] = var
        cb = tk.Checkbutton(grid, text=sig.cn, variable=var, bg=CARD, fg=TEXT,
                            activebackground=CARD, activeforeground=TEXT,
                            selectcolor=CARD, font=UI, bd=0, highlightthickness=0,
                            anchor="w", cursor="hand2",
                            command=lambda mm=m, ss=sig: self.toggle(mm, ss))
        cb.grid(row=r, column=c, sticky="w", padx=(0, 6), pady=4)
        lbl = tk.Label(grid, text="—  待回读", bg=CARD, fg=FAINT, font=UI_S, anchor="w")
        lbl.grid(row=r, column=c + 1, sticky="w", padx=(0, 26), pady=4)
        self.switch_state_lbl[key] = lbl
        grid.grid_columnconfigure(c + 1, weight=1)

    def _param_row(self, body, m, sig):
        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x", pady=3)
        tk.Label(row, text=sig.cn, bg=CARD, fg=TEXT, font=UI, width=16,
                 anchor="w").pack(side="left")

        key = (m.key, sig.name)
        choices = sig.choices()
        use_combo = self._semantic_enum(sig)
        if use_combo:
            var = tk.StringVar(value="—")
            cmb = ttk.Combobox(row, textvariable=var, width=24, state="readonly",
                               values=["%s（原始 %d）" % (t, raw) for raw, t in choices])
            cmb.pack(side="left")
            self._param_choices = getattr(self, "_param_choices", {})
            self._param_choices[key] = (var, choices)

            def on_pick(_e=None, mm=m, ss=sig, vv=var):
                raw = self._combo_raw(vv.get(), self._param_choices[(mm.key, ss.name)][1])
                if raw is None:
                    return
                self.send_values(mm, {ss.name: raw}, note="选择即下发")

            cmb.bind("<<ComboboxSelected>>", on_pick)
            lbl = tk.Label(row, text="广播当前：—", bg=CARD, fg=FAINT, font=UI_S)
            lbl.pack(side="left", padx=10)
            self.current_labels[key] = lbl
            flat_button(row, "下发", lambda mm=m, ss=sig, vv=var: self._send_choice(mm, ss, vv),
                        small=True).pack(side="left", padx=6)
        else:
            var = tk.StringVar(value="")
            sp = ttk.Spinbox(row, textvariable=var, from_=0, to=(1 << sig.length) - 1, width=8)
            sp.pack(side="left")
            tk.Label(row, text=sig.unit or "原始", bg=CARD, fg=MUTED,
                     font=UI_S).pack(side="left", padx=(4, 8))
            extra = "原始 0~%d" % ((1 << sig.length) - 1)
            if sig.offset:
                extra += " · 偏移 %+g" % sig.offset
            tk.Label(row, text=extra, bg=CARD, fg=FAINT, font=UI_S).pack(side="left", padx=6)
            lbl = tk.Label(row, text="广播当前：—", bg=CARD, fg=FAINT, font=UI_S)
            lbl.pack(side="left", padx=6)
            self.current_labels[key] = lbl
            flat_button(row, "发送", lambda mm=m, ss=sig, vv=var: self._send_numeric(mm, ss, vv),
                        small=True).pack(side="left")
        tk.Label(row, text="位 %s · 长 %d" % (sig.byte_span, sig.length), bg=CARD,
                 fg=FAINT, font=UI_S).pack(side="right")

    def _choices_for(self, m, sig):
        return getattr(self, "_param_choices", {}).get((m.key, sig.name), (None, sig.choices()))[1]

    @staticmethod
    def _semantic_enum(sig):
        """枚举文案是“中文名+数字”时，按数值处理而不是下拉框。"""
        if not sig.enum:
            return False
        if len(sig.enum) > 12:
            return False
        for raw, txt in sig.choices():
            if txt != str(raw) and txt.endswith(str(raw)) and raw > 1:
                return False
        return True

    def _combo_raw(self, text, choices):
        for raw, t in choices:
            if text == "%s（原始 %d）" % (t, raw):
                return raw
        return None

    def _send_choice(self, m, sig, var):
        raw = self._combo_raw(var.get(), self._choices_for(m, sig))
        if raw is None:
            self.set_status("请先在下拉框里选择 %s 的取值。" % sig.cn)
            return
        self.send_values(m, {sig.name: raw}, note="选择项下发")

    def _send_numeric(self, m, sig, var):
        try:
            raw = int(float(var.get()))
        except ValueError:
            self.set_status("%s 需要填整数原始值。" % sig.cn)
            return
        if raw < 0 or raw > (1 << sig.length) - 1:
            self.set_status("%s 超出 %d bit 范围（0~%d）。" % (sig.cn, sig.length, (1 << sig.length) - 1))
            return
        self.send_values(m, {sig.name: raw}, note="数值下发")

    def toggle(self, m, sig):
        key = (m.key, sig.name)
        var = self.switch_vars[key]
        on, off = sig.on_off_raw()
        raw = on if var.get() else off
        self.send_values(m, {sig.name: raw}, note="勾选即下发（%s）" % (
            sig.enum.get(str(raw), "原始 %d" % raw)))

    def read_all_config(self):
        n = 0
        for m in self.proto.messages_by("write"):
            f = write.read_frame(m, src=self._write_src(m))
            self._emit_tx(f)
            n += 1
        self.set_status("已下发 %d 条读取请求（控制码 1）。1 秒内若无应答，说明该控制器只做自广播，"
                        "以「实时数据 / 状态」页的广播值为准。" % n)

    # ---------------------------------------------------------- 下发
    def _write_src(self, m=None):
        """源地址：输入框有值就覆盖，否则用报文定义的发送节点。"""
        v = getattr(self, "var_write_src", None)
        if v is not None:
            txt = (v.get() or "").strip()
            if txt:
                try:
                    return int(txt, 0) & 0x1F
                except ValueError:
                    pass
        if m is not None and getattr(m, "src", ""):
            try:
                return int(m.src, 16) & 0x1F
            except ValueError:
                pass
        return 0x0E

    def _write_id_text(self, m, src):
        try:
            return "0x%08X" % write.frame_id(int(src), int(m.dst, 16), 0,
                                             int(m.cmd, 16), int(m.sub, 16))
        except Exception:
            return m.id_write

    def send_values(self, m, values, note=""):
        f = write.write_frame(m, values, src=self._write_src(m))
        self._last_tx = f
        self.lbl_tx.config(
            text="%s %s  ←  %s" % (f.id_str, f.data_str, note or "下发"),
            fg=TEXT)
        ok = self.send_frame_obj(f, m)
        if not ok:
            self.set_status("组帧完成但未下发：当前未打开设备。可先看「手工发送」页的数据帧。")

    def _emit_tx(self, f):
        self.rx_queue.put(f)

    def send_frame_obj(self, f, m=None):
        """真正下发；返回是否已发出。"""
        if self.backend is None or not getattr(self.backend, "supports_send", False):
            # 离线：只把 TX 帧记进日志，用于核对组帧
            self.decoded_log.append(decoder.decode(f, self.proto))
            self._append_log_row(self.decoded_log[-1])
            return False
        try:
            self.backend.send(f.can_id, f.data)
        except Exception as e:
            messagebox.showerror("发送失败", str(e))
            return False
        self._emit_tx(f)
        return True

    # ======================================================= 系统信息页
    def _page_info(self, host):
        msgs = self.proto.messages_by("info")
        by_node = {}
        for m in msgs:
            by_node.setdefault(m.node, []).append(m)
        if not msgs:
            card(host, "协议里没有 0x22 类系统信息", desc="请先载入协议表。")
            return
        for node in sorted(by_node):
            tk.Label(host, text=self.proto.node_label(node), bg=BG, fg=MUTED,
                     font=UI_B, anchor="w").pack(anchor="w", pady=(6, 8))
            for m in by_node[node]:
                self._field_card(host, m, cols=2, title=m.cn,
                                 meta="0x%s/0x%s · %s · 广播 %s" % (
                                     m.cmd[2:].upper(), m.sub[2:].upper(),
                                     m.period or "周期未标", m.id_publish))

        # 演示密钥广播下发：设置帧 0x0EFF2203；清零帧 0x0EFF2201（数据全 00）
        body = card(host, "演示密钥广播下发",
                    meta="广播 · 目标 0x1F · 控制码 7 · byte1-7 为七字节演示密钥，空格按 00 发",
                    desc="演示密钥只用于界面演示：固定演示值为 ASCII “DEMOKEY”。\n"
                         "「演示密钥清零」= 0x0EFF2201 数据全 00；本页所有帧均为虚构演示数据，不对应任何真实产品。")
        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x", pady=(2, 6))
        tk.Label(row, text="预留 00", bg=CARD, fg=FAINT, font=UI_S).pack(side="left", padx=(0, 12))
        self.key_vars = []
        for i in range(7):
            tk.Label(row, text="密钥 %d" % (i + 1), bg=CARD, fg=MUTED,
                     font=UI_S).pack(side="left", padx=(0, 2))
            v = tk.StringVar(value="")
            ttk.Entry(row, textvariable=v, width=3).pack(side="left", padx=(0, 8))
            self.key_vars.append(v)
        row2 = tk.Frame(body, bg=CARD)
        row2.pack(fill="x", pady=(2, 0))
        flat_button(row2, "广播密钥 0EFF2203", self.send_key_broadcast,
                    primary=True, small=True).pack(side="left")
        flat_button(row2, "密钥清零 0EFF2201", self.send_key_clear,
                    small=True).pack(side="left", padx=6)
        self.lbl_key_tx = tk.Label(row2, text="——  尚未下发", bg=CARD, fg=FAINT, font=MONO)
        self.lbl_key_tx.pack(side="left", padx=10)

    def _key_bytes(self):
        out = []
        for i, v in enumerate(getattr(self, "key_vars", [])):
            t = (v.get() or "").strip().lower().replace("0x", "")
            if not t:
                out.append(0)
                continue
            try:
                b = int(t, 16)
            except ValueError:
                b = -1
            if not 0 <= b <= 0xFF:
                messagebox.showwarning("密钥格式", "密钥 %d 要填两位十六进制（如 1A），空白按 00 发。" % (i + 1))
                return None
            out.append(b)
        return out

    def send_key_broadcast(self):
        key = self._key_bytes()
        if key is None:
            return
        if not messagebox.askyesno(
                "广播演示密钥",
                "将广播 0x0EFF2203：\n\n  00 %s\n\n演示用途，确定发？"
                % " ".join("%02X" % b for b in key)):
            return
        f = decoder.Frame(0x0EFF2203, bytes([0] + key), direction="TX")
        self.lbl_key_tx.config(text="%s  %s" % (f.id_str, f.data_str), fg=TEXT)
        if self.send_frame_obj(f):
            self.set_status("已广播演示密钥 %s" % f.id_str)
        else:
            self.set_status("密钥帧已组好但未下发：当前未打开设备（帧已记进日志）")

    def send_key_clear(self):
        if not messagebox.askyesno(
                "演示密钥清零",
                "将广播 0x0EFF2201：\n\n  00 00 00 00 00 00 00 00\n\n"
                "演示用途，确定发？"):
            return
        f = decoder.Frame(0x0EFF2201, bytes([0] * 8), direction="TX")
        self.lbl_key_tx.config(text="%s  %s" % (f.id_str, f.data_str), fg=BAD)
        if self.send_frame_obj(f):
            self.set_status("已发演示密钥清零 %s" % f.id_str)
        else:
            self.set_status("清零帧已组好但未下发：当前未打开设备（帧已记进日志）")

    def _field_card(self, host, m, signals=None, cols=2, title=None, meta=None,
                    fault_style=False, node_tag=None):
        signals = m.signals if signals is None else signals
        signals = [s for s in signals if not self._is_reserved(s)]
        body = card(host, title or m.cn, meta=meta)
        grid = tk.Frame(body, bg=CARD)
        grid.pack(fill="x")
        for i, sig in enumerate(signals):
            r, c = i // cols, (i % cols) * 2
            self._field_cell(grid, m, sig, r, c, fault_style)
        for c in range(cols):
            grid.grid_columnconfigure(c * 2 + 1, weight=1, minsize=120)
        if node_tag is not None:
            self.live_cards.append((node_tag, body.outer))
        return body

    def _field_cell(self, grid, m, sig, r, c, fault_style=False):
        tk.Label(grid, text=sig.cn, bg=CARD, fg=MUTED, font=UI_S, anchor="w",
                 width=19).grid(row=r, column=c, sticky="w", padx=(0, 8), pady=3)
        lbl = tk.Label(grid, text="—", bg=CARD, fg=FAINT, font=UI, anchor="w")
        lbl.grid(row=r, column=c + 1, sticky="w", padx=(0, 26), pady=3)
        mode = "fault" if (fault_style or ("fault" in sig.name.lower() or "故障" in sig.cn)) else "auto"
        self.value_widgets.setdefault((m.key, sig.name), []).append((lbl, sig, mode))

    # ======================================================= 实时数据页
    def _page_live(self, host):
        # KPI 条
        strip = tk.Frame(host, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        strip.pack(fill="x", pady=(0, 14))
        kpis = [("母线电压", "bus_voltage", "V"), ("相电流", "phase_current", "A"),
                ("SOC", "soc", "%"), ("电机温度", "motor_temp", "℃"),
                ("电机转速", "motor_speed", "rpm"), ("显示车速", "veh_speed", "km/h")]
        box = tk.Frame(strip, bg=CARD)
        box.pack(fill="x", padx=8, pady=12)
        self.kpi_note = {}
        for i, (name, sig_name, unit) in enumerate(kpis):
            cell = tk.Frame(box, bg=CARD)
            cell.grid(row=0, column=i, sticky="w", padx=12)
            tk.Label(cell, text=name, bg=CARD, fg=MUTED, font=UI_S).pack(anchor="w")
            v = tk.Label(cell, text="—", bg=CARD, fg=TEXT, font=NUM)
            v.pack(anchor="w")
            tk.Label(cell, text=unit, bg=CARD, fg=FAINT, font=UI_S).pack(anchor="w")
            note = tk.Label(cell, text="", bg=CARD, fg=FAINT, font=UI_S)
            note.pack(anchor="w")
            self.kpi[sig_name] = v
            self.kpi_note[sig_name] = note
            box.grid_columnconfigure(i, weight=1)

        # 节点筛选
        chips = tk.Frame(host, bg=BG)
        chips.pack(fill="x", pady=(0, 12))
        self.live_cards = []
        live_msgs = self.proto.messages_by("live")
        live_msgs.sort(key=lambda m: (0 if m.node == "0x04" else 1, m.node, m.sub))

        def chip(text, node, idx):
            b = tk.Label(chips, text=text, bg=CARD, fg=MUTED, font=UI_S, padx=10, pady=3,
                         highlightbackground=LINE, highlightthickness=1, cursor="hand2")
            b.grid(row=idx // 6, column=idx % 6, sticky="w", padx=(0, 8), pady=3)
            b.bind("<Button-1>", lambda e, n=node: self.filter_live(n, b))
            return b

        nodes = sorted({m.node for m in live_msgs},
                       key=lambda n: (0 if n == "0x04" else 1, n))
        self.chip_all = chip("全部", None, 0)
        self.cur_chip = self.chip_all
        self.cur_chip.configure(fg=TEXT, highlightbackground=ACCENT)
        for i, n in enumerate(nodes):
            chip(self.proto.node_label(n), n, i + 1)

        for m in live_msgs:
            node_tag = m.node
            if m.node == "0x04" and int(m.sub, 16) == 0x01 and m.fault_signals():
                self._field_card(host, m, signals=m.fault_signals(), cols=2,
                                 title=m.cn + " · 故障", meta="广播 %s · %s" % (
                                     m.id_publish, m.period or ""), fault_style=True,
                                 node_tag=node_tag)
                self._field_card(host, m, signals=m.state_signals(), cols=2,
                                 title=m.cn + " · 状态", meta="广播 %s · %s" % (
                                     m.id_publish, m.period or ""), node_tag=node_tag)
            else:
                self._field_card(host, m, cols=2, title=m.cn,
                                 meta="0x%s/0x%s  广播 %s · %s" % (
                                     m.cmd[2:].upper(), m.sub[2:].upper(),
                                     m.id_publish, m.period or ""),
                                 node_tag=node_tag)

    def filter_live(self, node, chip):
        if getattr(self, "cur_chip", None) is not None:
            self.cur_chip.configure(fg=MUTED, highlightbackground=LINE)
        chip.configure(fg=TEXT, highlightbackground=ACCENT)
        self.cur_chip = chip
        for tag, frame in self.live_cards:
            frame.pack_forget()
        for tag, frame in self.live_cards:
            if node is None or tag == node:
                frame.pack(fill="x", padx=0, pady=(0, 14))

    # ======================================================= 日志页
    def _page_log(self, host):
        head = tk.Frame(host, bg=BG)
        head.pack(fill="x", pady=(0, 10))
        flat_button(head, "暂停" if not self.paused else "继续", self.toggle_pause).pack(side="left")
        flat_button(head, "清空", self.clear_log).pack(side="left", padx=8)
        flat_button(head, "导出 CSV", self.export_log).pack(side="left", padx=8)
        flat_button(head, "导入日志回放", self.import_log).pack(side="left", padx=8)
        self.chk_auto = tk.BooleanVar(value=True)
        tk.Checkbutton(head, text="自动滚动", variable=self.chk_auto, bg=BG, fg=MUTED,
                       activebackground=BG, selectcolor=BG, font=UI_S, bd=0,
                       highlightthickness=0).pack(side="left", padx=12)
        self.lbl_log_info = tk.Label(head, text="0 帧", bg=BG, fg=FAINT, font=UI_S)
        self.lbl_log_info.pack(side="right")

        wrap = tk.Frame(host, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        wrap.pack(fill="both", expand=True)
        cols = ("id", "src", "dst", "ctrl", "cmd", "sub", "msg", "dir", "data", "count")
        self.tree_log = ttk.Treeview(wrap, columns=cols, show="headings")
        heads = {"id": ("CAN ID", 100), "src": ("源", 68), "dst": ("目标", 68),
                 "ctrl": ("控制", 52), "cmd": ("命令", 56), "sub": ("子命令", 56),
                 "msg": ("报文", 80), "dir": ("方向", 46), "data": ("最新数据", 190),
                 "count": ("次数", 48)}
        for c in cols:
            self.tree_log.heading(c, text=heads[c][0], anchor="w")
            self.tree_log.column(c, width=heads[c][1], anchor="w")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree_log.yview)
        self.tree_log.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree_log.pack(fill="both", expand=True, padx=1, pady=1)
        self.tree_log.bind("<Double-1>", self._open_detail)
        self.tree_log.tag_configure("unknown", foreground=FAINT)
        self.tree_log.tag_configure("tx", foreground=ACCENT)
        self.tree_log.tag_configure("odd", background="#FBFAF6")
        self.register_log_tree(self.tree_log)

    def register_log_tree(self, tv):
        if not hasattr(self, "log_trees"):
            self.log_trees = []
        self.log_trees.append(tv)

    def toggle_pause(self):
        self.paused = not self.paused
        self.set_status("日志已暂停" if self.paused else "日志继续")

    def clear_log(self):
        for tv in getattr(self, "log_trees", []):
            tv.delete(*tv.get_children())
        self.decoded_log.clear()
        self.log_groups.clear()
        self.total_frames = 0
        self.lbl_log_info.config(text="0 帧 / 0 个 ID")
        if hasattr(self, "lbl_conn_info"):
            self.lbl_conn_info.config(text="0 帧 / 0 个 ID")
        self.lbl_count.config(text="")

    def export_log(self):
        if not self.decoded_log:
            messagebox.showinfo("导出", "日志为空。")
            return
        p = filedialog.asksaveasfilename(
            title="导出日志", defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile="can_log_%s.csv" % datetime.datetime.now().strftime("%m%d_%H%M"))
        if not p:
            return
        logs.export_csv(p, self.decoded_log)
        self.set_status("已导出 %d 帧 → %s" % (len(self.decoded_log), p))

    def import_log(self):
        p = filedialog.askopenfilename(title="导入日志（xlsx / csv / txt）",
                                       filetypes=[("表格", "*.xlsx *.csv *.txt"), ("所有文件", "*.*")])
        if not p:
            return
        try:
            frames, note = logs.load_log(p)
        except Exception as e:
            messagebox.showerror("导入失败", str(e))
            return
        if not frames:
            messagebox.showwarning("导入", "没识别出 CAN 帧：文件需要有 CAN ID 列和 8 字节数据列。")
            return
        self.close_device()
        self.clear_log()
        self.set_status("回放 %s（%s）" % (os.path.basename(p), note))
        self.player = drivers.ReplayPlayer(frames, self.rx_queue, speed=1.0, loop=False,
                                           on_error=lambda e: self.set_status("回放出错：%s" % e))
        self.player.start()
        self._set_conn("回放中", WARN)

    def _open_detail(self, _e=None):
        sel = self.tree_log.selection()
        if not sel and hasattr(self, "tree_conn"):
            sel = self.tree_conn.selection()
        if not sel:
            return
        try:
            cid = int(sel[0], 16)
        except ValueError:
            return
        g = self.log_groups.get(cid)
        if g is None:
            return
        self._show_detail_window(g["d"])

    def _show_detail_window(self, d):
        win = tk.Toplevel(self)
        win.title("字段解释")
        win.configure(bg=BG)
        win.geometry("1020x600")
        head = tk.Frame(win, bg=BG)
        head.pack(fill="x", padx=24, pady=(20, 6))
        tk.Label(head, text="逐字段解释", bg=BG, fg=TEXT, font=SERIF_S).pack(anchor="w")
        fr = d.frame
        if d.message:
            tk.Label(head, text="%s · %s/0x%s · %s" % (
                d.message.node, d.message.cmd[2:].upper(), d.message.sub[2:].upper(), d.message.cn),
                bg=BG, fg=TEXT, font=UI_B).pack(anchor="w", pady=(4, 0))
            tk.Label(head, text="%s   [%s]   %s   %s" % (
                fr.id_str, fr.data_str, d.match, fr.time_str),
                bg=BG, fg=MUTED, font=MONO).pack(anchor="w", pady=(2, 0))
        else:
            tk.Label(head, text="未匹配报文：%s [%s] %s" % (fr.id_str, fr.data_str, d.match),
                     bg=BG, fg=MUTED, font=MONO).pack(anchor="w", pady=(4, 0))

        wrap = tk.Frame(win, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        wrap.pack(fill="both", expand=True, padx=24, pady=(6, 20))
        cols = ("name", "span", "raw", "val", "unit", "note")
        tv = ttk.Treeview(wrap, columns=cols, show="headings")
        heads = {"name": ("信号（中文 / English）", 235), "span": ("位段", 108),
                 "raw": ("原始值", 90), "val": ("物理值 / 解释", 170),
                 "unit": ("单位", 48), "note": ("说明 / 枚举 / 偏移", 330)}
        for c in cols:
            tv.heading(c, text=heads[c][0], anchor="w")
            tv.column(c, width=heads[c][1], anchor="w")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        tv.pack(fill="both", expand=True, padx=1, pady=1)
        tv.tag_configure("invalid", foreground=BAD)

        for f in d.fields:
            note = f.note
            if f.sig.enum:
                note = "；".join("%s=%s" % (k, v) for k, v in f.sig.choices())
            elif not note:
                note = "接收节点：%s" % (f.sig.receive or "—")
            tv.insert("", "end", tags=("invalid",) if f.invalid else (),
                      values=(f.sig.title, "%s / %s" % (f.sig.byte_span, f.sig.bit_span),
                              f.raw_str, f.value_str, f.sig.unit, note))

    # ======================================================= 连接页
    def _page_conn(self, host):
        body = card(host, "CAN 盒子", meta="ZLG / VCI 接口 · ctypes 直连 DLL",
                    desc="插上盒子后先在「设备管理器」确认出现对应设备，再打开本软件。"
                         "模拟模式无需硬件。本页会直接告诉你当前 Python 与 DLL 的位宽是否匹配。")
        self.var_kind = tk.StringVar(value="demo")
        kinds = [("模拟演示（无硬件）", "demo"),
                 ("ControlCAN.dll（VCI 接口 / USBCAN-I·II）", "vci"),
                 ("ZLGCan.dll（E-U / 2E-U / 200U / FD）", "zcan")]
        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x", pady=(2, 8))
        for txt, val in kinds:
            tk.Radiobutton(row, text=txt, value=val, variable=self.var_kind, bg=CARD, fg=TEXT,
                           activebackground=CARD, selectcolor=CARD, font=UI, bd=0,
                           highlightthickness=0, cursor="hand2",
                           command=self._on_kind).pack(side="left", padx=(0, 14))

        r2 = tk.Frame(body, bg=CARD)
        r2.pack(fill="x", pady=4)
        tk.Label(r2, text="DLL", bg=CARD, fg=MUTED, font=UI_S).pack(side="left", padx=(0, 6))
        self.var_dll = tk.StringVar(value="")
        ttk.Entry(r2, textvariable=self.var_dll, width=56).pack(side="left")
        flat_button(r2, "浏览", self._pick_dll, small=True).pack(side="left", padx=6)
        flat_button(r2, "自动查找", self._auto_dll, small=True).pack(side="left")
        flat_button(r2, "VCI 一键配置", self._preset_cx, small=True).pack(side="left", padx=6)

        self.lbl_bits = tk.Label(body, text="", bg=CARD, fg=FAINT, font=UI_S, anchor="w")
        self.lbl_bits.pack(fill="x", pady=(0, 2))
        self.var_dll.trace_add("write", lambda *a: self._show_bits())

        r3 = tk.Frame(body, bg=CARD)
        r3.pack(fill="x", pady=(6, 2))
        self.var_devtype = tk.StringVar()
        self.cmb_devtype = ttk.Combobox(r3, textvariable=self.var_devtype, width=34,
                                        state="readonly")
        self.cmb_devtype.pack(side="left")
        self._fill_devtypes("demo")
        self.var_index = tk.StringVar(value="0")
        self.var_chan = tk.StringVar(value="0")
        self.var_baud = tk.StringVar(value="500000")
        for label, var, vals, w in [("设备索引", self.var_index, ["0", "1"], 4),
                                    ("通道", self.var_chan, ["0", "1"], 4),
                                    ("波特率", self.var_baud,
                                     ["125000", "250000", "500000", "1000000"], 10)]:
            tk.Label(r3, text=label, bg=CARD, fg=MUTED, font=UI_S).pack(side="left", padx=(14, 4))
            ttk.Combobox(r3, textvariable=var, values=vals, width=w,
                         state="readonly").pack(side="left")

        r4 = tk.Frame(body, bg=CARD)
        r4.pack(fill="x", pady=(12, 2))
        flat_button(r4, "打开设备", self.open_device, primary=True).pack(side="left")
        flat_button(r4, "关闭设备", self.close_device).pack(side="left", padx=8)
        self.lbl_dev_state = tk.Label(r4, text="未连接", bg=CARD, fg=FAINT, font=UI_S)
        self.lbl_dev_state.pack(side="left", padx=10)

        tk.Label(body, text="VCI 接口设备类型一般选「类型4」，通道 0/1 对应两路 CAN；"
                            "官方调试工具开着会占住设备，先关掉。",
                 bg=CARD, fg=MUTED, font=UI_S, justify="left", wraplength=980,
                 anchor="w").pack(fill="x", pady=(10, 0))
        self._show_bits()
        self._auto_setup_cx()

        # ---------------- 手动发送（USBCANTOOL 风格）
        sbody = card(host, "手动发送", meta="29 位扩展帧 · Hex",
                     desc="帧 ID 直接填 8 位十六进制（如 0E1F2001 = 源 0x0E 上位机 · 目标 0x1F · 控制 0 写 · 命令 0x20 · 子命令 0x01）；"
                          "数据填 8 个字节，不足补 FF。发送前会把 ID 拆开显示源/目标/控制/命令/子命令。")
        s1 = tk.Frame(sbody, bg=CARD)
        s1.pack(fill="x", pady=2)
        self.var_conn_id = tk.StringVar(value="0E1F2001")
        self.var_conn_dlc = tk.StringVar(value="8")
        self.var_conn_data = tk.StringVar(value="FF FF FF FF FF FF FF FF")
        for label, var, w in [("帧 ID", self.var_conn_id, 12), ("DLC", self.var_conn_dlc, 3)]:
            tk.Label(s1, text=label, bg=CARD, fg=MUTED, font=UI_S).pack(side="left", padx=(0, 4))
            tk.Entry(s1, textvariable=var, width=w, font=MONO, bg="#FBFAF6", fg=TEXT,
                     relief="flat", highlightbackground=LINE, highlightthickness=1
                     ).pack(side="left", padx=(0, 12), ipady=3)
        tk.Label(s1, text="数据", bg=CARD, fg=MUTED, font=UI_S).pack(side="left", padx=(0, 4))
        tk.Entry(s1, textvariable=self.var_conn_data, width=30, font=MONO, bg="#FBFAF6",
                 fg=TEXT, relief="flat", highlightbackground=LINE, highlightthickness=1
                 ).pack(side="left", ipady=3)
        flat_button(s1, "发送", self.conn_send_frame, primary=True, small=True
                    ).pack(side="left", padx=8)

        s2 = tk.Frame(sbody, bg=CARD)
        s2.pack(fill="x", pady=(8, 0))
        tk.Label(s2, text="周期发送", bg=CARD, fg=MUTED, font=UI_S).pack(side="left", padx=(0, 4))
        self.var_conn_cycle = tk.StringVar(value="100")
        tk.Entry(s2, textvariable=self.var_conn_cycle, width=6, font=MONO, bg="#FBFAF6",
                 fg=TEXT, relief="flat", highlightbackground=LINE, highlightthickness=1
                 ).pack(side="left", ipady=3)
        tk.Label(s2, text="ms", bg=CARD, fg=FAINT, font=UI_S).pack(side="left", padx=4)
        self.var_conn_loop = tk.BooleanVar(value=False)
        tk.Checkbutton(s2, text="循环发送", variable=self.var_conn_loop, bg=CARD, fg=MUTED,
                       activebackground=CARD, selectcolor=CARD, font=UI_S, bd=0,
                       highlightthickness=0, cursor="hand2",
                       command=self._toggle_conn_loop).pack(side="left", padx=6)
        flat_button(s2, "读当前配置", self.read_all_config, small=True).pack(side="left", padx=10)
        self.lbl_conn_parse = tk.Label(s2, text="", bg=CARD, fg=FAINT, font=MONO, anchor="w")
        self.lbl_conn_parse.pack(side="left", padx=10)
        self.var_conn_id.trace_add("write", lambda *a: self._parse_conn_id())
        self.var_conn_data.trace_add("write", lambda *a: self._parse_conn_id())
        self._parse_conn_id()

        # ---------------- 报文接收（按 ID 合并）
        rbody = card(host, "报文接收", meta="按 CAN ID 合并 · 双击看字段解释",
                     desc="和报文日志页是同一份数据：每个 ID 一行，最新数据与次数实时刷新；双击任意一行打开逐字段解释。")
        head = tk.Frame(rbody, bg=CARD)
        head.pack(fill="x", pady=(0, 6))
        flat_button(head, "清空", self.clear_log, small=True).pack(side="left")
        self.lbl_conn_info = tk.Label(head, text="0 帧 / 0 个 ID", bg=CARD, fg=FAINT, font=UI_S)
        self.lbl_conn_info.pack(side="right")

        wrap = tk.Frame(rbody, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        wrap.pack(fill="both", expand=True)
        cols = ("id", "src", "dst", "ctrl", "cmd", "sub", "msg", "dir", "data", "count")
        self.tree_conn = ttk.Treeview(wrap, columns=cols, show="headings", height=12)
        for c, (t, w) in {"id": ("CAN ID", 96), "src": ("源", 64), "dst": ("目标", 64),
                          "ctrl": ("控制", 48), "cmd": ("命令", 48), "sub": ("子命令", 50),
                          "msg": ("报文", 76), "dir": ("方向", 42),
                          "data": ("最新数据", 180), "count": ("次数", 44)}.items():
            self.tree_conn.heading(c, text=t, anchor="w")
            self.tree_conn.column(c, width=w, anchor="w")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree_conn.yview)
        self.tree_conn.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree_conn.pack(fill="both", expand=True, padx=1, pady=1)
        self.tree_conn.bind("<Double-1>", self._open_detail)
        self.tree_conn.tag_configure("unknown", foreground=FAINT)
        self.tree_conn.tag_configure("tx", foreground=ACCENT)
        self.register_log_tree(self.tree_conn)

        # 协议来源
        pbody = card(host, "协议来源", meta="JSON 协议表")
        info = "%d 条报文 · %d 个信号" % (
            self.proto.stats()["messages"], self.proto.stats()["signals"])
        tk.Label(pbody, text=info, bg=CARD, fg=MUTED, font=UI_S, anchor="w").pack(anchor="w")

        # 全车节点总览（按节点地址表）
        nt = ttk.Treeview(pbody, columns=("addr", "name", "cnt"), show="headings",
                          height=min(13, len(protocol.NODE_CN) + 1))
        nt.heading("addr", text="地址", anchor="w")
        nt.heading("name", text="节点", anchor="w")
        nt.heading("cnt", text="协议报文", anchor="w")
        nt.column("addr", width=70, anchor="w")
        nt.column("name", width=180, anchor="w")
        nt.column("cnt", width=160, anchor="w")
        nt.pack(fill="x", pady=(8, 0))
        known = {}
        for m in self.proto.messages:
            known[m.node] = known.get(m.node, 0) + 1
        for addr, cn in sorted(protocol.NODE_CN.items(), key=lambda kv: int(kv[0], 16)):
            n = int(addr, 16)
            cnt = known.get("0x%02X" % n, 0)
            nt.insert("", "end", values=("0x%02X" % n, cn,
                                         "%d 条" % cnt if cnt else "未收录报文"))

        prow = tk.Frame(pbody, bg=CARD)
        prow.pack(fill="x", pady=(8, 0))
        self.lbl_proto_path = tk.Label(prow, text=self.proto_path, bg=CARD, fg=FAINT,
                                       font=MONO, anchor="w")
        self.lbl_proto_path.pack(side="left")
        flat_button(prow, "载入 DBC…", self.load_dbc, small=True).pack(side="right")

        # 接线
        wbody = card(host, "接线与上电顺序", meta="这一步错，通常收不到帧",
                     desc="CAN_H 接 CAN_H、CAN_L 接 CAN_L、共地；总线两端各 120Ω；500 kbit/s，29 位扩展帧。\n"
                          "先插 USB（确认驱动正常）→ 再给整车上电 → 打开本软件；演示模式下会循环播放示例帧。\n"
                          "同一总线只能有一个 0x0E 源地址：诊断仪与本软件同时在线会冲突。")

    def _auto_setup_cx(self):
        """启动时若找到 VCI 的 ControlCAN.dll 且位宽匹配，直接把驱动/类型/DLL 配好。"""
        p = drivers.find_dll("ControlCAN.dll")
        if not p:
            return
        if drivers.dll_bits(p) != drivers.py_bits():
            return                      # 位宽不匹配就不自动切，免得一开就报错
        self.var_kind.set("vci")
        self._on_kind()
        self.cmb_devtype.set([t for t, v in drivers.VCI_DEV_TYPES if v == 4][0])
        self.var_dll.set(p)
        self.set_status("已自动识别 ControlCAN.dll（类型4 · 索引0 · 通道0 · 500k）。"
                        "插上盒子后点「打开设备」即可。")

    def _fill_devtypes(self, kind):
        if kind == "zcan":
            items = drivers.ZLG_DEV_TYPES
        elif kind == "vci":
            items = drivers.VCI_DEV_TYPES
        else:
            items = [("模拟", 0)]
        self.cmb_devtype["values"] = [t for t, _ in items]
        self._dev_map = {t: v for t, v in items}
        self.var_devtype.set(self.cmb_devtype["values"][0])

    def _on_kind(self):
        self._fill_devtypes(self.var_kind.get())

    def _pick_dll(self):
        p = filedialog.askopenfilename(title="选择 DLL", filetypes=[("DLL", "*.dll")])
        if p:
            self.var_dll.set(p)

    def _auto_dll(self):
        name = "zlgcan.dll" if self.var_kind.get() == "zcan" else "ControlCAN.dll"
        p = drivers.find_dll(name)
        if p:
            self.var_dll.set(p)
            self.set_status("已找到 %s" % p)
        else:
            self.set_status("没找到 %s，请手动浏览。" % name)

    def _preset_cx(self):
        """VCI 一键配置：vci 驱动 + 类型 4 + 自动定位 ControlCAN.dll。"""
        self.var_kind.set("vci")
        self._on_kind()
        self.cmb_devtype.set([t for t, v in drivers.VCI_DEV_TYPES if v == 4][0])
        self.var_index.set("0")
        self.var_chan.set("0")
        p = drivers.find_dll("ControlCAN.dll")
        if p:
            self.var_dll.set(p)
        b = drivers.dll_bits(p) if p else None
        if p and b == 32 and drivers.py_bits() == 64:
            self.set_status("已定位 DLL，但它是 32 位、当前 Python 是 64 位 → 会被 Windows 拒绝加载。"
                            "请用 32 位解释器启动，或安装 32 位 Python。")
        elif p:
            self.set_status("VCI 配置就绪：类型4 · 索引0 · 通道0 · 500k · %s" % p)
        else:
            self.set_status("没找到 ControlCAN.dll，请浏览到配套开发包目录选择。")

    def _show_bits(self):
        try:
            p = self.var_dll.get().strip()
            if not p or not os.path.isfile(p):
                self.lbl_bits.config(
                    text="Python %d 位 · 未选择 DLL" % drivers.py_bits(), fg=FAINT)
                return
            b = drivers.dll_bits(p)
            pb = drivers.py_bits()
            if b == pb:
                self.lbl_bits.config(text="Python %d 位 · DLL %d 位 ✓ 可以加载" % (pb, b), fg=GOOD)
            else:
                self.lbl_bits.config(
                    text="Python %d 位 · DLL %s 位 ✗ 不兼容：Windows 会报 WinError 193。"
                         "装 32 位 Python 后 run.bat 会自动用它，或使用 64 位 DLL。" % (
                             pb, b or "?"), fg=BAD)
        except Exception:
            pass

    def load_dbc(self):
        p = filedialog.askopenfilename(title="载入 DBC", filetypes=[("DBC", "*.dbc")])
        if not p:
            return
        try:
            newp = protocol.Protocol.load(p)
        except Exception as e:
            messagebox.showerror("DBC 解析失败", str(e))
            return
        self.proto = newp
        self.proto_path = p
        self.lbl_proto_path.config(text=p)
        self.side_proto.config(text="协议：DBC+协议表  %d 报文 / %d 信号" % (
            newp.stats()["messages"], newp.stats()["signals"]))
        self._rebuild_pages()

    def _rebuild_pages(self):
        cur = self.current_page or "switch"
        for p in self.pages.values():
            p.destroy()
        self.value_widgets.clear()
        self.switch_vars.clear()
        self.switch_state_lbl.clear()
        self.current_labels.clear()
        self.kpi.clear()
        self.latest.clear()
        self.log_trees = []
        self.current_page = None
        self._build_pages()
        self.select(cur)
        self.set_status("协议已切换：%s" % self.proto_path)

    # ======================================================= 手工发送页
    def _page_send(self, host):
        body = card(host, "自由组帧", meta="ID = 源<<24 | 目标<<19 | 控制码<<16 | 命令<<8 | 子命令",
                    desc="控制码：0 写 · 1 读 · 2 正常应答 · 3 错误应答 · 7 周期发布（目标 0x1F）。\n"
                         "0x20/0x01 会写 Flash，别高频刷；演示密钥命令未确认前不要随意发。")
        r1 = tk.Frame(body, bg=CARD)
        r1.pack(fill="x", pady=2)
        self.var_src = tk.StringVar(value="0x0E")
        self.var_dst = tk.StringVar(value="0x1F")
        self.var_ctrl = tk.StringVar(value="0")
        self.var_cmd = tk.StringVar(value="0x20")
        self.var_sub = tk.StringVar(value="0x01")
        for label, var, w in [("源地址", self.var_src, 7), ("目标节点", self.var_dst, 7),
                              ("控制码", self.var_ctrl, 5), ("命令码", self.var_cmd, 7),
                              ("子命令", self.var_sub, 7)]:
            tk.Label(r1, text=label, bg=CARD, fg=MUTED, font=UI_S).pack(side="left", padx=(0, 4))
            if label == "控制码":
                ttk.Combobox(r1, textvariable=var, values=["0", "1", "2", "3", "7"],
                             width=w, state="readonly").pack(side="left", padx=(0, 12))
            else:
                ttk.Entry(r1, textvariable=var, width=w).pack(side="left", padx=(0, 12))

        r2 = tk.Frame(body, bg=CARD)
        r2.pack(fill="x", pady=(8, 2))
        tk.Label(r2, text="数据 8 字节 (Hex)", bg=CARD, fg=MUTED, font=UI_S).pack(side="left")
        self.var_payload = tk.StringVar(value="FF FF FF FF FF FF FF FF")
        ttk.Entry(r2, textvariable=self.var_payload, width=40).pack(side="left", padx=8)
        flat_button(r2, "计算 ID", self._calc_id, small=True).pack(side="left", padx=4)
        self.lbl_id = tk.Label(r2, text="ID = 0x00000000", bg=CARD, fg=ACCENT, font=MONO)
        self.lbl_id.pack(side="left", padx=10)
        flat_button(r2, "发送", self.send_frame, primary=True, small=True).pack(side="right")

        quick = tk.Frame(body, bg=CARD)
        quick.pack(fill="x", pady=(12, 2))
        tk.Label(quick, text="快捷", bg=CARD, fg=MUTED, font=UI_S).pack(side="left", padx=(0, 8))
        for text, dst, ctrl, cmd, sub in [
                ("读 MC 设置 0x20/0x01", 0x04, 1, 0x20, 0x01),
                ("读 MC 实时 0x23/0x01", 0x04, 1, 0x23, 0x01),
                ("读 BMS 信息 0x22/0x01", 0x03, 1, 0x22, 0x01),
                ("读 BCM 状态 0x22/0x01", 0x08, 1, 0x22, 0x01)]:
            flat_button(quick, text,
                        lambda a=dst, b=ctrl, c=cmd, d=sub: self._quick(a, b, c, d),
                        small=True).pack(side="left", padx=(0, 6))
        self._calc_id()

    def _frame_id(self):
        def num(s, d=0):
            try:
                return int(str(s), 0)
            except ValueError:
                return d
        return write.frame_id(num(self.var_src.get()), num(self.var_dst.get()),
                              num(self.var_ctrl.get()), num(self.var_cmd.get()),
                              num(self.var_sub.get()))

    def _calc_id(self):
        cid = self._frame_id()
        self.lbl_id.config(text="ID = 0x%08X" % cid)
        return cid

    # ---------------------------------------------------------- 连接页：USBCANTOOL 式发送
    def _conn_parse(self):
        """'0E1F2001' / '0x0E1F2001' → (can_id, ok)"""
        txt = (self.var_conn_id.get() or "").strip().replace(" ", "").replace("_", "")
        if txt.lower().startswith("0x"):
            txt = txt[2:]
        try:
            cid = int(txt, 16)
        except ValueError:
            return None
        return cid if 0 <= cid <= 0x1FFFFFFF else None

    def _parse_conn_id(self):
        cid = self._conn_parse()
        if cid is None:
            if hasattr(self, "lbl_conn_parse"):
                self.lbl_conn_parse.config(text="ID 需为 8 位十六进制", fg=BAD)
            return
        src = (cid >> 24) & 0x1F
        dst = (cid >> 19) & 0x1F
        ctrl = (cid >> 16) & 0x07
        cmd = (cid >> 8) & 0xFF
        sub = cid & 0xFF
        m, _s, _d, _c, _cm, _sb, how = self.proto.lookup(cid)
        txt = "%s → %s · %s · 0x%02X/0x%02X · %s" % (
            self.proto.node_label(src), self.proto.node_label(dst),
            self.proto.ctrl_label(ctrl), cmd, sub,
            (m.cn if m else "协议未收录"))
        self.lbl_conn_parse.config(text=txt, fg=TEXT if m else FAINT)

    def _conn_payload(self):
        toks = (self.var_conn_data.get() or "").replace(",", " ").split()
        vals = [int(t, 16) for t in toks]
        try:
            dlc = int(self.var_conn_dlc.get())
        except ValueError:
            dlc = len(vals)
        dlc = max(0, min(8, dlc))
        data = bytes(vals[:dlc])
        return data.ljust(dlc, b"\xFF")

    def _conn_frame(self):
        cid = self._conn_parse()
        if cid is None:
            messagebox.showwarning("帧 ID", "帧 ID 需为 8 位十六进制，例如 0E1F2001。")
            return None
        try:
            data = self._conn_payload()
        except ValueError:
            messagebox.showwarning("数据", "数据要填十六进制字节，例如 FF FF FF FF FF FF FF FF。")
            return None
        return decoder.Frame(cid, data, len(data), direction="TX")

    def conn_send_frame(self):
        f = self._conn_frame()
        if f is None:
            return
        ok = self.send_frame_obj(f)
        self.set_status(("已发送 " if ok else "离线组帧 ") + "%s [%s]" % (f.id_str, f.data_str))

    def _toggle_conn_loop(self):
        if self._loop_job:
            try:
                self.after_cancel(self._loop_job)
            except Exception:
                pass
            self._loop_job = None
        if self.var_conn_loop.get():
            self._conn_loop_tick()
            self.set_status("周期发送已启动，取消勾选即停止。")

    def _conn_loop_tick(self):
        if not self.var_conn_loop.get():
            self._loop_job = None
            return
        self.conn_send_frame()
        try:
            ms = max(10, int(self.var_conn_cycle.get()))
        except ValueError:
            ms = 100
        self._loop_job = self.after(ms, self._conn_loop_tick)

    def send_frame(self):
        try:
            payload = self.var_payload.get().replace(",", " ").split()
            data = bytes(int(x, 16) for x in payload)[:8]
            cid = self._calc_id()
            f = decoder.Frame(cid, data, len(data), direction="TX")
            ok = self.send_frame_obj(f)
            self.set_status(("已发送 " if ok else "离线组帧 ") + "%s [%s]" % (f.id_str, f.data_str))
        except Exception as e:
            messagebox.showerror("发送失败", str(e))

    def _quick(self, dst, ctrl, cmd, sub):
        self.var_dst.set("0x%02X" % dst)
        self.var_ctrl.set(str(ctrl))
        self.var_cmd.set("0x%02X" % cmd)
        self.var_sub.set("0x%02X" % sub)
        self.var_payload.set("00 00 00 00 00 00 00 00")
        self.send_frame()

    # ======================================================= OTA 页
    def _page_ota(self, host):
        body = card(host, "OTA 升级（预演）", meta="0x10/0x01~0x07 命令族",
                    desc="协议里预留了 OTA 命令族（文件长度 / CRC32 / 包序号 / 包数据 / 校验 / 结束 / 擦除），"
                         "但缺三样必要条件，缺了就必然刷坏控制器，所以这一页先留成说明：\n"
                         "① Bootloader 进入条件（密钥、跳转命令、是否要断电重上）\n"
                         "② 每包应答格式、超时与重发次数、失败回滚策略\n"
                         "③ 刷写窗口期其他节点是否需静默\n"
                         "拿到完整 Bootloader 说明与一份成功升级的完整报文后，这一页可直接接上现有收发框架。")
        self.txt_ota = tk.Text(body, height=10, bg="#FBFAF6", fg=MUTED, font=MONO,
                               bd=0, highlightbackground=LINE, highlightthickness=1,
                               padx=10, pady=8)
        self.txt_ota.pack(fill="both", expand=True, pady=(4, 0))
        self.txt_ota.insert("1.0", "// 刷写过程日志（预留）\n")
        self.txt_ota.config(state="disabled")

    # ---------------------------------------------------------- 设备
    def open_device(self):
        kind = self.var_kind.get()
        self.close_device()
        try:
            if kind == "demo":
                self.player = drivers.ReplayPlayer(drivers.demo_frames(), self.rx_queue,
                                                   speed=1.0, loop=True,
                                                   on_error=lambda e: self.set_status(str(e)))
                self.player.start()
                self._set_conn("模拟运行", WARN)
                self.set_status("模拟模式：示例帧循环播放（演示数据），用来核对界面与解码。")
                return
            be = drivers.open_backend(kind, self.var_dll.get().strip() or None,
                                      self._dev_map.get(self.var_devtype.get(), 4),
                                      int(self.var_index.get()), int(self.var_chan.get()),
                                      int(self.var_baud.get()))
            be.open()
            self.backend = be
            self.receiver = drivers.Receiver(be, self.rx_queue,
                                             on_error=lambda e: self.set_status("接收异常：%s" % e))
            self.receiver.start()
            self._set_conn("已连接", GOOD)
            self.set_status("已打开 %s，%s bit/s，等待帧…" % (be.name, self.var_baud.get()))
        except Exception as e:
            self._set_conn("连接失败", BAD)
            self.set_status("打开失败：%s" % e)
            if not getattr(self, "quiet_open", False):
                messagebox.showerror("打开设备失败", str(e))

    def auto_open(self, retry=None):
        """启动即连；失败不弹框，隔 3 秒再试（盒子插上后自动连上并开始收帧）。"""
        self.quiet_open = True
        try:
            self.open_device()
        finally:
            self.quiet_open = False
        if self.backend is not None or self.player is not None:
            return
        left = "无限" if retry is None else str(retry)
        self.set_status("未检测到硬件盒子，3 秒后重试（剩 %s 次）；把盒子插上就会自动连上并开始收帧。" % left)
        if retry is None:
            self.after(3000, lambda: self.auto_open(None))
        elif retry > 0:
            self.after(3000, lambda: self.auto_open(retry - 1))

    def close_device(self):
        if self.player is not None:
            self.player.stop()
            self.player = None
        if self.receiver is not None:
            self.receiver.stop()
            self.receiver = None
        if self.backend is not None:
            try:
                self.backend.close()
            except Exception:
                pass
            self.backend = None
        self._set_conn("未连接", MUTED)

    def _set_conn(self, text, color):
        dot = "●  " + text
        try:
            self.side_dot.config(text=dot, fg=color)
            self.chip.config(text=dot, fg=color)
            self.lbl_dev_state.config(text=text)
        except Exception:
            pass

    # ---------------------------------------------------------- 主循环
    def set_status(self, text):
        try:
            self.lbl_status.config(text=text)
        except Exception:
            pass

    def pump(self):
        n = 0
        try:
            while n < 400:
                f = self.rx_queue.get_nowait()
                n += 1
                self._handle_frame(f)
        except queue.Empty:
            pass
        self._tick()
        self.after(60, self.pump)

    def _handle_frame(self, f):
        d = decoder.decode(f, self.proto)
        self.total_frames += 1
        self.frame_times.append(time.time())

        if f.direction != "TX":
            if d.message is not None:
                self.latest[d.message.key] = {
                    "d": d, "ts": time.time(), "n": self.latest.get(d.message.key, {}).get("n", 0) + 1}

        if not self.paused:
            self.decoded_log.append(d)
            if len(self.decoded_log) > 6000:
                del self.decoded_log[:2000]
            self._append_log_row(d, len(self.decoded_log))

        if d.message is not None and f.direction != "TX":
            self._update_values(d)

    def _append_log_row(self, d, no=None):
        fr = d.frame
        g = self.log_groups.get(fr.can_id)
        if g is None:
            g = {"d": d, "count": 0, "dir": fr.direction}
            self.log_groups[fr.can_id] = g
        g["count"] += 1
        g["dir"] = fr.direction
        g["d"] = d
        tag = ()
        if d.unknown:
            tag = ("unknown",)
        elif fr.direction == "TX":
            tag = ("tx",)
        # 表里只放原始代码：节点地址 / 控制码 / 命令·子命令；
        # 节点中文名、报文名、字段解释一律进双击详情窗，避免一行塞两遍注释。
        src = "0x%02X" % d.src
        dst = "0x%02X" % d.dst
        ctrl = "0x%X" % d.ctrl
        if d.message:
            msg = "%s/%s" % (d.message.cmd[2:].upper(), d.message.sub[2:].upper())
        else:
            msg = ""
        values = (fr.id_str, src, dst, ctrl, "0x%02X" % d.cmd, "0x%02X" % d.sub,
                  msg, g["dir"], fr.data_str, str(g["count"]))
        iid = fr.id_str
        for tv in getattr(self, "log_trees", None) or [self.tree_log]:
            try:
                if tv.exists(iid):
                    tv.item(iid, values=values, tags=tag)
                else:
                    tv.insert("", "end", iid=iid, tags=tag, values=values)
                if self.chk_auto.get():
                    tv.see(iid)
            except tk.TclError:
                pass

    def _update_values(self, d):
        m = d.message
        for f in d.fields:
            widgets = self.value_widgets.get((m.key, f.sig.name))
            if not widgets:
                continue
            for lbl, sig, mode in widgets:
                text, fg = self._fmt(sig, f, mode)
                old = ""
                try:
                    old = lbl.cget("text")
                except tk.TclError:
                    continue
                lbl.config(text=text)
                if lbl in self._flash_jobs:      # 正在跳字：颜色交给闪烁回调
                    self._flash_base[lbl] = fg
                    continue
                lbl.config(fg=fg)
                if old not in ("", "—") and old != text and fg not in (FAINT,):
                    self._flash_value(lbl, fg)
        # 写页“广播当前”与勾选状态回读
        for (wkey, wname), (bkey, bname) in self.counterpart.items():
            if bkey != m.key:
                continue
            f = d.field(bname)
            if f is None:
                continue
            self._sync_write_state(wkey, wname, f)

    def _flash_value(self, lbl, base_fg):
        """数值变化后红字跳动 3 秒（300 ms 一档，共 10 档），跳完恢复原色。"""
        self._flash_base[lbl] = base_fg

        def tick(n=0):
            if n >= 10:
                try:
                    lbl.config(fg=self._flash_base.get(lbl, base_fg))
                except tk.TclError:
                    pass
                self._flash_jobs.pop(lbl, None)
                self._flash_base.pop(lbl, None)
                return
            try:
                lbl.config(fg=BAD if n % 2 == 0 else self._flash_base.get(lbl, base_fg))
            except tk.TclError:
                self._flash_jobs.pop(lbl, None)
                return
            self._flash_jobs[lbl] = lbl.after(300, lambda: tick(n + 1))

        tick(0)

    def _sync_write_state(self, wkey, wname, f):
        msg = self.proto.by_key(*wkey)
        sig = msg.signal(wname)
        if sig is None:
            return
        if f.invalid:
            text, fg = "无效（FF）", FAINT
            if (wkey, wname) in self.switch_state_lbl:
                self.switch_state_lbl[(wkey, wname)].config(text="—  控制器返回无效", fg=FAINT)
            if (wkey, wname) in self.current_labels:
                self.current_labels[(wkey, wname)].config(text="广播当前：无效", fg=FAINT)
            return
        if (wkey, wname) in self.switch_vars:
            self.switch_vars[(wkey, wname)].set(bool(f.raw))
            self.switch_state_lbl[(wkey, wname)].config(
                text="●  %s" % (f.text or ("开" if f.raw else "关")),
                fg=GOOD if f.raw else MUTED)
        if (wkey, wname) in self.current_labels:
            txt, _fg = self._fmt(sig, f)
            self.current_labels[(wkey, wname)].config(text="广播当前：%s" % txt, fg=MUTED)

    def _fmt(self, sig, f, mode="auto"):
        if f.invalid:
            return "无效", FAINT
        if sig.enum:
            txt = f.text or "—"
            # 枚举文案只是“中文名+数字”的 → 直接显示数值
            if (sig.cn[:2] == txt[:2] and txt.endswith(str(f.raw))
                    and len(txt) > len(str(f.raw)) and "无效" not in txt):
                num = "%.4g" % f.phys
                return (num + (" " + sig.unit if sig.unit else "")), TEXT
            if "未定义" in txt:
                return txt, WARN
            if mode == "fault" or ("故障" in txt and "正常" not in txt):
                return txt, BAD if f.raw else GOOD
            return txt, TEXT if f.raw else MUTED
        if f.phys is None:
            return "—", FAINT
        if sig.unit:
            return "%.4g %s" % (f.phys, sig.unit), TEXT
        return ("%d" % int(f.phys)) if abs(f.phys - int(f.phys)) < 1e-9 else ("%.3f" % f.phys), TEXT

    def _tick(self):
        now = time.time()
        self.frame_times = [t for t in self.frame_times if now - t < 1.0]
        rate = len(self.frame_times)
        self.side_rate.config(text="%d 帧/s · 累计 %d" % (rate, self.total_frames))
        if self.current_page == "log":
            self.lbl_log_info.config(text="%d 帧 / %d 个 ID" % (
                len(self.decoded_log), len(self.log_groups)))
        if hasattr(self, "lbl_conn_info"):
            self.lbl_conn_info.config(text="%d 帧 / %d 个 ID" % (
                len(self.decoded_log), len(self.log_groups)))
        self._update_kpi()
        self._dim_stale(now)

    def _update_kpi(self):
        for name, lbl in self.kpi.items():
            val, note, invalid = "—", "", False
            for st in self.latest.values():
                d = st["d"]
                f = None
                for x in d.fields:
                    if x.sig.cn == name or x.sig.name == name:
                        f = x
                        break
                if f is None or f.phys is None:
                    continue
                if f.invalid:
                    invalid = True
                    continue
                val = ("%.4g" % f.phys) if (f.sig.factor != 1 or f.sig.offset) \
                    else ("%d" % int(f.phys))
                if f.sig.offset:
                    # 温度/电流这类带偏移的信号，卡上直接标原始值
                    note = "原始 %d · 偏移 %+g" % (f.raw, f.sig.offset)
                break
            if val == "—" and invalid:
                val = "无效"
            try:
                old = lbl.cget("text")
                lbl.config(text=val)
                base = FAINT if val in ("—", "无效") else TEXT
                if lbl in self._flash_jobs:
                    self._flash_base[lbl] = base
                else:
                    lbl.config(fg=base)
                    if val not in ("—", "无效", "") and old not in ("", "—") and old != val:
                        self._flash_value(lbl, base)
                n = self.kpi_note.get(name)
                if n is not None:
                    n.config(text=note)
            except Exception:
                pass

    def _dim_stale(self, now):
        for key, st in list(self.latest.items()):
            m = self.proto.by_key(*key)
            limit = max(1.5, (m.cycle_ms or 200) * 3 / 1000.0) if m else 1.5
            if now - st["ts"] > limit:
                for sig in (m.signals if m else []):
                    for lbl, s, mode in self.value_widgets.get((key, sig.name), []):
                        if lbl in self._flash_jobs:
                            continue
                        if lbl.cget("fg") not in (FAINT, BAD, GOOD, MUTED):
                            lbl.config(fg=MUTED)

    def on_close(self):
        try:
            self.close_device()
        except Exception:
            pass
        self.destroy()


def run(proto_path=None):
    app = App(proto_path)
    if os.environ.get("CANHOST_AUTOCONNECT") == "1":
        # 启动即打开设备并开始收帧
        app.after(300, lambda: app.auto_open(None))
    app.mainloop()
