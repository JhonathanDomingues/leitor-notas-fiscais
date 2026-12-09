"""Persistência com SQLAlchemy 2. SQLite em dev/testes, Postgres em produção.

Valores monetários são gravados em **centavos** (inteiro) e quantidades em
**milésimos**: soma exata em qualquer banco, sem depender de suporte a DECIMAL
(o SQLite não tem).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker


class Status(StrEnum):
    PENDENTE = "pendente"
    PROCESSANDO = "processando"
    CONCLUIDA = "concluida"
    ERRO = "erro"


def agora() -> datetime:
    return datetime.now(UTC)


def para_centavos(valor: Decimal | None) -> int | None:
    return None if valor is None else int((valor * 100).to_integral_value())


def de_centavos(valor: int | None) -> Decimal | None:
    return None if valor is None else (Decimal(valor) / 100).quantize(Decimal("0.01"))


class Base(DeclarativeBase):
    pass


class Nota(Base):
    __tablename__ = "notas"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    nome_arquivo: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(64))
    tamanho_bytes: Mapped[int] = mapped_column(Integer)
    storage_chave: Mapped[str] = mapped_column(String(255))

    status: Mapped[str] = mapped_column(String(20), index=True, default=Status.PENDENTE.value)
    tentativas: Mapped[int] = mapped_column(Integer, default=0)
    erro: Mapped[str | None] = mapped_column(Text)

    origem_texto: Mapped[str | None] = mapped_column(String(20))
    motor_ocr: Mapped[str | None] = mapped_column(String(30))
    texto_extraido: Mapped[str | None] = mapped_column(Text)
    confianca: Mapped[float | None] = mapped_column(Float)
    confianca_ocr: Mapped[float | None] = mapped_column(Float)

    emissor_razao_social: Mapped[str | None] = mapped_column(String(255))
    emissor_cnpj: Mapped[str | None] = mapped_column(String(14), index=True)
    emissor_cnpj_valido: Mapped[bool | None] = mapped_column(Boolean)
    data_emissao: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    subtotal_centavos: Mapped[int | None] = mapped_column(BigInteger)
    desconto_centavos: Mapped[int | None] = mapped_column(BigInteger)
    total_centavos: Mapped[int | None] = mapped_column(BigInteger)
    forma_pagamento: Mapped[str | None] = mapped_column(String(30))
    chave_acesso: Mapped[str | None] = mapped_column(String(44))
    chave_acesso_valida: Mapped[bool | None] = mapped_column(Boolean)
    modelo_documento: Mapped[str | None] = mapped_column(String(20))
    categoria: Mapped[str | None] = mapped_column(String(30), index=True)
    categoria_origem: Mapped[str | None] = mapped_column(String(30))
    alertas: Mapped[list[dict]] = mapped_column(JSON, default=list)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=agora, onupdate=agora)
    processado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    itens: Mapped[list[ItemNota]] = relationship(
        back_populates="nota", cascade="all, delete-orphan", order_by="ItemNota.ordem", lazy="selectin"
    )


class ItemNota(Base):
    __tablename__ = "itens_nota"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nota_id: Mapped[str] = mapped_column(ForeignKey("notas.id", ondelete="CASCADE"), index=True)
    ordem: Mapped[int] = mapped_column(Integer)
    numero: Mapped[int | None] = mapped_column(Integer)
    codigo: Mapped[str | None] = mapped_column(String(20))
    descricao: Mapped[str] = mapped_column(String(255))
    quantidade_milesimos: Mapped[int] = mapped_column(BigInteger)
    unidade: Mapped[str | None] = mapped_column(String(10))
    valor_unitario_centavos: Mapped[int] = mapped_column(BigInteger)
    valor_total_centavos: Mapped[int] = mapped_column(BigInteger)

    nota: Mapped[Nota] = relationship(back_populates="itens")


class Database:
    def __init__(self, url: str) -> None:
        kwargs: dict = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            caminho = url.split("///", 1)[-1]
            if caminho and caminho != ":memory:":
                Path(caminho).parent.mkdir(parents=True, exist_ok=True)
            kwargs["connect_args"] = {"check_same_thread": False}
        self.engine: Engine = create_engine(url, **kwargs)
        if url.startswith("sqlite"):
            event.listen(self.engine, "connect", _sqlite_pragmas)
        self.sessao = sessionmaker(self.engine, expire_on_commit=False)

    def criar_tabelas(self) -> None:
        Base.metadata.create_all(self.engine)


def _sqlite_pragmas(conexao, _registro) -> None:  # noqa: ANN001
    cur = conexao.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA journal_mode=WAL")  # API e thread do worker lendo/escrevendo juntos
    cur.close()
