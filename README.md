# Leitor de Notas Fiscais

API que recebe a foto de um cupom fiscal ou NFC-e (JPG/PNG) ou um PDF, extrai os dados **de forma assíncrona** (OCR, parser e validações) e consolida as despesas por categoria e por emissor. Serve para controle de gastos pessoais ou para o reembolso de despesas numa empresa, sem digitar cupom por cupom.

> Todos os cupons em `samples/` são **sintéticos e fictícios**, gerados por `scripts/gerar_cupons.py`. Emissores, endereços, CNPJs e chaves de acesso são inventados; os CNPJs e as chaves têm dígito verificador válido só para exercitar a validação.

```mermaid
flowchart LR
    C([Cliente]) -->|POST /notas| API[API FastAPI]
    API -->|sha256: já existe?| DB[(Postgres / SQLite)]
    API -->|original| ST[(Storage<br/>MinIO S3 / pasta)]
    API -->|id da nota| Q[[Fila<br/>Redis RQ / memória]]
    API -.->|202 + id| C
    Q --> W[Worker]
    W -->|lê arquivo| ST
    W --> X{PDF com texto?}
    X -->|sim| PDF[pdfplumber]
    X -->|não| OCR[OCR<br/>Tesseract / RapidOCR]
    PDF --> P[Parser<br/>emissor, itens, totais, chave]
    OCR --> P
    P --> V[Validações<br/>CNPJ, chave mod 11, soma]
    V --> CAT[Categoria<br/>regras + LLM opcional]
    CAT --> DB
    C -->|GET /notas/id| API
```

<p align="center"><img src="docs/exemplo.png" alt="Cupom sintético ao lado do JSON extraído" width="100%"></p>

