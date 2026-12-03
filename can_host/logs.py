# -*- coding: utf-8 -*-
"""日志导入 / 导出。

* 只读 xlsx 用标准库 zipfile+xml 解析，不依赖 openpyxl；
* 导入时按“找 ID、找数据字节”的启发式识别列，兼容各家上位机导出的表；
* 导出为 CSV（UTF-8-SIG，Excel 直接打开不乱码）。
"""
import csv
import datetime
import os
import re
import zipfile
import xml.etree.ElementTree as ET

from .decoder import Frame

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
ID_RE = re.compile(r"^(0x)?([0-9A-Fa-f]{7,8})$")
HEX_BLOB_RE = re.compile(r"^[0-9A-Fa-f]{16,}$")
BYTE_RE = re.compile(r"^[0-9A-Fa-f]{2}$")
TS_RE = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?$")


# ---------------------------------------------------------------- xlsx 读取
def _col_index(ref):
    letters = re.match(r"([A-Z]+)", ref).group(1)
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_xlsx_rows(path, max_sheets=1):
    """返回 [[str,...],...]（第一个工作表）。数值/文本都转成字符串。"""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter(
                    "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))
        sheet_files = sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml", n))
        if not sheet_files:
            return []
        root = ET.fromstring(z.read(sheet_files[0]))
        rows = []
        for row in root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row"):
            cells = {}
            for c in row:
                ref = c.get("r") or ""
                t = c.get("t")
                if t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(
                        "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
                else:
                    v = c.find("m:v", NS)
                    val = v.text if v is not None else ""
                    if t == "s" and val != "":
                        try:
                            val = shared[int(val)]
                        except Exception:
                            pass
                if ref:
                    cells[_col_index(ref)] = (val or "").strip()
            if cells:
                width = max(cells) + 1
                rows.append([cells.get(i, "") for i in range(width)])
        return rows


def read_csv_rows(path):
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            with open(path, encoding=enc, newline="") as f:
                return [r for r in csv.reader(f)]
        except UnicodeDecodeError:
            continue
    raise IOError("无法识别文件编码：%s" % path)


def read_table(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return read_xlsx_rows(path)
    if ext in (".csv", ".txt"):
        return read_csv_rows(path)
    raise IOError("只支持 .xlsx / .csv / .txt，收到 %s" % ext)


# ---------------------------------------------------------------- 帧提取
def _parse_ts(tok):
    m = TS_RE.match(tok)
    if m:
        h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
        us = int((m.group(4) or "0").ljust(6, "0"))
        today = datetime.date.today()
        return datetime.datetime.combine(today, datetime.time(h, mi, s, us))
    try:
        return float(tok)
    except ValueError:
        return None


def rows_to_frames(rows):
    """从任意表格里抽取帧。返回 (frames, 统计说明)。"""
    frames = []
    skipped = 0
    for row in rows:
        # 单元格里常是 "11 F2 05 03 …" 整串，按空白再拆一层
        toks = []
        for c in row:
            if not c:
                continue
            for t in str(c).replace("-", " ").split():
                if t:
                    toks.append(t)
        if not toks:
            continue
        id_idx = None
        can_id = None
        for i, t in enumerate(toks):
            m = ID_RE.match(t)
            if m and i < 4:                 # ID 一般在靠前的列
                v = int(m.group(2), 16)
                if 0 < v <= 0x1FFFFFFF:
                    id_idx, can_id = i, v
                    break
        if id_idx is None:
            skipped += 1
            continue
        # 数据：优先“连写的 16 位以上 hex”，否则连续 2 位 hex
        data = None
        for t in toks[id_idx + 1:]:
            tt = t.replace("-", " ").replace(".", " ")
            if HEX_BLOB_RE.match(t) and len(t) % 2 == 0:
                data = bytes(int(t[i:i + 2], 16) for i in range(0, len(t), 2))
                break
        if data is None:
            buf = []
            for t in toks[id_idx + 1:]:
                if BYTE_RE.match(t):
                    buf.append(int(t, 16))
                elif buf:
                    break
            if buf:
                data = bytes(buf)
        if data is None:
            skipped += 1
            continue
        ts = None
        for t in toks[:id_idx]:
            ts = _parse_ts(t)
            if ts is not None:
                break
        if ts is None:
            ts = datetime.datetime.now()
        direction = "TX" if any("发" in t or "TX" in t.upper() for t in toks) else "RX"
        frames.append(Frame(can_id, data, len(data), ts, direction, ext=can_id > 0x7FF))
    note = "解析 %d 行 → %d 帧（跳过 %d 行，未识别到 ID/数据）" % (len(rows), len(frames), skipped)
    return frames, note


def load_log(path):
    rows = read_table(path)
    return rows_to_frames(rows)


# ---------------------------------------------------------------- 导出
def export_csv(path, decoded_list):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["时间", "方向", "通道", "CAN ID", "DLC", "数据(Hex)",
                    "节点", "报文(命令/子命令)", "类型", "匹配方式", "解码摘要", "字段明细"])
        for d in decoded_list:
            fr = d.frame
            detail = " | ".join("%s=%s" % (f.sig.name, f.value_str) for f in d.fields)
            w.writerow([fr.time_str, fr.direction, fr.channel, fr.id_str, fr.dlc, fr.data_str,
                        d.node_name, "%s/%s %s" % (d.message.cmd, d.message.sub, d.message.name) if d.message else "",
                        d.message.type if d.message else "未知报文", d.match, d.summary, detail])
