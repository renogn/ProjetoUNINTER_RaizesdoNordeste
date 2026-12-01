import hashlib
import hmac
import json
import time
from datetime import datetime

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.enums import Perfil, StatusPagamento
from app.errors import AppError, nao_encontrado
from app.models import Pagamento, Pedido, Usuario
from app.paginacao import Paginacao, envelope, paginar
from app.schemas import Pagina, PagamentoIn, PagamentoOut, WebhookIn, WebhookOut, erros
from app.security import exigir_perfis, usuario_atual
from app.services import auditoria, idempotencia, pagamento_service, pedido_service
from app.services.gateway import RespostaGateway

router = APIRouter(prefix="/pagamentos", tags=["pagamentos"])


def _out(pag: Pagamento, usuario: Usuario | None = None, com_pedido: bool = False) -> dict:
    resposta_gateway = None
    if usuario is not None and usuario.perfil == Perfil.GERENTE and pag.payload_resposta:
        resposta_gateway = json.loads(pag.payload_resposta)
    return PagamentoOut(
        id=pag.id, pedido_id=pag.pedido_id, status=pag.status, forma_pagamento=pag.metodo, valor=pag.valor,
        tentativa=pag.tentativa, referencia_externa=pag.referencia_externa, motivo=pag.motivo,
        processado_em=pag.processado_em,
        pedido={"id": pag.pedido.id, "status": pag.pedido.status} if com_pedido else None,
        resposta_gateway=resposta_gateway,
    ).model_dump(mode="json", by_alias=True, exclude_none=True)


def _no_escopo(pag: Pagamento, usuario: Usuario) -> None:
    pedido_service.verificar_escopo(pag.pedido, usuario)  # 404 fora do escopo


@router.post("", status_code=201, response_model=PagamentoOut,
             summary="Solicitar pagamento (nova tentativa após negativa)",
             description="O primeiro pagamento é feito por POST /pedidos. Exige `Idempotency-Key`.",
             responses={202: {"model": PagamentoOut, "description": "Pagamento pendente"},
                        **erros(400, 401, 402, 403, 404, 409, 422)})
def solicitar(dados: PagamentoIn, request: Request,
              idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
              usuario: Usuario = Depends(exigir_perfis(Perfil.CLIENTE, Perfil.ATENDENTE, Perfil.GERENTE)),
              db: Session = Depends(get_db)):
    chave = idempotencia.exigir_chave(idempotency_key)
    escopo = f"POST /pagamentos:usuario={usuario.id}"
    hash_atual = idempotencia.hash_payload(dados.model_dump(mode="json"))
    reenvio = idempotencia.verificar(db, chave, escopo, hash_atual)
    if reenvio is not None:
        return reenvio

    pedido = pedido_service.obter(db, dados.pedido_id, usuario)
    pagamento_service.validar_nova_tentativa(db, pedido)  # valida antes de reservar a chave
    registro = idempotencia.reservar(db, chave, escopo, hash_atual)
    db.commit()

    pag = pagamento_service.processar_tentativa(db, pedido, dados.forma_pagamento.value,
                                                dados.simulacao_pagamento.value, usuario.id, request)
    if pag.status == StatusPagamento.NEGADO.value:
        status_code, corpo = pedido_service.resposta_pagamento(db, pedido, pag, request)
    else:
        db.refresh(pedido)
        status_code = 201 if pag.status == StatusPagamento.APROVADO.value else 202
        corpo = _out(pag, com_pedido=True)
    idempotencia.concluir(registro, status_code, corpo)
    db.commit()
    return JSONResponse(corpo, status_code=status_code)


