"""Build a small test PDF with German and Spanish text, a table, a picture with
French text inside it, and a scanned page. Run: python tests/make_sample.py out.pdf"""

from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def _font(path: str, size: int):
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def picture_with_text() -> Image.Image:
    img = Image.new("RGB", (900, 360), (232, 241, 250))
    d = ImageDraw.Draw(img)
    d.rectangle((30, 40, 300, 320), fill=(40, 90, 160))
    d.ellipse((380, 60, 520, 200), fill=(250, 190, 60))
    d.text((360, 230), "Attention : surface chaude", font=_font(FONT_BOLD, 34), fill=(180, 30, 30))
    d.text((360, 285), "Ne pas toucher en marche", font=_font(FONT, 26), fill=(30, 30, 30))
    d.text((60, 160), "Entrée", font=_font(FONT_BOLD, 40), fill=(255, 255, 255))
    return img


def scanned_page() -> Image.Image:
    w, h = 1654, 2339  # A4 at 200 dpi
    img = Image.new("L", (w, h), 248)
    d = ImageDraw.Draw(img)
    d.text((150, 180), "Lieferschein Nr. 4711", font=_font(FONT_BOLD, 56), fill=20)
    body = [
        "Sehr geehrte Damen und Herren,",
        "",
        "hiermit bestätigen wir die Lieferung der folgenden Waren.",
        "Bitte prüfen Sie die Sendung sofort nach dem Empfang",
        "und melden Sie Schäden innerhalb von drei Tagen.",
        "",
        "Mit freundlichen Grüßen",
        "Ihr Versandteam",
    ]
    y = 360
    for line in body:
        d.text((150, y), line, font=_font(FONT, 40), fill=30)
        y += 64
    img = img.rotate(0.4, fillcolor=248)  # a slightly crooked scan
    return img.convert("RGB")


def build(out: Path) -> None:
    c = canvas.Canvas(str(out), pagesize=A4)
    W, H = A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pdfmetrics.registerFont(TTFont("DV", FONT))
    pdfmetrics.registerFont(TTFont("DVB", FONT_BOLD))

    # Page 1: German text, a table and a picture with French text
    c.setFont("DVB", 20)
    c.drawString(56, H - 72, "Bedienungsanleitung für den Frequenzumrichter")
    c.setFont("DV", 11)
    para = [
        "Lesen Sie diese Anleitung vollständig, bevor Sie das Gerät in Betrieb nehmen.",
        "Die Installation darf nur von qualifiziertem Fachpersonal durchgeführt werden.",
        "Trennen Sie das Gerät vom Netz, bevor Sie Wartungsarbeiten ausführen.",
    ]
    y = H - 110
    for line in para:
        c.drawString(56, y, line)
        y -= 15
    c.setFont("DVB", 13)
    c.drawString(56, y - 16, "Technische Daten")
    y -= 44
    rows = [("Eingangsspannung", "380 – 480 V"), ("Ausgangsleistung", "7,5 kW"), ("Schutzart", "IP20"), ("Umgebungstemperatur", "-10 bis 50 °C")]
    c.setFont("DV", 10.5)
    for label, value in rows:
        c.rect(56, y - 5, 200, 20, stroke=1, fill=0)
        c.rect(256, y - 5, 150, 20, stroke=1, fill=0)
        c.drawString(62, y + 1, label)
        c.drawString(262, y + 1, value)
        y -= 20
    buf = io.BytesIO()
    picture_with_text().save(buf, format="PNG")
    c.drawImage(ImageReader(io.BytesIO(buf.getvalue())), 56, 150, width=480, height=192)
    c.setFont("DV", 9)
    c.drawString(56, 136, "Abbildung 1: Warnhinweis am Gehäuse")
    c.showPage()

    # Page 2: Spanish text with a bulleted list
    c.setFont("DVB", 18)
    c.drawString(56, H - 72, "Guía de inicio rápido")
    c.setFont("DV", 11)
    y = H - 108
    for line in [
        "Este documento describe los pasos básicos para poner en marcha el equipo.",
        "Conserve este manual en un lugar seguro para futuras consultas.",
    ]:
        c.drawString(56, y, line)
        y -= 15
    y -= 10
    for item in [
        "• Conecte el cable de alimentación a la toma de corriente.",
        "• Pulse el botón de encendido durante tres segundos.",
        "• Espere hasta que la luz verde deje de parpadear.",
    ]:
        c.drawString(70, y, item)
        y -= 18
    c.showPage()

    # Page 3: a scanned page (an image only, no text layer)
    buf = io.BytesIO()
    scanned_page().save(buf, format="JPEG", quality=80)
    c.drawImage(ImageReader(io.BytesIO(buf.getvalue())), 0, 0, width=W, height=H)
    c.showPage()
    c.save()


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "sample.pdf"))
