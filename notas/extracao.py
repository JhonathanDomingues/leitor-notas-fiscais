"""Do arquivo binário ao texto: OCR para imagens, texto nativo para PDFs.

PDF com camada de texto (NFC-e baixada do site da SEFAZ, por exemplo) é lido
com pdfplumber, sem OCR, que é mais rápido e não erra. Se a página não tem
texto (PDF escaneado), ela é renderizada a 300 dpi e vai para o OCR.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from .erros import ArquivoInvalido
from .ocr import MotorOCR
from .ocr.sidecar import CHAVE_GABARITO

Image.MAX_IMAGE_PIXELS = 40_000_000  # protege contra "decompression bomb"
MAX_PAGINAS_PDF = 5
MIN_CARACTERES_TEXTO = 40

TIPOS = {"image/jpeg": "jpg", "image/png": "png", "application/pdf": "pdf"}


def detectar_tipo(dados: bytes) -> str | None:
    """Tipo real pelos *magic bytes*; o Content-Type do cliente não é confiável."""
    if dados.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if dados.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if dados.startswith(b"%PDF-"):
        return "application/pdf"
    return None


@dataclass(frozen=True)
class TextoExtraido:
    texto: str
    origem: str  # "pdf-texto" | "ocr"
    motor: str | None
    confianca_ocr: float | None


def _abrir_imagem(dados: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(dados))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ArquivoInvalido(f"imagem ilegível: {exc}") from exc
    info = dict(img.info)
    img = ImageOps.exif_transpose(img)  # fotos de celular vêm com rotação no EXIF
    for chave in (CHAVE_GABARITO, "comment"):  # metadados usados só pelo motor sidecar (testes)
        if chave in info:
            img.info.setdefault(chave, info[chave])
    return img


def _texto_pdf(dados: bytes, motor: MotorOCR) -> TextoExtraido:
    import pdfplumber

    try:
        pdf = pdfplumber.open(io.BytesIO(dados))
    except Exception as exc:  # pdfminer lança vários tipos diferentes
        raise ArquivoInvalido(f"PDF ilegível: {exc}") from exc
    with pdf:
        paginas = pdf.pages[:MAX_PAGINAS_PDF]
        texto = "\n".join((p.extract_text(layout=False) or "") for p in paginas)
        if len(re.sub(r"\s", "", texto)) >= MIN_CARACTERES_TEXTO:
            return TextoExtraido(texto=texto, origem="pdf-texto", motor=None, confianca_ocr=None)

        # PDF escaneado: renderiza e faz OCR página a página.
        partes, confs = [], []
        for pagina in paginas:
            imagem = pagina.to_image(resolution=300).original
            r = motor.reconhecer(imagem)
            partes.append(r.texto)
            if r.confianca is not None:
                confs.append(r.confianca)
    return TextoExtraido(
        texto="\n".join(partes), origem="ocr", motor=motor.nome,
        confianca_ocr=round(sum(confs) / len(confs), 3) if confs else None,
    )


def extrair_texto(dados: bytes, motor: MotorOCR) -> TextoExtraido:
    tipo = detectar_tipo(dados)
    if tipo == "application/pdf":
        return _texto_pdf(dados, motor)
    if tipo in ("image/jpeg", "image/png"):
        r = motor.reconhecer(_abrir_imagem(dados))
        return TextoExtraido(texto=r.texto, origem="ocr", motor=motor.nome, confianca_ocr=r.confianca)
    raise ArquivoInvalido("tipo de arquivo não suportado (use JPG, PNG ou PDF)")
