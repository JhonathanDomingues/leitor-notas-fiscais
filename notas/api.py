"""API HTTP (FastAPI)."""

import logging
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import text

from . import __version__
from .config import Settings, get_settings
from .container import Container, montar
from .dominio import Categoria
from .erros import ArquivoInvalido
from .esquemas import NotaDetalhe, Pagina, ResumoDespesas, UploadResposta, detalhe_de, resumo_de
from .servico import Filtros

log = logging.getLogger(__name__)
TAMANHO_BLOCO = 1024 * 1024

DESCRICAO = """
Recebe fotos de cupons fiscais e NFC-e (JPG/PNG) ou PDFs, extrai os dados de forma
**assíncrona** (OCR + parser + validações) e consolida as despesas por categoria e emissor.

Fluxo: `POST /notas` → **202** com o `id` → o worker processa → `GET /notas/{id}`.
Todos os dados de exemplo deste projeto são **fictícios**.
"""


def criar_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.container = montar(settings)
        yield
        app.state.container.db.engine.dispose()

    app = FastAPI(
        title="Leitor de Notas Fiscais",
        version=__version__,
        description=DESCRICAO,
        lifespan=lifespan,
        openapi_tags=[
            {"name": "notas", "description": "Upload e consulta de cupons e notas"},
            {"name": "despesas", "description": "Consolidação de gastos"},
            {"name": "infra", "description": "Saúde do serviço"},
        ],
    )

    def container(request: Request) -> Container:
        return request.app.state.container

    Dep = Annotated[Container, Depends(container)]

    @app.post(
        "/notas", status_code=status.HTTP_202_ACCEPTED, response_model=UploadResposta, tags=["notas"],
        summary="Envia um cupom (JPG, PNG ou PDF) para processamento",
        responses={200: {"description": "Arquivo já enviado antes (dedupe por sha256)", "model": UploadResposta},
                   413: {"description": "Arquivo acima do limite"}, 415: {"description": "Tipo não suportado"}},
    )
    async def enviar_nota(c: Dep, response: Response, arquivo: Annotated[UploadFile, File()]) -> UploadResposta:
        limite = int(c.settings.max_upload_mb * 1024 * 1024)
        dados = bytearray()
        while bloco := await arquivo.read(TAMANHO_BLOCO):  # lê em blocos para não aceitar arquivo gigante
            dados.extend(bloco)
            if len(dados) > limite:
                raise HTTPException(413, f"arquivo maior que {c.settings.max_upload_mb:g} MB")
        try:
            nota, duplicada = c.servico.registrar(bytes(dados), arquivo.filename or "arquivo")
        except ArquivoInvalido as exc:
            codigo = 400 if "vazio" in str(exc) else 415
            raise HTTPException(codigo, str(exc)) from exc
        except Exception as exc:
            log.exception("falha ao registrar upload")
            raise HTTPException(503, "fila ou storage indisponível; tente novamente") from exc
        if duplicada:
            response.status_code = status.HTTP_200_OK
        response.headers["Location"] = f"/notas/{nota.id}"
        return UploadResposta(
            id=nota.id, status=nota.status, duplicada=duplicada, sha256=nota.sha256,
            links={"self": f"/notas/{nota.id}", "arquivo": f"/notas/{nota.id}/arquivo"},
        )

    @app.get("/notas/{nota_id}", response_model=NotaDetalhe, tags=["notas"], summary="Status e campos extraídos")
    def obter_nota(nota_id: str, c: Dep) -> NotaDetalhe:
        nota = c.servico.obter(nota_id)
        if nota is None:
            raise HTTPException(404, "nota não encontrada")
        return detalhe_de(nota)

    @app.get("/notas", response_model=Pagina, tags=["notas"], summary="Lista notas com filtros e paginação")
    def listar_notas(
        c: Dep,
        de: Annotated[date | None, Query(description="Data de emissão inicial (AAAA-MM-DD)")] = None,
        ate: Annotated[date | None, Query(description="Data de emissão final (inclusiva)")] = None,
        cnpj: Annotated[str | None, Query(description="CNPJ do emissor, com ou sem máscara")] = None,
        categoria: Categoria | None = None,
        status_: Annotated[str | None, Query(alias="status", pattern="^(pendente|processando|concluida|erro)$")] = None,
        pagina: Annotated[int, Query(ge=1)] = 1,
        por_pagina: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> Pagina:
        filtros = Filtros(de=de, ate=ate, cnpj=cnpj, categoria=categoria.value if categoria else None, status=status_)
        notas, total = c.servico.listar(filtros, pagina, por_pagina)
        return Pagina(itens=[resumo_de(n) for n in notas], total=total, pagina=pagina, por_pagina=por_pagina)

    @app.get("/notas/{nota_id}/arquivo", tags=["notas"], summary="Arquivo original (redirect para URL assinada ou stream)",
             responses={200: {"content": {"image/png": {}, "image/jpeg": {}, "application/pdf": {}}},
                        307: {"description": "URL temporária do S3/MinIO"}})
    def baixar_arquivo(nota_id: str, c: Dep) -> Response:
        nota = c.servico.obter(nota_id)
        if nota is None:
            raise HTTPException(404, "nota não encontrada")
        url = c.storage.url_download(nota.storage_chave, nota.nome_arquivo)
        if url:
            return RedirectResponse(url, status_code=307)
        return Response(
            c.storage.ler(nota.storage_chave), media_type=nota.content_type,
            headers={"Content-Disposition": f'inline; filename="{nota.nome_arquivo}"'},
        )

    @app.post("/notas/{nota_id}/reprocessar", status_code=202, response_model=NotaDetalhe, tags=["notas"],
              summary="Reenfileira a nota (por exemplo, depois de trocar o motor de OCR)")
    def reprocessar(nota_id: str, c: Dep) -> NotaDetalhe:
        nota = c.servico.reprocessar(nota_id)
        if nota is None:
            raise HTTPException(404, "nota não encontrada")
        return detalhe_de(nota)

    @app.get("/despesas/resumo", response_model=ResumoDespesas, tags=["despesas"],
             summary="Total do mês por categoria e por emissor")
    def resumo(c: Dep, mes: Annotated[str, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", examples=["2026-11"])]) -> ResumoDespesas:
        return c.servico.resumo(mes)

    @app.get("/health", tags=["infra"], summary="Verifica banco, storage e fila")
    def health(c: Dep) -> JSONResponse:
        def banco() -> None:
            with c.db.engine.connect() as conexao:
                conexao.execute(text("SELECT 1"))

        checagens: dict[str, str] = {}
        for nome, teste in (
            ("banco", banco),
            ("storage", c.storage.verificar),
            ("fila", c.fila.verificar),
        ):
            try:
                teste()
                checagens[nome] = "ok"
            except Exception as exc:  # noqa: BLE001
                checagens[nome] = f"falha: {exc.__class__.__name__}"
        ok = all(v == "ok" for v in checagens.values())
        return JSONResponse(
            {"status": "ok" if ok else "degradado", "versao": __version__, "checagens": checagens,
             "drivers": {"storage": c.storage.nome, "fila": c.fila.nome, "llm": c.settings.llm_provider}},
            status_code=200 if ok else 503,
        )

    return app


app = criar_app()
