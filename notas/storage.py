"""Armazenamento do arquivo original. Drivers: `local` (pasta) e `s3` (MinIO/AWS).

A chave é derivada do sha256 (`notas/ab/abcdef....png`): o mesmo conteúdo
sempre cai no mesmo objeto, o que torna o upload idempotente.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Protocol

from .config import Settings


class Storage(Protocol):
    nome: str

    def salvar(self, chave: str, dados: bytes, content_type: str) -> None: ...
    def ler(self, chave: str) -> bytes: ...
    def url_download(self, chave: str, nome_arquivo: str) -> str | None:
        """URL temporária para o cliente baixar direto; `None` = a API faz o stream."""
    def verificar(self) -> None: ...


def chave_para(sha256: str, extensao: str) -> str:
    return f"notas/{sha256[:2]}/{sha256}.{extensao}"


class StorageLocal:
    nome = "local"

    def __init__(self, raiz: str) -> None:
        self.raiz = Path(raiz).resolve()
        self.raiz.mkdir(parents=True, exist_ok=True)

    def _caminho(self, chave: str) -> Path:
        caminho = (self.raiz / chave).resolve()
        if not caminho.is_relative_to(self.raiz):  # defesa contra path traversal
            raise ValueError("chave de storage inválida")
        return caminho

    def salvar(self, chave: str, dados: bytes, content_type: str) -> None:
        destino = self._caminho(chave)
        destino.parent.mkdir(parents=True, exist_ok=True)
        # escrita atômica: arquivo temporário + rename
        fd, tmp = tempfile.mkstemp(dir=destino.parent, prefix=".tmp-")
        with os.fdopen(fd, "wb") as f:
            f.write(dados)
        os.replace(tmp, destino)

    def ler(self, chave: str) -> bytes:
        return self._caminho(chave).read_bytes()

    def url_download(self, chave: str, nome_arquivo: str) -> str | None:
        return None

    def verificar(self) -> None:
        if not os.access(self.raiz, os.W_OK):
            raise RuntimeError(f"sem permissão de escrita em {self.raiz}")


class StorageS3:
    nome = "s3"

    def __init__(self, s: Settings) -> None:
        import boto3
        from botocore.config import Config

        cfg = Config(signature_version="s3v4", s3={"addressing_style": "path"}, retries={"max_attempts": 3})
        kwargs = dict(
            region_name=s.s3_regiao, aws_access_key_id=s.s3_access_key,
            aws_secret_access_key=s.s3_secret_key, config=cfg,
        )
        self.bucket = s.s3_bucket
        self.expira = s.s3_url_expira_segundos
        self._s3 = boto3.client("s3", endpoint_url=s.s3_endpoint_url, **kwargs)
        # URLs assinadas precisam do host que o *cliente* enxerga (localhost:9000),
        # não do host interno da rede do compose (minio:9000).
        self._assinador = boto3.client("s3", endpoint_url=s.s3_endpoint_publico or s.s3_endpoint_url, **kwargs)

    def garantir_bucket(self) -> None:
        from botocore.exceptions import ClientError

        try:
            self._s3.head_bucket(Bucket=self.bucket)
        except ClientError:
            self._s3.create_bucket(Bucket=self.bucket)

    def salvar(self, chave: str, dados: bytes, content_type: str) -> None:
        self._s3.put_object(Bucket=self.bucket, Key=chave, Body=dados, ContentType=content_type)

    def ler(self, chave: str) -> bytes:
        return self._s3.get_object(Bucket=self.bucket, Key=chave)["Body"].read()

    def url_download(self, chave: str, nome_arquivo: str) -> str | None:
        return self._assinador.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": chave,
                    "ResponseContentDisposition": f'inline; filename="{nome_arquivo}"'},
            ExpiresIn=self.expira,
        )

    def verificar(self) -> None:
        self._s3.head_bucket(Bucket=self.bucket)


def criar_storage(s: Settings) -> Storage:
    if s.storage_driver == "s3":
        st = StorageS3(s)
        st.garantir_bucket()
        return st
    return StorageLocal(s.storage_dir)
