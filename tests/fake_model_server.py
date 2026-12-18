"""A stand-in for an OpenAI-compatible model server, for tests and demos without a GPU.

It answers /v1/chat/completions with fixed English for the sample documents
(tests/make_sample.py and tests/make_schematics.py) and returns anything else
unchanged, which Layglot treats as untranslated. It is not a translator: previews
made with it show the layout work, not translation quality.
Run: python tests/fake_model_server.py 8090
"""

from __future__ import annotations

import difflib
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PHRASES = {
    "Bedienungsanleitung für den Frequenzumrichter": "Operating instructions for the frequency inverter",
    "Lesen Sie diese Anleitung vollständig, bevor Sie das Gerät in Betrieb nehmen. Die Installation darf nur von qualifiziertem Fachpersonal durchgeführt werden. Trennen Sie das Gerät vom Netz, bevor Sie Wartungsarbeiten ausführen.":
        "Read these instructions completely before putting the device into operation. Installation may only be carried out by qualified specialists. Disconnect the device from the mains before carrying out maintenance work.",
    "Technische Daten": "Technical data",
    "Eingangsspannung": "Input voltage",
    "Ausgangsleistung": "Output power",
    "Schutzart": "Protection class",
    "Umgebungstemperatur": "Ambient temperature",
    "-10 bis 50 °C": "-10 to 50 °C",
    "Abbildung 1: Warnhinweis am Gehäuse": "Figure 1: Warning label on the housing",
    "Entrée": "Inlet",
    "Attention : surface chaude": "Caution: hot surface",
    "Ne pas toucher en marche": "Do not touch while running",
    "Guía de inicio rápido": "Quick start guide",
    "Este documento describe los pasos básicos para poner en marcha el equipo. Conserve este manual en un lugar seguro para futuras consultas.":
        "This document describes the basic steps for starting up the equipment. Keep this manual in a safe place for future reference.",
    "• Conecte el cable de alimentación a la toma de corriente.": "• Connect the power cable to the outlet.",
    "• Pulse el botón de encendido durante tres segundos.": "• Press the power button for three seconds.",
    "• Espere hasta que la luz verde deje de parpadear.": "• Wait until the green light stops flashing.",
    "Lieferschein Nr. 4711": "Delivery note No. 4711",
    "Sehr geehrte Damen und Herren,": "Dear Sir or Madam,",
    "hiermit bestätigen wir die Lieferung der folgenden Waren. Bitte prüfen Sie die Sendung sofort nach dem Empfang und melden Sie Schäden innerhalb von drei Tagen.":
        "We hereby confirm the delivery of the following goods. Please check the shipment immediately on receipt and report any damage within three days.",
    "Mit freundlichen Grüßen": "Kind regards",
    "Ihr Versandteam": "Your shipping team",
}


# Chinese labels of tests/make_schematics.py, as Layglot sends them (codes masked as {{n}}).
PHRASES.update({
    "{{1}} 输入/输出地址表 {{2}} LIST": "{{1}} {{2}} LIST",
    "{{1}}. 变频器参数设置详见调试说明书第{{2}}章。": "{{1}}. For VFD parameter settings, see chapter {{2}} of the commissioning manual.",
    "{{1}}. 所有接地线采用黄绿双色线，截面积不小于{{2}}。": "{{1}}. All earth wires are green/yellow, cross-section at least {{2}}.",
    "{{1}}. 未注明的控制线截面积均为{{2}} ，颜色为蓝色。": "{{1}}. Unmarked control wires are {{2}}, blue.",
    "主接触器线圈": "Main contactor coil",
    "变频器控制柜": "VFD control cabinet",
    "变频器故障输出": "VFD fault output",
    "变频器频率给定 {{1}}": "VFD frequency reference {{1}}",
    "图 {{1}} 柜门警示标签": "Fig. {{1}} Cabinet door warning label",
    "张工": "Zhang (Eng.)",
    "李工": "Li (Eng.)",
    "急停按钮常闭触点": "E-stop button NC contact",
    "柜体布置图 (示意)": "Cabinet layout (schematic)",
    "柜内温度 {{1}}": "Cabinet temperature {{1}}",
    "示例电气有限公司": "Example Electric Co., Ltd.",
    "第 {{1}} 张共 {{2}} 张": "Sheet {{1}} of {{2}}",
    "至{{1}}输入": "To {{1}} input",
    "至端子排 {{1}}": "To terminal strip {{1}}",
    "额定电压三相 {{1}}": "Rated voltage 3-phase {{1}}",
    "高压危险": "DANGER: HIGH VOLTAGE",
    "电源分配图": "Power distribution diagram",
    "铭牌": "Nameplate",
    "非专业人员禁止打开": "Authorised personnel only",
    "元件明细表": "Parts list",
    "元件明细": "Parts list",
    "所有接地线采用黄绿双色线": "All earth wires yellow-green",
    "面积不小于": "cross-section at least",
    "未注明的控制线截面积均为": "Unmarked control wires:",
    "颜色为蓝色": "colour blue",
    "变频器参数设置详见调试说明书第": "VFD parameters: see commissioning manual, chapter",
    "非专业人员禁止打开": "Authorized personnel only",
})


def translate(text: str) -> str:
    if text in PHRASES:
        return PHRASES[text]
    match = difflib.get_close_matches(text, PHRASES.keys(), n=1, cutoff=0.8)
    return PHRASES[match[0]] if match else text


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length))
        items = json.loads(body["messages"][-1]["content"])
        # A shortening request sends {"text", "max"} objects; the stand-in returns the text as it is.
        out = [t["text"] if isinstance(t, dict) else translate(t) for t in items]
        content = json.dumps({"t": out}, ensure_ascii=False)
        reply = {"choices": [{"message": {"role": "assistant", "content": content}}]}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def serve(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8090).serve_forever()
