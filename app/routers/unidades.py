from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.enums import Perfil
from app.errors import nao_encontrado
from app.models import CardapioUnidade, ItemCardapio, Unidade, Usuario
from app.paginacao import Paginacao, envelope, paginar
from app.schemas import (
    CardapioOut, ItemCardapioOut, Pagina, ProdutoUnidadeIn, ProdutoUnidadeOut, UnidadeOut, erros,
)
from app.security import exigir_perfis
from app.services import auditoria, estoque_service

router = APIRouter(prefix="/unidades", tags=["unidades"])


def _unidade_out(u: Unidade) -> dict:
    return UnidadeOut.model_validate(u).model_dump(mode="json", by_alias=True)


@router.get("", response_model=Pagina[UnidadeOut], summary="Listar unidades", responses=erros(400))
def listar(pag: Paginacao = Depends(), ativa: bool = True, q: str | None = Query(None, max_length=100),
           db: Session = Depends(get_db)):
    consulta = select(Unidade).where(Unidade.ativa.is_(ativa)).order_by(Unidade.id)
    if q:
        consulta = consulta.where(Unidade.nome.ilike(f"%{q}%"))
    itens, meta = paginar(db, consulta, pag)
    return envelope([_unidade_out(u) for u in itens], meta)


@router.get("/{id}", response_model=UnidadeOut, summary="Consultar unidade", responses=erros(400, 404))
def consultar(id: int = Path(gt=0), db: Session = Depends(get_db)):
    unidade = db.get(Unidade, id)
    if unidade is None:
        raise nao_encontrado("Unidade")
    return _unidade_out(unidade)


@router.get("/{unidadeId}/cardapio", response_model=CardapioOut,
            summary="Consultar cardápio da unidade (com disponibilidade por estoque)", responses=erros(400, 404))
def cardapio(unidade_id: int = Path(alias="unidadeId", gt=0), pag: Paginacao = Depends(),
             q: str | None = Query(None, max_length=100),
             apenas_disponiveis: bool = Query(False, alias="apenasDisponiveis"),
             db: Session = Depends(get_db)):
    unidade = db.get(Unidade, unidade_id)
    if unidade is None or not unidade.ativa:
        raise nao_encontrado("Unidade")
    consulta = (select(CardapioUnidade).join(ItemCardapio)
                .where(CardapioUnidade.unidade_id == unidade_id, ItemCardapio.ativo.is_(True))
                .order_by(ItemCardapio.nome))
    if q:
        consulta = consulta.where(ItemCardapio.nome.ilike(f"%{q}%"))
    if apenas_disponiveis:
        # disponibilidade depende do estoque, então o filtro é feito após o cálculo
        todos = list(db.scalars(consulta))
        itens = [i for i in estoque_service.cardapio_com_disponibilidade(db, unidade_id, todos) if i["disponivel"]]
        total = len(itens)
        pagina = itens[pag.offset: pag.offset + pag.limit]
        meta = {"page": pag.page, "limit": pag.limit, "total": total,
                "totalPages": -(-total // pag.limit) if total else 0}
    else:
        entradas, meta = paginar(db, consulta, pag)
        pagina = estoque_service.cardapio_com_disponibilidade(db, unidade_id, entradas)
    dados = [ItemCardapioOut.model_validate(i).model_dump(mode="json", by_alias=True) for i in pagina]
    return {"unidadeId": unidade_id, **envelope(dados, meta)}


@router.put("/{unidadeId}/produtos/{produtoId}", response_model=ProdutoUnidadeOut,
            summary="Configurar preço e disponibilidade do produto na unidade (GERENTE)",
            responses={201: {"model": ProdutoUnidadeOut, "description": "Vinculado pela primeira vez"},
                       **erros(401, 403, 404, 422)})
def configurar_produto(dados: ProdutoUnidadeIn, request: Request,
                       unidade_id: int = Path(alias="unidadeId", gt=0),
                       produto_id: int = Path(alias="produtoId", gt=0),
                       gerente: Usuario = Depends(exigir_perfis(Perfil.GERENTE)),
                       db: Session = Depends(get_db)):
    if db.get(Unidade, unidade_id) is None:
        raise nao_encontrado("Unidade")
    if db.get(ItemCardapio, produto_id) is None:
        raise nao_encontrado("Produto")
    entrada = db.get(CardapioUnidade, (unidade_id, produto_id))
    criado = entrada is None
    antes = None if criado else {"preco": str(entrada.preco), "disponivel": entrada.disponivel}
    if criado:
        entrada = CardapioUnidade(unidade_id=unidade_id, item_id=produto_id)
        db.add(entrada)
    entrada.preco = dados.preco
    entrada.disponivel = dados.disponivel
    auditoria.registrar(db, "CARDAPIO_UNIDADE_ALTERADO", "cardapio_unidade", f"{unidade_id}:{produto_id}",
                        gerente.id, antes=antes, depois={"preco": str(dados.preco), "disponivel": dados.disponivel},
                        request=request)
    db.commit()
    corpo = ProdutoUnidadeOut(unidade_id=unidade_id, produto_id=produto_id, preco=entrada.preco,
                              disponivel=entrada.disponivel).model_dump(mode="json", by_alias=True)
    return JSONResponse(corpo, status_code=201 if criado else 200)
