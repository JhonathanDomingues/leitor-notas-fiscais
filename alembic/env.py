"""Migrações. Usa a mesma DATABASE_URL da aplicação."""
from sqlalchemy import create_engine

from alembic import context
from notas.config import get_settings
from notas.db import Base

target_metadata = Base.metadata
url = get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(url)
    with engine.connect() as conexao:
        context.configure(
            connection=conexao, target_metadata=target_metadata, compare_type=True,
            render_as_batch=conexao.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
