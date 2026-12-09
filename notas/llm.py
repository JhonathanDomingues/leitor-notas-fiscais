"""Classificação da despesa por LLM (opcional).

Provedores: `anthropic` (SDK oficial), `openai` e `ollama` (HTTP direto via
httpx, para não puxar mais dependências). Em todos os casos:

* só vão para o modelo o nome do emissor e a descrição dos itens. CNPJ,
  chave de acesso e valores não saem da infraestrutura (minimização de dados);
* a resposta é validada contra a lista fechada de categorias. Qualquer coisa
  fora dela vira `LLMIndisponivel`, e quem chamou cai para as regras.
"""
from __future__ import annotations

import json

import httpx

from .config import Settings
from .dominio import Categoria, CupomExtraido

MODELOS_PADRAO = {
    "anthropic": "claude-opus-5-5",
    "openai": "gpt-4o-mini",
    "ollama": "llama3.1",
}
CATEGORIAS = [c.value for c in Categoria]
SISTEMA = (
    "Você classifica despesas de cupons fiscais brasileiros. Responda apenas com JSON no formato "
    '{"categoria": "<uma das opções>"}. Opções: ' + ", ".join(CATEGORIAS) + "."
)
ESQUEMA = {
    "type": "object",
    "properties": {"categoria": {"type": "string", "enum": CATEGORIAS}},
    "required": ["categoria"],
    "additionalProperties": False,
}


class LLMIndisponivel(RuntimeError):
    """Qualquer falha do LLM: rede, timeout, recusa ou resposta fora do esperado."""


def _prompt(cupom: CupomExtraido) -> str:
    itens = "\n".join(f"- {i.descricao}" for i in cupom.itens[:30]) or "- (nenhum item legível)"
    return f"Emissor: {cupom.emissor.razao_social or 'desconhecido'}\nItens:\n{itens}"


def _validar(resposta: str) -> Categoria:
    try:
        valor = json.loads(resposta)["categoria"]
        return Categoria(str(valor).strip().lower())
    except (ValueError, KeyError, TypeError) as exc:
        raise LLMIndisponivel(f"resposta inválida do LLM: {resposta[:80]!r}") from exc


def _anthropic(prompt: str, s: Settings) -> str:
    try:
        import anthropic
    except ImportError as exc:  # dependência opcional
        raise LLMIndisponivel("pacote 'anthropic' não instalado") from exc
    client = anthropic.Anthropic(api_key=s.anthropic_api_key, timeout=s.llm_timeout_segundos, max_retries=1)
    try:
        resp = client.beta.messages.create(
            model=s.llm_modelo or MODELOS_PADRAO["anthropic"],
            max_tokens=1024,
            system=SISTEMA,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": ESQUEMA}},
            # Se o modelo principal recusar, a API tenta outro modelo na mesma chamada.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.APIError as exc:
        raise LLMIndisponivel(f"anthropic: {exc.__class__.__name__}") from exc
    if resp.stop_reason == "refusal":
        raise LLMIndisponivel("anthropic: pedido recusado")
    return next((b.text for b in resp.content if b.type == "text"), "")


def _openai(prompt: str, s: Settings) -> str:
    r = httpx.post(
        f"{s.openai_base_url.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {s.openai_api_key}"},
        json={
            "model": s.llm_modelo or MODELOS_PADRAO["openai"],
            "messages": [{"role": "system", "content": SISTEMA}, {"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0,
        },
        timeout=s.llm_timeout_segundos,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def _ollama(prompt: str, s: Settings) -> str:
    r = httpx.post(
        f"{s.ollama_url.rstrip('/')}/api/chat",
        json={
            "model": s.llm_modelo or MODELOS_PADRAO["ollama"],
            "messages": [{"role": "system", "content": SISTEMA}, {"role": "user", "content": prompt}],
            "format": ESQUEMA,
            "stream": False,
            "options": {"temperature": 0},
        },
        timeout=s.llm_timeout_segundos,
    )
    r.raise_for_status()
    return r.json()["message"]["content"]


_PROVEDORES = {"anthropic": _anthropic, "openai": _openai, "ollama": _ollama}


def classificar_com_llm(cupom: CupomExtraido, settings: Settings) -> Categoria:
    chamada = _PROVEDORES.get(settings.llm_provider)
    if chamada is None:
        raise LLMIndisponivel(f"provedor desconhecido: {settings.llm_provider}")
    try:
        return _validar(chamada(_prompt(cupom), settings))
    except LLMIndisponivel:
        raise
    except Exception as exc:  # noqa: BLE001 - o LLM nunca pode derrubar o processamento da nota
        raise LLMIndisponivel(f"{settings.llm_provider}: {exc.__class__.__name__}") from exc
