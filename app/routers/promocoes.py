from datetime import date

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import agora, get_db
from app.enums import CanalPedido, Perfil
from app.errors import conflito, nao_encontrado
from app.models import ItemCardapio, Promocao, Unidade, Usuario
from app.paginacao import Paginacao, envelope, paginar
from app.schemas import Pagina, PromocaoIn, PromocaoOut, erros
from app.security import exigir_perfis
from app.services import auditoria

router = APIRouter(prefix="/promocoes", tags=["promocoes"])
apenas_gerente = exigir_perfis(Perfil.GERENTE)


def _out(p: Promocao) -> dict:
    return PromocaoOut.model_validate(p).model_dump(mode="json", by_alias=True)


def _obter(db: Session, id: int) -> Promocao:
    promocao = db.get(Promocao, id)
    if promocao is None:
        raise nao_encontrado("Promoção")
    return promocao


def _validar(db: Session, dados: PromocaoIn, exceto_id: int | None = None) -> dict:
    if dados.unidade_id is not None and db.get(Unidade, dados.unidade_id) is None:
        raise nao_encontrado("Unidade")
    if dados.produto_id is not None and db.get(ItemCardapio, dados.produto_id) is None:
        raise nao_encontrado("Produto")
    if dados.codigo:
        existente = db.scalar(select(Promocao.id).where(Promocao.codigo == dados.codigo))
        if existente is not None and existente != exceto_id:
            raise conflito("CODIGO_PROMOCAO_JA_EXISTE", f"O código {dados.codigo} já está em uso.")
    valores = dados.model_dump()
    valores["tipo"] = dados.tipo.value
    valores["canal"] = dados.canal.value if dados.canal else None
    return valores


@router.post("", status_code=201, response_model=PromocaoOut, summary="Criar promoção (GERENTE)",
             description=(
                 "Promoção sem `codigo` é aplicada automaticamente; com `codigo`, só quando o pedido envia "
                 "`codigoPromocao`. Campos vazios (`unidadeId`, `produtoId`, `canal`) valem para todos. "
                 "Cada item recebe no máximo uma promoção: maior `prioridade`; empate, maior desconto."
             ),
             responses=erros(401, 403, 404, 409, 422))
def criar(dados: PromocaoIn, request: Request, response: Response,
          gerente: Usuario = Depends(apenas_gerente), db: Session = Depends(get_db)):
    promocao = Promocao(**_validar(db, dados))
    db.add(promocao)
    db.flush()
    auditoria.registrar(db, "PROMOCAO_CRIADA", "promocao", promocao.id, gerente.id,
                        depois=dados.model_dump(mode="json"), request=request)
    db.commit()
    response.headers["Location"] = f"/promocoes/{promocao.id}"
    return _out(promocao)


@router.get("", response_model=Pagina[PromocaoOut], summary="Listar promoções (GERENTE)",
            responses=erros(400, 401, 403))
def listar(pag: Paginacao = Depends(), ativa: bool | None = None,
           vigentes: bool = Query(False, description="Somente ativas e dentro da vigência hoje"),
           unidade_id: int | None = Query(None, alias="unidadeId"),
           produto_id: int | None = Query(None, alias="produtoId"),
           canal: CanalPedido | None = None,
           _: Usuario = Depends(apenas_gerente), db: Session = Depends(get_db)):
    consulta = select(Promocao).order_by(Promocao.id.desc())
    if ativa is not None:
        consulta = consulta.where(Promocao.ativa.is_(ativa))
    if vigentes:
        hoje: date = agora().date()
        consulta = consulta.where(Promocao.ativa.is_(True), Promocao.inicio <= hoje, Promocao.fim >= hoje)
    if unidade_id is not None:
        consulta = consulta.where(Promocao.unidade_id == unidade_id)
    if produto_id is not None:
        consulta = consulta.where(Promocao.produto_id == produto_id)
    if canal is not None:
        consulta = consulta.where(Promocao.canal == canal.value)
    itens, meta = paginar(db, consulta, pag)
    return envelope([_out(p) for p in itens], meta)


@router.get("/{id}", response_model=PromocaoOut, summary="Consultar promoção (GERENTE)",
            responses=erros(400, 401, 403, 404))
def consultar(id: int = Path(gt=0), _: Usuario = Depends(apenas_gerente), db: Session = Depends(get_db)):
    return _out(_obter(db, id))


@router.put("/{id}", response_model=PromocaoOut, summary="Atualizar promoção (GERENTE)",
            description="Pedidos já criados não mudam: guardam o desconto aplicado na compra.",
            responses=erros(401, 403, 404, 409, 422))
def atualizar(dados: PromocaoIn, request: Request, id: int = Path(gt=0),
              gerente: Usuario = Depends(apenas_gerente), db: Session = Depends(get_db)):
    promocao = _obter(db, id)
    antes = PromocaoOut.model_validate(promocao).model_dump(mode="json")
    for campo, valor in _validar(db, dados, exceto_id=id).items():
        setattr(promocao, campo, valor)
    auditoria.registrar(db, "PROMOCAO_ATUALIZADA", "promocao", id, gerente.id,
                        antes=antes, depois=dados.model_dump(mode="json"), request=request)
    db.commit()
    return _out(promocao)


@router.delete("/{id}", status_code=204, summary="Desativar promoção (GERENTE)",
               description="Desativação lógica: o histórico dos pedidos que usaram a promoção é preservado.",
               responses=erros(401, 403, 404))
def desativar(request: Request, id: int = Path(gt=0),
              gerente: Usuario = Depends(apenas_gerente), db: Session = Depends(get_db)):
    promocao = _obter(db, id)
    promocao.ativa = False
    auditoria.registrar(db, "PROMOCAO_DESATIVADA", "promocao", id, gerente.id, request=request)
    db.commit()
    return Response(status_code=204)
