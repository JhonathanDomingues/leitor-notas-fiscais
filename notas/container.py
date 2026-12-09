"""Monta as dependências a partir das configurações (composition root)."""
from __future__ import annotations

from dataclasses import dataclass

from .config import Settings
from .db import Database
from .fila import Fila, criar_fila
from .ocr import criar_motor
from .servico import ServicoNotas
from .storage import Storage, criar_storage


@dataclass
class Container:
    settings: Settings
    db: Database
    storage: Storage
    fila: Fila
    servico: ServicoNotas


def montar(settings: Settings) -> Container:
    db = Database(settings.database_url)
    if settings.criar_tabelas_no_start:
        db.criar_tabelas()
    storage = criar_storage(settings)
    servico = ServicoNotas(settings, db, storage, motor_ocr=lambda: criar_motor(settings))
    fila = criar_fila(settings, servico.processar)
    servico.fila = fila
    return Container(settings, db, storage, fila, servico)
