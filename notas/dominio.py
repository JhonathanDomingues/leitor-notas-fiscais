"""Modelos do domínio: o que sai do parser e é persistido/exposto pela API.

Dinheiro é sempre `Decimal` (nunca float). No banco ele é gravado em centavos
(inteiro), o que dá soma exata tanto no SQLite quanto no Postgres.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field


class Severidade(StrEnum):
    INFO = "info"
    AVISO = "aviso"
    ERRO = "erro"


class Alerta(BaseModel):
    codigo: str = Field(examples=["TOTAL_DIVERGENTE"])
    severidade: Severidade
    mensagem: str


class Emissor(BaseModel):
    razao_social: str | None = None
    cnpj: str | None = Field(default=None, examples=["12.345.678/0001-95"])
    cnpj_valido: bool = False


class Item(BaseModel):
    numero: int | None = None
    codigo: str | None = None
    descricao: str
    quantidade: Decimal
    unidade: str | None = None
    valor_unitario: Decimal
    valor_total: Decimal


class FormaPagamento(StrEnum):
    DINHEIRO = "dinheiro"
    CARTAO_CREDITO = "cartao_credito"
    CARTAO_DEBITO = "cartao_debito"
    PIX = "pix"
    VALE_ALIMENTACAO = "vale_alimentacao"
    VALE_REFEICAO = "vale_refeicao"
    OUTROS = "outros"


class CupomExtraido(BaseModel):
    """Resultado do parsing de um cupom/NFC-e. Todos os campos são opcionais:
    o OCR pode falhar em qualquer um deles, e a ausência vira alerta, não exceção."""

    emissor: Emissor = Field(default_factory=Emissor)
    data_emissao: datetime | None = None
    itens: list[Item] = Field(default_factory=list)
    subtotal: Decimal | None = None
    desconto: Decimal | None = None
    total: Decimal | None = None
    forma_pagamento: FormaPagamento | None = None
    chave_acesso: str | None = None
    chave_acesso_valida: bool | None = None
    modelo_documento: str | None = Field(default=None, examples=["NFC-e"])


class Categoria(StrEnum):
    ALIMENTACAO = "alimentacao"
    TRANSPORTE = "transporte"
    SAUDE = "saude"
    EDUCACAO = "educacao"
    MORADIA = "moradia"
    LAZER = "lazer"
    VESTUARIO = "vestuario"
    SERVICOS = "servicos"
    OUTROS = "outros"
