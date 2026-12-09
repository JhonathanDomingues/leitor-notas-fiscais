#!/usr/bin/env bash
# Teste de fumaça do docker-compose: sobe tudo, envia um cupom e espera o worker concluir.
# Uso: scripts/smoke_compose.sh   (requer docker compose, curl e python3)
set -euo pipefail
cd "$(dirname "$0")/.."
API=${API:-http://localhost:8000}

docker compose up -d --build

echo "Aguardando a API ficar saudável..."
for _ in $(seq 1 60); do
  curl -fsS "$API/health" >/dev/null 2>&1 && break
  sleep 3
done
curl -fsS "$API/health"; echo

echo "Enviando samples/cupom_01_supermercado.png..."
ID=$(curl -fsS -F "arquivo=@samples/cupom_01_supermercado.png" "$API/notas" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
echo "id=$ID"

for _ in $(seq 1 40); do
  STATUS=$(curl -fsS "$API/notas/$ID" | python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])')
  echo "status=$STATUS"
  [[ "$STATUS" == "concluida" || "$STATUS" == "erro" ]] && break
  sleep 3
done

curl -fsS "$API/notas/$ID" | python3 -c '
import json, sys
n = json.load(sys.stdin)
print(json.dumps({k: n[k] for k in ("status", "emissor", "total", "categoria", "alertas", "erro")}, ensure_ascii=False, indent=2))
assert n["status"] == "concluida", n["erro"]
assert n["emissor"]["cnpj"] == "12.345.678/0001-95", "CNPJ não reconhecido pelo Tesseract"
assert n["total"] == "106.73", "total não reconhecido pelo Tesseract"
'

# dedupe: o mesmo arquivo de novo devolve 200 e o mesmo id
CODE=$(curl -s -o /dev/null -w '%{http_code}' -F "arquivo=@samples/cupom_01_supermercado.png" "$API/notas")
[[ "$CODE" == "200" ]] || { echo "dedupe falhou: HTTP $CODE"; exit 1; }

# o original deve estar no MinIO (redirect para URL assinada)
CODE=$(curl -s -o /dev/null -w '%{http_code}' "$API/notas/$ID/arquivo")
[[ "$CODE" == "307" ]] || { echo "download falhou: HTTP $CODE"; exit 1; }

echo "Smoke test OK"
