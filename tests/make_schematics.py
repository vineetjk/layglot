"""Build realistic Chinese/English electrical drawings for testing Layglot.

The sheets look like what a CAD package exports for a motor control cabinet: wires,
symbols, small labels (some only 4 pt), net names and part numbers in English,
descriptions in Chinese, text turned 90 degrees along wires, Chinese written
top-to-bottom, a parts list, a title block, notes, a symbol stored once and reused
(a form XObject), a scanned copy, a page with pictures that contain Chinese, and a
page where every label is drawn as outlines the way CAD exports SHX fonts.

Three kinds of Chinese font are used, because real files vary:
  - TrueType subsets with one-byte codes (what ReportLab writes),
  - a non-embedded Type0 font with the UniGB-UCS2-H CMap (common in older files),
  - an embedded Type0 font with Identity-H (what most modern tools write), added with PDFium.

Usage:
    python tests/make_schematics.py out.pdf            # the 5 sample sheets
    python tests/make_schematics.py big.pdf --pages 300  # many sheets, for speed tests
"""

from __future__ import annotations

import argparse
import ctypes
import io
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

WQY = "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"
NOTO = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
W, H = landscape(A3)

CN = "CN"  # TrueType subset (one-byte codes)
CID = "STSong-Light"  # Type0, UniGB-UCS2-H, not embedded
EN = "Helvetica"


def setup_fonts() -> None:
    pdfmetrics.registerFont(TTFont(CN, WQY, subfontIndex=0))
    pdfmetrics.registerFont(UnicodeCIDFont(CID))


def text(c, x, y, s, size=6.0, font=CN, anchor="left"):
    c.setFont(font, size)
    if anchor == "center":
        c.drawCentredString(x, y, s)
    elif anchor == "right":
        c.drawRightString(x, y, s)
    else:
        c.drawString(x, y, s)


def rotated(c, x, y, s, angle, size=5.0, font=CN):
    c.saveState()
    c.translate(x, y)
    c.rotate(angle)
    c.setFont(font, size)
    c.drawString(0, 0, s)
    c.restoreState()


def stacked(c, x, y, s, size=8.0, font=CN):
    """Chinese written top to bottom, one character per line, as many drawings do."""
    c.setFont(font, size)
    for i, ch in enumerate(s):
        c.drawCentredString(x, y - i * size * 1.15, ch)


def border(c, sheet: int, total: int) -> None:
    c.setLineWidth(1.2)
    c.rect(20, 20, W - 40, H - 40)
    c.setLineWidth(0.4)
    c.rect(30, 30, W - 60, H - 60)
    for i in range(8):  # zone markers along the frame
        x = 30 + (W - 60) * (i + 0.5) / 8
        text(c, x, H - 28, str(i + 1), 6, EN, "center")
        text(c, x, 23, str(i + 1), 6, EN, "center")
    for i, letter in enumerate("ABCDEF"):
        y = H - 30 - (H - 60) * (i + 0.5) / 6
        text(c, 25, y, letter, 6, EN, "center")


def define_contactor(c) -> None:
    """A contactor symbol with its Chinese name, stored once and reused (a form XObject)."""
    c.beginForm("KMsym")
    c.setLineWidth(0.6)
    for dx in (0, 25, 50):
        c.line(dx, 0, dx, 12)
        c.line(dx, 12, dx + 8, 26)
        c.line(dx, 30, dx, 42)
        c.circle(dx, 30, 1.2, stroke=1, fill=0)
    c.setDash(2, 2)
    c.line(4, 19, 54, 19)
    c.setDash()
    text(c, 60, 14, "交流接触器", 5)
    c.endForm()


