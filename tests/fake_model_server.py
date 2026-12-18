"""A stand-in for an OpenAI-compatible model server, for tests and demos without a GPU.

It answers /v1/chat/completions with fixed English for the sample document
(tests/make_sample.py) and marks anything else as untranslated. It is not a translator.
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
        content = json.dumps({"t": [translate(t) for t in items]}, ensure_ascii=False)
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
