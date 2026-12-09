"""Integração com OCR de verdade sobre os cupons sintéticos de `samples/`.

Não roda por padrão (`-m 'not ocr'` no pyproject). Para rodar:

    OCR_TEST_ENGINE=tesseract pytest -m ocr   # CI: apt install tesseract-ocr tesseract-ocr-por
    OCR_TEST_ENGINE=rapidocr  pytest -m ocr   # local: pip install rapidocr-onnxruntime

Sem variável, usa o que houver (tesseract, depois rapidocr) e pula se não houver nada.
As asserções são deliberadamente sobre os campos que mais importam para o
controle de despesas (CNPJ e total) e sobre o alerta do cupom inconsistente.
"""
import os
import shutil
from decimal import Decimal

import pytest

from notas.config import Settings
from notas.consistencia import verificar
from notas.extracao import extrair_texto
from notas.ocr import criar_motor
from notas.parser import interpretar

from .conftest import GABARITO, ler_sample

pytestmark = pytest.mark.ocr
IMAGENS = [n for n in sorted(GABARITO) if not n.endswith(".pdf") or "escaneado" in n]


def _engine() -> str:
    escolhido = os.environ.get("OCR_TEST_ENGINE")
    if escolhido:
        return escolhido
    if shutil.which("tesseract"):
        return "tesseract"
    try:
        import rapidocr_onnxruntime  # noqa: F401

        return "rapidocr"
    except ImportError:
        pytest.skip("nenhum motor de OCR instalado")


@pytest.fixture(scope="module")
def motor():
    return criar_motor(Settings(_env_file=None, ocr_engine=_engine()))


@pytest.mark.parametrize("nome", IMAGENS)
def test_ocr_real_extrai_cnpj_e_total(motor, nome):
    g = GABARITO[nome]
    extraido = extrair_texto(ler_sample(nome), motor)
    cupom = interpretar(extraido.texto)
    contexto = f"\n--- texto reconhecido por {motor.nome} ---\n{extraido.texto}"

    assert extraido.origem == "ocr"
    assert cupom.emissor.cnpj == g["cnpj"], contexto
    assert cupom.emissor.cnpj_valido, contexto
    assert cupom.total == Decimal(g["total"]), contexto

    alertas = {a.codigo for a in verificar(cupom)}
    if g["inconsistente"]:
        assert "TOTAL_DIVERGENTE" in alertas, contexto
