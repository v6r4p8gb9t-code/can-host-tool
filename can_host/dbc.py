# -*- coding: utf-8 -*-
"""通用 .dbc 解析器：不依赖 cantools，标准库正则解析，产出与 protocol.json 同构的字典。

支持：BO_ / SG_ / VAL_ / VAL_TABLE_ / CM_ SG_ / CM_ BO_ / BA_ "GenMsgCycleTime"
中文注释在 CM_ 里，文件编码可能是 GBK，先试 UTF-8 再退 GBK。
本模块只保留通用解析能力，报文中文名在缺少注释时按节点 / 命令 / 子命令补。
"""
import os
import re

BU_RE = re.compile(r"^BO_\s+(\d+)\s+(\w+)\s*:\s*(\d+)\s+(\w+)", re.M)
SG_RE = re.compile(
    r"SG_\s+(\w+)\s*(?:M|m\d+M?)?\s*:\s*(\d+)\|(\d+)@([01])([+-])\s*"
    r"\(\s*([-\d.eE+]+)\s*,\s*([-\d.eE+]+)\s*\)\s*"
    r"\[\s*([-\d.eE+]*)\s*\|\s*([-\d.eE+]*)\s*\]\s*"
    r'"(.*?)"\s*(.*)')
VAL_RE = re.compile(r"^VAL_\s+(\d+)\s+(\w+)\s+(.*?);", re.M | re.S)
VAL_TABLE_RE = re.compile(r"^VAL_TABLE_\s+(\w+)\s+(.*?);", re.M | re.S)
CM_SG_RE = re.compile(r'CM_\s+SG_\s+(\d+)\s+(\w+)\s+"(.*?)"\s*;', re.S)
CM_BO_RE = re.compile(r'CM_\s+BO_\s+(\d+)\s+"(.*?)"\s*;', re.S)
CYCLE_RE = re.compile(r'BA_\s+"GenMsgCycleTime"\s+BO_\s+(\d+)\s+(\d+)\s*;')

CTRL_NAMES = {0: "点对点写", 1: "点对点读", 2: "正常应答", 3: "错误应答",
              4: "长数据起始", 5: "长数据传输", 6: "长数据结束", 7: "周期发布"}


