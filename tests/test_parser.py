"""Parser sobre textos de cupom em layouts diferentes (limpos e com ruído de OCR)."""
from datetime import datetime
from decimal import Decimal

import pytest

from notas.dominio import FormaPagamento
from notas.parser import interpretar, ler_quantidade, ler_valor

from .conftest import GABARITO, SAMPLES

D = Decimal

# Layout 1: NFC-e tabular (colunas QTD UN VL UNIT VL TOTAL), "valor total" bruto + "valor a pagar"
NFCE_TABULAR = """
MERCADINHO DA ESQUINA FICTICIO ME
CNPJ: 11.222.333/0001-81  IE: 123456
RUA SEM NOME, 1 - BAIRRO - CIDADE/UF
Documento Auxiliar da Nota Fiscal de Consumidor Eletronica
#   CODIGO  DESCRICAO        QTD UN  VL UNIT  VL TOTAL
001 7890000000017 PAO DE FORMA      1 UN    9,99    9,99
002 7890000000024 MANTEIGA 200G     2 UN   12,50   25,00
003 7890000000031 MACA GALA     0,750 KG    11,90    8,93
QTD. TOTAL DE ITENS                        3
VALOR TOTAL R$                         43,92
DESCONTO R$                             1,92
VALOR A PAGAR R$                       42,00
FORMA DE PAGAMENTO               VALOR PAGO
Cartão de Débito                       42,00
Consulte pela Chave de Acesso em www.sefaz.exemplo
3526 1111 2223 3300 0181 6500 1000 0000 0110 0000 0019
NFC-e nº 000000001 Série 001 Emissão 03/11/2026 09:15:00
"""

# Layout 2: cupom com cada item em duas linhas (descrição / qtd x unitário = total)
DUAS_LINHAS = """
AUTO POSTO FICTICIO LTDA
CNPJ 11.222.333/0001-81
ITEM CODIGO DESCRICAO
QTD UN VL UNIT VL TOTAL
001 000101 ETANOL HIDRATADO
40,000 LT x 4,59 = 183,60
002 000202 ARLA 32 BALDE
1 UN x 79,90 = 79,90
TOTAL R$ 263,50
DINHEIRO 300,00
TROCO R$ 36,50
10/11/2026 às 22:41
"""

# Layout 3: item em linha única com "x", SUBTOTAL/DESCONTO/TOTAL
LINHA_UNICA = """
FARMACIA POPULAR EXEMPLO LTDA
CNPJ: 11.222.333/0001-81
ITEM DESCRICAO QTD UN x VL UNIT VL TOTAL
1 PARACETAMOL 750MG 2 UN x 12,00 24,00
2 SORO FISIOLOGICO 3 UN x 5,50 16,50
SUBTOTAL 40,50
DESCONTO 0,50
TOTAL 40,00
PAGAMENTO: PIX
Emissao: 15-11-2026 08:00
"""

# Texto real do RapidOCR sobre samples/cupom_01 (pontuação no lugar de espaço, O/0 trocados)
OCR_RUIDOSO = """SUPERMERCADOBOMPRECOFICTICIOLTDA
CNPJ::12.345.678/0001-95:IE::ISENT0
#.DESCRICAO QTD UN VL.UN VLTOT
001 ARR0Z.TIPO.1'5KG 1 UN 24,90 24;90
002:FEIJA0 CARI0CA1KG 2 UN. 8,49 16,.98
003 LEITE INTEGRAL.1L 6 UN. :4,79 28,74
004.CAFE.T0RRAD0'.500G 1 UN 17,90 17, 90
OO5.BANANA:PRATA 1;235.KG 6,99 8,63
0060LE0DE:S0JA.900ML 2.UN 7,29 14,58
QTD...TOTAL DE.ITENS
VALOR TOTALR$ 111,73
DESCONTO R$ 5,00
VALOR .A PAGAR R$ 106,73
FORMADE.PAGAMENTO VALOR PAGO
PIX 106,73
35261112 34567800 0195 6500
1000.0045 2113.58017995
Emissao:.07/11/2026.18:42:10
"""


