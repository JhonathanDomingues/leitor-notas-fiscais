#!/usr/bin/env python3
"""Gera o material visual do README rodando o pipeline **de verdade**.

1. Sobe a API em processo (drivers locais: SQLite, pasta, fila síncrona) com o
   motor de OCR escolhido em OCR_ENGINE (padrão: auto = Tesseract ou RapidOCR).
2. Envia `samples/cupom_01_supermercado.png` e monta `docs/_build/exemplo.html`
   com o cupom ao lado do JSON devolvido por `GET /notas/{id}`.
3. Envia o cupom inconsistente e grava `docs/alerta.svg` (terminal via rich).

Depois, `scripts/capturar_telas.py` (Playwright) transforma as páginas em PNG.
O motor sidecar é recusado aqui: as imagens do README precisam de OCR real.
"""
from __future__ import annotations

import base64
import html
import json
import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from fastapi.testclient import TestClient  # noqa: E402
from rich.console import Console  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.table import Table  # noqa: E402
from rich.text import Text  # noqa: E402

from notas.api import criar_app  # noqa: E402
from notas.config import Settings  # noqa: E402

DOCS = RAIZ / "docs"
BUILD = DOCS / "_build"
SAMPLES = RAIZ / "samples"


def processar(cliente: TestClient, nome: str) -> dict:
    dados = (SAMPLES / nome).read_bytes()
    r = cliente.post("/notas", files={"arquivo": (nome, dados, "image/png")})
    r.raise_for_status()
    nota = cliente.get(f"/notas/{r.json()['id']}").json()
    if nota["status"] != "concluida":
        raise SystemExit(f"{nome}: {nota['status']} {nota['erro']}")
    return nota


# ------------------------------------------------------------------ exemplo
def _json_compacto(nota: dict) -> str:
    """JSON indentado, mas com cada item numa linha só (cabe na imagem)."""
    campos = {k: nota[k] for k in (
        "id", "status", "emissor", "data_emissao", "itens", "subtotal", "desconto", "total",
        "forma_pagamento", "chave_acesso", "chave_acesso_valida", "modelo_documento",
        "categoria", "categoria_origem", "confianca", "extracao", "alertas",
    )}
    linhas = ["{"]
    for i, (k, v) in enumerate(campos.items()):
        fim = "," if i < len(campos) - 1 else ""
        if k == "itens":
            linhas.append('  "itens": [')
            for j, item in enumerate(v):
                resumo = {c: item[c] for c in ("descricao", "quantidade", "unidade", "valor_unitario", "valor_total")}
                linhas.append("    " + json.dumps(resumo, ensure_ascii=False) + ("," if j < len(v) - 1 else ""))
            linhas.append(f"  ]{fim}")
        elif isinstance(v, dict):
            linhas.append(f'  "{k}": ' + json.dumps(v, ensure_ascii=False) + fim)
        else:
            linhas.append(f'  "{k}": ' + json.dumps(v, ensure_ascii=False) + fim)
    linhas.append("}")
    return "\n".join(linhas)


def _realcar(texto_json: str) -> str:
    import re

    esc = html.escape(texto_json)
    padrao = re.compile(r'(&quot;(?:[^&]|&(?!quot;))*?&quot;)(\s*:)?|\b(true|false|null)\b|(-?\b\d+(?:\.\d+)?\b)')

    def troca(m: re.Match[str]) -> str:
        if m.group(1):
            classe = "k" if m.group(2) else "s"
            return f'<span class="{classe}">{m.group(1)}</span>{m.group(2) or ""}'
        if m.group(3):
            return f'<span class="b">{m.group(3)}</span>'
        return f'<span class="n">{m.group(4)}</span>'

    return padrao.sub(troca, esc)


def gerar_exemplo(nota: dict, motor: str) -> Path:
    img = base64.b64encode((SAMPLES / "cupom_01_supermercado.png").read_bytes()).decode()
    pagina = f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><title>exemplo</title>
