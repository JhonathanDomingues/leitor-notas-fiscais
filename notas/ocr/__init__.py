"""Motores de OCR plugáveis. Escolha com `OCR_ENGINE`.

| Motor       | Onde usar                       | Observação                                         |
|-------------|---------------------------------|----------------------------------------------------|
| `tesseract` | produção (imagem do worker)     | pytesseract + pacote `tesseract-ocr-por`            |
| `rapidocr`  | desenvolvimento local, sem apt  | `pip install rapidocr-onnxruntime` (modelos ONNX)  |
| `sidecar`   | **somente testes**              | lê o texto-gabarito embutido no PNG sintético      |
| `auto`      | padrão                          | tesseract se houver binário, senão rapidocr        |
"""
from __future__ import annotations

import shutil

from ..config import Settings
from ..erros import ErroPermanente
from .base import MotorOCR, ResultadoOCR


def criar_motor(settings: Settings) -> MotorOCR:
    nome = settings.ocr_engine
    if nome == "auto":
        if shutil.which("tesseract"):
            nome = "tesseract"
        else:
            try:
                import rapidocr_onnxruntime  # noqa: F401

                nome = "rapidocr"
            except ImportError:
                nome = "nenhum"
    if nome == "tesseract":
        from .tesseract import MotorTesseract

        return MotorTesseract(idioma=settings.tesseract_idioma)
    if nome == "rapidocr":
        from .rapid import MotorRapidOCR

        return MotorRapidOCR()
    if nome == "sidecar":
        from .sidecar import MotorSidecar

        return MotorSidecar()
    return MotorDesligado()


class MotorDesligado:
    nome = "nenhum"

    def reconhecer(self, imagem):  # noqa: ANN001
        raise ErroPermanente(
            "nenhum motor de OCR disponível: instale o Tesseract (tesseract-ocr-por) "
            "ou `pip install rapidocr-onnxruntime`, ou envie um PDF com texto"
        )


__all__ = ["MotorOCR", "ResultadoOCR", "criar_motor"]