@router.get("", response_model=Pagina[PagamentoOut], summary="Listar pagamentos", responses=erros(400, 401))
def listar(pag: Paginacao = Depends(), pedido_id: int | None = Query(None, alias="pedidoId"),
           status: StatusPagamento | None = None,
           data_inicio: datetime | None = Query(None, alias="dataInicio"),
           data_fim: datetime | None = Query(None, alias="dataFim"),
           usuario: Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    consulta = select(Pagamento).join(Pedido).order_by(Pagamento.id.desc())
    if usuario.perfil == Perfil.CLIENTE:
        consulta = consulta.where(Pedido.cliente_id == usuario.id)
    elif usuario.perfil in (Perfil.ATENDENTE, Perfil.COZINHA):
        consulta = consulta.where(Pedido.unidade_id == usuario.unidade_id)
    if pedido_id is not None:
        consulta = consulta.where(Pagamento.pedido_id == pedido_id)
    if status is not None:
        consulta = consulta.where(Pagamento.status == status.value)
    if data_inicio:
        consulta = consulta.where(Pagamento.criado_em >= data_inicio.replace(tzinfo=None))
    if data_fim:
        consulta = consulta.where(Pagamento.criado_em <= data_fim.replace(tzinfo=None))
    itens, meta = paginar(db, consulta, pag)
    return envelope([_out(p) for p in itens], meta)


@router.get("/{id}", response_model=PagamentoOut, summary="Consultar pagamento", responses=erros(400, 401, 404))
def consultar(id: int = Path(gt=0), usuario: Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    pag = db.get(Pagamento, id)
    if pag is None:
        raise nao_encontrado("Pagamento")
    _no_escopo(pag, usuario)
    return _out(pag, usuario, com_pedido=True)


@router.post("/webhook", response_model=WebhookOut, summary="Confirmação assíncrona do gateway (HMAC)",
             description=(
                 "Chamado pelo gateway, sem JWT. Cabeçalhos: `X-Timestamp` (epoch em segundos) e "
                 "`X-Signature` = HMAC-SHA256 hex de `\"{timestamp}.{corpo bruto}\"` com WEBHOOK_SECRET."
             ),
             responses=erros(401, 404, 422))
async def webhook(request: Request, x_signature: str | None = Header(None, alias="X-Signature"),
                  x_timestamp: str | None = Header(None, alias="X-Timestamp"),
                  db: Session = Depends(get_db)):
    corpo_bruto = await request.body()
    if not x_signature or not x_timestamp or not x_timestamp.isdigit():
        raise AppError(401, "NAO_AUTENTICADO", "Assinatura do webhook ausente.")
    if abs(time.time() - int(x_timestamp)) > settings.WEBHOOK_TOLERANCIA_SEGUNDOS:
        raise AppError(401, "NAO_AUTENTICADO", "Timestamp do webhook fora da janela permitida.")
    esperado = hmac.new(settings.WEBHOOK_SECRET.encode(), f"{x_timestamp}.".encode() + corpo_bruto,
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(esperado, x_signature):
        raise AppError(401, "NAO_AUTENTICADO", "Assinatura do webhook inválida.")

    try:
        dados = WebhookIn.model_validate_json(corpo_bruto)
    except ValidationError as exc:
        detalhes = [{"campo": ".".join(str(p) for p in e["loc"]), "mensagem": e["msg"]} for e in exc.errors()]
        raise AppError(422, "VALIDACAO_INVALIDA", "Um ou mais campos são inválidos.", detalhes)

    pag = pagamento_service.localizar_por_referencia(db, dados.referencia_externa, dados.referencia_cliente)
    if pag is None:
        raise nao_encontrado("Pagamento")
    resposta = RespostaGateway(referencia=dados.referencia_externa, status=dados.status.value,
                               motivo=dados.motivo, bruto=dados.model_dump(mode="json"))
    auditoria.registrar(db, "WEBHOOK_RECEBIDO", "pagamento", pag.id, None,
                        depois={"status": dados.status.value}, request=request)
    pagamento_service.aplicar_resultado(db, pag, resposta, None, request)  # idempotente
    db.commit()
    return {"recebido": True, "pagamentoId": pag.id, "status": pag.status}


@router.post("/{id}/reconciliar", response_model=PagamentoOut,
             summary="Forçar reconciliação com o gateway (GERENTE)", responses=erros(400, 401, 403, 404))
def reconciliar(request: Request, id: int = Path(gt=0),
                gerente: Usuario = Depends(exigir_perfis(Perfil.GERENTE)), db: Session = Depends(get_db)):
    pag = db.get(Pagamento, id)
    if pag is None:
        raise nao_encontrado("Pagamento")
    pagamento_service.reconciliar(db, pag, gerente.id, request)
    db.refresh(pag)
    return _out(pag, gerente, com_pedido=True)
