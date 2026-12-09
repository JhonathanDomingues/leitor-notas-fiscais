"""Ciclo completo com drivers locais: upload -> fila síncrona -> worker -> consulta."""
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from notas.db import Nota

from .conftest import GABARITO, enviar, ler_sample

# O PDF escaneado precisa de OCR de verdade (o sidecar não enxerga o gabarito numa página renderizada).
SAMPLES_SIDECAR = [n for n in sorted(GABARITO) if "escaneado" not in n]


@pytest.mark.parametrize("nome", SAMPLES_SIDECAR)
def test_upload_processa_e_consulta(cliente, nome):
    g = GABARITO[nome]
    r = enviar(cliente, nome)
    assert r.status_code == 202, r.text
    corpo = r.json()
    assert corpo["duplicada"] is False and r.headers["location"] == f"/notas/{corpo['id']}"

    nota = cliente.get(f"/notas/{corpo['id']}").json()
    assert nota["status"] == "concluida", nota["erro"]
    assert nota["emissor"] == {"razao_social": g["emissor"], "cnpj": g["cnpj"], "cnpj_valido": True}
    assert Decimal(nota["total"]) == Decimal(g["total"])
    assert len(nota["itens"]) == g["qtd_itens"]
    assert nota["categoria"] == g["categoria"] and nota["categoria_origem"] == "regras"
    assert nota["chave_acesso"] == g["chave_acesso"] and nota["chave_acesso_valida"] is True
    assert nota["extracao"]["origem"] == ("pdf-texto" if nome.endswith(".pdf") else "ocr")
    codigos = {a["codigo"] for a in nota["alertas"]}
    assert ("TOTAL_DIVERGENTE" in codigos) is g["inconsistente"]
    assert 0 < nota["confianca"] <= 1


def test_cupom_inconsistente_gera_alerta_e_reduz_confianca(cliente):
    ok = cliente.get(f"/notas/{enviar(cliente, 'cupom_01_supermercado.png').json()['id']}").json()
    ruim = cliente.get(f"/notas/{enviar(cliente, 'cupom_04_inconsistente.png').json()['id']}").json()
    alerta = next(a for a in ruim["alertas"] if a["codigo"] == "TOTAL_DIVERGENTE")
    assert alerta["severidade"] == "erro" and "R$ 10,00" in alerta["mensagem"]
    assert ruim["confianca"] < ok["confianca"]


def test_dedupe_por_hash(cliente, monkeypatch):
    servico = cliente.app.state.container.servico
    chamadas = []
    original = servico.processar
    monkeypatch.setattr(servico.fila, "_processar", lambda nid: (chamadas.append(nid), original(nid)))

    primeiro = enviar(cliente, "cupom_03_farmacia.png")
    segundo = enviar(cliente, "outro_nome.png", ler_sample("cupom_03_farmacia.png"))
    assert primeiro.status_code == 202 and segundo.status_code == 200
    assert segundo.json()["duplicada"] is True
    assert segundo.json()["id"] == primeiro.json()["id"]
    assert len(chamadas) == 1  # não reprocessou
    with servico.db.sessao() as s:
        assert s.scalar(select(func.count()).select_from(Nota)) == 1


def test_validacao_de_upload(cliente, settings):
    assert enviar(cliente, "vazio.png", b"").status_code == 400
    r = enviar(cliente, "planilha.png", b"PK\x03\x04 isto e um zip")  # extensão mente, magic bytes não
    assert r.status_code == 415
    settings.max_upload_mb = 0.01
    assert enviar(cliente, "cupom_01_supermercado.png").status_code == 413


def test_listagem_com_filtros_e_paginacao(cliente):
    for nome in SAMPLES_SIDECAR:
        enviar(cliente, nome)
    todas = cliente.get("/notas", params={"por_pagina": 2}).json()
    assert todas["total"] == len(SAMPLES_SIDECAR) and len(todas["itens"]) == 2

    pagina3 = cliente.get("/notas", params={"por_pagina": 2, "pagina": 3}).json()
    assert len(pagina3["itens"]) == 1

    alimentacao = cliente.get("/notas", params={"categoria": "alimentacao"}).json()
    assert {n["emissor"]["razao_social"] for n in alimentacao["itens"]} == {
        GABARITO["cupom_01_supermercado.png"]["emissor"], GABARITO["cupom_04_inconsistente.png"]["emissor"]
    }

    por_cnpj = cliente.get("/notas", params={"cnpj": "98765432000198"}).json()  # sem máscara
    assert [n["total"] for n in por_cnpj["itens"]] == ["232.12"]

    periodo = cliente.get("/notas", params={"de": "2026-11-15", "ate": "2026-11-21"}).json()
    assert periodo["total"] == 2  # farmácia (18/11) e restaurante (21/11)

    assert cliente.get("/notas", params={"categoria": "invalida"}).status_code == 422


def test_resumo_de_despesas(cliente):
    for nome in SAMPLES_SIDECAR:
        enviar(cliente, nome)
    r = cliente.get("/despesas/resumo", params={"mes": "2026-11"}).json()
    esperado = sum(Decimal(GABARITO[n]["total"]) for n in SAMPLES_SIDECAR)
    assert Decimal(r["total"]) == esperado and r["quantidade_notas"] == len(SAMPLES_SIDECAR)
    cats = {c["chave"]: Decimal(c["total"]) for c in r["por_categoria"]}
    assert cats["alimentacao"] == Decimal("106.73") + Decimal("97.40")
    assert r["por_emissor"][0]["chave"] == "98.765.432/0001-98"  # maior gasto primeiro
    assert r["notas_com_alerta"] == 1

    vazio = cliente.get("/despesas/resumo", params={"mes": "2026-01"}).json()
    assert vazio["total"] == "0.00" and vazio["por_categoria"] == []
    assert cliente.get("/despesas/resumo", params={"mes": "2026-13"}).status_code == 422


def test_download_do_arquivo_original(cliente):
    dados = ler_sample("cupom_01_supermercado.png")
    nota_id = enviar(cliente, "cupom_01_supermercado.png").json()["id"]
    r = cliente.get(f"/notas/{nota_id}/arquivo")
    assert r.status_code == 200 and r.content == dados and r.headers["content-type"] == "image/png"


def test_reprocessar_e_404(cliente):
    nota_id = enviar(cliente, "cupom_02_posto.jpg").json()["id"]
    r = cliente.post(f"/notas/{nota_id}/reprocessar")
    assert r.status_code == 202 and r.json()["status"] == "concluida"
    for url in ("/notas/nao-existe", "/notas/nao-existe/arquivo"):
        assert cliente.get(url).status_code == 404


def test_health(cliente):
    r = cliente.get("/health")
    assert r.status_code == 200
    assert r.json()["checagens"] == {"banco": "ok", "storage": "ok", "fila": "ok"}
