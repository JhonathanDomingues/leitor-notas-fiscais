"""Tesseract via pytesseract (motor de produção, instalado na imagem do worker)."""
from __future__ import annotations

from collections import defaultdict

from PIL import Image

from .base import ResultadoOCR, preparar

# psm 6: bloco uniforme de texto, que é o caso de um cupom.
_CONFIG = "--oem 1 --psm 6 -c preserve_interword_spaces=1"


class MotorTesseract:
    nome = "tesseract"

    def __init__(self, idioma: str = "por") -> None:
        import pytesseract

        self._pt = pytesseract
        self.idioma = idioma

    def reconhecer(self, imagem: Image.Image) -> ResultadoOCR:
        dados = self._pt.image_to_data(
            preparar(imagem), lang=self.idioma, config=_CONFIG, output_type=self._pt.Output.DICT
        )
        linhas: dict[tuple[int, int, int], list[str]] = defaultdict(list)
        confs: list[float] = []
        for i, palavra in enumerate(dados["text"]):
            if not palavra.strip():
                continue
            linhas[(dados["block_num"][i], dados["par_num"][i], dados["line_num"][i])].append(palavra)
            conf = float(dados["conf"][i])
            if conf >= 0:
                confs.append(conf / 100)
        texto = "\n".join(" ".join(p) for _, p in sorted(linhas.items()))
        return ResultadoOCR(texto=texto, confianca=round(sum(confs) / len(confs), 3) if confs else None)
