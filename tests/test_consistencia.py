from datetime import datetime
from decimal import Decimal

from notas.consistencia import confianca_campos, verificar
from notas.dominio import CupomExtraido, Emissor, FormaPagamento, Item
from notas.validadores import montar_chave_acesso

D = Decimal
CNPJ = "11.222.333/0001-81"


def cupom(**kw) -> CupomExtraido:
    base = dict(
        emissor=Emissor(razao_social="LOJA FICTICIA LTDA", cnpj=CNPJ, cnpj_valido=True),
        data_emissao=datetime(2026, 11, 3, 10, 0),
        itens=[
            Item(numero=1, descricao="A", quantidade=D("2"), valor_unitario=D("10.00"), valor_total=D("20.00")),
            Item(numero=2, descricao="B", quantidade=D("0.333"), valor_unitario=D("9.99"), valor_total=D("3.32")),
        ],
        subtotal=D("23.32"), desconto=D("3.32"), total=D("20.00"),
        forma_pagamento=FormaPagamento.PIX,
        chave_acesso=montar_chave_acesso(cuf="35", aamm="2611", cnpj=CNPJ, numero=1, codigo=1),
        chave_acesso_valida=True,
    )
    base.update(kw)
    return CupomExtraido(**base)


def codigos(c: CupomExtraido) -> set[str]:
    return {a.codigo for a in verificar(c, agora=datetime(2026, 12, 1))}


def test_cupom_consistente_nao_gera_alertas():
    assert codigos(cupom()) == set()
    assert confianca_campos(cupom()) == 1.0


def test_total_divergente():
    c = cupom(subtotal=None, desconto=None, total=D("30.00"))
    alertas = verificar(c, agora=datetime(2026, 12, 1))
    divergente = next(a for a in alertas if a.codigo == "TOTAL_DIVERGENTE")
    assert divergente.severidade == "erro"
    assert "R$ 23,32" in divergente.mensagem and "R$ 6,68" in divergente.mensagem


def test_tolerancia_de_centavos():
    # 1 centavo de diferença (arredondamento) passa; 3 centavos não.
    assert "TOTAL_DIVERGENTE" not in codigos(cupom(subtotal=None, desconto=None, total=D("23.33")))
    assert "TOTAL_DIVERGENTE" in codigos(cupom(subtotal=None, desconto=None, total=D("23.35")))


def test_desconto_divergente():
    assert "DESCONTO_DIVERGENTE" in codigos(cupom(total=D("19.00")))


def test_item_inconsistente():
    itens = [Item(numero=1, descricao="CAFE", quantidade=D("3"), valor_unitario=D("5.00"), valor_total=D("18.00"))]
    c = cupom(itens=itens, subtotal=None, desconto=None, total=D("18.00"))
    assert codigos(c) == {"ITEM_INCONSISTENTE"}


def test_cnpj_invalido_e_ausente():
    assert "CNPJ_INVALIDO" in codigos(cupom(emissor=Emissor(razao_social="X", cnpj="11.222.333/0001-82")))
    assert "CNPJ_AUSENTE" in codigos(cupom(emissor=Emissor(razao_social="X")))


def test_chave_invalida_ilegivel_e_divergente():
    chave = cupom().chave_acesso
    assert "CHAVE_INVALIDA" in codigos(cupom(chave_acesso=chave[:-1] + "9" if chave[-1] != "9" else chave[:-1] + "8",
                                             chave_acesso_valida=False))
    assert "CHAVE_ILEGIVEL" in codigos(cupom(chave_acesso=chave[:40], chave_acesso_valida=False))
    outra = montar_chave_acesso(cuf="35", aamm="2611", cnpj="12345678000195", numero=1, codigo=1)
    assert "CHAVE_CNPJ_DIVERGENTE" in codigos(cupom(chave_acesso=outra))
    assert "CHAVE_DATA_DIVERGENTE" in codigos(cupom(data_emissao=datetime(2026, 10, 30)))


def test_data_futura_e_campos_ausentes():
    assert "DATA_FUTURA" in codigos(cupom(data_emissao=datetime(2027, 1, 1)))
    vazio = CupomExtraido()
    assert {"CNPJ_AUSENTE", "DATA_AUSENTE", "TOTAL_AUSENTE", "SEM_ITENS", "CHAVE_AUSENTE"} <= codigos(vazio)
    assert confianca_campos(vazio) == 0.0
