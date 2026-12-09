"""Regras de consistência: transformam um `CupomExtraido` em alertas legíveis.

A ideia é nunca aceitar um número em silêncio: se a soma dos itens não fecha
com o total, ou se o CNPJ não passa no dígito verificador, o usuário vê um
alerta e decide. Isso pega tanto erro de OCR quanto cupom realmente errado.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from .dominio import Alerta, CupomExtraido, Severidade
from .validadores import decompor_chave, somente_digitos

CENTAVO = Decimal("0.01")


def _brl(valor: Decimal) -> str:
    inteiro, _, cent = f"{valor:,.2f}".partition(".")
    return f"R$ {inteiro.replace(',', '.')},{cent}"


def verificar(cupom: CupomExtraido, *, tolerancia_centavos: int = 2, agora: datetime | None = None) -> list[Alerta]:
    tol = CENTAVO * tolerancia_centavos
    agora = agora or datetime.now()
    alertas: list[Alerta] = []

    def add(codigo: str, sev: Severidade, msg: str) -> None:
        alertas.append(Alerta(codigo=codigo, severidade=sev, mensagem=msg))

    # Emissor
    if not cupom.emissor.cnpj:
        add("CNPJ_AUSENTE", Severidade.AVISO, "CNPJ do emissor não encontrado no texto.")
    elif not cupom.emissor.cnpj_valido:
        add("CNPJ_INVALIDO", Severidade.ERRO, f"CNPJ {cupom.emissor.cnpj} não passa no dígito verificador (erro de OCR ou documento adulterado).")
    if not cupom.emissor.razao_social:
        add("EMISSOR_AUSENTE", Severidade.INFO, "Razão social do emissor não identificada.")

    # Data
    if cupom.data_emissao is None:
        add("DATA_AUSENTE", Severidade.AVISO, "Data de emissão não encontrada.")
    elif cupom.data_emissao > agora + timedelta(days=1):
        add("DATA_FUTURA", Severidade.ERRO, f"Data de emissão no futuro ({cupom.data_emissao:%d/%m/%Y}).")

    # Totais
    if cupom.total is None:
        add("TOTAL_AUSENTE", Severidade.ERRO, "Valor total não encontrado; a nota não entra no resumo de despesas.")
    if not cupom.itens:
        add("SEM_ITENS", Severidade.AVISO, "Nenhum item reconhecido.")

    for item in cupom.itens:
        esperado = (item.quantidade * item.valor_unitario).quantize(CENTAVO)
        # A NFC-e permite truncar ou arredondar o total do item: aceitamos 1 centavo + tolerância.
        if abs(esperado - item.valor_total) > tol:
            add(
                "ITEM_INCONSISTENTE", Severidade.AVISO,
                f"Item {item.numero or '?'} ({item.descricao[:30]}): {item.quantidade} x {_brl(item.valor_unitario)} = "
                f"{_brl(esperado)}, mas o cupom mostra {_brl(item.valor_total)}.",
            )

    if cupom.itens and cupom.total is not None:
        soma = sum((i.valor_total for i in cupom.itens), Decimal("0"))
        desconto = cupom.desconto or Decimal("0")
        bruto = cupom.subtotal if cupom.subtotal is not None else cupom.total + desconto
        if abs(soma - bruto) > tol:
            add(
                "TOTAL_DIVERGENTE", Severidade.ERRO,
                f"A soma dos itens ({_brl(soma)}) não bate com o valor bruto do cupom ({_brl(bruto)}); diferença de {_brl(abs(soma - bruto))}.",
            )
        if cupom.subtotal is not None and abs(cupom.subtotal - desconto - cupom.total) > tol:
            add(
                "DESCONTO_DIVERGENTE", Severidade.ERRO,
                f"Subtotal {_brl(cupom.subtotal)} - desconto {_brl(desconto)} deveria dar {_brl(cupom.subtotal - desconto)}, "
                f"mas o total é {_brl(cupom.total)}.",
            )

    # Chave de acesso
    if cupom.chave_acesso is None:
        add("CHAVE_AUSENTE", Severidade.INFO, "Chave de acesso não encontrada (cupom antigo ou trecho ilegível).")
    elif len(cupom.chave_acesso) != 44:
        add("CHAVE_ILEGIVEL", Severidade.AVISO, f"Chave de acesso com {len(cupom.chave_acesso)} dígitos legíveis (esperado: 44).")
    elif not cupom.chave_acesso_valida:
        add("CHAVE_INVALIDA", Severidade.ERRO, "Dígito verificador da chave de acesso não confere (módulo 11).")
    else:
        chave = decompor_chave(cupom.chave_acesso)
        if cupom.emissor.cnpj and chave.cnpj != somente_digitos(cupom.emissor.cnpj):
            add("CHAVE_CNPJ_DIVERGENTE", Severidade.ERRO, "O CNPJ embutido na chave de acesso é diferente do CNPJ impresso.")
        if cupom.data_emissao and chave.ano_mes != cupom.data_emissao.strftime("%y%m"):
            add("CHAVE_DATA_DIVERGENTE", Severidade.AVISO, "O ano/mês embutido na chave de acesso é diferente da data de emissão.")

    return alertas


def confianca_campos(cupom: CupomExtraido) -> float:
    """Fração dos campos essenciais extraídos *e* válidos (0 a 1)."""
    checagens = [
        bool(cupom.emissor.cnpj_valido),
        bool(cupom.emissor.razao_social),
        cupom.data_emissao is not None,
        cupom.total is not None,
        bool(cupom.itens),
        bool(cupom.chave_acesso_valida),
        cupom.forma_pagamento is not None,
    ]
    return sum(checagens) / len(checagens)
