"""Retry, marcação de erro, fila em memória e extração de PDF."""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from notas.api import criar_app
from notas.extracao import extrair_texto
from notas.ocr.base import ResultadoOCR

from .conftest import SAMPLES, enviar, ler_sample


class StorageInstavel:
    """Envolve o storage real e falha nas primeiras `falhas` leituras (rede, MinIO reiniciando...)."""

    def __init__(self, real, falhas: int) -> None:
        self.real, self.falhas, self.leituras = real, falhas, 0
        self.nome = real.nome

    def __getattr__(self, nome):
        return getattr(self.real, nome)

    def ler(self, chave):
        self.leituras += 1
        if self.leituras <= self.falhas:
            raise ConnectionError("storage fora do ar")
        return self.real.ler(chave)


def _instavel(cliente, falhas):
    servico = cliente.app.state.container.servico
    servico.storage = StorageInstavel(servico.storage, falhas)
    return servico.storage


def test_falha_transitoria_e_retentada_ate_concluir(cliente):
    storage = _instavel(cliente, falhas=2)
    nota = cliente.get(f"/notas/{enviar(cliente, 'cupom_01_supermercado.png').json()['id']}").json()
    assert nota["status"] == "concluida"
    assert nota["tentativas"] == 3 and storage.leituras == 3
    assert nota["erro"] is None


def test_falha_persistente_marca_erro_apos_max_tentativas(cliente):
    _instavel(cliente, falhas=99)
    nota = cliente.get(f"/notas/{enviar(cliente, 'cupom_01_supermercado.png').json()['id']}").json()
    assert nota["status"] == "erro"
    assert nota["tentativas"] == 3
    assert "tentativa 3/3" in nota["erro"] and "storage fora do ar" in nota["erro"]


def test_erro_permanente_nao_e_retentado(cliente):
    # JPG sem gabarito: o motor sidecar recusa, e tentar de novo não adiantaria.
    buf = io.BytesIO()
    Image.new("RGB", (200, 100), "white").save(buf, "JPEG")
    nota = cliente.get(f"/notas/{enviar(cliente, 'foto.jpg', buf.getvalue()).json()['id']}").json()
    assert nota["status"] == "erro" and nota["tentativas"] == 1
    assert "sidecar" in nota["erro"]


def test_reenviar_arquivo_que_deu_erro_reprocessa(cliente):
    storage = _instavel(cliente, falhas=3)
    primeiro = enviar(cliente, "cupom_03_farmacia.png").json()
    assert cliente.get(f"/notas/{primeiro['id']}").json()["status"] == "erro"
    segundo = enviar(cliente, "cupom_03_farmacia.png")
    assert segundo.status_code == 202 and segundo.json()["id"] == primeiro["id"]
    assert cliente.get(f"/notas/{primeiro['id']}").json()["status"] == "concluida"
    assert storage.leituras == 4


def test_fila_em_memoria_processa_em_segundo_plano(settings):
    settings.fila_driver = "memory"
    with TestClient(criar_app(settings)) as cliente:
        fila = cliente.app.state.container.fila
        ids = [enviar(cliente, n).json()["id"] for n in ("cupom_01_supermercado.png", "cupom_02_posto.jpg")]
        fila.aguardar()
        assert [cliente.get(f"/notas/{i}").json()["status"] for i in ids] == ["concluida", "concluida"]


class MotorFalso:
    nome = "falso"

    def __init__(self, texto: str = "") -> None:
        self.texto, self.chamadas = texto, 0

    def reconhecer(self, imagem):
        self.chamadas += 1
        assert imagem.width > 500  # página renderizada a 300 dpi
        return ResultadoOCR(texto=self.texto, confianca=0.9)


def test_pdf_com_texto_nao_usa_ocr():
    motor = MotorFalso()
    r = extrair_texto(ler_sample("cupom_05_livraria.pdf"), motor)
    assert r.origem == "pdf-texto" and motor.chamadas == 0
    assert "LIVRARIA LER MAIS FICTICIA LTDA" in r.texto


def test_pdf_escaneado_cai_para_ocr():
    gabarito = (SAMPLES / "cupom_06_padaria_escaneado.txt").read_text(encoding="utf-8")
    motor = MotorFalso(gabarito)
    r = extrair_texto(ler_sample("cupom_06_padaria_escaneado.pdf"), motor)
    assert r.origem == "ocr" and r.motor == "falso" and motor.chamadas == 1
    assert r.confianca_ocr == 0.9


def test_pdf_corrompido_e_erro_permanente():
    from notas.erros import ArquivoInvalido

    with pytest.raises(ArquivoInvalido):
        extrair_texto(b"%PDF-1.4 lixo", MotorFalso())
