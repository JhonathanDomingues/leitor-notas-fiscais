"""Validação de CNPJ e da chave de acesso da NF-e/NFC-e pelo dígito verificador.

O CNPJ segue a mesma lógica do projeto extrator-contratos-lgpd (copiada aqui
porque cada projeto é um repositório independente).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_UFS = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
    "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL",
    "28": "SE", "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR",
    "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF",
}
_MODELOS = {"55": "NF-e", "65": "NFC-e", "59": "CF-e SAT"}


def somente_digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor or "")


# --------------------------------------------------------------------------- CNPJ
def _dv_cnpj(base: str) -> int:
    pesos = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    if len(base) == 13:
        pesos = [6] + pesos
    resto = sum(int(x) * p for x, p in zip(base, pesos, strict=False)) % 11
    return 0 if resto < 2 else 11 - resto


def cnpj_valido(valor: str) -> bool:
    d = somente_digitos(valor)
    if len(d) != 14 or d == d[0] * 14:
        return False
    return int(d[12]) == _dv_cnpj(d[:12]) and int(d[13]) == _dv_cnpj(d[:13])


def completar_cnpj(base12: str) -> str:
    """Calcula os dois dígitos verificadores (usado pelo gerador de cupons fictícios)."""
    b = somente_digitos(base12)
    if len(b) != 12:
        raise ValueError("a base do CNPJ precisa de 12 dígitos")
    b += str(_dv_cnpj(b))
    return b + str(_dv_cnpj(b))


def formatar_cnpj(valor: str) -> str:
    d = somente_digitos(valor)
    if len(d) != 14:
        return valor
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


# ------------------------------------------------------------- Chave de acesso
def dv_chave_acesso(base43: str) -> int:
    """Módulo 11 com pesos 2..9 da direita para a esquerda (Manual de Orientação do Contribuinte)."""
    if len(base43) != 43 or not base43.isdigit():
        raise ValueError("a base da chave precisa de 43 dígitos")
    total, peso = 0, 2
    for algarismo in reversed(base43):
        total += int(algarismo) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = total % 11
    return 0 if resto < 2 else 11 - resto


def chave_acesso_valida(valor: str) -> bool:
    d = somente_digitos(valor)
    return len(d) == 44 and dv_chave_acesso(d[:43]) == int(d[43])


@dataclass(frozen=True)
class ChaveAcesso:
    """Campos embutidos nos 44 dígitos da chave."""

    uf: str | None
    ano_mes: str  # AAMM
    cnpj: str
    modelo: str
    serie: str
    numero: str

    @property
    def descricao_modelo(self) -> str:
        return _MODELOS.get(self.modelo, f"modelo {self.modelo}")


def decompor_chave(valor: str) -> ChaveAcesso:
    d = somente_digitos(valor)
    if len(d) != 44:
        raise ValueError("a chave de acesso tem 44 dígitos")
    return ChaveAcesso(
        uf=_UFS.get(d[0:2]),
        ano_mes=d[2:6],
        cnpj=d[6:20],
        modelo=d[20:22],
        serie=d[22:25],
        numero=d[25:34],
    )


def montar_chave_acesso(
    *, cuf: str, aamm: str, cnpj: str, modelo: str = "65", serie: int = 1,
    numero: int, tipo_emissao: int = 1, codigo: int,
) -> str:
    """Monta uma chave válida (usado pelo gerador de cupons fictícios e pelos testes)."""
    base = f"{cuf}{aamm}{somente_digitos(cnpj)}{modelo}{serie:03d}{numero:09d}{tipo_emissao}{codigo:08d}"
    return base + str(dv_chave_acesso(base))
