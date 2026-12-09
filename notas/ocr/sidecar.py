"""Motor "sidecar": **apenas para testes**. Não faz OCR.

O gerador de cupons sintéticos (`scripts/gerar_cupons.py`) grava no próprio
PNG, num bloco de texto (chunk `tEXt` com a chave `gabarito`), ou no
comentário do JPEG (prefixo `gabarito:`), o texto exato que foi desenhado. Este motor devolve esse texto. Serve para testar o
pipeline inteiro (upload, fila, worker, parser, banco) de forma determinística,
em qualquer máquina, sem depender da qualidade de um OCR real.

Uma imagem sem gabarito (qualquer foto real) gera erro permanente.
"""
from __future__ import annotations

from PIL import Image

from ..erros import ErroPermanente
from .base import ResultadoOCR

CHAVE_GABARITO = "gabarito"


class MotorSidecar:
    nome = "sidecar"

    def reconhecer(self, imagem: Image.Image) -> ResultadoOCR:
        texto = imagem.info.get(CHAVE_GABARITO)
        comentario = imagem.info.get("comment") or b""
        if not texto and isinstance(comentario, bytes) and comentario.startswith(b"gabarito:"):
            texto = comentario[len(b"gabarito:"):].decode("utf-8")
        if not texto:
            raise ErroPermanente("motor sidecar só funciona com cupons sintéticos que trazem o gabarito embutido")
        return ResultadoOCR(texto=texto, confianca=1.0)
