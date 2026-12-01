"""Simula o gateway chamando o webhook com assinatura HMAC.

Uso: python scripts/enviar_webhook.py PAG-12-T1 APROVADO [http://localhost:8000]
     (a referência PAG-{pedidoId}-T{tentativa} aparece no pagamento pendente)
"""
import hashlib
import hmac
import json
import os
import sys
import time

import httpx

if len(sys.argv) < 3:
    sys.exit(__doc__)

referencia, status = sys.argv[1], sys.argv[2]
base = sys.argv[3] if len(sys.argv) > 3 else "http://localhost:8000"
segredo = os.getenv("WEBHOOK_SECRET", "segredo-webhook-mock")

corpo = json.dumps({"referenciaCliente": referencia, "status": status}).encode()
ts = str(int(time.time()))
assinatura = hmac.new(segredo.encode(), f"{ts}.".encode() + corpo, hashlib.sha256).hexdigest()
r = httpx.post(f"{base}/pagamentos/webhook", content=corpo,
               headers={"Content-Type": "application/json", "X-Timestamp": ts, "X-Signature": assinatura})
print(r.status_code, json.dumps(r.json(), indent=2, ensure_ascii=False))