def power_section(c, v: int) -> None:
    c.setLineWidth(0.7)
    text(c, 60, H - 60, "主回路 MAIN CIRCUIT", 9)
    text(c, 80, H - 78, "三相 AC380V 50Hz 电源进线", 6.5)
    for i, (name, y) in enumerate((("L1", H - 90), ("L2", H - 100), ("L3", H - 110))):
        c.line(80, y, 900, y)
        text(c, 66, y - 2, name, 6, EN)
    text(c, 66, H - 122, "PE", 6, EN)
    c.setDash(4, 2)
    c.line(80, H - 120, 900, H - 120)
    c.setDash()

    # Circuit breaker QF
    for dx, y in ((0, H - 90), (14, H - 100), (28, H - 110)):
        x = 190 + dx
        c.line(x, y, x, H - 150)
        c.circle(x, y, 1.3, stroke=1, fill=1)
        c.line(x, H - 150, x + 7, H - 164)
        c.line(x, H - 168, x, H - 210)
    c.setDash(3, 2)
    c.rect(182, H - 172, 44, 26)
    c.setDash()
    text(c, 232, H - 158, f"QF{v}", 6, EN)
    text(c, 232, H - 166, "断路器", 5)
    text(c, 232, H - 173, "NXB-63 3P C32", 4.5, EN)

    # Contactors (the reused symbol)
    for i, x in enumerate((190, 470)):
        c.saveState()
        c.translate(x, H - 260)
        c.doForm("KMsym")
        c.restoreState()
        text(c, x - 30, H - 240, f"KM{v + i}", 6, EN)

    # VFD
    c.rect(180, H - 400, 140, 90)
    text(c, 250, H - 345, "变频器", 9, CN, "center")
    text(c, 250, H - 360, f"VFD{v} 7.5kW", 6, EN, "center")
    for j, t in enumerate(("R", "S", "T")):
        text(c, 195 + j * 14, H - 320, t, 5, EN, "center")
    for j, t in enumerate(("U", "V", "W")):
        text(c, 195 + j * 14, H - 396, t, 5, EN, "center")
    # Two runs in one text object with no move between them
    t = c.beginText(186, H - 380)
    t.setFont(CN, 5)
    t.textOut("控制电源")
    t.setFont(EN, 5)
    t.textOut(" 24VDC")
    c.drawText(t)

    # Braking resistor
    c.rect(340, H - 370, 50, 14)
    text(c, 340, H - 382, f"制动电阻 R{v} 100Ω 1.5kW", 4.5)

    # Motor
    c.line(195, H - 400, 195, H - 440)
    c.line(209, H - 400, 209, H - 440)
    c.line(223, H - 400, 223, H - 440)
    c.circle(209, H - 470, 26)
    text(c, 209, H - 468, "M", 10, EN, "center")
    text(c, 209, H - 480, "3~", 6, EN, "center")
    text(c, 245, H - 462, f"电机 M{v}", 6)
    text(c, 245, H - 470, "7.5kW 380V 15.4A", 5, EN)

    # Wire to the terminal strip, labelled along the wire
    c.line(420, H - 330, 420, H - 560)
    rotated(c, 416, H - 520, "至端子排 XT1-3", 90, 5)
    rotated(c, 430, H - 380, "屏蔽电缆 4x2.5mm²", 270, 4.5)

    # Text written top to bottom
    stacked(c, 50, H - 300, "控制柜", 8)
    stacked(c, 150, H - 520, "接地", 6)


def control_section(c, v: int) -> None:
    x0, x1 = 600, 880
    top, bottom = H - 150, H - 470
    c.setLineWidth(0.6)
    text(c, x0, top + 14, "控制回路 CONTROL", 8)
    c.line(x0, top, x0, bottom)
    c.line(x1, top, x1, bottom)
    text(c, x0 - 4, top + 3, "+24V", 5, EN, "right")
    text(c, x1 + 4, top + 3, "0V", 5, EN)
    rungs = [
        ("SB0", "急停按钮", "KA1", "中间继电器"),
        ("SB1", "启动", "KM1", "交流接触器线圈"),
        ("SB2", "停止", "HL1", "运行指示灯"),
        ("KA2", "故障复位", "HL2", "故障指示灯"),
        ("ST1", "温控器 40°C", "FAN1", "柜内散热风扇"),
        ("X0", "至PLC输入", "X1", "至PLC输入"),
    ]
    for i, (a, a_cn, b, b_cn) in enumerate(rungs):
        y = top - 30 - i * 48
        c.line(x0, y, x0 + 60, y)
        c.line(x0 + 60, y + 6, x0 + 60, y - 6)
        c.line(x0 + 66, y + 6, x0 + 66, y - 6)
        c.line(x0 + 66, y, x1 - 60, y)
        c.circle(x1 - 50, y, 8)
        c.line(x1 - 42, y, x1, y)
        text(c, x0 + 52, y + 9, a, 4.5, EN)
        text(c, x0 + 52, y - 14, a_cn, 4.5)
        text(c, x1 - 58, y + 11, b, 4.5, EN)
        text(c, x1 - 70, y - 17, b_cn, 4.5)
        text(c, x0 + 100, y + 2, f"{100 + i}", 4, EN)  # wire numbers


