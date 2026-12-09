"""Worker RQ: `python -m notas.worker` (ou `--healthcheck` para o Docker).

Com `FILA_DRIVER=memory|sync` não há worker separado: o processamento roda
no próprio processo da API.
"""
from __future__ import annotations

import argparse
import logging
import shutil
import sys
from functools import lru_cache

from .config import get_settings
from .container import Container, montar

log = logging.getLogger("notas.worker")


@lru_cache
def _container() -> Container:
    return montar(get_settings())


def processar_job(nota_id: str) -> None:
    """Ponto de entrada do job enfileirado pela API (referenciado por nome no RQ)."""
    _container().servico.processar(nota_id)


def healthcheck() -> int:
    s = get_settings()
    from redis import Redis

    Redis.from_url(s.redis_url, socket_connect_timeout=3).ping()
    if s.ocr_engine == "tesseract" and not shutil.which("tesseract"):
        print("tesseract não encontrado", file=sys.stderr)
        return 1
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--healthcheck", action="store_true")
    args = ap.parse_args()
    if args.healthcheck:
        sys.exit(healthcheck())

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from redis import Redis
    from rq import Queue, SimpleWorker

    s = get_settings()
    c = _container()
    log.info("worker iniciado: fila=%s ocr=%s storage=%s", s.fila_nome, c.servico.motor.nome, c.storage.nome)
    conexao = Redis.from_url(s.redis_url)
    # SimpleWorker executa o job no próprio processo (sem fork por job): o motor de OCR
    # é carregado uma vez e conexões de banco/S3 não são herdadas por processos filhos.
    # Para escalar, suba mais réplicas do worker. O scheduler é o que agenda os retries.
    SimpleWorker([Queue(s.fila_nome, connection=conexao)], connection=conexao).work(with_scheduler=True)


if __name__ == "__main__":
    main()
