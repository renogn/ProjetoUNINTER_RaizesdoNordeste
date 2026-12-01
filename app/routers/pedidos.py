from datetime import datetime

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.enums import CanalPedido, Perfil, StatusPedido
from app.errors import acesso_negado
from app.models import Pedido, Usuario
from app.paginacao import Paginacao, envelope, paginar
from app.schemas import (
    Pagina, PedidoDetalheOut, PedidoIn, PedidoListaOut, PedidoOut, StatusPedidoIn, StatusPedidoOut, erros,
)
from app.security import exigir_perfis, usuario_atual
from app.services import idempotencia, pedido_service

router = APIRouter(prefix="/pedidos", tags=["pedidos"])

_ORDENACAO = {"criadoEm": Pedido.criado_em, "total": Pedido.total, "id": Pedido.id}


@router.post(
    "",
    summary="Criar pedido e solicitar pagamento (MOCK)",
    description=(
        "Cria o pedido, reserva o estoque e chama o gateway mock. `canalPedido` é obrigatório "
        "(APP, TOTEM, BALCAO, PICKUP, WEB). Exige o cabeçalho `Idempotency-Key`.\n\n"
        "- **201**: pagamento aprovado, pedido EM_PREPARO\n"
        "- **202**: gateway sem resposta, pagamento PENDENTE\n"
        "- **402**: pagamento negado; o pedido existe e aceita nova tentativa em POST /pagamentos\n\n"
        "Use `simulacaoPagamento` (APROVAR, NEGAR, TIMEOUT) para provocar cada desfecho."
    ),
    status_code=201,
    response_model=PedidoOut,
    responses={202: {"model": PedidoOut, "description": "Pagamento pendente"},
               200: {"model": PedidoOut, "description": "Reenvio idempotente (resposta original)"},
               **erros(400, 401, 402, 403, 404, 409, 422)},
)
def criar(dados: PedidoIn, request: Request,
          idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
          usuario: Usuario = Depends(exigir_perfis(Perfil.CLIENTE, Perfil.ATENDENTE, Perfil.GERENTE)),
          db: Session = Depends(get_db)):
    chave = idempotencia.exigir_chave(idempotency_key)
    status_code, corpo = pedido_service.criar(db, dados, usuario, chave, request)
    if isinstance(corpo, JSONResponse):  # reenvio idempotente
        return corpo
    headers = {"Location": f"/pedidos/{corpo['id']}"} if status_code in (201, 202) else None
    return JSONResponse(corpo, status_code=status_code, headers=headers)


@router.get("", response_model=Pagina[PedidoListaOut], summary="Listar e filtrar pedidos (inclusive por canal)",
            responses=erros(400, 401))
def listar(pag: Paginacao = Depends(),
           canal_pedido: CanalPedido | None = Query(None, alias="canalPedido"),
           status: StatusPedido | None = None,
           unidade_id: int | None = Query(None, alias="unidadeId", description="Somente GERENTE"),
           cliente_id: int | None = Query(None, alias="clienteId"),
           data_inicio: datetime | None = Query(None, alias="dataInicio"),
           data_fim: datetime | None = Query(None, alias="dataFim"),
           sort: str = Query("-criadoEm", pattern=r"^-?(criadoEm|total|id)$"),
           usuario: Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    coluna = _ORDENACAO[sort.lstrip("-")]
    consulta = select(Pedido).order_by(coluna.desc() if sort.startswith("-") else coluna, Pedido.id.desc())

    perfil = usuario.perfil
    if perfil == Perfil.CLIENTE:
        consulta = consulta.where(Pedido.cliente_id == usuario.id)
    elif perfil in (Perfil.ATENDENTE, Perfil.COZINHA):
        if unidade_id is not None and unidade_id != usuario.unidade_id:
            raise acesso_negado("Você só pode consultar pedidos da própria unidade.")
        consulta = consulta.where(Pedido.unidade_id == usuario.unidade_id)
        if perfil == Perfil.COZINHA and status is None:
            status = StatusPedido.EM_PREPARO  # fila padrão da cozinha
    elif unidade_id is not None:
        consulta = consulta.where(Pedido.unidade_id == unidade_id)

    if canal_pedido is not None:
        consulta = consulta.where(Pedido.canal_pedido == canal_pedido.value)
    if status is not None:
        consulta = consulta.where(Pedido.status == status.value)
    if cliente_id is not None and perfil != Perfil.CLIENTE:
        consulta = consulta.where(Pedido.cliente_id == cliente_id)
    if data_inicio:
        consulta = consulta.where(Pedido.criado_em >= data_inicio.replace(tzinfo=None))
    if data_fim:
        consulta = consulta.where(Pedido.criado_em <= data_fim.replace(tzinfo=None))

    itens, meta = paginar(db, consulta, pag)
    return envelope([PedidoListaOut.model_validate(p).model_dump(mode="json", by_alias=True)
                     for p in itens], meta)


@router.get("/{id}", response_model=PedidoDetalheOut, summary="Consultar pedido (com histórico e pagamentos)",
            responses=erros(400, 401, 404))
def consultar(id: int = Path(gt=0), usuario: Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    return pedido_service.serializar_detalhe(pedido_service.obter(db, id, usuario))


@router.patch("/{id}/status", response_model=StatusPedidoOut, summary="Atualizar status do pedido",
              description=(
                  "Transições: EM_PREPARO→PRONTO (COZINHA, GERENTE); PRONTO→ENTREGUE (ATENDENTE, GERENTE); "
                  "AGUARDANDO_PAGAMENTO ou EM_PREPARO→CANCELADO (CLIENTE dono, ATENDENTE, GERENTE); "
                  "PRONTO→CANCELADO (GERENTE). `motivo` é obrigatório para CANCELADO."
              ),
              responses=erros(400, 401, 403, 404, 409, 422))
def atualizar_status(dados: StatusPedidoIn, request: Request, id: int = Path(gt=0),
                     usuario: Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    pedido = pedido_service.atualizar_status(db, id, dados.status, dados.motivo, usuario, request)
    return StatusPedidoOut(id=pedido.id, status=pedido.status, atualizado_em=pedido.atualizado_em
                           ).model_dump(mode="json", by_alias=True)
