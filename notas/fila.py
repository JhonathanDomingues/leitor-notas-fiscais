"""Fila de processamento. Drivers:

* `redis`  – RQ, para produção (API e worker em processos/containers separados);
* `memory` – thread em segundo plano no próprio processo da API (dev, `uvicorn --reload`);
* `sync`   – executa na hora, dentro da requisição (testes: determinístico).

O retry fica na fila (RQ `Retry` ou laço local); a decisão de *se* vale a pena
tentar de novo fica no serviço (`ErroPermanente` não é retentado).
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from typing import Protocol

from .config import Settings

log = logging.getLogger(__name__)
Processador = Callable[[str], None]
INTERVALOS_RETRY = [5, 30, 120]  # segundos entre tentativas no Redis


class Fila(Protocol):
    nome: str

    def enfileirar(self, nota_id: str) -> None: ...
    def verificar(self) -> None: ...


def _executar_com_retry(processar: Processador, nota_id: str, tentativas: int, espera: float) -> None:
    for n in range(1, tentativas + 1):
        try:
            processar(nota_id)
            return
        except Exception:  # o serviço já registrou o erro na nota
            log.exception("tentativa %s/%s falhou para a nota %s", n, tentativas, nota_id)
            if espera:
                time.sleep(espera * n)


class FilaSync:
    nome = "sync"

    def __init__(self, processar: Processador, tentativas: int) -> None:
        self._processar, self._tentativas = processar, tentativas

    def enfileirar(self, nota_id: str) -> None:
        _executar_com_retry(self._processar, nota_id, self._tentativas, espera=0)

    def verificar(self) -> None:
        return None


class FilaMemoria:
    nome = "memory"

    def __init__(self, processar: Processador, tentativas: int, espera: float = 0.5) -> None:
        self._processar, self._tentativas, self._espera = processar, tentativas, espera
        self._fila: queue.Queue[str] = queue.Queue()
        self._thread = threading.Thread(target=self._laco, name="worker-memoria", daemon=True)
        self._thread.start()

    def _laco(self) -> None:
        while True:
            nota_id = self._fila.get()
            try:
                _executar_com_retry(self._processar, nota_id, self._tentativas, self._espera)
            finally:
                self._fila.task_done()

    def enfileirar(self, nota_id: str) -> None:
        self._fila.put(nota_id)

    def aguardar(self) -> None:
        """Bloqueia até a fila esvaziar (usado em testes)."""
        self._fila.join()

    def verificar(self) -> None:
        if not self._thread.is_alive():
            raise RuntimeError("thread do worker em memória morreu")


class FilaRedis:
    nome = "redis"

    def __init__(self, s: Settings) -> None:
        from redis import Redis
        from rq import Queue

        self.conexao = Redis.from_url(s.redis_url)
        self.fila = Queue(s.fila_nome, connection=self.conexao)
        self._tentativas = s.max_tentativas

    def enfileirar(self, nota_id: str) -> None:
        from rq import Retry

        retries = max(self._tentativas - 1, 0)
        self.fila.enqueue(
            "notas.worker.processar_job", nota_id,
            retry=Retry(max=retries, interval=INTERVALOS_RETRY[:retries]) if retries else None,
            job_timeout=300, result_ttl=3600, failure_ttl=7 * 24 * 3600,
        )

    def verificar(self) -> None:
        self.conexao.ping()


def criar_fila(s: Settings, processar: Processador) -> Fila:
    if s.fila_driver == "redis":
        return FilaRedis(s)
    if s.fila_driver == "memory":
        return FilaMemoria(processar, s.max_tentativas)
    return FilaSync(processar, s.max_tentativas)
