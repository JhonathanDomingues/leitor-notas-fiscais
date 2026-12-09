#!/usr/bin/env python3
"""Captura as imagens do README com Playwright (Chromium headless).

* docs/exemplo.png  <- docs/_build/exemplo.html (gerado por scripts/gerar_docs.py)
* docs/alerta.png   <- docs/alerta.svg (terminal rich)
* docs/swagger.png  <- /docs de uma API subida localmente com drivers locais

Uso:
    python scripts/gerar_docs.py                       # roda o pipeline de verdade
    python scripts/capturar_telas.py [--python-api .venv/bin/python]

`--python-api` é o interpretador com as dependências do projeto (para subir o
uvicorn); o Playwright pode estar em outro ambiente.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parents[1]
DOCS = RAIZ / "docs"


def subir_api(python: str, porta: int, tmp: str) -> subprocess.Popen:
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{tmp}/swagger.db",
        "STORAGE_DRIVER": "local", "STORAGE_DIR": f"{tmp}/arquivos",
        "FILA_DRIVER": "sync", "OCR_ENGINE": "nenhum", "LLM_PROVIDER": "none",
    }
    proc = subprocess.Popen(
        [python, "-m", "uvicorn", "notas.api:app", "--port", str(porta), "--log-level", "warning"],
        cwd=RAIZ, env=env,
    )
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{porta}/health", timeout=1)
            return proc
        except OSError:
            time.sleep(0.5)
    proc.kill()
    raise SystemExit("a API não subiu")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--python-api", default=sys.executable)
    ap.add_argument("--porta", type=int, default=8765)
    args = ap.parse_args()

    exemplo = DOCS / "_build" / "exemplo.html"
    if not exemplo.exists():
        raise SystemExit("rode antes: python scripts/gerar_docs.py")

    with sync_playwright() as p:
        navegador = p.chromium.launch()
        pagina = navegador.new_page(viewport={"width": 1640, "height": 900}, device_scale_factor=1.5)

        pagina.goto(exemplo.as_uri())
        pagina.locator(".quadro").screenshot(path=str(DOCS / "exemplo.png"))
        print("docs/exemplo.png")

        # o SVG do rich não tem tamanho fixo: embrulha numa página com largura definida
        pagina.set_content(
            '<body style="margin:0;background:#0f172a"><div id="t" style="display:inline-block;padding:18px">'
            f'<img src="{(DOCS / "alerta.svg").as_uri()}" style="width:1300px;display:block"></div></body>'
        )
        pagina.wait_for_load_state("networkidle")
        pagina.locator("#t").screenshot(path=str(DOCS / "alerta.png"))
        print("docs/alerta.png")

        with tempfile.TemporaryDirectory() as tmp:
            api = subir_api(args.python_api, args.porta, tmp)
            try:
                swagger = navegador.new_page(viewport={"width": 1280, "height": 900}, device_scale_factor=1.25)
                swagger.goto(f"http://127.0.0.1:{args.porta}/docs")
                swagger.wait_for_selector(".opblock-summary", timeout=30_000)
                swagger.add_style_tag(content=".swagger-ui .topbar{display:none} .swagger-ui .information-container{padding-top:0}")
                swagger.wait_for_timeout(500)
                fim = swagger.locator("section.models").bounding_box()
                altura = int(fim["y"] + 60) if fim else 1100
                swagger.screenshot(path=str(DOCS / "swagger.png"), full_page=True,
                                   clip={"x": 0, "y": 0, "width": 1280, "height": altura})
                print("docs/swagger.png")
            finally:
                api.terminate()
                api.wait(timeout=10)
        navegador.close()


if __name__ == "__main__":
    main()
