"""Exceções de domínio.

A distinção importa para o retry: erro permanente (arquivo corrompido, OCR
desligado) não melhora com nova tentativa, então a nota vai direto para
`erro`. Qualquer outra exceção é tratada como transitória (storage fora do ar,
banco reiniciando) e o job é reenfileirado até `MAX_TENTATIVAS`.
"""


class ErroPermanente(Exception):
    """Falha que não se resolve tentando de novo."""


class ArquivoInvalido(ErroPermanente):
    """Upload com tipo não suportado, vazio ou corrompido."""
