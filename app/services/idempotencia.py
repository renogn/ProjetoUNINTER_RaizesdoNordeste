import hashlib
import json
from datetime import timedelta

from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import agora
from app.errors import AppError
from app.models import Idempotencia


def exigir_chave(chave: str | None) -> str:
    if not chave or not chave.strip():
        raise AppError(400, "IDEMPOTENCY_KEY_AUSENTE",
                       "O cabeçalho Idempotency-Key é obrigatório nesta operação.")
    chave = chave.strip()
    if len(chave) > 80:
        raise AppError(400, "PARAMETRO_INVALIDO", "Idempotency-Key deve ter no máximo 80 caracteres.")
    return chave


def hash_payload(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def verificar(db: Session, chave: str, escopo: str, hash_atual: str) -> JSONResponse | None:
    registro = db.scalar(select(Idempotencia).where(
        Idempotencia.chave == chave, Idempotencia.escopo == escopo))
    if registro is None:
        return None
    if registro.expira_em < agora():
        db.delete(registro)
        db.commit()
        return None
    if registro.hash_payload != hash_atual:
        raise AppError(422, "IDEMPOTENCY_KEY_CONFLITO",
                       "Esta Idempotency-Key já foi usada com um payload diferente.")
    if registro.status_code is None:
        raise AppError(409, "REQUISICAO_EM_PROCESSAMENTO",
                       "Uma requisição com esta Idempotency-Key ainda está em processamento.")
    status = 200 if registro.status_code < 300 else registro.status_code
    return JSONResponse(json.loads(registro.resposta), status_code=status,
                        headers={"Idempotent-Replayed": "true"})


def reservar(db: Session, chave: str, escopo: str, hash_atual: str) -> Idempotencia:
    registro = Idempotencia(
        chave=chave, escopo=escopo, hash_payload=hash_atual,
        expira_em=agora() + timedelta(hours=settings.IDEMPOTENCIA_RETENCAO_HORAS),
    )
    db.add(registro)
    return registro


def concluir(registro: Idempotencia, status_code: int, corpo: dict) -> None:
    registro.status_code = status_code
    registro.resposta = json.dumps(corpo, ensure_ascii=False, default=str)
