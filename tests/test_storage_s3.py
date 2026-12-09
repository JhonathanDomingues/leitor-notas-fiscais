"""Driver S3 (MinIO em produção) contra o mock da AWS do moto."""
import pytest
from fastapi.testclient import TestClient

moto = pytest.importorskip("moto")

from notas.api import criar_app  # noqa: E402
from notas.storage import StorageS3, criar_storage  # noqa: E402

from .conftest import enviar, ler_sample  # noqa: E402


@pytest.fixture
def settings_s3(settings, monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "teste")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "teste")
    settings.storage_driver = "s3"
    settings.s3_bucket = "notas-teste"
    settings.s3_endpoint_publico = "http://localhost:9000"
    with moto.mock_aws():
        yield settings


def test_cria_bucket_grava_le_e_assina_url(settings_s3):
    st = criar_storage(settings_s3)
    assert isinstance(st, StorageS3)
    st.verificar()  # o bucket foi criado no start
    st.salvar("notas/ab/abc.png", b"conteudo", "image/png")
    assert st.ler("notas/ab/abc.png") == b"conteudo"
    url = st.url_download("notas/ab/abc.png", "cupom.png")
    # a URL usa o host público, não o endereço interno do compose
    assert url.startswith("http://localhost:9000/notas-teste/notas/ab/abc.png?")
    assert "X-Amz-Signature=" in url and "X-Amz-Expires=300" in url


def test_ciclo_completo_com_s3(settings_s3):
    with TestClient(criar_app(settings_s3)) as cliente:
        nota_id = enviar(cliente, "cupom_01_supermercado.png").json()["id"]
        assert cliente.get(f"/notas/{nota_id}").json()["status"] == "concluida"
        r = cliente.get(f"/notas/{nota_id}/arquivo", follow_redirects=False)
        assert r.status_code == 307 and r.headers["location"].startswith("http://localhost:9000/")
        sha = cliente.get(f"/notas/{nota_id}").json()["sha256"]
        assert cliente.app.state.container.storage.ler(f"notas/{sha[:2]}/{sha}.png") == ler_sample("cupom_01_supermercado.png")