def terminal_strip(c) -> None:
    x, y = 420, H - 600
    text(c, x, y + 30, "端子排 XT1", 6)
    for i in range(40):
        c.rect(x + i * 9, y, 9, 18)
        text(c, x + i * 9 + 4.5, y + 7, str(i + 1), 4, EN, "center")
    text(c, x, y - 10, "备用", 4.5)
    text(c, x + 200, y - 10, "Spare terminals 31-40", 4.5, EN)


def hatch(c, seed: int) -> None:
    """Lots of vector work, like the cabinet layout and hatching in a real CAD export."""
    rnd = random.Random(seed)
    c.setLineWidth(0.2)
    x0, y0, w, h = 40, 40, 360, 150
    c.rect(x0, y0, w, h)
    for i in range(0, 600):
        x = x0 + (i * 3) % w
        c.line(x, y0, min(x0 + w, x + 6), y0 + 6)
    for _ in range(2500):
        x = rnd.uniform(x0 + 4, x0 + w - 4)
        y = rnd.uniform(y0 + 10, y0 + h - 4)
        c.line(x, y, x + rnd.uniform(-3, 3), y)
    text(c, x0 + 4, y0 + h + 4, "柜体布置图 (示意)", 6)


def notes(c) -> None:
    x, y = 430, 160
    text(c, x, y, "说明：", 7)
    lines = [
        "1. 所有接地线采用黄绿双色线，截面积不小于2.5mm²。",
        "2. 未注明的控制线截面积均为1.0mm²，颜色为蓝色。",
        "3. 变频器参数设置详见调试说明书第5章。",
        "4. All dimensions in mm.",
    ]
    for i, line in enumerate(lines):
        text(c, x + 8, y - 10 - i * 9, line, 6)


def parts_list(c, v: int) -> None:
    x, top = 905, H - 50
    cols = [0, 20, 85, 175, 200, 240]
    rows = [
        ("序号", "名称", "型号规格", "数量", "备注"),
        ("1", "断路器", "NXB-63 3P C32", "1", ""),
        ("2", "交流接触器", "CJX2-3210 AC220V", "2", ""),
        ("3", "变频器", f"VFD075-{v:03d}", "1", "进口"),
        ("4", "按钮", "LA38-11", "3", "红/绿"),
        ("5", "指示灯", "AD16-22D 24V", "2", "绿色"),
        ("6", "开关电源", "LRS-150-24", "1", ""),
    ]
    rh = 12
    c.setLineWidth(0.4)
    text(c, x, top + 6, "元件明细表", 7)
    for r, row in enumerate(rows):
        y = top - r * rh
        c.line(x, y, x + cols[-1], y)
        for k, cell in enumerate(row):
            if cell:
                font = CID if (r == 0 or k == 1) else EN
                if any("\u4e00" <= ch <= "\u9fff" for ch in cell):
                    font = CID if r == 0 else CN
                text(c, x + cols[k] + 2, y - 9, cell, 5, font)
    y_end = top - len(rows) * rh
    c.line(x, y_end, x + cols[-1], y_end)
    for k in cols:
        c.line(x + k, top, x + k, y_end)


def title_block(c, sheet: int, total: int) -> None:
    x, y, w, h = 760, 30, 400, 100
    c.setLineWidth(0.6)
    c.rect(x, y, w, h)
    for k in (25, 50, 75):
        c.line(x, y + k, x + 330, y + k)
    c.line(x + 330, y + 50, x + w, y + 50)
    for k in (60, 190, 250, 330):
        c.line(x + k, y, x + k, y + h)
    cells = [
        (0, 75, "公司", "示例电气有限公司"),
        (0, 50, "项目", "变频器控制柜"),
        (0, 25, "图名", "主回路原理图"),
        (0, 0, "图号", f"E-{sheet:03d}"),
        (190, 75, "设计", "张工"),
        (190, 50, "审核", "李工"),
        (190, 25, "日期", "2026-12-18"),
        (190, 0, "比例", "NTS"),
    ]
    for cx, cy, label, value in cells:
        text(c, x + cx + 4, y + cy + 9, label, 6, CID)
        text(c, x + cx + 64, y + cy + 9, value, 6)
    text(c, x + 336, y + 72, "版本 A", 6)
    text(c, x + 336, y + 22, f"第 {sheet} 张 共 {total} 张", 5.5)


