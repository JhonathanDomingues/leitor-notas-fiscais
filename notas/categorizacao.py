"""Categorização da despesa: regras determinísticas e, opcionalmente, um LLM.

As regras sempre rodam. O LLM só é consultado quando está configurado *e*
as regras não estão confiantes; qualquer falha dele (timeout, resposta fora
da lista, recusa) cai de volta para as regras. Assim o sistema nunca depende
de um serviço externo para funcionar.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from .config import Settings
from .dominio import Categoria, CupomExtraido
from .parser import sem_acento

log = logging.getLogger(__name__)

# (padrão, peso). Palavras no nome do emissor pesam mais que palavras nos itens.
REGRAS: dict[Categoria, list[str]] = {
    Categoria.ALIMENTACAO: [
        r"SUPERMERCADO", r"MERCADO", r"MERCEARIA", r"ATACAD", r"PADARIA", r"PANIFICADORA", r"RESTAURANTE",
        r"LANCHONETE", r"PIZZARIA", r"HORTIFRUTI", r"ACOUGUE", r"CAFE\b", r"BAR\b",
        r"ARROZ", r"FEIJAO", r"LEITE", r"PAO\b", r"CARNE", r"FRANGO", r"BANANA", r"TOMATE", r"OLEO",
        r"ACUCAR", r"CAFE", r"REFRIGERANTE", r"SUCO", r"PRATO", r"REFEICAO", r"SOBREMESA", r"MACARRAO", r"QUEIJO",
    ],
    Categoria.TRANSPORTE: [
        r"POSTO", r"AUTO POSTO", r"COMBUSTIVE", r"ESTACIONAMENTO", r"PEDAGIO", r"TRANSPORTE",
        r"GASOLINA", r"ETANOL", r"DIESEL", r"GNV", r"ARLA", r"LUBRIFICANTE", r"OLEO MOTOR",
    ],
    Categoria.SAUDE: [
        r"FARMACIA", r"DROGARIA", r"DROGA", r"CLINICA", r"LABORATORIO", r"HOSPITAL", r"ODONTO",
        r"DIPIRONA", r"PARACETAMOL", r"IBUPROFENO", r"VITAMINA", r"\bMG\b", r"COMPRIMIDO", r"XAROPE", r"PROTETOR SOLAR",
    ],
    Categoria.EDUCACAO: [r"LIVRARIA", r"PAPELARIA", r"ESCOLA", r"CURSO", r"LIVRO", r"CADERNO", r"CANETA", r"LAPIS", r"APOSTILA"],
    Categoria.MORADIA: [r"MATERIAIS? DE CONSTRUCAO", r"HOME CENTER", r"FERRAGEM", r"CIMENTO", r"TINTA", r"LAMPADA", r"TORNEIRA"],
    Categoria.LAZER: [r"CINEMA", r"TEATRO", r"INGRESSO", r"PARQUE", r"BRINQUEDO", r"JOGO"],
    Categoria.VESTUARIO: [r"MODAS?", r"CALCADOS", r"CONFEC", r"CAMISETA", r"CALCA", r"TENIS", r"MEIA"],
    Categoria.SERVICOS: [r"LAVANDERIA", r"BARBEARIA", r"SALAO", r"OFICINA", r"CHAVEIRO"],
}
PESO_EMISSOR = 3.0
PESO_ITEM = 1.0


@dataclass(frozen=True)
class Classificacao:
    categoria: Categoria
    confianca: float
    origem: str  # "regras" | "llm:<provedor>"


def por_regras(cupom: CupomExtraido) -> Classificacao:
    emissor = sem_acento(cupom.emissor.razao_social or "").upper()
    itens = [sem_acento(i.descricao).upper() for i in cupom.itens]
    pontos: dict[Categoria, float] = {}
    for categoria, padroes in REGRAS.items():
        p = 0.0
        for padrao in padroes:
            if re.search(padrao, emissor):
                p += PESO_EMISSOR
            p += PESO_ITEM * sum(1 for d in itens if re.search(padrao, d))
        if p:
            pontos[categoria] = p
    if not pontos:
        return Classificacao(Categoria.OUTROS, 0.0, "regras")
    ordenado = sorted(pontos.items(), key=lambda kv: kv[1], reverse=True)
    melhor, p1 = ordenado[0]
    p2 = ordenado[1][1] if len(ordenado) > 1 else 0.0
    # Confiança = margem sobre o segundo colocado, com bônus se o emissor confirmou.
    confianca = (p1 - p2) / p1
    if re.search("|".join(REGRAS[melhor]), emissor):
        confianca = min(1.0, confianca + 0.25)
    return Classificacao(melhor, round(confianca, 2), "regras")


def categorizar(cupom: CupomExtraido, settings: Settings) -> tuple[Classificacao, str | None]:
    """Devolve a classificação e, se o LLM falhou, uma mensagem para virar alerta informativo."""
    regras = por_regras(cupom)
    if settings.llm_provider == "none" or regras.confianca >= settings.llm_limiar_regras:
        return regras, None

    from .llm import LLMIndisponivel, classificar_com_llm

    try:
        categoria = classificar_com_llm(cupom, settings)
        return Classificacao(categoria, 0.9, f"llm:{settings.llm_provider}"), None
    except LLMIndisponivel as exc:
        log.warning("LLM indisponível, usando regras: %s", exc)
        return regras, f"Categorização por LLM falhou ({exc}); usada a regra local."
