from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.enums import Perfil, TipoMovimentoEstoque
from app.errors import validacao
from app.models import EstoqueUnidade, MovimentoEstoque, Usuario
from app.paginacao import Paginacao, envelope, paginar
from app.schemas import (
    EntradaEstoqueIn, EstoqueOut, MovimentoEstoqueOut, MovimentoRegistradoOut, Pagina, SaidaEstoqueIn,
    erros,
)
from app.security import exigir_perfis
from app.services import auditoria, estoque_service

router = APIRouter(prefix="/estoque", tags=["estoque"])


def _registrado(mov: MovimentoEstoque, saldo) -> dict:
    return MovimentoRegistradoOut(
        movimento_id=mov.id, tipo=mov.tipo, unidade_id=mov.unidade_id, insumo_id=mov.insumo_id,
        quantidade=mov.quantidade, saldo_disponivel=saldo, criado_em=mov.criado_em,
    ).model_dump(mode="json", by_alias=True)


@router.post("/entradas", status_code=201, response_model=MovimentoRegistradoOut,
             summary="Registrar entrada de estoque (GERENTE)", responses=erros(401, 403, 404, 422))
def entrada(dados: EntradaEstoqueIn, request: Request,
            gerente: Usuario = Depends(exigir_perfis(Perfil.GERENTE)), db: Session = Depends(get_db)):
    mov, saldo = estoque_service.registrar_entrada(db, dados.unidade_id, dados.insumo_id, dados.quantidade,
                                                   dados.motivo.value, dados.observacao, gerente.id)
    auditoria.registrar(db, "ESTOQUE_ENTRADA", "estoque", f"{dados.unidade_id}:{dados.insumo_id}", gerente.id,
                        depois={"quantidade": str(dados.quantidade), "motivo": dados.motivo.value}, request=request)
    db.commit()
    return _registrado(mov, saldo)


@router.post("/saidas", status_code=201, response_model=MovimentoRegistradoOut,
             summary="Registrar saída manual de estoque (GERENTE)", responses=erros(401, 403, 404, 409, 422))
def saida(dados: SaidaEstoqueIn, request: Request,
          gerente: Usuario = Depends(exigir_perfis(Perfil.GERENTE)), db: Session = Depends(get_db)):
    mov, saldo = estoque_service.registrar_saida(db, dados.unidade_id, dados.insumo_id, dados.quantidade,
                                                 dados.motivo.value, dados.observacao, gerente.id)
    auditoria.registrar(db, "ESTOQUE_SAIDA", "estoque", f"{dados.unidade_id}:{dados.insumo_id}", gerente.id,
                        depois={"quantidade": str(dados.quantidade), "motivo": dados.motivo.value}, request=request)
    db.commit()
    return _registrado(mov, saldo)


@router.get("", response_model=Pagina[EstoqueOut], summary="Consultar estoque por unidade",
            responses=erros(400, 401, 403))
def consultar(pag: Paginacao = Depends(), unidade_id: int | None = Query(None, alias="unidadeId"),
              insumo_id: int | None = Query(None, alias="insumoId"),
              abaixo_do_minimo: bool | None = Query(None, alias="abaixoDoMinimo"),
              usuario: Usuario = Depends(exigir_perfis(Perfil.GERENTE, Perfil.ATENDENTE, Perfil.COZINHA)),
              db: Session = Depends(get_db)):
    if usuario.perfil != Perfil.GERENTE:
        unidade_id = usuario.unidade_id  # equipe só vê a própria unidade
    elif unidade_id is None:
        raise validacao("unidadeId", "Parâmetro obrigatório para GERENTE.")
    consulta = (select(EstoqueUnidade).where(EstoqueUnidade.unidade_id == unidade_id)
                .order_by(EstoqueUnidade.insumo_id))
    if insumo_id is not None:
        consulta = consulta.where(EstoqueUnidade.insumo_id == insumo_id)
    if abaixo_do_minimo is True:
        consulta = consulta.where(EstoqueUnidade.qtd_disponivel - EstoqueUnidade.qtd_reservada < EstoqueUnidade.qtd_minima)
    elif abaixo_do_minimo is False:
        consulta = consulta.where(EstoqueUnidade.qtd_disponivel - EstoqueUnidade.qtd_reservada >= EstoqueUnidade.qtd_minima)
    itens, meta = paginar(db, consulta, pag)
    dados = [EstoqueOut(
        unidade_id=e.unidade_id, insumo_id=e.insumo_id, insumo=f"{e.insumo.nome} ({e.insumo.unidade_medida})",
        qtd_disponivel=e.qtd_disponivel, qtd_reservada=e.qtd_reservada, qtd_minima=e.qtd_minima,
        abaixo_do_minimo=(e.qtd_disponivel - e.qtd_reservada) < e.qtd_minima,
    ).model_dump(mode="json", by_alias=True) for e in itens]
    return envelope(dados, meta)


@router.get("/movimentos", response_model=Pagina[MovimentoEstoqueOut],
            summary="Consultar movimentações de estoque (GERENTE)", responses=erros(400, 401, 403))
def movimentos(pag: Paginacao = Depends(), unidade_id: int | None = Query(None, alias="unidadeId"),
               insumo_id: int | None = Query(None, alias="insumoId"), tipo: TipoMovimentoEstoque | None = None,
               pedido_id: int | None = Query(None, alias="pedidoId"),
               data_inicio: datetime | None = Query(None, alias="dataInicio"),
               data_fim: datetime | None = Query(None, alias="dataFim"),
               _: Usuario = Depends(exigir_perfis(Perfil.GERENTE)), db: Session = Depends(get_db)):
    consulta = select(MovimentoEstoque).order_by(MovimentoEstoque.id.desc())
    filtros = {
        MovimentoEstoque.unidade_id: unidade_id, MovimentoEstoque.insumo_id: insumo_id,
        MovimentoEstoque.pedido_id: pedido_id, MovimentoEstoque.tipo: tipo.value if tipo else None,
    }
    for coluna, valor in filtros.items():
        if valor is not None:
            consulta = consulta.where(coluna == valor)
    if data_inicio:
        consulta = consulta.where(MovimentoEstoque.criado_em >= data_inicio.replace(tzinfo=None))
    if data_fim:
        consulta = consulta.where(MovimentoEstoque.criado_em <= data_fim.replace(tzinfo=None))
    itens, meta = paginar(db, consulta, pag)
    return envelope([MovimentoEstoqueOut.model_validate(m).model_dump(mode="json", by_alias=True)
                     for m in itens], meta)
