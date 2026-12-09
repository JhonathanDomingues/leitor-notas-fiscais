import json
from decimal import Decimal

import httpx
import pytest

from notas import categorizacao, llm
from notas.categorizacao import categorizar, por_regras
from notas.config import Settings
from notas.dominio import Categoria, CupomExtraido, Emissor, Item
from notas.parser import interpretar

from .conftest import GABARITO, SAMPLES


def cupom(emissor: str, *itens: str) -> CupomExtraido:
    return CupomExtraido(
        emissor=Emissor(razao_social=emissor),
        itens=[Item(descricao=d, quantidade=Decimal(1), valor_unitario=Decimal(1), valor_total=Decimal(1)) for d in itens],
    )


@pytest.mark.parametrize("nome", sorted(GABARITO))
def test_regras_classificam_os_samples(nome):
    c = interpretar((SAMPLES / nome).with_suffix(".txt").read_text(encoding="utf-8"))
    assert por_regras(c).categoria.value == GABARITO[nome]["categoria"]


@pytest.mark.parametrize(
    ("emissor", "itens", "esperado"),
    [
        ("AUTO POSTO X LTDA", ["GASOLINA COMUM"], Categoria.TRANSPORTE),
        ("COMERCIO GERAL LTDA", ["DIPIRONA 500MG", "IBUPROFENO 400MG"], Categoria.SAUDE),
        ("LOJA CENTRAL", ["CADERNO", "CANETA AZUL"], Categoria.EDUCACAO),
        ("CASA DAS TINTAS", ["TINTA ACRILICA", "LAMPADA LED"], Categoria.MORADIA),
        ("EMPRESA XYZ", ["SERVICO DIVERSO"], Categoria.OUTROS),
    ],
)
def test_regras(emissor, itens, esperado):
    assert por_regras(cupom(emissor, *itens)).categoria is esperado


def test_regras_sem_sinal_tem_confianca_zero():
    r = por_regras(cupom("EMPRESA XYZ", "ITEM 1"))
    assert (r.categoria, r.confianca, r.origem) == (Categoria.OUTROS, 0.0, "regras")


def _s(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def test_sem_llm_usa_regras():
    cls, aviso = categorizar(cupom("SUPERMERCADO X", "ARROZ"), _s(llm_provider="none"))
    assert cls.origem == "regras" and aviso is None


def test_llm_nao_e_chamado_quando_regras_estao_confiantes(monkeypatch):
    monkeypatch.setattr(llm, "classificar_com_llm", lambda *a: pytest.fail("não deveria chamar o LLM"))
    cls, _ = categorizar(cupom("SUPERMERCADO X", "ARROZ"), _s(llm_provider="ollama"))
    assert cls.origem == "regras" and cls.categoria is Categoria.ALIMENTACAO


def test_llm_usado_quando_regras_tem_duvida(monkeypatch):
    monkeypatch.setattr(llm, "classificar_com_llm", lambda c, s: Categoria.LAZER)
    cls, aviso = categorizar(cupom("EMPRESA XYZ", "ITEM GENERICO"), _s(llm_provider="anthropic"))
    assert (cls.categoria, cls.origem, aviso) == (Categoria.LAZER, "llm:anthropic", None)


def test_falha_do_llm_cai_para_regras(monkeypatch):
    def quebra(c, s):
        raise llm.LLMIndisponivel("timeout")

    monkeypatch.setattr(llm, "classificar_com_llm", quebra)
    cls, aviso = categorizar(cupom("EMPRESA XYZ", "ITEM"), _s(llm_provider="openai"))
    assert cls.origem == "regras" and "timeout" in aviso


def _resposta_falsa(conteudo: dict, status: int = 200):
    def post(url, **kw):
        return httpx.Response(status, json=conteudo, request=httpx.Request("POST", url))

    return post


def test_ollama_resposta_valida(monkeypatch):
    monkeypatch.setattr(llm.httpx, "post", _resposta_falsa({"message": {"content": json.dumps({"categoria": "lazer"})}}))
    assert llm.classificar_com_llm(cupom("CINEMA X"), _s(llm_provider="ollama")) is Categoria.LAZER


def test_openai_categoria_fora_da_lista_e_rejeitada(monkeypatch):
    resposta = {"choices": [{"message": {"content": json.dumps({"categoria": "cassino"})}}]}
    monkeypatch.setattr(llm.httpx, "post", _resposta_falsa(resposta))
    with pytest.raises(llm.LLMIndisponivel):
        llm.classificar_com_llm(cupom("X"), _s(llm_provider="openai", openai_api_key="k"))


def test_erro_http_vira_llm_indisponivel(monkeypatch):
    monkeypatch.setattr(llm.httpx, "post", _resposta_falsa({}, status=500))
    with pytest.raises(llm.LLMIndisponivel):
        llm.classificar_com_llm(cupom("X"), _s(llm_provider="ollama"))
    # e, no fluxo completo, a categorização continua funcionando pelas regras
    cls, aviso = categorizacao.categorizar(cupom("EMPRESA XYZ", "ITEM"), _s(llm_provider="ollama"))
    assert cls.origem == "regras" and aviso


def test_prompt_nao_envia_cnpj_nem_valores():
    c = cupom("LOJA X", "ITEM A")
    c.emissor.cnpj = "11.222.333/0001-81"
    prompt = llm._prompt(c)
    assert "11.222.333" not in prompt and "LOJA X" in prompt and "ITEM A" in prompt
