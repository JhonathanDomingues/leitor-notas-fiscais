"""Casos de uso: registrar upload (com dedupe), processar nota e consultas.

Não conhece HTTP nem RQ: recebe storage, fila e motor de OCR prontos. Isso é
o que permite rodar o mesmo código na API, no worker e nos testes.
"""
from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import categorizacao, consistencia
from .config import Settings
from .db import Database, ItemNota, Nota, Status, agora, de_centavos, para_centavos
from .dominio import Alerta, Severidade
from .erros import ArquivoInvalido, ErroPermanente
from .esquemas import GrupoDespesa, ResumoDespesas
from .extracao import TIPOS, detectar_tipo, extrair_texto
from .fila import Fila
from .ocr import MotorOCR
from .parser import interpretar
from .storage import Storage, chave_para
from .validadores import formatar_cnpj, somente_digitos

log = logging.getLogger(__name__)
LIMIAR_OCR_BAIXO = 0.6


@dataclass
class Filtros:
    de: date | None = None
    ate: date | None = None
    cnpj: str | None = None
    categoria: str | None = None
    status: str | None = None


class ServicoNotas:
    def __init__(
        self, settings: Settings, db: Database, storage: Storage, motor_ocr: Callable[[], MotorOCR],
    ) -> None:
        self.s, self.db, self.storage = settings, db, storage
        self._fabrica_motor = motor_ocr
        self._motor: MotorOCR | None = None
        self.fila: Fila | None = None  # injetada depois (a fila síncrona precisa do serviço)

    @property
    def motor(self) -> MotorOCR:
        if self._motor is None:  # carregar modelos de OCR é caro: uma vez por processo
            self._motor = self._fabrica_motor()
        return self._motor

    # ------------------------------------------------------------ upload
    def registrar(self, dados: bytes, nome_arquivo: str) -> tuple[Nota, bool]:
        """Grava o arquivo e enfileira. Devolve (nota, duplicada)."""
        if not dados:
            raise ArquivoInvalido("arquivo vazio")
        tipo = detectar_tipo(dados)
        if tipo is None:
            raise ArquivoInvalido("tipo de arquivo não suportado (use JPG, PNG ou PDF)")
        sha = hashlib.sha256(dados).hexdigest()

        with self.db.sessao() as sessao:
            existente = sessao.scalar(select(Nota).where(Nota.sha256 == sha))
            if existente and existente.status != Status.ERRO:
                return existente, True

        chave = chave_para(sha, TIPOS[tipo])
        self.storage.salvar(chave, dados, tipo)  # idempotente: mesma chave para o mesmo conteúdo

        with self.db.sessao() as sessao:
            if existente:  # o mesmo arquivo falhou antes: reenviar reprocessa
                nota = sessao.get(Nota, existente.id)
                assert nota
                nota.status, nota.tentativas, nota.erro = Status.PENDENTE, 0, None
                sessao.commit()
            else:
                nota = Nota(
                    sha256=sha, nome_arquivo=(nome_arquivo or "arquivo")[:255], content_type=tipo,
                    tamanho_bytes=len(dados), storage_chave=chave, status=Status.PENDENTE, alertas=[],
                )
                sessao.add(nota)
                try:
                    sessao.commit()
                except IntegrityError:  # corrida: dois uploads idênticos ao mesmo tempo
                    sessao.rollback()
                    outra = sessao.scalar(select(Nota).where(Nota.sha256 == sha))
                    assert outra
                    return outra, True

        self._enfileirar(nota.id)
        return self.obter(nota.id) or nota, False

    def reprocessar(self, nota_id: str) -> Nota | None:
        with self.db.sessao() as sessao:
            nota = sessao.get(Nota, nota_id)
            if nota is None:
                return None
            nota.status, nota.tentativas, nota.erro = Status.PENDENTE, 0, None
            sessao.commit()
        self._enfileirar(nota_id)
        return self.obter(nota_id)

    def _enfileirar(self, nota_id: str) -> None:
        assert self.fila is not None
        try:
            self.fila.enfileirar(nota_id)
        except Exception as exc:
            self._marcar(nota_id, Status.ERRO, f"falha ao enfileirar: {exc}")
            raise

    def _marcar(self, nota_id: str, status: Status, erro: str | None = None) -> None:
        with self.db.sessao() as sessao:
            nota = sessao.get(Nota, nota_id)
            if nota:
                nota.status, nota.erro = status, erro
                sessao.commit()

    # -------------------------------------------------------- processamento
    def processar(self, nota_id: str) -> None:
        """Executado pelo worker. Lança exceção só quando vale a pena tentar de novo."""
        with self.db.sessao() as sessao:
            nota = sessao.get(Nota, nota_id)
            if nota is None:
                log.warning("nota %s não existe mais", nota_id)
                return
            if nota.status == Status.CONCLUIDA:
                return  # entrega duplicada da fila: idempotente
            nota.status = Status.PROCESSANDO
            nota.tentativas += 1
            tentativa, chave = nota.tentativas, nota.storage_chave
            sessao.commit()

        try:
            dados = self.storage.ler(chave)
            self._executar_pipeline(nota_id, dados)
        except ErroPermanente as exc:
            log.info("nota %s: erro permanente: %s", nota_id, exc)
            self._marcar(nota_id, Status.ERRO, str(exc))
        except Exception as exc:
            ultima = tentativa >= self.s.max_tentativas
            msg = f"tentativa {tentativa}/{self.s.max_tentativas}: {exc.__class__.__name__}: {exc}"
            self._marcar(nota_id, Status.ERRO if ultima else Status.PENDENTE, msg)
            if not ultima:
                raise  # a fila agenda a próxima tentativa
            log.exception("nota %s: desistindo após %s tentativas", nota_id, tentativa)

    def _executar_pipeline(self, nota_id: str, dados: bytes) -> None:
        extraido = extrair_texto(dados, self.motor)
        if not extraido.texto.strip():
            raise ErroPermanente("nenhum texto reconhecido no arquivo")
        cupom = interpretar(extraido.texto)
        alertas = consistencia.verificar(cupom, tolerancia_centavos=self.s.tolerancia_centavos)

        conf_ocr = extraido.confianca_ocr if extraido.confianca_ocr is not None else 1.0
        if conf_ocr < LIMIAR_OCR_BAIXO:
            alertas.append(Alerta(codigo="BAIXA_CONFIANCA_OCR", severidade=Severidade.AVISO,
                                  mensagem=f"Confiança média do OCR baixa ({conf_ocr:.0%}); revise os campos."))
        classificacao, aviso_llm = categorizacao.categorizar(cupom, self.s)
        if aviso_llm:
            alertas.append(Alerta(codigo="LLM_INDISPONIVEL", severidade=Severidade.INFO, mensagem=aviso_llm))

        confianca = 0.4 * conf_ocr + 0.6 * consistencia.confianca_campos(cupom)
        if any(a.severidade == Severidade.ERRO for a in alertas):
            confianca *= 0.8

        with self.db.sessao() as sessao:
            nota = sessao.get(Nota, nota_id)
            assert nota
            nota.origem_texto, nota.motor_ocr = extraido.origem, extraido.motor
            nota.texto_extraido, nota.confianca_ocr = extraido.texto, extraido.confianca_ocr
            nota.emissor_razao_social = cupom.emissor.razao_social
            nota.emissor_cnpj = somente_digitos(cupom.emissor.cnpj) if cupom.emissor.cnpj else None
            nota.emissor_cnpj_valido = cupom.emissor.cnpj_valido
            nota.data_emissao = cupom.data_emissao
            nota.subtotal_centavos = para_centavos(cupom.subtotal)
            nota.desconto_centavos = para_centavos(cupom.desconto)
            nota.total_centavos = para_centavos(cupom.total)
            nota.forma_pagamento = cupom.forma_pagamento.value if cupom.forma_pagamento else None
            nota.chave_acesso, nota.chave_acesso_valida = cupom.chave_acesso, cupom.chave_acesso_valida
            nota.modelo_documento = cupom.modelo_documento
            nota.categoria, nota.categoria_origem = classificacao.categoria.value, classificacao.origem
            nota.alertas = [a.model_dump(mode="json") for a in alertas]
            nota.confianca = round(confianca, 2)
            nota.itens = [
                ItemNota(
                    ordem=n, numero=i.numero, codigo=i.codigo, descricao=i.descricao[:255],
                    quantidade_milesimos=int((i.quantidade * 1000).to_integral_value()), unidade=i.unidade,
                    valor_unitario_centavos=para_centavos(i.valor_unitario),
                    valor_total_centavos=para_centavos(i.valor_total),
                )
                for n, i in enumerate(cupom.itens)
            ]
            nota.status, nota.erro, nota.processado_em = Status.CONCLUIDA, None, agora()
            sessao.commit()

    # ----------------------------------------------------------- consultas
    def obter(self, nota_id: str) -> Nota | None:
        with self.db.sessao() as sessao:
            return sessao.get(Nota, nota_id)

    def listar(self, f: Filtros, pagina: int, por_pagina: int) -> tuple[list[Nota], int]:
        consulta = select(Nota)
        if f.de:
            consulta = consulta.where(Nota.data_emissao >= datetime.combine(f.de, datetime.min.time()))
        if f.ate:
            consulta = consulta.where(Nota.data_emissao <= datetime.combine(f.ate, datetime.max.time()))
        if f.cnpj:
            consulta = consulta.where(Nota.emissor_cnpj == somente_digitos(f.cnpj))
        if f.categoria:
            consulta = consulta.where(Nota.categoria == f.categoria)
        if f.status:
            consulta = consulta.where(Nota.status == f.status)
        with self.db.sessao() as sessao:
            total = sessao.scalar(select(func.count()).select_from(consulta.subquery())) or 0
            notas = sessao.scalars(
                consulta.order_by(Nota.data_emissao.desc().nulls_last(), Nota.criado_em.desc())
                .offset((pagina - 1) * por_pagina).limit(por_pagina)
            ).all()
        return list(notas), total

    def resumo(self, mes: str) -> ResumoDespesas:
        ano, m = (int(x) for x in mes.split("-"))
        inicio = datetime(ano, m, 1)
        fim = datetime(ano + (m == 12), m % 12 + 1, 1)
        base = (Nota.status == Status.CONCLUIDA, Nota.total_centavos.is_not(None),
                Nota.data_emissao >= inicio, Nota.data_emissao < fim)

        with self.db.sessao() as sessao:
            por_cat = sessao.execute(
                select(Nota.categoria, func.sum(Nota.total_centavos), func.count())
                .where(*base).group_by(Nota.categoria).order_by(func.sum(Nota.total_centavos).desc())
            ).all()
            por_emi = sessao.execute(
                select(Nota.emissor_cnpj, func.max(Nota.emissor_razao_social), func.sum(Nota.total_centavos), func.count())
                .where(*base).group_by(Nota.emissor_cnpj).order_by(func.sum(Nota.total_centavos).desc())
            ).all()
            alertas = [a for (a,) in sessao.execute(select(Nota.alertas).where(*base)).all()]

        def brl(c: int | None) -> Decimal:
            return de_centavos(int(c or 0)) or Decimal("0.00")

        return ResumoDespesas(
            mes=mes,
            total=brl(sum(int(c or 0) for _, c, _ in por_cat)),
            quantidade_notas=sum(q for *_, q in por_cat),
            notas_com_alerta=sum(1 for a in alertas if any(x.get("severidade") == "erro" for x in (a or []))),
            por_categoria=[GrupoDespesa(chave=c or "outros", total=brl(t), quantidade=q) for c, t, q in por_cat],
            por_emissor=[GrupoDespesa(chave=formatar_cnpj(cnpj) if cnpj else "desconhecido", descricao=nome, total=brl(t), quantidade=q)
                         for cnpj, nome, t, q in por_emi],
        )
