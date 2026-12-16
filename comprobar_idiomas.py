#!/usr/bin/env python3
"""Comprueba que todo texto de la interfaz tiene traducción en idiomas.json (en, fr, de).

Busca en index.html las claves de t('…') y del HTML fijo (data-i18n, data-i18n-t) y avisa de las que faltan, de las
traducciones con {variables} distintas a las de su clave y de las traducciones que ya no se usan (solo informa: algunas
se usan a través de una variable, como t(EFFORT_NAME[k])). Sale con 1 si falta alguna. Uso: python3 comprobar_idiomas.py
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
html = open(os.path.join(HERE, "index.html"), encoding="utf-8").read()
tr = json.load(open(os.path.join(HERE, "idiomas.json"), encoding="utf-8"))
# todos los <script>, también el principal (<script type="text/x-cg-main" id="cgMain">, que se ejecuta tras pintar)
SCRIPT_RE = r"<script(?:\s[^>]*)?>(.*?)</script>"
script = "\n".join(re.findall(SCRIPT_RE, html, re.S))
markup = re.sub(SCRIPT_RE, "", html, flags=re.S)  # el HTML fijo, sin el JS

keys = set()
for m in re.finditer(r"""\bt\(\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"|`((?:[^`\\$]|\\.)*)`)""", script):
    raw = next(g for g in m.groups() if g is not None)
    keys.add(re.sub(r"\\(.)", lambda x: {"n": "\n", "t": "\t"}.get(x.group(1), x.group(1)), raw))
keys.discard("texto en español")  # el ejemplo del comentario
keys.discard("")
for m in re.finditer(r"data-i18n(?!-)[^>]*>([^<]+)<", markup):
    keys.add(m.group(1).strip())
for m in re.finditer(r'data-i18n-t title="([^"]+)"', markup):
    keys.add(m.group(1))

bad = 0
for lang in ("en", "fr", "de"):
    d = tr.get(lang, {})
    for k in sorted(keys - d.keys()):
        print(f"[{lang}] falta: {k!r}")
        bad += 1
    for k, v in d.items():
        if sorted(re.findall(r"\{(\w+)\}", k)) != sorted(re.findall(r"\{(\w+)\}", v)):
            print(f"[{lang}] variables distintas: {k!r} → {v!r}")
            bad += 1
unused = sorted(k for k in tr.get("en", {}) if k not in keys)
print(f"{len(keys)} claves en uso · {bad} problemas · {len(unused)} traducciones sin clave literal (pueden usarse por variable)")
sys.exit(1 if bad else 0)
