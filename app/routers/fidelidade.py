from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.enums import Perfil, TipoMovimentoPontos
from app.errors import conflito
from app.models import MovimentoPontos, Usuario
from app.paginacao import Paginacao, envelope, paginar
from app.schemas import (
    ConsentimentoIn, ConsentimentoOut, MovimentoPontosOut, Pagina, SaldoOut, SimulacaoResgateOut, erros,
)
from app.security import exigir_perfis
from app.services import auditoria, fidelidade_service

router = APIRouter(prefix="/fidelidade", tags=["fidelidade"])
apenas_cliente = exigir_perfis(Perfil.CLIENTE)


@router.put("/consentimento", response_model=ConsentimentoOut,
            summary="Aceitar ou revogar o programa de fidelidade (LGPD)", responses=erros(401, 403, 422))
def consentimento(dados: ConsentimentoIn, request: Request, usuario: Usuario = Depends(apenas_cliente),
                  db: Session = Depends(get_db)):
    registro, conta = fidelidade_service.registrar_consentimento(db, usuario.id, dados.aceito, dados.versao_termo)
    auditoria.registrar(db, "CONSENTIMENTO_FIDELIDADE", "usuario", usuario.id, usuario.id,
                        depois={"aceito": dados.aceito, "versaoTermo": dados.versao_termo}, request=request)
    db.commit()
    return ConsentimentoOut(
        aceito=registro.concedido, versao_termo=registro.versao_termo, registrado_em=registro.registrado_em,
        conta_fidelidade={"id": conta.id, "saldo_pontos": conta.saldo_pontos} if conta else None,
    ).model_dump(mode="json", by_alias=True)


@router.get("/saldo", response_model=SaldoOut, summary="Consultar saldo de pontos", responses=erros(401, 403, 409))
def saldo(usuario: Usuario = Depends(apenas_cliente), db: Session = Depends(get_db)):
    conta = fidelidade_service.exigir_conta_ativa(db, usuario.id)
    return SaldoOut(cliente_id=usuario.id, saldo_pontos=conta.saldo_pontos,
                    resgatavel_em_reais=fidelidade_service.valor_em_reais(conta.saldo_pontos),
                    consentimento_vigente=True).model_dump(mode="json", by_alias=True)


@router.get("/historico", response_model=Pagina[MovimentoPontosOut], summary="Consultar histórico de pontos",
            responses=erros(400, 401, 403, 409))
def historico(pag: Paginacao = Depends(), tipo: TipoMovimentoPontos | None = None,
              data_inicio: datetime | None = Query(None, alias="dataInicio"),
              data_fim: datetime | None = Query(None, alias="dataFim"),
              usuario: Usuario = Depends(apenas_cliente), db: Session = Depends(get_db)):
    conta = fidelidade_service.exigir_conta_ativa(db, usuario.id)
    consulta = select(MovimentoPontos).where(MovimentoPontos.conta_id == conta.id).order_by(MovimentoPontos.id.desc())
    if tipo is not None:
        consulta = consulta.where(MovimentoPontos.tipo == tipo.value)
    if data_inicio:
        consulta = consulta.where(MovimentoPontos.criado_em >= data_inicio.replace(tzinfo=None))
    if data_fim:
        consulta = consulta.where(MovimentoPontos.criado_em <= data_fim.replace(tzinfo=None))
    itens, meta = paginar(db, consulta, pag)
    return envelope([MovimentoPontosOut.model_validate(m).model_dump(mode="json", by_alias=True)
                     for m in itens], meta)


@router.get("/simulacao-resgate", response_model=SimulacaoResgateOut, summary="Simular resgate de pontos",
            responses=erros(400, 401, 403, 409))
def simulacao(pontos: int = Query(..., ge=100, multiple_of=100, description="Múltiplo de 100"),
              usuario: Usuario = Depends(apenas_cliente), db: Session = Depends(get_db)):
    conta = fidelidade_service.exigir_conta_ativa(db, usuario.id)
    if pontos > conta.saldo_pontos:
        raise conflito("SALDO_PONTOS_INSUFICIENTE", "Saldo de pontos insuficiente.",
                       contexto={"saldoPontos": conta.saldo_pontos, "solicitado": pontos})
    return SimulacaoResgateOut(pontos=pontos, desconto_equivalente=fidelidade_service.valor_em_reais(pontos),
                               saldo_apos=conta.saldo_pontos - pontos).model_dump(mode="json", by_alias=True)