def test_layout_tabular_nfce():
    c = interpretar(NFCE_TABULAR)
    assert c.emissor.razao_social == "MERCADINHO DA ESQUINA FICTICIO ME"
    assert c.emissor.cnpj == "11.222.333/0001-81" and c.emissor.cnpj_valido
    assert [i.descricao for i in c.itens] == ["PAO DE FORMA", "MANTEIGA 200G", "MACA GALA"]
    assert c.itens[0].codigo == "7890000000017"
    assert c.itens[2].quantidade == D("0.75") and c.itens[2].unidade == "KG"
    assert (c.subtotal, c.desconto, c.total) == (D("43.92"), D("1.92"), D("42.00"))
    assert c.forma_pagamento is FormaPagamento.CARTAO_DEBITO  # com acento no original
    assert c.data_emissao == datetime(2026, 11, 3, 9, 15)
    assert len(c.chave_acesso) == 44


def test_layout_duas_linhas():
    c = interpretar(DUAS_LINHAS)
    assert len(c.itens) == 2
    assert c.itens[0].descricao == "ETANOL HIDRATADO" and c.itens[0].valor_total == D("183.60")
    assert c.itens[1].codigo == "000202" and c.itens[1].quantidade == 1
    assert c.total == D("263.50")  # "TROCO" e "DINHEIRO 300,00" não confundem o total
    assert c.forma_pagamento is FormaPagamento.DINHEIRO
    assert c.data_emissao == datetime(2026, 11, 10, 22, 41)
    assert c.chave_acesso is None


def test_layout_linha_unica_com_x():
    c = interpretar(LINHA_UNICA)
    assert [(i.numero, i.descricao, i.valor_total) for i in c.itens] == [
        (1, "PARACETAMOL 750MG", D("24.00")),
        (2, "SORO FISIOLOGICO", D("16.50")),
    ]
    assert (c.subtotal, c.desconto, c.total) == (D("40.50"), D("0.50"), D("40.00"))
    assert c.forma_pagamento is FormaPagamento.PIX
    assert c.data_emissao == datetime(2026, 11, 15, 8, 0)


def test_texto_ruidoso_de_ocr():
    c = interpretar(OCR_RUIDOSO)
    assert c.emissor.cnpj == "12.345.678/0001-95" and c.emissor.cnpj_valido
    assert len(c.itens) == 6
    assert c.itens[0].descricao == "ARROZ TIPO 1 5KG"
    assert c.itens[4].quantidade == D("1.235")
    assert sum(i.valor_total for i in c.itens) == D("111.73")
    assert c.total == D("106.73") and c.subtotal == D("111.73")
    assert c.chave_acesso_valida is True and c.modelo_documento == "NFC-e"
    assert c.data_emissao == datetime(2026, 11, 7, 18, 42, 10)


def test_texto_vazio_nao_quebra():
    c = interpretar("")
    assert c.total is None and c.itens == [] and c.emissor.cnpj is None


def test_cnpj_do_consumidor_nao_e_confundido_com_o_do_emissor():
    texto = "LOJA EXEMPLO LTDA\nCNPJ: 11.222.333/0001-81\n" + "\n" * 20 + "CONSUMIDOR CNPJ: 12.345.678/0001-95\nTOTAL R$ 10,00"
    assert interpretar(texto).emissor.cnpj == "11.222.333/0001-81"


@pytest.mark.parametrize("nome", sorted(GABARITO))
def test_textos_dos_samples_batem_com_o_gabarito(nome):
    g = GABARITO[nome]
    c = interpretar((SAMPLES / nome).with_suffix(".txt").read_text(encoding="utf-8"))
    assert c.emissor.cnpj == g["cnpj"]
    assert c.emissor.razao_social == g["emissor"]
    assert str(c.total) == g["total"]
    assert len(c.itens) == g["qtd_itens"]
    assert str(sum(i.valor_total for i in c.itens)) == g["soma_itens"]
    assert c.chave_acesso == g["chave_acesso"] and c.chave_acesso_valida
    assert c.data_emissao.isoformat() == g["data_emissao"]


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [("1.234,56", D("1234.56")), ("1234,56", D("1234.56")), ("R$ 12.50", D("12.50")), ("1.000", D("1000.00")), ("", None)],
)
def test_ler_valor(texto, esperado):
    assert ler_valor(texto) == esperado


@pytest.mark.parametrize(("texto", "esperado"), [("1", D("1")), ("0,456", D("0.456")), ("2,000", D("2")), ("32.150", D("32.15"))])
def test_ler_quantidade(texto, esperado):
    assert ler_quantidade(texto) == esperado
