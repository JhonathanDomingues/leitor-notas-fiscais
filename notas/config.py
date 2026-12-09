"""Configuração por variáveis de ambiente (12-factor).

Os valores padrão rodam tudo localmente, sem nenhum serviço externo:
SQLite, pasta local como storage, fila síncrona e o melhor OCR disponível na máquina.
Em produção, o docker-compose troca cada driver por variável de ambiente.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Banco
    database_url: str = "sqlite:///./dados/notas.db"
    criar_tabelas_no_start: bool = Field(
        default=True,
        description="Atalho de desenvolvimento. Em produção use `alembic upgrade head`.",
    )

    # Storage
    storage_driver: Literal["local", "s3"] = "local"
    storage_dir: str = "./dados/arquivos"
    s3_bucket: str = "notas"
    s3_endpoint_url: str | None = None
    s3_endpoint_publico: str | None = Field(
        default=None,
        description="Endpoint usado só para assinar URLs (o navegador não enxerga o host interno do compose).",
    )
    s3_regiao: str = "us-east-1"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_url_expira_segundos: int = 300

    # Fila
    fila_driver: Literal["sync", "memory", "redis"] = "sync"
    redis_url: str = "redis://localhost:6379/0"
    fila_nome: str = "notas"
    max_tentativas: int = 3

    # OCR
    ocr_engine: Literal["auto", "tesseract", "rapidocr", "sidecar", "nenhum"] = "auto"
    tesseract_idioma: str = "por"

    # LLM (opcional; a categorização por regras é sempre o fallback)
    llm_provider: Literal["none", "anthropic", "openai", "ollama"] = "none"
    llm_modelo: str | None = None
    llm_timeout_segundos: float = 20.0
    llm_limiar_regras: float = Field(
        default=0.75,
        description="Se as regras já têm confiança acima disto, o LLM nem é chamado.",
    )
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    ollama_url: str = "http://localhost:11434"

    # Upload e regras de negócio
    max_upload_mb: float = 10.0
    tolerancia_centavos: int = Field(default=2, description="Diferença aceita entre soma dos itens e total.")


@lru_cache
def get_settings() -> Settings:
    return Settings()
