"""RapidOCR (PaddleOCR exportado para ONNX). Roda só com pip, sem pacote de sistema.

Útil para desenvolvimento local quando não há Tesseract. O RapidOCR devolve
caixas por palavra/trecho; aqui elas são reagrupadas em linhas pela posição
vertical, que é o formato que o parser espera.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

from .base import ResultadoOCR, preparar


class MotorRapidOCR:
    nome = "rapidocr"

    def __init__(self) -> None:
        from rapidocr_onnxruntime import RapidOCR

        self._ocr = RapidOCR()

    def reconhecer(self, imagem: Image.Image) -> ResultadoOCR:
        img = preparar(imagem, largura_minima=900).convert("RGB")
        resultado, _ = self._ocr(np.asarray(img))
        if not resultado:
            return ResultadoOCR(texto="", confianca=0.0)

        caixas = []
        for caixa, texto, score in resultado:
            ys = [p[1] for p in caixa]
            caixas.append((min(ys), max(ys), min(p[0] for p in caixa), texto, float(score)))
        caixas.sort(key=lambda c: (c[0] + c[1]) / 2)

        linhas: list[list[tuple]] = []
        for c in caixas:
            centro, altura = (c[0] + c[1]) / 2, c[1] - c[0]
            if linhas:
                ult = linhas[-1]
                centro_ult = sum((x[0] + x[1]) / 2 for x in ult) / len(ult)
                if abs(centro - centro_ult) < altura * 0.5:
                    ult.append(c)
                    continue
            linhas.append([c])

        texto = "\n".join(" ".join(c[3] for c in sorted(linha, key=lambda c: c[2])) for linha in linhas)
        confianca = sum(c[4] for c in caixas) / len(caixas)
        return ResultadoOCR(texto=texto, confianca=round(confianca, 3))
