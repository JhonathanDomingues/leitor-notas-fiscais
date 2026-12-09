"""Driver `redis` (RQ) de ponta a ponta usando fakeredis: enfileira pela API e
processa com um worker RQ de verdade em modo burst."""
import pytest
from fastapi.testclient import TestClient

fakeredis = pytest.importorskip("fakeredis")
from rq import SimpleWorker  # noqa: E402

from notas import fila as modulo_fila  # noqa: E402
from notas import worker as modulo_worker  # noqa: E402
from notas.api import criar_app  # noqa: E402

from .conftest import enviar  # noqa: E402


@pytest.fixture
def cliente_redis(settings, monkeypatch):
    servidor = fakeredis.FakeServer()
    monkeypatch.setattr("redis.Redis.from_url", lambda *a, **k: fakeredis.FakeRedis(server=servidor))
    settings.fila_driver = "redis"
    with TestClient(criar_app(settings)) as c:
        # o job RQ chama notas.worker.processar_job, que monta o container a partir do ambiente;
        # aqui ele usa o mesmo container da API de teste.
        monkeypatch.setattr(modulo_worker, "_container", lambda: c.app.state.container)
        yield c


def _rodar_worker(cliente) -> None:
    fila = cliente.app.state.container.fila
    SimpleWorker([fila.fila], connection=fila.conexao).work(burst=True)


def test_upload_fica_pendente_ate_o_worker_rodar(cliente_redis):
    r = enviar(cliente_redis, "cupom_01_supermercado.png")
    assert r.status_code == 202 and r.json()["status"] == "pendente"
    nota_id = r.json()["id"]
    assert cliente_redis.get(f"/notas/{nota_id}").json()["status"] == "pendente"
    assert cliente_redis.app.state.container.fila.fila.count == 1

    _rodar_worker(cliente_redis)
    nota = cliente_redis.get(f"/notas/{nota_id}").json()
    assert nota["status"] == "concluida" and nota["total"] == "106.73"
    assert cliente_redis.get("/health").json()["checagens"]["fila"] == "ok"


def test_job_com_falha_transitoria_e_reagendado(cliente_redis, monkeypatch):
    servico = cliente_redis.app.state.container.servico
    leitura_real = servico.storage.ler
    chamadas = []

    def ler_instavel(chave):
        chamadas.append(chave)
        if len(chamadas) == 1:
            raise ConnectionError("MinIO reiniciando")
        return leitura_real(chave)

    monkeypatch.setattr(servico.storage, "ler", ler_instavel)
    monkeypatch.setattr(modulo_fila, "INTERVALOS_RETRY", [0, 0, 0])

    nota_id = enviar(cliente_redis, "cupom_03_farmacia.png").json()["id"]
    _rodar_worker(cliente_redis)
    nota = cliente_redis.get(f"/notas/{nota_id}").json()
    # 1ª tentativa falhou e voltou para "pendente"; o RQ reagenda (intervalo 0 = fila na hora)
    assert nota["tentativas"] >= 1
    _rodar_worker(cliente_redis)
    nota = cliente_redis.get(f"/notas/{nota_id}").json()
    assert nota["status"] == "concluida" and nota["tentativas"] == 2