*Imagem gerada por `scripts/gerar_docs.py`, que roda o pipeline inteiro (upload, fila, worker, OCR, parser, validações e categorização) sobre `samples/cupom_01_supermercado.png`. O OCR usado aqui foi o RapidOCR (o ambiente de desenvolvimento não tinha Tesseract); repare que ele juntou as palavras da razão social, o que está descrito em [Limitações](#limitações-do-ocr).*

## O que faz

- **Upload assíncrono:** `POST /notas` valida tipo (pelos *magic bytes*, não pela extensão) e tamanho, grava o original no storage, enfileira e responde **202** com o `id`. O processamento pesado fica no worker.
- **Dedupe por sha256:** o mesmo arquivo enviado duas vezes devolve **200** com o mesmo `id`, sem reprocessar. Se o envio anterior terminou em erro, reenviar reprocessa.
- **Extração:** OCR para imagens; texto nativo para PDFs, com queda automática para OCR quando o PDF é escaneado.
- **Parser** de cupom e NFC-e em três layouts de item (tabular, linha única com "x" e duas linhas), robusto ao ruído típico de OCR (`FEIJA0`, `16,.98`, `UN. :4,79`).
- **Validações:** CNPJ e chave de acesso (44 dígitos, DV módulo 11), CNPJ da chave igual ao impresso, soma dos itens igual ao total (com tolerância), subtotal menos desconto, data futura. Tudo vira **alerta** legível, nunca falha silenciosa.
- **Categorização** (alimentação, transporte, saúde etc.) por regras e, opcionalmente, por LLM (`anthropic`, `openai` ou `ollama`), sempre com fallback para as regras.
- **Resumo do mês** por categoria e por emissor.
- **Retry** com distinção entre erro transitório (storage fora do ar: tenta de novo) e permanente (arquivo corrompido: marca `erro` na hora).

### Alerta de consistência

O cupom `samples/cupom_04_inconsistente.png` tem o total impresso R$ 10,00 acima da soma dos itens:

<p align="center"><img src="docs/alerta.png" alt="Terminal mostrando o alerta TOTAL_DIVERGENTE" width="100%"></p>

### Swagger

<p align="center"><img src="docs/swagger.png" alt="Swagger da API" width="85%"></p>

## Arquitetura

Cada dependência externa fica atrás de uma interface pequena, com um driver para produção e outro para desenvolvimento e testes. O mesmo código roda no notebook, no CI e no compose.

| Peça | Produção (`docker-compose`) | Dev e testes | Variável |
|---|---|---|---|
| Banco | Postgres 16 + Alembic | SQLite | `DATABASE_URL` |
| Storage | MinIO (S3, boto3) | pasta local | `STORAGE_DRIVER=s3\|local` |
| Fila | Redis + RQ (worker separado) | `memory` (thread) ou `sync` (na requisição) | `FILA_DRIVER=redis\|memory\|sync` |
| OCR | Tesseract (`tesseract-ocr-por`) | RapidOCR (só pip) ou `sidecar` (testes) | `OCR_ENGINE` |
| LLM | opcional | desligado | `LLM_PROVIDER=none\|anthropic\|openai\|ollama` |

| Arquivo | Responsabilidade |
|---|---|
| `notas/api.py` | Rotas HTTP, validação de upload, health |
| `notas/servico.py` | Casos de uso: registrar (dedupe), processar (retry), consultar, resumir |
| `notas/extracao.py` | Arquivo para texto: tipo real, PDF com texto ou OCR |
| `notas/ocr/` | Motores plugáveis: `tesseract`, `rapidocr`, `sidecar` |
| `notas/parser.py` | Texto do cupom para campos estruturados |
| `notas/consistencia.py` | Regras de consistência e alertas; confiança por campos |
| `notas/categorizacao.py`, `notas/llm.py` | Regras de categoria e LLM opcional |
| `notas/validadores.py` | DV de CNPJ e da chave de acesso |
| `notas/storage.py`, `notas/fila.py`, `notas/db.py` | Drivers de storage, fila e banco |
| `notas/worker.py` | Worker RQ e healthcheck do container |
| `alembic/` | Migrações (testadas contra os modelos) |
| `scripts/` | Gerador de cupons, imagens do README e smoke test do compose |

## Como rodar

### Com Docker Compose (produção local)

Sobe `api`, `worker` (com Tesseract), `redis`, `postgres`, `minio` e um `minio-init` que cria o bucket. Todos têm healthcheck; as imagens rodam com usuário não-root.

```bash
cp .env.example .env          # opcional: os padrões do compose já funcionam
docker compose up -d --build
curl -s localhost:8000/health
scripts/smoke_compose.sh      # envia um cupom e espera o worker concluir
```

Console do MinIO em <http://localhost:9001> (`minioadmin` / `minioadmin`). A API aplica `alembic upgrade head` antes de subir.

### Local, sem Docker

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -r requirements-ocr-local.txt   # OCR via pip (RapidOCR), se não tiver Tesseract

pytest -q                                   # 95 testes, sem nenhum serviço externo
FILA_DRIVER=memory uvicorn notas.api:app --reload
```

Sem `.env`, a aplicação usa SQLite em `./dados/notas.db`, a pasta `./dados/arquivos`, a fila escolhida e `OCR_ENGINE=auto` (Tesseract se o binário existir, senão RapidOCR). Para usar o Tesseract localmente: `sudo apt install tesseract-ocr tesseract-ocr-por`.

## Endpoints

| Método | Rota | Descrição |
|---|---|---|
| `POST` | `/notas` | Upload (multipart, campo `arquivo`). **202** com o id; **200** se for duplicado; 400, 413 ou 415 em caso de upload inválido |
| `GET` | `/notas/{id}` | Status (`pendente`, `processando`, `concluida` ou `erro`), campos, confiança e alertas |
| `GET` | `/notas` | Lista paginada: `de`, `ate`, `cnpj`, `categoria`, `status`, `pagina`, `por_pagina` |
| `GET` | `/notas/{id}/arquivo` | Original: **307** para URL assinada (S3) ou stream (storage local) |
| `POST` | `/notas/{id}/reprocessar` | Reenfileira (por exemplo, depois de trocar o motor de OCR) |
| `GET` | `/despesas/resumo?mes=AAAA-MM` | Total do mês por categoria e por emissor |
| `GET` | `/health` | Verifica banco, storage e fila (503 se algo falhar) |

```bash
# upload
curl -s -F "arquivo=@samples/cupom_01_supermercado.png" localhost:8000/notas
# {"id":"5e26...","status":"pendente","duplicada":false,"sha256":"...","links":{...}}

# consulta (repita até status = concluida)
curl -s localhost:8000/notas/5e26...

# reenviar o mesmo arquivo: HTTP 200 e o mesmo id
curl -s -o /dev/null -w '%{http_code}\n' -F "arquivo=@samples/cupom_01_supermercado.png" localhost:8000/notas

# filtros e paginação
curl -s 'localhost:8000/notas?de=2026-11-01&ate=2026-11-30&categoria=alimentacao&por_pagina=10'
curl -s 'localhost:8000/notas?cnpj=12.345.678/0001-95'

# resumo do mês
curl -s 'localhost:8000/despesas/resumo?mes=2026-11'

# arquivo original
curl -sL localhost:8000/notas/5e26.../arquivo -o original.png
```

## Formato do JSON

Valores monetários saem como **string decimal** (`"106.73"`) para não perder precisão em clientes que usam float. Trecho real de `GET /notas/{id}` (OCR RapidOCR, mesma execução da imagem acima):

```json
{
  "id": "3e8666be-32fc-46ec-accc-b4febf3027a3",
  "status": "concluida",
  "nome_arquivo": "cupom_01_supermercado.png",
  "tentativas": 1,
  "erro": null,
  "emissor": {"razao_social": "SUPERMERCADOBOMPRECOFICTICIOLTDA", "cnpj": "12.345.678/0001-95", "cnpj_valido": true},
  "data_emissao": "2026-11-07T18:42:10",
  "itens": [
    {"numero": 1, "codigo": null, "descricao": "ARROZ TIPO 1 5KG", "quantidade": "1", "unidade": "UN", "valor_unitario": "24.90", "valor_total": "24.90"},
    {"numero": 5, "codigo": null, "descricao": "BANANA PRATA", "quantidade": "1.235", "unidade": "KG", "valor_unitario": "6.99", "valor_total": "8.63"}
  ],
  "subtotal": "111.73",
  "desconto": "5.00",
  "total": "106.73",
  "forma_pagamento": "pix",
  "chave_acesso": "35261112345678000195650010000045211358017995",
  "chave_acesso_valida": true,
  "modelo_documento": "NFC-e",
  "categoria": "alimentacao",
  "categoria_origem": "regras",
  "confianca": 0.92,
  "extracao": {"origem": "ocr", "motor_ocr": "rapidocr", "confianca_ocr": 0.798},
  "alertas": []
}
```

`confianca` (0 a 1) combina a confiança média do OCR (40%) com a fração de campos essenciais extraídos **e válidos** (60%), e cai 20% se houver alerta de severidade `erro`. Não é uma probabilidade calibrada; serve para ordenar o que revisar primeiro.

Alertas possíveis:

| Código | Severidade | Quando |
|---|---|---|
| `TOTAL_DIVERGENTE` | erro | soma dos itens diferente do valor bruto (tolerância: `TOLERANCIA_CENTAVOS`, padrão 2) |
| `DESCONTO_DIVERGENTE` | erro | subtotal menos desconto diferente do total |
| `CNPJ_INVALIDO` / `CNPJ_AUSENTE` | erro / aviso | DV do CNPJ não confere / CNPJ não encontrado |
| `CHAVE_INVALIDA` / `CHAVE_ILEGIVEL` / `CHAVE_AUSENTE` | erro / aviso / info | DV módulo 11 / menos de 44 dígitos legíveis / sem chave |
| `CHAVE_CNPJ_DIVERGENTE` / `CHAVE_DATA_DIVERGENTE` | erro / aviso | CNPJ ou ano/mês embutidos na chave diferentes dos impressos |
| `ITEM_INCONSISTENTE` | aviso | quantidade × unitário diferente do total do item |
| `DATA_FUTURA` / `DATA_AUSENTE` / `TOTAL_AUSENTE` / `SEM_ITENS` | variadas | campos impossíveis ou não encontrados |
| `BAIXA_CONFIANCA_OCR` | aviso | confiança média do OCR abaixo de 60% |
| `LLM_INDISPONIVEL` | info | o LLM falhou e a categoria veio das regras |

## Decisões técnicas

- **Assíncrono com 202.** OCR leva de centenas de milissegundos a alguns segundos por imagem e pode falhar por motivos externos. A API só valida, grava e enfileira; o cliente consulta o status. Assim a API não segura conexões, o worker escala separado (mais réplicas) e uma falha vira retry, não timeout no cliente.
- **Dedupe por conteúdo.** O sha256 do arquivo é `UNIQUE` no banco e também a chave no storage (`notas/ab/abcd....png`): reenviar é idempotente, sem custo de OCR. Corrida entre dois uploads idênticos é resolvida pela constraint (o segundo recebe a nota do primeiro).
- **Retry com classificação de erro.** `ErroPermanente` (arquivo ilegível, OCR desligado) marca `erro` na primeira tentativa. Qualquer outra exceção volta a nota para `pendente` e é retentada (RQ `Retry` com intervalos de 5 s, 30 s e 120 s) até `MAX_TENTATIVAS`; na última, a nota fica `erro` com a mensagem. O processamento é idempotente: uma entrega duplicada da fila não reprocessa nota concluída.
- **Drivers plugáveis, não mocks.** Os testes usam os drivers locais de verdade (SQLite, pasta, fila síncrona) o RQ real sobre fakeredis e o boto3 real sobre o mock S3 do moto. O OCR `sidecar` existe **só para testes**: lê o texto-gabarito que o gerador embute no próprio PNG/JPG, para testar o pipeline inteiro de forma determinística. Ele recusa qualquer imagem sem gabarito.
- **Degradação sem LLM.** As regras sempre rodam. O LLM só é chamado quando está configurado **e** as regras estão em dúvida (`LLM_LIMIAR_REGRAS`); a resposta precisa estar na lista fechada de categorias. Timeout, erro HTTP, recusa ou resposta fora da lista caem para as regras com um alerta `info`. Só vão para o LLM o nome do emissor e as descrições dos itens; CNPJ, chave e valores ficam na sua infraestrutura. Com `anthropic`, o padrão é o modelo `claude-opus-5-5` com esforço baixo, saída estruturada (JSON Schema com `enum`) e o *fallback* de modelo do lado do servidor ativado.
- **Dinheiro em centavos.** No banco, valores são inteiros (centavos) e quantidades, milésimos. A soma é exata em qualquer banco, sem depender de `DECIMAL` (que o SQLite não tem). Na API, `Decimal` serializado como string.
- **Tipo real do arquivo.** O `Content-Type` e a extensão vêm do cliente; o tipo é decidido pelos *magic bytes*. O upload é lido em blocos e cortado no limite (`MAX_UPLOAD_MB`); o Pillow tem limite de pixels contra *decompression bomb*.
- **Worker sem fork por job.** O worker usa o `SimpleWorker` do RQ: o motor de OCR é carregado uma vez e conexões de banco e S3 não são herdadas por processos filhos. Para escalar, suba mais réplicas.
- **URL assinada com host público.** Dentro do compose, o MinIO é `minio:9000`, um endereço que o navegador não alcança. As URLs de download são assinadas com `S3_ENDPOINT_PUBLICO`.

## Limitações do OCR

Medição real feita neste repositório com o **RapidOCR** (o ambiente de desenvolvimento não tinha Tesseract) sobre os 6 cupons de `samples/`:

| Campo | Resultado |
|---|---|
| CNPJ, total, data, forma de pagamento, chave de acesso | 6 de 6 corretos |
| Itens | 17 de 17 itens nos 5 cupons processados por OCR (o PDF com texto não passa por OCR); 2 descrições com palavras coladas (`CARIOCA1KG`, `OLEODE`) |
| Razão social | 4 de 6 exatas; em 2 o OCR juntou as palavras (`SUPERMERCADOBOMPRECOFICTICIOLTDA`) |

O que isso **não** prova, e por quê:

- **Cupons sintéticos são fáceis.** Fonte limpa, papel reto, contraste alto, rotação de no máximo 1,2°. Foto de cupom real tem perspectiva, papel amassado, impressão térmica desbotada, sombra e reflexo. Não há correção de perspectiva nem *deskew* neste projeto; o próximo passo seria detectar as bordas do papel (OpenCV) antes do OCR.
- **O Tesseract não foi executado localmente.** O motor de produção roda no job `ocr-tesseract` do CI e no `compose-smoke`, mas os números da tabela acima são do RapidOCR.
- **O parser é baseado em regras.** Cobre os layouts mais comuns de NFC-e e cupom; um layout muito diferente vai gerar `SEM_ITENS` ou `TOTAL_DIVERGENTE` (o que é o comportamento desejado: alerta, não dado errado em silêncio). A alternativa para layouts arbitrários é um modelo multimodal com saída estruturada, usando estas mesmas validações como segunda barreira.
- **A razão social sai como o OCR leu.** Uma melhoria simples seria consultar o CNPJ (que é validado pelo DV) numa base cadastral e usar o nome oficial.
- **CNPJ alfanumérico** (novo formato da Receita Federal) ainda não é reconhecido: o validador e o parser tratam só o CNPJ numérico.
- **QR Code não é lido.** A chave vem do texto impresso. Ler o QR Code daria a chave sem erro de OCR.

## Testes

```bash
pytest -q                                   # 95 testes, ~2 s, sem serviços externos
OCR_TEST_ENGINE=rapidocr pytest -m ocr      # OCR real sobre os samples (local)
OCR_TEST_ENGINE=tesseract pytest -m ocr     # idem com Tesseract (job do CI)
```

| Arquivo | Cobre |
|---|---|
| `test_validadores.py` | DV de CNPJ e da chave de acesso, decomposição da chave, qualquer dígito trocado invalida |
| `test_parser.py` | três layouts, texto real do RapidOCR com ruído, gabarito de todos os samples, conversão de valores |
| `test_consistencia.py` | soma, desconto, item, tolerância, CNPJ, chave (DV, CNPJ e data embutidos), data futura |
| `test_categorizacao.py` | regras por sample e por palavra-chave; LLM só quando há dúvida; falha, HTTP 500 e categoria fora da lista caem para as regras; o prompt não leva CNPJ |
| `test_api.py` | ciclo completo upload → fila → worker → consulta para cada sample, dedupe, 400/413/415, filtros, paginação, resumo, download, health |
| `test_worker.py` | retry de falha transitória, erro após `MAX_TENTATIVAS`, erro permanente sem retry, reenvio após erro, fila em memória, PDF com texto e PDF escaneado |
| `test_fila_redis.py` | driver RQ de verdade (fakeredis): nota fica `pendente` até o worker rodar; falha transitória reagendada |
| `test_storage_s3.py` | driver S3 com moto: criação do bucket, URL assinada com o host público, 307 no download |
| `test_migracoes.py` | `alembic upgrade head` sem divergência dos modelos; SQL offline para Postgres |
| `test_ocr_real.py` | (`-m ocr`) CNPJ e total corretos e alerta do cupom inconsistente com um OCR real |

O CI (`.github/workflows/ci.yml`) roda ruff e os testes, o job `ocr-tesseract` (instala `tesseract-ocr tesseract-ocr-por` e roda `pytest -m ocr`) e o `compose-smoke`, que sobe o compose inteiro e processa um cupom. `screenshots.yml` (manual) regenera as imagens do README com o Tesseract.

## Regenerar cupons e imagens

```bash
python scripts/gerar_cupons.py                  # samples/ (determinístico pela semente)
python scripts/gerar_docs.py                    # roda o pipeline: docs/_build/exemplo.html e docs/alerta.svg
python scripts/capturar_telas.py                # Playwright: docs/exemplo.png, alerta.png e swagger.png
```

## Licença

MIT
# leitor-notas-fiscais
