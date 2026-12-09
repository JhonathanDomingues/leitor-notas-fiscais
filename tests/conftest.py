from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from notas.api import criar_app
from notas.config import Settings

RAIZ = Path(__file__).resolve().parents[1]
SAMPLES = RAIZ / "samples"
GABARITO = {g["arquivo"]: g for g in json.loads((SAMPLES / "gabarito.json").read_text(encoding="utf-8"))}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Drivers locais: SQLite, pasta, fila síncrona e OCR sidecar (gabarito embutido)."""
    return Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'notas.db'}",
        storage_driver="local",
        storage_dir=str(tmp_path / "arquivos"),
        fila_driver="sync",
        ocr_engine="sidecar",
        llm_provider="none",
        max_tentativas=3,
    )


@pytest.fixture
def cliente(settings: Settings):
    with TestClient(criar_app(settings)) as c:
        yield c


def ler_sample(nome: str) -> bytes:
    return (SAMPLES / nome).read_bytes()


def enviar(cliente: TestClient, nome: str, dados: bytes | None = None):
    dados = ler_sample(nome) if dados is None else dados
    return cliente.post("/notas", files={"arquivo": (nome, dados, "application/octet-stream")})
