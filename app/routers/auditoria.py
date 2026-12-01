from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.enums import Perfil
from app.models import AuditoriaLog, Usuario
from app.paginacao import Paginacao, envelope, paginar
from app.schemas import AuditoriaOut, Pagina, erros
from app.security import exigir_perfis

router = APIRouter(prefix="/auditoria", tags=["auditoria"])


@router.get("", response_model=Pagina[AuditoriaOut], summary="Consultar log de auditoria (GERENTE)",
            responses=erros(400, 401, 403))
def listar(pag: Paginacao = Depends(), acao: str | None = Query(None, max_length=40),
           entidade: str | None = Query(None, max_length=40),
           entidade_id: str | None = Query(None, alias="entidadeId", max_length=40),
           usuario_id: int | None = Query(None, alias="usuarioId"),
           data_inicio: datetime | None = Query(None, alias="dataInicio"),
           data_fim: datetime | None = Query(None, alias="dataFim"),
           _: Usuario = Depends(exigir_perfis(Perfil.GERENTE)), db: Session = Depends(get_db)):
    consulta = select(AuditoriaLog).order_by(AuditoriaLog.id.desc())
    for coluna, valor in {AuditoriaLog.acao: acao, AuditoriaLog.entidade: entidade,
                          AuditoriaLog.entidade_id: entidade_id, AuditoriaLog.usuario_id: usuario_id}.items():
        if valor is not None:
            consulta = consulta.where(coluna == valor)
    if data_inicio:
        consulta = consulta.where(AuditoriaLog.criado_em >= data_inicio.replace(tzinfo=None))
    if data_fim:
        consulta = consulta.where(AuditoriaLog.criado_em <= data_fim.replace(tzinfo=None))
    itens, meta = paginar(db, consulta, pag)
    return envelope([AuditoriaOut.model_validate(a).model_dump(mode="json", by_alias=True) for a in itens], meta)