def schematic_sheet(c, sheet: int, total: int, v: int = 1) -> None:
    border(c, sheet, total)
    power_section(c, v)
    control_section(c, v)
    terminal_strip(c)
    hatch(c, sheet)
    notes(c)
    parts_list(c, v)
    title_block(c, sheet, total)


def cjk_image(lines: list[tuple[str, int]], size=(520, 300), bg=(232, 236, 240), fg=(20, 30, 60)) -> Image.Image:
    img = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    y = 18
    for s, px in lines:
        font = ImageFont.truetype(NOTO, px)
        d.text((22, y), s, font=font, fill=fg)
        y += int(px * 1.5)
    d.rectangle([6, 6, size[0] - 7, size[1] - 7], outline=(90, 90, 90), width=3)
    return img


def io_page(c, sheet: int, total: int) -> None:
    border(c, sheet, total)
    text(c, 60, H - 60, "PLC 输入/输出地址表 I/O LIST", 10)
    cols = [60, 120, 260, 520, 640]
    head = ("地址", "信号名称", "说明", "类型", "备注")
    data = [
        ("X0", "急停", "急停按钮常闭触点", "DI", ""),
        ("X1", "启动", "启动按钮", "DI", ""),
        ("X2", "停止", "停止按钮", "DI", ""),
        ("X3", "VFD_FLT", "变频器故障输出", "DI", "常开"),
        ("Y0", "KM1", "主接触器线圈", "DO", ""),
        ("Y1", "HL1", "运行指示灯", "DO", "24VDC"),
        ("AI0", "PT100", "柜内温度 0-100°C", "AI", "4-20mA"),
        ("AO0", "FREQ_REF", "变频器频率给定 0-10V", "AO", ""),
    ]
    y = H - 90
    for r, row in enumerate([head] + data):
        for k, cell in enumerate(row):
            text(c, cols[k], y, cell, 7 if r == 0 else 6.5)
        c.line(55, y - 4, 700, y - 4)
        y -= 18
    plate = cjk_image([("铭牌", 34), ("型号: VFD075", 26), ("额定功率: 7.5kW", 26), ("额定电压: 三相 380V", 26), ("出厂编号: 2026120015", 22)])
    c.drawImage(ImageReader(plate), 760, H - 330, width=300, height=173)
    warn = cjk_image([("高压危险", 52), ("DANGER 400V", 30), ("非专业人员禁止打开", 28)], size=(420, 220), bg=(250, 204, 21), fg=(0, 0, 0))
    c.drawImage(ImageReader(warn), 760, H - 520, width=220, height=115)
    text(c, 760, H - 535, "图 1 柜门警示标签", 6)
    title_block(c, sheet, total)


def outlined_page(c, sheet: int, total: int) -> None:
    """Every label drawn as glyph outlines, like a CAD export of SHX text."""
    from fontTools.pens.basePen import BasePen
    from fontTools.ttLib import TTCollection

    font = TTCollection(WQY).fonts[0]
    glyphs = font.getGlyphSet()
    cmap = font.getBestCmap()
    upem = font["head"].unitsPerEm

    class Pen(BasePen):
        def __init__(self, path, ox, oy, scale):
            super().__init__(glyphs)
            self.p, self.ox, self.oy, self.s = path, ox, oy, scale

        def _t(self, pt):
            return self.ox + pt[0] * self.s, self.oy + pt[1] * self.s

        def _moveTo(self, pt):
            self.p.moveTo(*self._t(pt))

        def _lineTo(self, pt):
            self.p.lineTo(*self._t(pt))

        def _curveToOne(self, a, b, d):
            self.p.curveTo(*self._t(a), *self._t(b), *self._t(d))

        def _closePath(self):
            self.p.close()

    def outline(x, y, s, size):
        path = c.beginPath()
        scale = size / upem
        for ch in s:
            name = cmap.get(ord(ch))
            if not name:
                x += size * 0.5
                continue
            glyphs[name].draw(Pen(path, x, y, scale))
            x += glyphs[name].width * scale
        c.drawPath(path, stroke=0, fill=1)

    border(c, sheet, total)
    c.setLineWidth(0.7)
    outline(60, H - 70, "电源分配图 POWER DISTRIBUTION", 12)
    for i in range(4):
        y = H - 140 - i * 90
        c.line(100, y, 700, y)
        c.rect(300, y - 15, 80, 30)
        outline(310, y - 4, f"QF{10 + i}", 9)
        outline(400, y + 6, ["照明回路", "插座回路", "空调回路", "备用回路"][i], 10)
        outline(400, y - 10, "AC220V 16A", 8)
    outline(860, 80, "图号 E-005", 10)


