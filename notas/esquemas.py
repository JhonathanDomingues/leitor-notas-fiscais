"""Esquemas de resposta da API (Pydantic). Valores monetários saem como string decimal ("49.80")."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from .db import Nota, Status, de_centavos
from .dominio import Alerta, Emissor, Item
from .validadores import formatar_cnpj


class UploadResposta(BaseModel):
    id: str
    status: Status
    duplicada: bool = Field(description="O mesmo arquivo (sha256) já tinha sido enviado; nada foi reprocessado.")
    sha256: str
    links: dict[str, str]


class NotaResumo(BaseModel):
    id: str
    status: Status
    nome_arquivo: str
    emissor: Emissor
    data_emissao: datetime | None
    total: Decimal | None
    categoria: str | None
    confianca: float | None
    qtd_alertas: int
    criado_em: datetime


class NotaDetalhe(BaseModel):
    id: str
    status: Status
    nome_arquivo: str
    sha256: str
    tentativas: int
    erro: str | None
    emissor: Emissor
    data_emissao: datetime | None
    itens: list[Item]
    subtotal: Decimal | None
    desconto: Decimal | None
    total: Decimal | None
    forma_pagamento: str | None
    chave_acesso: str | None
    chave_acesso_valida: bool | None
    modelo_documento: str | None
    categoria: str | None
    categoria_origem: str | None
    confianca: float | None = Field(description="0 a 1: combina a confiança do OCR com a fração de campos válidos.")
    extracao: dict[str, str | float | None]
    alertas: list[Alerta]
    criado_em: datetime
    processado_em: datetime | None


class Pagina(BaseModel):
    itens: list[NotaResumo]
    total: int
    pagina: int
    por_pagina: int


class GrupoDespesa(BaseModel):
    chave: str
    descricao: str | None = None
    total: Decimal
    quantidade: int


class ResumoDespesas(BaseModel):
    mes: str
    total: Decimal
    quantidade_notas: int
    notas_com_alerta: int
    por_categoria: list[GrupoDespesa]
    por_emissor: list[GrupoDespesa]


def _emissor(n: Nota) -> Emissor:
    return Emissor(
        razao_social=n.emissor_razao_social,
        cnpj=formatar_cnpj(n.emissor_cnpj) if n.emissor_cnpj else None,
        cnpj_valido=bool(n.emissor_cnpj_valido),
    )


def resumo_de(n: Nota) -> NotaResumo:
    return NotaResumo(
        id=n.id, status=Status(n.status), nome_arquivo=n.nome_arquivo, emissor=_emissor(n),
        data_emissao=n.data_emissao, total=de_centavos(n.total_centavos), categoria=n.categoria,
        confianca=n.confianca, qtd_alertas=len(n.alertas or []), criado_em=n.criado_em,
    )


def detalhe_de(n: Nota) -> NotaDetalhe:
    return NotaDetalhe(
        id=n.id, status=Status(n.status), nome_arquivo=n.nome_arquivo, sha256=n.sha256,
        tentativas=n.tentativas, erro=n.erro, emissor=_emissor(n), data_emissao=n.data_emissao,
        itens=[
            Item(
                numero=i.numero, codigo=i.codigo, descricao=i.descricao,
                quantidade=(Decimal(i.quantidade_milesimos) / 1000).normalize(), unidade=i.unidade,
                valor_unitario=de_centavos(i.valor_unitario_centavos), valor_total=de_centavos(i.valor_total_centavos),
            )
            for i in n.itens
        ],
        subtotal=de_centavos(n.subtotal_centavos), desconto=de_centavos(n.desconto_centavos),
        total=de_centavos(n.total_centavos), forma_pagamento=n.forma_pagamento,
        chave_acesso=n.chave_acesso, chave_acesso_valida=n.chave_acesso_valida,
        modelo_documento=n.modelo_documento, categoria=n.categoria, categoria_origem=n.categoria_origem,
        confianca=n.confianca,
        extracao={"origem": n.origem_texto, "motor_ocr": n.motor_ocr, "confianca_ocr": n.confianca_ocr},
        alertas=[Alerta.model_validate(a) for a in (n.alertas or [])],
        criado_em=n.criado_em, processado_em=n.processado_em,
    )
