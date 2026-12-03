# -*- coding: utf-8 -*-
"""协议库：加载 protocol.json 或直接解析 .dbc，按 29 位扩展帧 ID 定位报文与信号。"""
import json
import os


class Signal(object):
    __slots__ = ("name", "cn", "en", "start", "length", "factor", "offset", "offset_text",
                 "unit", "enum", "bitmap", "invalid", "signed", "dtype", "kind", "receive",
                 "reserved", "endian")

    def __init__(self, d):
        self.name = d.get("name", "")
        self.cn = d.get("cn", "")
        self.en = d.get("en", "")
        self.start = int(d.get("start", 0))
        self.length = int(d.get("len", 8))
        self.factor = float(d.get("factor", 1.0) or 1.0)
        self.offset = float(d.get("offset", 0.0) or 0.0)
        self.offset_text = d.get("offset_text", "")
        self.unit = d.get("unit", "")
        self.enum = d.get("enum", {}) or {}
        self.bitmap = [tuple(x) for x in (d.get("bitmap", []) or [])]
        self.invalid = d.get("invalid", []) or []
        self.signed = bool(d.get("signed"))
        self.dtype = d.get("dtype", "")
        self.kind = d.get("kind", "")
        self.receive = d.get("receive", "")
        self.reserved = bool(d.get("reserved"))
        self.endian = d.get("endian", "motorola")

    @property
    def bit_span(self):
        if self.endian == "intel":
            return "%d~%d" % (self.start, self.start + self.length - 1)
        # Motorola：起始位是 MSB，向低位展开
        end = self.start - self.length + 1
        return "%d→%d" % (self.start, end)

    @property
    def byte_span(self):
        ids = []
        if self.endian == "intel":
            ids = [self.start // 8, (self.start + self.length - 1) // 8]
        else:
            ids = [self.start // 8, (self.start - self.length + 1) // 8]
        lo, hi = min(ids), max(ids)
        return "byte%d" % lo if lo == hi else "byte%d-%d" % (lo, hi)

    @property
    def label(self):
        return self.cn or self.name

    @property
    def title(self):
        if self.cn and self.cn != self.name:
            return "%s  %s" % (self.cn, self.name)
        return self.name

    def on_off_text(self):
        """布尔/开关类：返回 (开时文案, 关时文案)。"""
        on = self.enum.get("1", "开启")
        off = self.enum.get("0", "关闭")
        return on, off

    def on_off_raw(self):
        """开关类信号“开/关”对应的原始值。

        演示协议里有两套写法：
          * 功能开关设置：0x00 关闭 / 0x01 开启 / 0x03 无效
          * 功能控制（灯控等）：0x00 No Request / 0x01 Request ON / 0x02 Request OFF
        勾选框要发对值，不能一律 1/0。
        """
        on = off = None
        for raw, txt in self.choices():
            t = txt.lower()
            if on is None and ("turn on" in t or "request on" in t or "开启" in txt
                               or "常亮" in txt):
                on = raw
            if off is None and ("turn off" in t or "request off" in t or "关闭" in txt
                                or "熄灭" in txt):
                off = raw
        return (1 if on is None else on), (0 if off is None else off)

    @property
    def is_switch(self):
        """能不能用方框勾选：只有“开 / 关 / 无效”这几种取值，且位宽 ≤ 3。"""
        if self.length > 3 or not self.enum:
            return False
        vals = set(self.choices())
        if len(vals) == 2 and all(r in (0, 1) for r, _ in vals):
            return True
        on, off = self.on_off_raw()
        on_txt = self.enum.get(str(on), "")
        off_txt = self.enum.get(str(off), "")
        if not on_txt or not off_txt:
            return False
        # 其余取值必须都是“无效 / 保留 / 无请求”这类，否则是枚举而不是开关
        for raw, txt in vals:
            if raw in (on, off):
                continue
            t = txt.lower()
            if not ("invalid" in t or "reserved" in t or "无效" in txt or "保留" in txt
                    or "no request" in t):
                return False
        return True

    def choices(self):
        """枚举可选项（按原始值排序），返回 [(raw, text)]。"""
        out = []
        for k, v in self.enum.items():
            try:
                out.append((int(k), v))
            except ValueError:
                continue
        return sorted(out)


class Message(object):
    __slots__ = ("node", "dst", "node_name", "sender", "cmd", "sub", "name", "cn", "type", "period",
                 "cycle_ms", "direction", "id_publish", "id_query", "id_ack", "id_write",
                 "signals", "dbc_name", "src", "aliases")
    def __init__(self, d):
        self.node = d["node"]
        self.dst = d.get("dst", "0x00")
        self.node_name = d.get("node_name", "") or d.get("sender", "")
        self.sender = d.get("sender", "")
        self.cmd = d["cmd"]
        self.sub = d["sub"]
        self.name = d.get("name", "")
        self.cn = d.get("cn", "") or self.name
        self.type = d.get("type", "")
        self.period = d.get("period", "")
        self.cycle_ms = int(d.get("cycle_ms", 0) or 0)
        self.direction = d.get("direction", "")
        self.id_publish = d.get("id_publish", "")
        self.id_query = d.get("id_query", "")
        self.id_ack = d.get("id_ack", "")
        self.id_write = d.get("id_write", "")
        self.dbc_name = d.get("dbc_name", "")
        self.src = d.get("src", "")
        self.aliases = list(d.get("aliases") or [])
        self.signals = [Signal(s) for s in d.get("signals", [])]

    @property
    def key(self):
        return (self.node, self.dst, self.cmd, self.sub)

    @property
    def title(self):
        return "%s %s/%s %s" % (self.node, self.cmd, self.sub, self.cn)

    @property
    def is_write(self):
        return int(self.cmd, 16) in (0x20, 0x21)

    @property
    def is_info(self):
        if int(self.cmd, 16) == 0x22:
            return True
        # 通用信息查询（版本号 0x01/0x01、SN 0x01/0x02）也是只读信息类
        return self.node == "0x00" and int(self.cmd, 16) == 0x01

    @property
    def is_live(self):
        return int(self.cmd, 16) == 0x23

    def signal(self, name):
        for s in self.signals:
            if s.name == name:
                return s
        return None

    def fault_signals(self):
        return [s for s in self.signals if ("fault" in s.name.lower() or "故障" in s.cn)]

    def state_signals(self):
        return [s for s in self.signals if s not in self.fault_signals()]


# 演示总线节点地址表（通用行业名）。
NODE_CN = {
    "0x00": "通用命令（任意节点应答）",
    "0x03": "BMS 电池管理",
    "0x04": "MC 电机控制器",
    "0x06": "HMI 仪表",
    "0x08": "BCM 灯控盒",
    "0x0e": "上位机 / 诊断",
    "0x1f": "广播",
}


class Protocol(object):
    def __init__(self, doc):
        self.doc = doc
        self.meta = doc.get("meta", {})
        self.nodes = doc.get("nodes", {})
        self.ctrl = doc.get("control_codes", {})
        self.messages = [Message(m) for m in doc.get("messages", [])]
        self._by_key = {m.key: m for m in self.messages}
        self._by_nodst = {}
        self._by_node = {}
        for m in self.messages:
            self._by_nodst.setdefault((m.node, m.cmd, m.sub), []).append(m)
            self._by_node.setdefault((m.node, m.cmd, m.sub), m)   # 写帧：按目标节点匹配
        self._generic = {}
        for m in self.messages:                   # 通用命令（版本号 / SN / 密钥）：按命令匹配
            if m.node == "0x00":
                self._generic.setdefault((m.cmd, m.sub), m)

    @classmethod
    def load(cls, path=None):
        if path is None:
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            path = os.path.join(root, "protocol", "protocol.json")
        if path.lower().endswith(".dbc"):
            from . import dbc
            return cls(dbc.parse_to_doc(path))
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    # ---------- 查询 ----------
    def by_key(self, *k):
        if len(k) == 4:
            return self._by_key.get(tuple(k))
        if len(k) == 3:
            cand = self._by_nodst.get(tuple(k))
            return cand[0] if cand else None
        return None

    def lookup(self, can_id):
        src = (can_id >> 24) & 0x1F
        dst = (can_id >> 19) & 0x1F
        ctrl = (can_id >> 16) & 0x07
        cmd = (can_id >> 8) & 0xFF
        sub = can_id & 0xFF
        node = "0x%02X" % src
        m = self._by_key.get((node, "0x%02X" % dst, "0x%02X" % cmd, "0x%02X" % sub))
        if m is not None:
            return m, src, dst, ctrl, cmd, sub, "节点精确匹配"
        cand = self._by_nodst.get((node, "0x%02X" % cmd, "0x%02X" % sub))
        if cand and len(cand) == 1 and cand[0].dst == "0x%02X" % dst:
            return cand[0], src, dst, ctrl, cmd, sub, "节点匹配（目标一致）"
        # 写入帧：上位机 0x0E → 目标节点；报文本身是 0x1F 广播定义，按目标节点找回
        m2 = self._by_node.get(("0x%02X" % dst, "0x%02X" % cmd, "0x%02X" % sub))
        if m2 is not None:
            return m2, src, dst, ctrl, cmd, sub, "写入帧（按目标节点匹配）"
        # 节点自广播的「设置回读」：与它自己的设置帧同命令同布局（如 BCM 0x08/0x08/0x20/0x01）
        if ctrl == 7:
            for m3 in self._by_nodst.get((node, "0x%02X" % cmd, "0x%02X" % sub), []):
                if m3.dst == node:
                    return m3, src, dst, ctrl, cmd, sub, "同节点回读（按设置帧布局）"
        g = self._generic.get(("0x%02X" % cmd, "0x%02X" % sub))
        if g is not None:
            return g, src, dst, ctrl, cmd, sub, "通用命令"
        return None, src, dst, ctrl, cmd, sub, "未匹配"

    def node_name(self, addr):
        if isinstance(addr, int):
            addr = "0x%02X" % addr
        return self.nodes.get(addr) or NODE_CN.get(addr.lower(), "")

    def node_label(self, node):
        if isinstance(node, int):
            node = "0x%02X" % node
        up = node.upper().replace("0X", "0x")
        name = NODE_CN.get(up.lower()) or self.nodes.get(up) or "未知节点"
        return "%s (%s)" % (name, up)

    def ctrl_label(self, ctrl):
        n = self.ctrl.get("0x%x" % ctrl, "")
        return "0x%X %s" % (ctrl, n) if n else "0x%X" % ctrl

    def ctrl_name(self, ctrl):
        return self.ctrl.get("0x%x" % ctrl, "")

    def messages_by(self, kind=None, node=None):
        out = []
        for m in self.messages:
            if node and m.node != node:
                continue
            if kind == "write" and not m.is_write:
                continue
            if kind == "info" and not m.is_info:
                continue
            if kind == "live" and not m.is_live:
                continue
            out.append(m)
        return out

    def stats(self):
        return {"messages": len(self.messages),
                "signals": sum(len(m.signals) for m in self.messages),
                "nodes": len(self.nodes)}