<style>
  :root {{ --fundo:#0f172a; --cartao:#111827; --borda:#1f2937; --texto:#e5e7eb; --sutil:#94a3b8; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--fundo); font-family:Inter,"DejaVu Sans",Arial,sans-serif; color:var(--texto); }}
  .quadro {{ width:1640px; padding:28px 32px 32px; }}
  h1 {{ font-size:22px; margin:0 0 4px; font-weight:650; }}
  .sub {{ color:var(--sutil); font-size:14px; margin-bottom:20px; }}
  .sub code {{ color:#fbbf24; }}
  .linha {{ display:flex; gap:28px; align-items:flex-start; }}
  .cupom {{ background:#e5e7eb; padding:14px; border-radius:10px; flex:0 0 auto; }}
  .cupom img {{ width:460px; display:block; }}
  .seta {{ align-self:center; font-size:40px; color:#38bdf8; }}
  .json {{ flex:1; background:var(--cartao); border:1px solid var(--borda); border-radius:10px; padding:18px 20px; }}
  .json .titulo {{ color:var(--sutil); font-size:13px; margin-bottom:10px; font-family:"DejaVu Sans Mono",monospace; }}
  pre {{ margin:0; font:12.6px/1.55 "DejaVu Sans Mono",Menlo,monospace; white-space:pre; }}
  .k {{ color:#7dd3fc; }} .s {{ color:#a7f3d0; }} .n {{ color:#fca5a5; }} .b {{ color:#c4b5fd; }}
</style></head><body><div class="quadro">
  <h1>Cupom NFC-e sintético → JSON extraído</h1>
  <div class="sub">Execução real do pipeline: upload → fila → worker → OCR <code>{html.escape(motor)}</code> → parser → validações → categorização por regras. Dados 100% fictícios.</div>
  <div class="linha">
    <div class="cupom"><img src="data:image/png;base64,{img}" alt="cupom"></div>
    <div class="seta">→</div>
    <div class="json"><div class="titulo">GET /notas/{nota['id']}</div><pre>{_realcar(_json_compacto(nota))}</pre></div>
  </div>
</div></body></html>"""
    BUILD.mkdir(parents=True, exist_ok=True)
    destino = BUILD / "exemplo.html"
    destino.write_text(pagina, encoding="utf-8")
    (BUILD / "exemplo.json").write_text(json.dumps(nota, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino


# ------------------------------------------------------------------- alerta
def brl(v: str | None) -> str:
    if v is None:
        return "-"
    inteiro, _, cent = f"{Decimal(v):,.2f}".partition(".")
    return f"R$ {inteiro.replace(',', '.')},{cent}"


def gerar_alerta(nota: dict, motor: str) -> Path:
    console = Console(record=True, width=124, force_terminal=True, color_system="truecolor")
    console.print(Text(f"$ curl -s localhost:8000/notas/{nota['id'][:8]}… | resumo   # OCR: {motor}", style="dim"))
    tabela = Table(show_header=True, header_style="bold cyan", box=None, pad_edge=False)
    tabela.add_column("#", justify="right", width=3)
    tabela.add_column("Descrição", min_width=34)
    tabela.add_column("Qtd", justify="right")
    tabela.add_column("Unitário", justify="right")
    tabela.add_column("Total", justify="right")
    for i, item in enumerate(nota["itens"], 1):
        tabela.add_row(str(i), item["descricao"], item["quantidade"], brl(item["valor_unitario"]), brl(item["valor_total"]))
    soma = sum(Decimal(i["valor_total"]) for i in nota["itens"])
    tabela.add_section()
    tabela.add_row("", Text("Soma dos itens", style="bold"), "", "", Text(brl(str(soma)), style="bold green"))
    tabela.add_row("", Text("Total impresso no cupom", style="bold"), "", "", Text(brl(nota["total"]), style="bold red"))

    cabecalho = Text.assemble(
        (nota["emissor"]["razao_social"] or "?", "bold"), "   CNPJ ", (nota["emissor"]["cnpj"] or "?", "cyan"),
        (" ✔ DV ok" if nota["emissor"]["cnpj_valido"] else " ✘ DV inválido", "green" if nota["emissor"]["cnpj_valido"] else "red"),
        "\n", f"{nota['data_emissao']}  ·  categoria: ", (nota["categoria"], "magenta"),
        f"  ·  confiança: {nota['confianca']:.2f}",
    )
    console.print(Panel.fit(cabecalho, title="cupom_04_inconsistente.png", border_style="cyan"))
    console.print(tabela)
    cores = {"erro": "bold white on red", "aviso": "black on yellow", "info": "white on blue"}
    for a in nota["alertas"]:
        console.print(Text.assemble((f" {a['severidade'].upper()} ", cores[a["severidade"]]), " ", (a["codigo"], "bold"), "  ", a["mensagem"]))
    destino = DOCS / "alerta.svg"
    console.save_svg(str(destino), title="leitor-notas-fiscais: alerta de consistência")
    return destino


def main() -> None:
    engine = os.environ.get("OCR_ENGINE", "auto")
    if engine == "sidecar":
        raise SystemExit("use um OCR real (tesseract ou rapidocr) para gerar as imagens do README")
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(
            _env_file=None, database_url=f"sqlite:///{tmp}/docs.db", storage_dir=f"{tmp}/arquivos",
            fila_driver="sync", storage_driver="local", ocr_engine=engine, llm_provider="none",
        )
        with TestClient(criar_app(settings)) as cliente:
            motor = cliente.app.state.container.servico.motor.nome
            exemplo = processar(cliente, "cupom_01_supermercado.png")
            alerta = processar(cliente, "cupom_04_inconsistente.png")
    print("exemplo:", gerar_exemplo(exemplo, motor))
    print("alerta: ", gerar_alerta(alerta, motor))
    print(f"motor de OCR usado: {motor}")


if __name__ == "__main__":
    main()
