from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.enums import Perfil
from app.errors import nao_encontrado
from app.models import ItemCardapio, Usuario
from app.paginacao import Paginacao, envelope, paginar
from app.schemas import Pagina, ProdutoIn, ProdutoOut, erros
from app.security import exigir_perfis
from app.services import auditoria

router = APIRouter(prefix="/produtos", tags=["produtos"])

_ORDENACAO = {"nome": ItemCardapio.nome, "precoBase": ItemCardapio.preco_base, "id": ItemCardapio.id}


def _out(p: ItemCardapio) -> dict:
    return ProdutoOut.model_validate(p).model_dump(mode="json", by_alias=True)


def _obter(db: Session, id: int) -> ItemCardapio:
    produto = db.get(ItemCardapio, id)
    if produto is None:
        raise nao_encontrado("Produto")
    return produto


@router.post("", status_code=201, response_model=ProdutoOut, summary="Criar produto (GERENTE)",
             responses=erros(401, 403, 422))
def criar(dados: ProdutoIn, request: Request, response: Response,
          gerente: Usuario = Depends(exigir_perfis(Perfil.GERENTE)), db: Session = Depends(get_db)):
    produto = ItemCardapio(**dados.model_dump())
    db.add(produto)
    db.flush()
    auditoria.registrar(db, "PRODUTO_CRIADO", "produto", produto.id, gerente.id,
                        depois=dados.model_dump(mode="json"), request=request)
    db.commit()
    response.headers["Location"] = f"/produtos/{produto.id}"
    return _out(produto)


@router.get("", response_model=Pagina[ProdutoOut], summary="Listar produtos", responses=erros(400))
def listar(pag: Paginacao = Depends(), q: str | None = Query(None, max_length=100), ativo: bool = True,
           sort: str = Query("nome", pattern=r"^-?(nome|precoBase|id)$",
                             description="nome, precoBase ou id; prefixo '-' para decrescente"),
           db: Session = Depends(get_db)):
    coluna = _ORDENACAO[sort.lstrip("-")]
    consulta = select(ItemCardapio).where(ItemCardapio.ativo.is_(ativo)).order_by(
        coluna.desc() if sort.startswith("-") else coluna)
    if q:
        consulta = consulta.where(ItemCardapio.nome.ilike(f"%{q}%"))
    itens, meta = paginar(db, consulta, pag)
    return envelope([_out(p) for p in itens], meta)


@router.get("/{id}", response_model=ProdutoOut, summary="Consultar produto", responses=erros(400, 404))
def consultar(id: int = Path(gt=0), db: Session = Depends(get_db)):
    return _out(_obter(db, id))


@router.put("/{id}", response_model=ProdutoOut, summary="Atualizar produto (GERENTE)",
            responses=erros(401, 403, 404, 422))
def atualizar(dados: ProdutoIn, request: Request, id: int = Path(gt=0),
              gerente: Usuario = Depends(exigir_perfis(Perfil.GERENTE)), db: Session = Depends(get_db)):
    produto = _obter(db, id)
    antes = ProdutoOut.model_validate(produto).model_dump(mode="json")
    for campo, valor in dados.model_dump().items():
        setattr(produto, campo, valor)
    auditoria.registrar(db, "PRODUTO_ATUALIZADO", "produto", id, gerente.id,
                        antes=antes, depois=dados.model_dump(mode="json"), request=request)
    db.commit()
    return _out(produto)


@router.delete("/{id}", status_code=204, summary="Remover produto (desativação lógica, GERENTE)",
               responses=erros(401, 403, 404))
def remover(request: Request, id: int = Path(gt=0),
            gerente: Usuario = Depends(exigir_perfis(Perfil.GERENTE)), db: Session = Depends(get_db)):
    produto = _obter(db, id)
    produto.ativo = False
    auditoria.registrar(db, "PRODUTO_DESATIVADO", "produto", id, gerente.id, request=request)
    db.commit()
    return Response(status_code=204)
