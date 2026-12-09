"""Parsing do texto de um cupom fiscal / NFC-e em campos estruturados.

O texto vem de OCR (ruidoso) ou de um PDF com texto (limpo). Por isso o parser:

* compara rótulos sem acento e em maiúsculas;
* corrige confusões típicas de OCR só dentro de tokens numéricos (O->0, l->1...);
* aceita três layouts de item (linha única com "x", duas linhas e tabular);
* nunca lança exceção por campo ausente: devolve `None` e quem decide o que
  fazer (alertas) é o módulo de consistência.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation

from .dominio import CupomExtraido, Emissor, FormaPagamento, Item
from .validadores import (
    chave_acesso_valida,
    cnpj_valido,
    decompor_chave,
    formatar_cnpj,
    somente_digitos,
)

# ----------------------------------------------------------------- utilidades
_VALOR = r"\d{1,3}(?:\.\d{3})+,\d{2}|\d+[.,]\d{2}"
_QTD = r"\d+(?:[.,]\d{1,3})?"
_UN = r"UN|UND|KG|G|LT|L|ML|PC|PCT|CX|FR|M|M2|M3"
_MOEDA = r"(?:R\s?[$S5]\s*)?"

_TRADUCAO_OCR = str.maketrans({"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "|": "1", "S": "5", "B": "8"})
_TOKEN_NUMERICO = re.compile(r"(?<![A-Za-z])[\dOoDlI|SB][\dOoDlI|SB.,]*\d[\dOoDlI|SB.,]*(?![A-Za-z])")


def sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


def _corrigir_numeros(linha: str) -> str:
    """Troca letras parecidas com dígitos apenas em tokens que já são majoritariamente numéricos."""

    def troca(m: re.Match[str]) -> str:
        token = m.group(0)
        digitos = sum(c.isdigit() for c in token)
        return token.translate(_TRADUCAO_OCR) if digitos >= len(token) / 2 else token

    return _TOKEN_NUMERICO.sub(troca, linha)


def ler_valor(texto: str) -> Decimal | None:
    """Converte '1.234,56', '1234,56' ou '1234.56' (OCR trocando vírgula por ponto) em Decimal."""
    t = re.sub(r"[^\d.,]", "", texto or "")
    if not t:
        return None
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".")
    elif "," in t:
        t = t.replace(",", ".")
    elif t.count(".") == 1 and len(t.split(".")[1]) == 3:
        t = t.replace(".", "")  # milhar sem centavos
    try:
        return Decimal(t).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def ler_quantidade(texto: str) -> Decimal | None:
    """Quantidade usa até 3 casas decimais e quase nunca passa de mil: '1,000' e '1.000' valem 1."""
    t = (texto or "").replace(",", ".")
    try:
        return Decimal(t).normalize() if t else None
    except InvalidOperation:
        return None


def _normalizar_ocr(linha: str) -> str:
    """Desfaz os ruídos mais comuns de OCR em cupom térmico.

    Ex.: "002:FEIJA0 CARI0CA 2.UN 8,49 16,.98" -> "002 FEIJAO CARIOCA 2 UN 8,49 16,98".
    Em texto limpo (PDF) estas regras não alteram nada relevante.
    """
    # NFKC converte pontuação "fullwidth" (comum em modelos de OCR treinados em CJK) para ASCII
    t = unicodedata.normalize("NFKC", linha)
    t = t.replace("×", "x").replace("·", " ").replace("'", " ").replace("`", " ")
    # pontuação usada pelo OCR no lugar de espaço: entre letras, ou entre letra e número
    t = re.sub(r"(?<=[A-Za-z])[.:;]+(?=[A-Za-z0-9])|(?<=[A-Za-z0-9])[.:;-](?=[A-Za-z])", " ", t)
    t = re.sub(r"([A-Za-z]\w*):(?=\w)", r"\1 ", t)  # "FPS50:1UN" (mas preserva "18:42:10")
    for _ in range(2):  # duas passadas: "UN. :4,79" tem dois ruídos seguidos
        t = re.sub(r"\s*[.:;]+\s+|\s+[.:;]+", " ", t)
    t = re.sub(r"^(\d{3})[.:;](?=\d{4,})", r"\1 ", t)  # "001:000101" (item:código)
    # vírgula decimal quebrada: "16,.98", "17, 90", "24;90"
    t = re.sub(r"(\d)[,;]\.?\s?(\d{2,3})\b", r"\1,\2", t)
    # número do item colado na descrição: "001DIPIRONA", "OO5 BANANA", "0060LEO"
    t = re.sub(r"^([0-9Oo]{3})(?=[A-Za-z]|0[A-Za-z])", lambda m: m.group(1).translate(_TRADUCAO_OCR) + " ", t)
    t = re.sub(r"^([Oo]{1,2}\d|[Oo]\d{2})(?=\s)", lambda m: m.group(1).translate(_TRADUCAO_OCR), t)
    # zero dentro de palavra: "FEIJA0", "S0JA", "0LEO"
    t = re.sub(r"(?<=[A-Za-z])0(?![0-9])|(?<![0-9])0(?=[A-Za-z]{2})", "O", t)
    # e o contrário, letra O dentro de número seguido de unidade: "50OML" -> "500ML"
    t = re.sub(r"(?<=\d)[Oo](?=\d|(?:ML|MG|KG|G|L)\b)", "0", t)
    return t


def _limpar_linhas(texto: str) -> list[str]:
    linhas = []
    for bruta in texto.splitlines():
        linha = re.sub(r"[ \t]+", " ", _normalizar_ocr(bruta)).strip(" -=*_.:")
        if linha:
            linhas.append(_corrigir_numeros(linha.strip()))
    return linhas


def _chave(linha: str) -> str:
    """Forma canônica para comparar rótulos: maiúsculas, sem acento."""
    return sem_acento(linha).upper()


# ------------------------------------------------------------------- emissor
_RE_CNPJ = re.compile(r"(\d{2})[\s.:]{0,3}(\d{3})[\s.:]{0,3}(\d{3})\s?/?\s?(\d{4})\s?-?\s?(\d{2})(?!\d)")
_CABECALHOS_IGNORADOS = (
    "DOCUMENTO AUXILIAR", "NFC-E", "NOTA FISCAL", "CUPOM", "DANFE", "EXTRATO", "CONSUMIDOR",
)


def _extrair_emissor(linhas: list[str]) -> tuple[Emissor, int]:
    idx_cnpj, cnpj = -1, None
    # 1) linha rotulada "CNPJ" nas primeiras linhas (evita pegar o CNPJ/CPF do consumidor)
    for i, linha in enumerate(linhas[:15]):
        if "CNPJ" in _chave(linha):
            m = _RE_CNPJ.search(linha)
            if m:
                idx_cnpj, cnpj = i, "".join(m.groups())
                break
    # 2) qualquer número com formato de CNPJ no topo
    if cnpj is None:
        for i, linha in enumerate(linhas[:15]):
            m = _RE_CNPJ.search(linha)
            if m and len(somente_digitos(linha)) < 30:  # não confundir com a chave de acesso
                idx_cnpj, cnpj = i, "".join(m.groups())
                break

    razao = None
    limite = idx_cnpj if idx_cnpj >= 0 else min(len(linhas), 4)
    for linha in linhas[:limite]:
        k = _chave(linha)
        letras = sum(c.isalpha() for c in k)
        if letras >= 3 and letras >= len(k.replace(" ", "")) * 0.6 and not any(h in k for h in _CABECALHOS_IGNORADOS):
            razao = linha.upper()
            break

    emissor = Emissor(
        razao_social=razao,
        cnpj=formatar_cnpj(cnpj) if cnpj else None,
        cnpj_valido=bool(cnpj and cnpj_valido(cnpj)),
    )
    return emissor, idx_cnpj


# ------------------------------------------------------------------ data/hora
_RE_DATA_HORA = re.compile(
    r"(\d{2})[/.-](\d{2})[/.-](\d{4})(?:\D{0,6}?(\d{2})[:.h](\d{2})(?:[:.](\d{2}))?)?"
)


def _extrair_data(linhas: list[str]) -> datetime | None:
    candidatas = sorted(
        (0 if "EMISS" in _chave(lin) else 1, i, lin) for i, lin in enumerate(linhas) if _RE_DATA_HORA.search(lin)
    )
    for _, _, linha in candidatas:
        m = _RE_DATA_HORA.search(linha)
        assert m
        d, mes, a, h, mi, s = m.groups()
        try:
            return datetime(int(a), int(mes), int(d), int(h or 0), int(mi or 0), int(s or 0))
        except ValueError:
            continue
    return None


# --------------------------------------------------------------------- itens
_PREFIXO_ITEM = r"^(?P<n>\d{1,3})\s+(?:(?P<cod>\d{4,14})\s+)?"
_RE_ITEM_LINHA = re.compile(
    _PREFIXO_ITEM
    + rf"(?P<desc>.+?)\s+(?P<qtd>{_QTD})\s*(?P<un>{_UN})?\s*[xX*]\s*{_MOEDA}(?P<vu>{_VALOR})"
    + rf"\s+(?:=\s*)?{_MOEDA}(?P<vt>{_VALOR})(?:\s*[A-Z]{{1,2}})?$",
    re.IGNORECASE,
)
_RE_ITEM_TABULAR = re.compile(
    _PREFIXO_ITEM
    + rf"(?P<desc>.+?)\s+(?P<qtd>{_QTD})\s+(?P<un>{_UN})\s+(?P<vu>{_VALOR})\s+(?P<vt>{_VALOR})$",
    re.IGNORECASE,
)
_RE_ITEM_DESCRICAO = re.compile(_PREFIXO_ITEM + r"(?P<desc>.*[A-Za-z]{2}.*)$")
_RE_ITEM_VALORES = re.compile(
    rf"^(?P<qtd>{_QTD})\s*(?P<un>{_UN})?\s*[xX*]\s*{_MOEDA}(?P<vu>{_VALOR})\s+(?:=\s*)?{_MOEDA}(?P<vt>{_VALOR})(?:\s*[A-Z]{{1,2}})?$",
    re.IGNORECASE,
)
_FIM_ITENS = ("QTD. TOTAL", "QTD TOTAL", "QTDE", "SUBTOTAL", "VALOR TOTAL", "TOTAL R", "TOTAL DE ITENS", "VALOR A PAGAR")


def _extrair_itens(linhas: list[str]) -> tuple[list[Item], int]:
    """Devolve os itens e o índice da linha onde a lista termina."""
    inicio = 0
    for i, linha in enumerate(linhas):
        k = _chave(linha)
        if "DESCRI" in k or re.search(r"\bCOD(IGO)?\b", k):
            inicio = i + 1
            break

    itens: list[Item] = []
    fim = len(linhas)
    i = inicio
    while i < len(linhas):
        linha = linhas[i]
        k = _chave(linha)
        if itens and any(f in k for f in _FIM_ITENS):
            fim = i
            break
        m = _RE_ITEM_LINHA.match(linha) or _RE_ITEM_TABULAR.match(linha)
        if m and (item := _novo_item(m.groupdict())):
            itens.append(item)
            i += 1
            continue
        m_desc = _RE_ITEM_DESCRICAO.match(linha)
        if m_desc and i + 1 < len(linhas):
            m_val = _RE_ITEM_VALORES.match(linhas[i + 1])
            if m_val:
                item = _novo_item({**m_desc.groupdict(), **m_val.groupdict()})
                if item:
                    itens.append(item)
                    i += 2
                    continue
        i += 1
    return itens, fim


def _novo_item(g: dict[str, str | None]) -> Item | None:
    qtd, vu, vt = ler_quantidade(g["qtd"] or ""), ler_valor(g["vu"] or ""), ler_valor(g["vt"] or "")
    if qtd is None or vu is None or vt is None or not g.get("desc"):
        return None
    return Item(
        numero=int(g["n"]) if g.get("n") else None,
        codigo=g.get("cod"),
        descricao=(g["desc"] or "").strip(" -").upper(),
        quantidade=qtd,
        unidade=(g.get("un") or "").upper() or None,
        valor_unitario=vu,
        valor_total=vt,
    )


# -------------------------------------------------------------------- totais
_RE_VALOR_FINAL = re.compile(rf"{_MOEDA}-?\s*({_VALOR})\s*$")


def _valor_da_linha(linhas: list[str], i: int) -> Decimal | None:
    """Valor no fim da linha; se o rótulo ficou sozinho, tenta a linha seguinte."""
    m = _RE_VALOR_FINAL.search(linhas[i])
    if not m and i + 1 < len(linhas) and re.fullmatch(rf"{_MOEDA}-?\s*({_VALOR})", linhas[i + 1]):
        m = _RE_VALOR_FINAL.search(linhas[i + 1])
    return ler_valor(m.group(1)) if m else None


def _extrair_totais(linhas: list[str], inicio: int) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    a_pagar = total_rotulado = subtotal = desconto = None
    for i in range(inicio, len(linhas)):
        k = _chave(linhas[i])
        if "ITENS" in k and "TOTAL" in k and "VALOR" not in k:
            continue  # "QTD. TOTAL DE ITENS 5"
        if "TROCO" in k or "VALOR PAGO" in k or "TRIBUTOS" in k or "IMPOSTO" in k:
            continue
        if "A PAGAR" in k:
            a_pagar = a_pagar or _valor_da_linha(linhas, i)
        elif "DESCONTO" in k:
            desconto = desconto or _valor_da_linha(linhas, i)
        elif "SUBTOTAL" in k or "TOTAL BRUTO" in k:
            subtotal = subtotal or _valor_da_linha(linhas, i)
        elif re.match(r"^(VALOR\s*)?TOTAL", k):
            total_rotulado = total_rotulado or _valor_da_linha(linhas, i)

    if a_pagar is not None:
        # Layout NFC-e: "Valor total" é o bruto e "Valor a pagar" é o líquido.
        return subtotal or total_rotulado, desconto, a_pagar
    return subtotal, desconto, total_rotulado


# ---------------------------------------------------------------- pagamento
_PAGAMENTOS = [
    (r"CARTAO\s*DE\s*CREDITO|CREDITO\b", FormaPagamento.CARTAO_CREDITO),
    (r"CARTAO\s*DE\s*DEBITO|DEBITO\b", FormaPagamento.CARTAO_DEBITO),
    (r"\bPIX\b", FormaPagamento.PIX),
    (r"VALE\s*ALIMENTACAO", FormaPagamento.VALE_ALIMENTACAO),
    (r"VALE\s*REFEICAO", FormaPagamento.VALE_REFEICAO),
    (r"\bDINHEIRO\b", FormaPagamento.DINHEIRO),
]


def _extrair_pagamento(linhas: list[str], inicio: int) -> FormaPagamento | None:
    trecho = linhas[inicio:]
    for i, linha in enumerate(trecho):
        if "PAGAMENTO" in _chave(linha):
            trecho = trecho[i:]
            break
    for linha in trecho:
        k = _chave(linha)
        for padrao, forma in _PAGAMENTOS:
            if re.search(padrao, k):
                return forma
    return None


# ------------------------------------------------------------ chave de acesso
def _extrair_chave(linhas: list[str]) -> str | None:
    """A chave costuma vir em 11 grupos de 4 dígitos, às vezes quebrada em duas linhas."""
    blocos: list[str] = []
    for linha in linhas:
        if re.fullmatch(r"[\d\s.:;,-]+", linha) or "CHAVE" in _chave(linha):
            digitos = somente_digitos(linha)
            if len(digitos) >= 16:
                blocos.append(digitos)
                continue
        blocos.append("")
    for i, bloco in enumerate(blocos):
        for juntar in (bloco, bloco + (blocos[i + 1] if i + 1 < len(blocos) else "")):
            if len(juntar) == 44:
                return juntar
    # OCR comeu ou inventou dígitos: devolve o melhor palpite para o alerta mostrar
    maiores = [b for b in blocos if len(b) >= 40]
    return maiores[0] if maiores else None


# ----------------------------------------------------------------- principal
def interpretar(texto: str) -> CupomExtraido:
    linhas = _limpar_linhas(texto)
    emissor, idx_cnpj = _extrair_emissor(linhas)
    itens, fim_itens = _extrair_itens(linhas)
    subtotal, desconto, total = _extrair_totais(linhas, fim_itens if itens else max(idx_cnpj, 0))
    chave = _extrair_chave(linhas)

    chave_ok = chave_acesso_valida(chave) if chave else None
    modelo = decompor_chave(chave).descricao_modelo if chave and chave_ok else None

    return CupomExtraido(
        emissor=emissor,
        data_emissao=_extrair_data(linhas),
        itens=itens,
        subtotal=subtotal,
        desconto=desconto,
        total=total,
        forma_pagamento=_extrair_pagamento(linhas, fim_itens if itens else 0),
        chave_acesso=chave,
        chave_acesso_valida=chave_ok,
        modelo_documento=modelo,
    )