def add_identity_h_labels(pdf_path: Path, page_index: int = 0) -> None:
    """Add labels in an embedded Type0 font with Identity-H, the way most modern tools write CJK."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    doc = pdfium.PdfDocument(str(pdf_path))
    data = Path(WQY).read_bytes()
    buf = ctypes.create_string_buffer(data, len(data))
    font = raw.FPDFText_LoadFont(doc.raw, ctypes.cast(buf, ctypes.POINTER(ctypes.c_uint8)), len(data), raw.FPDF_FONT_TRUETYPE, True)
    page = doc[page_index]
    labels = [("变压器 T1 10kVA", 7, 470, H - 640 + 120), ("接线盒 JB1", 6, 560, H - 640 + 120)]
    for s, size, x, y in labels:
        obj = raw.FPDFPageObj_CreateTextObj(doc.raw, font, size)
        ws = (s + "\0").encode("utf-16-le")
        raw.FPDFText_SetText(obj, ctypes.cast(ctypes.c_char_p(ws), ctypes.POINTER(raw.FPDF_WCHAR)))
        raw.FPDFPageObj_Transform(obj, 1, 0, 0, 1, x, y)
        raw.FPDFPage_InsertObject(page.raw, obj)
    raw.FPDFPage_GenerateContent(page.raw)
    tmp = pdf_path.with_suffix(".tmp.pdf")
    doc.save(str(tmp))
    page.close()
    doc.close()
    tmp.replace(pdf_path)


def scanned_copy(pdf_path: Path, page_index: int) -> Image.Image:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf_path))
    img = doc[page_index].render(scale=200 / 72).to_pil().convert("L")
    doc.close()
    img = img.rotate(0.35, resample=Image.BICUBIC, fillcolor=255, expand=False)
    rnd = random.Random(7)
    px = img.load()
    for _ in range(img.width * img.height // 400):
        x, y = rnd.randrange(img.width), rnd.randrange(img.height)
        px[x, y] = rnd.choice((0, 90, 160))
    return img.filter(ImageFilter.GaussianBlur(0.4))


def build(out: Path, pages: int = 0) -> Path:
    setup_fonts()
    if pages:
        c = canvas.Canvas(str(out), pagesize=(W, H))
        define_contactor(c)
        for i in range(pages):
            schematic_sheet(c, i + 1, pages, v=1 + (i % 9))
            c.showPage()
        c.save()
        return out

    total = 5
    first = out.with_suffix(".sheet1.pdf")
    c = canvas.Canvas(str(first), pagesize=(W, H))
    define_contactor(c)
    schematic_sheet(c, 1, total)
    c.showPage()
    c.save()
    add_identity_h_labels(first)
    scan = scanned_copy(first, 0)

    c = canvas.Canvas(str(out), pagesize=(W, H))
    define_contactor(c)
    schematic_sheet(c, 1, total)  # drawn again so page 1 below is replaced by the Identity-H version
    c.showPage()
    schematic_sheet(c, 2, total, v=2)
    c.showPage()
    bio = io.BytesIO()
    scan.save(bio, "JPEG", quality=70)
    c.drawImage(ImageReader(io.BytesIO(bio.getvalue())), 0, 0, width=W, height=H)
    c.showPage()
    io_page(c, 4, total)
    c.showPage()
    outlined_page(c, 5, total)
    c.showPage()
    c.save()

    from pypdf import PdfReader, PdfWriter

    merged = PdfWriter(clone_from=str(out))
    merged.pages[0].replace_contents  # keep pypdf happy about lazy loading
    first_page = PdfReader(str(first)).pages[0]
    merged.insert_page(first_page, 0)
    merged.remove_page(1)
    merged.write(str(out))
    first.unlink()
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--pages", type=int, default=0, help="build this many schematic sheets instead of the 5 samples")
    args = ap.parse_args()
    print(build(Path(args.out), args.pages))
    sys.exit(0)
