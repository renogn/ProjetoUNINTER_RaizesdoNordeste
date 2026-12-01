import json
import logging
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import AuditoriaLog

log = logging.getLogger("api.auditoria")

# Campos que nunca podem ir para o log (LGPD / segurança)
_CAMPOS_PROIBIDOS = {"senha", "senha_hash", "senhaHash", "novaSenha", "senhaAtual", "token",
                     "accessToken", "refreshToken"}


def _limpar(dados: dict[str, Any] | None) -> str | None:
    if dados is None:
        return None
    seguro = {k: v for k, v in dados.items() if k not in _CAMPOS_PROIBIDOS}
    return json.dumps(seguro, ensure_ascii=False, default=str)


def registrar(
    db: Session,
    acao: str,
    entidade: str,
    entidade_id: Any = None,
    usuario_id: int | None = None,
    antes: dict | None = None,
    depois: dict | None = None,
    request: Request | None = None,
) -> None:
    ip = trace_id = None
    if request is not None:
        ip = request.client.host if request.client else None
        trace_id = getattr(request.state, "trace_id", None)
    db.add(AuditoriaLog(
        usuario_id=usuario_id, acao=acao, entidade=entidade,
        entidade_id=None if entidade_id is None else str(entidade_id),
        dados_antes=_limpar(antes), dados_depois=_limpar(depois), ip=ip, trace_id=trace_id,
    ))
    log.info("auditoria acao=%s entidade=%s id=%s usuario=%s trace=%s",
             acao, entidade, entidade_id, usuario_id, trace_id)
