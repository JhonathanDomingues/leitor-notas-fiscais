from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from PIL import Image, ImageOps


@dataclass(frozen=True)
class ResultadoOCR:
    texto: str
    confianca: float | None  # média 0..1 informada pelo motor, quando existe


class MotorOCR(Protocol):
    nome: str

    def reconhecer(self, imagem: Image.Image) -> ResultadoOCR: ...


def preparar(imagem: Image.Image, largura_minima: int = 1200) -> Image.Image:
    """Pré-processamento comum: tons de cinza, contraste e ampliação.

    Cupons de bobina térmica são estreitos e de fonte pequena; ampliar para
    ~1200 px de largura melhora bastante o Tesseract.
    """
    img = ImageOps.grayscale(imagem)
    img = ImageOps.autocontrast(img, cutoff=1)
    if img.width < largura_minima:
        fator = largura_minima / img.width
        img = img.resize((largura_minima, round(img.height * fator)), Image.Resampling.LANCZOS)
    return img
