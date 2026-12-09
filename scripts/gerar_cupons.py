#!/usr/bin/env python3
"""Gera cupons NFC-e **sintéticos e fictícios** em `samples/`.

Todos os emissores, endereços, CNPJs e chaves de acesso são inventados. Os
CNPJs e as chaves têm dígito verificador válido só para exercitar a validação.

Para cada cupom o script grava:

* a imagem (PNG/JPG) com fonte monoespaçada, largura de bobina térmica de
  80 mm, ruído leve e rotação opcional;
* o texto-gabarito embutido no próprio arquivo (chunk `tEXt` do PNG ou
  comentário do JPEG), usado pelo motor de OCR `sidecar` nos testes;
* `samples/gabarito.json` com os valores esperados de cada cupom.

Também gera um PDF com camada de texto e um PDF escaneado (só imagem).

Uso: python scripts/gerar_cupons.py [--saida samples] [--semente 42]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, PngImagePlugin

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from notas.validadores import completar_cnpj, formatar_cnpj, montar_chave_acesso  # noqa: E402

COLUNAS = 48  # bobina de 80 mm com fonte padrão
FONTES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",  # Debian/Ubuntu
    "/usr/share/fonts/dejavu/DejaVuSansMono.ttf",  # Fedora
    "/usr/share/fonts/TTF/DejaVuSansMono.ttf",  # Arch
    "/Library/Fonts/Courier New.ttf",
    "C:/Windows/Fonts/consola.ttf",
]


@dataclass
class ItemSintetico:
    descricao: str
    quantidade: Decimal
    unidade: str
    unitario: Decimal
    codigo: str | None = None

    @property
    def total(self) -> Decimal:
        return (self.quantidade * self.unitario).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class CupomSintetico:
    arquivo: str
    layout: str  # tabular | duas_linhas | linha_unica
    emissor: str
    base_cnpj: str
    endereco: str
    data: datetime
    numero: int
    itens: list[ItemSintetico]
    pagamento: str
    categoria_esperada: str
    desconto: Decimal = Decimal("0")
    total_impresso: Decimal | None = None  # força um total errado (cupom inconsistente)
    estilo_total: str = "a_pagar"  # a_pagar | total
    rotacao: float = 0.0
    ruido: float = 0.015
    descricao_demo: str = ""
    extras: dict = field(default_factory=dict)

    @property
    def cnpj(self) -> str:
        return completar_cnpj(self.base_cnpj)

    @property
    def soma_itens(self) -> Decimal:
        return sum((i.total for i in self.itens), Decimal("0"))

    @property
    def total(self) -> Decimal:
        return self.total_impresso if self.total_impresso is not None else self.soma_itens - self.desconto

    @property
    def chave(self) -> str:
        return montar_chave_acesso(
            cuf="35", aamm=self.data.strftime("%y%m"), cnpj=self.cnpj, numero=self.numero,
            codigo=(self.numero * 7919) % 10**8,
        )


def D(v: str) -> Decimal:
    return Decimal(v)


def brl(v: Decimal) -> str:
    inteiro, _, cent = f"{v:,.2f}".partition(".")
    return f"{inteiro.replace(',', '.')},{cent}"


def qtd(v: Decimal) -> str:
    return str(int(v)) if v == v.to_integral_value() else f"{v:.3f}".replace(".", ",")


CUPONS = [
    CupomSintetico(
        arquivo="cupom_01_supermercado.png", layout="tabular",
        emissor="SUPERMERCADO BOM PRECO FICTICIO LTDA", base_cnpj="123456780001",
        endereco="RUA DAS AMOSTRAS, 100 - CENTRO - SAO PAULO/SP",
        data=datetime(2026, 11, 7, 18, 42, 10), numero=4521, pagamento="PIX",
        categoria_esperada="alimentacao", desconto=D("5.00"),
        descricao_demo="layout tabular, desconto, PIX",
        itens=[
            ItemSintetico("ARROZ TIPO 1 5KG", D("1"), "UN", D("24.90")),
            ItemSintetico("FEIJAO CARIOCA 1KG", D("2"), "UN", D("8.49")),
            ItemSintetico("LEITE INTEGRAL 1L", D("6"), "UN", D("4.79")),
            ItemSintetico("CAFE TORRADO 500G", D("1"), "UN", D("17.90")),
            ItemSintetico("BANANA PRATA", D("1.235"), "KG", D("6.99")),
            ItemSintetico("OLEO DE SOJA 900ML", D("2"), "UN", D("7.29")),
        ],
    ),
    CupomSintetico(
        arquivo="cupom_02_posto.jpg", layout="duas_linhas",
        emissor="AUTO POSTO ESTRADA FICTICIA LTDA", base_cnpj="987654320001",
        endereco="AV. DOS TESTES, 2500 - CAMPINAS/SP",
        data=datetime(2026, 11, 12, 7, 55, 3), numero=88123, pagamento="CARTAO DE DEBITO",
        categoria_esperada="transporte", rotacao=1.2, ruido=0.03,
        descricao_demo="duas linhas por item, JPG, rotação de 1,2° e ruído",
        itens=[
            ItemSintetico("GASOLINA COMUM", D("32.150"), "LT", D("6.29"), codigo="000101"),
            ItemSintetico("ADITIVO PARA RADIADOR", D("1"), "UN", D("29.90"), codigo="004410"),
        ],
    ),
    CupomSintetico(
        arquivo="cupom_03_farmacia.png", layout="linha_unica",
        emissor="DROGARIA SAUDE EXEMPLO LTDA", base_cnpj="456789010001",
        endereco="RUA FICTICIA DA SAUDE, 45 - SANTOS/SP",
        data=datetime(2026, 11, 18, 10, 5, 44), numero=301, pagamento="CARTAO DE CREDITO",
        categoria_esperada="saude", desconto=D("3.20"), estilo_total="total",
        descricao_demo="item em linha única com 'x', SUBTOTAL + DESCONTO + TOTAL",
        itens=[
            ItemSintetico("DIPIRONA 500MG 10CP", D("2"), "UN", D("8.90")),
            ItemSintetico("VITAMINA C 1G 30CP", D("1"), "UN", D("32.50")),
            ItemSintetico("PROTETOR SOLAR FPS50", D("1"), "UN", D("59.90")),
        ],
    ),
    CupomSintetico(
        arquivo="cupom_04_inconsistente.png", layout="tabular",
        emissor="RESTAURANTE SABOR DE TESTE LTDA", base_cnpj="234567890001",
        endereco="RUA DO EXEMPLO, 77 - SAO PAULO/SP",
        data=datetime(2026, 11, 21, 13, 10, 0), numero=1207, pagamento="VALE REFEICAO",
        categoria_esperada="alimentacao", total_impresso=D("97.40"), estilo_total="total",
        descricao_demo="total impresso R$ 10,00 acima da soma dos itens",
        itens=[
            ItemSintetico("PRATO EXEC FRANGO", D("2"), "UN", D("32.90")),
            ItemSintetico("SUCO LARANJA 500ML", D("2"), "UN", D("8.90")),
            ItemSintetico("SOBREMESA DO DIA", D("1"), "UN", D("3.80")),
        ],
        extras={"inconsistente": True},
    ),
    CupomSintetico(
        arquivo="cupom_05_livraria.pdf", layout="linha_unica",
        emissor="LIVRARIA LER MAIS FICTICIA LTDA", base_cnpj="345678120001",
        endereco="PRACA DOS DADOS, 10 - SAO PAULO/SP",
        data=datetime(2026, 11, 25, 16, 20, 31), numero=55, pagamento="DINHEIRO",
        categoria_esperada="educacao", estilo_total="total",
        descricao_demo="PDF com camada de texto (sem OCR)",
        itens=[
            ItemSintetico("LIVRO ALGORITMOS", D("1"), "UN", D("89.90")),
            ItemSintetico("CADERNO 10 MATERIAS", D("2"), "UN", D("24.50")),
            ItemSintetico("CANETA AZUL CX12", D("1"), "CX", D("18.00")),
        ],
    ),
    CupomSintetico(
        arquivo="cupom_06_padaria_escaneado.pdf", layout="tabular",
        emissor="PADARIA PAO QUENTE EXEMPLO LTDA", base_cnpj="567890230001",
        endereco="RUA DAS FORNADAS, 9 - SAO PAULO/SP",
        data=datetime(2026, 11, 28, 8, 3, 12), numero=9001, pagamento="VALE ALIMENTACAO",
        categoria_esperada="alimentacao",
        descricao_demo="PDF escaneado (só imagem): cai para OCR",
        itens=[
            ItemSintetico("PAO FRANCES", D("0.540"), "KG", D("18.90")),
            ItemSintetico("QUEIJO MUSSARELA", D("0.250"), "KG", D("54.90")),
            ItemSintetico("CAFE COM LEITE", D("2"), "UN", D("6.50")),
        ],
    ),
]


# --------------------------------------------------------------------- texto
def _linha(esq: str, dir_: str = "") -> str:
    return esq + " " * max(1, COLUNAS - len(esq) - len(dir_)) + dir_ if dir_ else esq


def _centro(txt: str) -> str:
    return txt.center(COLUNAS).rstrip()


def renderizar_texto(c: CupomSintetico) -> str:
    sep = "-" * COLUNAS
    L = [
        _centro(c.emissor),
        _centro(f"CNPJ: {formatar_cnpj(c.cnpj)}  IE: ISENTO"),
        _centro(c.endereco),
        sep,
        _centro("Documento Auxiliar da Nota Fiscal"),
        _centro("de Consumidor Eletronica"),
        sep,
    ]
    if c.layout == "tabular":
        L.append(f"{'#':<3} {'DESCRICAO':<19} {'QTD':>5} {'UN':<2} {'VL UN':>6} {'VL TOT':>8}")
        for n, i in enumerate(c.itens, 1):
            L.append(
                f"{n:03d} {i.descricao[:19]:<19} {qtd(i.quantidade):>5} {i.unidade:<2} "
                f"{brl(i.unitario):>6} {brl(i.total):>8}"
            )
    elif c.layout == "duas_linhas":
        L.append("ITEM CODIGO DESCRICAO")
        L.append("     QTD UN x VL UNIT              VL TOTAL")
        for n, i in enumerate(c.itens, 1):
            L.append(f"{n:03d} {i.codigo} {i.descricao}")
            L.append(_linha(f"     {qtd(i.quantidade)} {i.unidade} x {brl(i.unitario)}", brl(i.total)))
    else:  # linha_unica
        L.append("ITEM DESCRICAO        QTD UN x VL UNIT  VL TOTAL")
        for n, i in enumerate(c.itens, 1):
            L.append(_linha(f"{n:03d} {i.descricao[:22]} {qtd(i.quantidade)} {i.unidade} x {brl(i.unitario)}", brl(i.total)))
    L.append(sep)
    L.append(_linha("QTD. TOTAL DE ITENS", str(len(c.itens))))
    if c.estilo_total == "a_pagar":
        L.append(_linha("VALOR TOTAL R$", brl(c.soma_itens)))
        if c.desconto:
            L.append(_linha("DESCONTO R$", brl(c.desconto)))
        L.append(_linha("VALOR A PAGAR R$", brl(c.total)))
    else:
        if c.desconto:
            L.append(_linha("SUBTOTAL R$", brl(c.soma_itens)))
            L.append(_linha("DESCONTO R$", brl(c.desconto)))
        L.append(_linha("TOTAL R$", brl(c.total)))
    L.append(_linha("FORMA DE PAGAMENTO", "VALOR PAGO"))
    pago = c.total if c.pagamento != "DINHEIRO" else (c.total // 10 + 1) * 10
    L.append(_linha(c.pagamento, brl(pago)))
    if c.pagamento == "DINHEIRO":
        L.append(_linha("TROCO R$", brl(pago - c.total)))
    grupos = [c.chave[i:i + 4] for i in range(0, 44, 4)]
    L += [
        sep,
        _centro("Consulte pela Chave de Acesso em"),
        _centro("www.fazenda.sp.gov.br/nfce/consulta"),
        _centro(" ".join(grupos[:6])),
        _centro(" ".join(grupos[6:])),
        sep,
        _centro("CONSUMIDOR NAO IDENTIFICADO"),
        _centro(f"NFC-e n {c.numero:09d} Serie 001"),
        _centro(f"Emissao: {c.data:%d/%m/%Y %H:%M:%S}"),
        _centro("Protocolo de Autorizacao: 135260000012345"),
        _centro("DOCUMENTO FICTICIO - SEM VALOR FISCAL"),
    ]
    return "\n".join(L)


# -------------------------------------------------------------------- imagem
def _fonte(tamanho: int, negrito: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for caminho in FONTES:
        if negrito:
            caminho = caminho.replace("Mono.ttf", "Mono-Bold.ttf")
        if Path(caminho).exists():
            return ImageFont.truetype(caminho, tamanho)
    return ImageFont.load_default(size=tamanho)


def renderizar_imagem(c: CupomSintetico, texto: str, rng: random.Random, tamanho: int = 22) -> Image.Image:
    fonte, negrito = _fonte(tamanho), _fonte(tamanho, negrito=True)
    larg_char = fonte.getlength("M")
    altura_linha = int(tamanho * 1.45)
    linhas = texto.splitlines()
    margem = 28
    qr = 150
    w = int(larg_char * COLUNAS + 2 * margem)
    h = altura_linha * len(linhas) + 2 * margem + qr + 30

    papel = Image.new("L", (w, h), 250)
    d = ImageDraw.Draw(papel)
    for n, linha in enumerate(linhas):
        f = negrito if n == 0 or linha.startswith(("VALOR A PAGAR", "TOTAL R$")) else fonte
        tinta = rng.randint(15, 45)  # impressão térmica não é uniforme
        d.text((margem, margem + n * altura_linha), linha, font=f, fill=tinta)

    # Bloco decorativo que lembra um QR Code (padrão aleatório, não é um QR válido).
    x0, y0, cel = (w - qr) // 2, h - qr - margem + 10, qr // 25
    for i in range(25):
        for j in range(25):
            canto = (i < 7 and j < 7) or (i < 7 and j > 17) or (i > 17 and j < 7)
            borda = canto and (i in (0, 6, 18, 24) or j in (0, 6, 18, 24) or (2 <= i % 18 <= 4 and 2 <= j % 18 <= 4))
            if borda or (not canto and rng.random() < 0.45):
                d.rectangle([x0 + j * cel, y0 + i * cel, x0 + (j + 1) * cel - 1, y0 + (i + 1) * cel - 1], fill=25)

    # Ruído de papel térmico: pontos claros/escuros e leve desfoque.
    px = papel.load()
    for _ in range(int(w * h * c.ruido)):
        x, y = rng.randrange(w), rng.randrange(h)
        px[x, y] = rng.choice((140, 200, 255))
    papel = papel.filter(ImageFilter.GaussianBlur(0.5))

    if c.rotacao:
        papel = papel.rotate(c.rotacao, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=235)
    return papel


def _salvar_png(img: Image.Image, texto: str, destino: Path) -> None:
    meta = PngImagePlugin.PngInfo()
    meta.add_text("gabarito", texto)
    meta.add_text("Description", "Cupom NFC-e FICTICIO gerado para testes. Sem valor fiscal.")
    img.save(destino, pnginfo=meta, optimize=True)


def _salvar_pdf_texto(texto: str, destino: Path) -> None:
    from fpdf import FPDF

    linhas = texto.splitlines()
    pdf = FPDF(unit="mm", format=(80, 12 + 3.6 * len(linhas)))
    pdf.set_margins(3, 4, 3)
    pdf.set_auto_page_break(False)
    pdf.add_page()
    pdf.set_font("Courier", size=6.9)
    pdf.set_creator("leitor-notas-fiscais (cupom ficticio)")
    for linha in linhas:
        pdf.cell(0, 3.6, linha, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(destino))


def gabarito(c: CupomSintetico) -> dict:
    return {
        "arquivo": c.arquivo,
        "descricao": c.descricao_demo,
        "layout": c.layout,
        "emissor": c.emissor,
        "cnpj": formatar_cnpj(c.cnpj),
        "data_emissao": c.data.isoformat(),
        "qtd_itens": len(c.itens),
        "soma_itens": str(c.soma_itens),
        "desconto": str(c.desconto),
        "total": str(c.total),
        "forma_pagamento": c.pagamento,
        "chave_acesso": c.chave,
        "categoria": c.categoria_esperada,
        "inconsistente": bool(c.extras.get("inconsistente")),
    }


def gerar(saida: Path, semente: int = 42) -> list[dict]:
    saida.mkdir(parents=True, exist_ok=True)
    rng = random.Random(semente)
    registros = []
    for c in CUPONS:
        texto = renderizar_texto(c)
        destino = saida / c.arquivo
        if destino.suffix == ".png":
            _salvar_png(renderizar_imagem(c, texto, rng), texto, destino)
        elif destino.suffix == ".jpg":
            img = renderizar_imagem(c, texto, rng)
            img.save(destino, quality=88, comment=b"gabarito:" + texto.encode())
        elif "escaneado" in destino.stem:
            renderizar_imagem(c, texto, rng).convert("RGB").save(destino, resolution=200)
        else:
            _salvar_pdf_texto(texto, destino)
        (saida / f"{destino.stem}.txt").write_text(texto + "\n", encoding="utf-8")
        registros.append(gabarito(c))
        print(f"  {c.arquivo:34} total R$ {brl(c.total):>8}  {c.descricao_demo}")
    (saida / "gabarito.json").write_text(json.dumps(registros, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return registros


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--saida", type=Path, default=RAIZ / "samples")
    ap.add_argument("--semente", type=int, default=42)
    args = ap.parse_args()
    print(f"Gerando cupons fictícios em {args.saida}:")
    gerar(args.saida, args.semente)


if __name__ == "__main__":
    main()