def _read_text(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("gbk", "replace")


def _to_int(s):
    s = (s or "").strip()
    if not s:
        return 0
    try:
        return int(s, 0)
    except ValueError:
        try:
            return int(float(s))
        except ValueError:
            return 0


def _parse_val_pairs(text):
    """'3 "无响应" 2 "互认成功" 1 "xx"' -> {'3':'无响应', ...}"""
    out = {}
    for m in re.finditer(r'(-?\d+)\s+"(.*?)"', text, re.S):
        out[m.group(1)] = m.group(2).strip()
    return out


def parse_to_doc(path):
    s = _read_text(path)

    tables = {m.group(1): _parse_val_pairs(m.group(2)) for m in VAL_TABLE_RE.finditer(s)}

    cm_sg = {}
    for m in CM_SG_RE.finditer(s):
        cm_sg[(int(m.group(1)), m.group(2))] = " ".join(m.group(3).split())
    cm_bo = {int(m.group(1)): " ".join(m.group(2).split()) for m in CM_BO_RE.finditer(s)}
    cycles = {int(m.group(1)): int(m.group(2)) for m in CYCLE_RE.finditer(s)}

    # 信号枚举：VAL_ 可能是直接值，也可能引用 VAL_TABLE_
    sig_vals = {}
    for m in VAL_RE.finditer(s):
        raw_id, sig, body = int(m.group(1)), m.group(2), m.group(3).strip()
        if body in tables:
            sig_vals[(raw_id, sig)] = dict(tables[body])
        else:
            pairs = _parse_val_pairs(body)
            if pairs:
                sig_vals[(raw_id, sig)] = pairs

    # 报文块
    starts = [(m.start(), m) for m in BU_RE.finditer(s)]
    doc = {"meta": {}, "control_codes": {("0x%x" % k): v for k, v in CTRL_NAMES.items()},
           "nodes": {}, "messages": []}

    node_names = {}
    for raw, name, dlc, sender in [(m.group(1), m.group(2), m.group(3), m.group(4)) for _, m in starts]:
        raw = int(raw)
        ext_id = raw & 0x1FFFFFFF
        node = (ext_id >> 24) & 0x1F
        dst = (ext_id >> 19) & 0x1F
        cmd = (ext_id >> 8) & 0xFF
        sub = ext_id & 0xFF
        node_key = "0x%02X" % node
        cn = cm_bo.get(raw) or "%s 报文 0x%02X/0x%02X" % (sender, cmd, sub)

        start_pos = s.find("BO_ %d" % raw)
        end_pos = s.find("\nBO_ ", start_pos + 4)
        if end_pos < 0:
            end_pos = len(s)
        block = s[start_pos:end_pos]

        signals = []
        for sm in SG_RE.finditer(block):
            sname, start, length, order, sign, factor, offset, vmin, vmax, unit, rest = sm.groups()
            sender_recv = rest.strip()
            scn = cm_sg.get((raw, sname), "")
            # 注释里“中文 + 英文长名”混排的，只留中文主名
            if scn and re.search(r"[A-Za-z]{3,}", scn) and re.search(r"[\u4e00-\u9fff]", scn):
                head = re.split(r"\s+(?=[A-Za-z]{3,})", scn)[0].strip()
                if head:
                    scn = head
            sig = {
                "name": sname,
                "cn": scn,
                "en": "",
                "start": int(start),
                "len": int(length),
                "endian": "motorola" if order == "0" else "intel",
                "signed": sign == "-",
                "factor": float(factor),
                "offset": float(offset),
                "unit": unit,
                "min": vmin, "max": vmax,
                "enum": sig_vals.get((raw, sname), {}),
                "bitmap": [],
                "invalid": [],
                "kind": ("布尔位" if int(length) == 1 else
                         "位域" if int(length) <= 8 else "多字节量"),
                "receive": sender_recv,
                "reserved": False,
                "dbc_name": name,
            }
            # 无效值标记：枚举里的“无效 / 保留”项
            for k, v in sig["enum"].items():
                if "无效" in v or "保留" in v:
                    sig.setdefault("invalid_vals", []).append(k)
            signals.append(sig)

        signals.sort(key=lambda x: x["start"])
        msg = {
            "node": node_key,
            "dst": "0x%02X" % dst,
            "node_name": node_names.get(node, ""),
            "sender": sender,
            "cmd": "0x%02X" % cmd,
            "sub": "0x%02X" % sub,
            "name": name,
            "cn": cn,
            "type": "",
            "period": ("%dms" % cycles[raw]) if raw in cycles else "",
            "cycle_ms": cycles.get(raw, 0),
            "direction": "",
            "id_publish": "0x%08X" % ((node << 24) | (0x1F << 19) | (7 << 16) | (cmd << 8) | sub),
            "id_query": "0x%08X" % ((0x0E << 24) | (node << 19) | (1 << 16) | (cmd << 8) | sub),
            "id_ack": "0x%08X" % ((node << 24) | (0x0E << 19) | (2 << 16) | (cmd << 8) | sub),
            "id_write": "0x%08X" % ((0x0E << 24) | (node << 19) | (0 << 16) | (cmd << 8) | sub),
            "dbc_id": "0x%08X" % ext_id,
            "signals": signals,
        }
        doc["messages"].append(msg)

    # 节点名（从报文名/发送节点推）
    for m in doc["messages"]:
        doc["nodes"].setdefault(m["node"], m["sender"])
    doc["meta"] = {
        "source": os.path.basename(path),
        "format": "DBC",
        "byte_order": "全部信号 @0 = Motorola（大端，起始位是 MSB 位号）",
    }
    doc["messages"].sort(key=lambda m: (int(m["node"], 16), int(m["cmd"], 16), int(m["sub"], 16)))
    return doc
