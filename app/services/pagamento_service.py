import json
import logging
from dataclasses import asdict

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import agora
from app.enums import StatusPagamento as SP
from app.enums import StatusPedido
from app.errors import conflito
from app.models import Pagamento, Pedido
from app.services import auditoria, pedido_service
from app.services.gateway import GatewayIndisponivel, RequisicaoCobranca, RespostaGateway, obter_gateway

log = logging.getLogger("api.pagamentos")


def _referencia(pedido_id: int, tentativa: int) -> str:
    return f"PAG-{pedido_id}-T{tentativa}"


def _gravar_resposta(pag: Pagamento, resp: RespostaGateway | None, erro: str | None = None) -> None:
    corpo = asdict(resp) if resp else {"erro": erro}
    corpo.pop("bruto", None)
    pag.payload_resposta = json.dumps(corpo, ensure_ascii=False, default=str)


def validar_nova_tentativa(db: Session, pedido: Pedido) -> int:
    if pedido.status == StatusPedido.AGUARDANDO_PAGAMENTO.value and pedido.expira_em < agora():
        pedido_service.cancelar(db, pedido, "Prazo de pagamento expirado", None)
        db.commit()
    if pedido.status != StatusPedido.AGUARDANDO_PAGAMENTO.value:
        raise conflito("PEDIDO_NAO_AGUARDANDO_PAGAMENTO",
                       f"O pedido está {pedido.status} e não aceita pagamento.",
                       contexto={"pedidoStatus": pedido.status})
    if any(p.status == SP.PENDENTE.value for p in pedido.pagamentos):
        raise conflito("PAGAMENTO_PENDENTE_EXISTENTE",
                       "Já existe um pagamento pendente de confirmação para este pedido.")
    tentativas = len(pedido.pagamentos)
    if tentativas >= settings.PAGAMENTO_MAX_TENTATIVAS:
        raise conflito("TENTATIVAS_PAGAMENTO_ESGOTADAS",
                       f"Limite de {settings.PAGAMENTO_MAX_TENTATIVAS} tentativas atingido.")
    return tentativas + 1


def processar_tentativa(db: Session, pedido: Pedido, metodo: str, simulacao: str,
                        usuario_id: int | None, request: Request | None) -> Pagamento:
    tentativa = validar_nova_tentativa(db, pedido)
    pag = Pagamento(pedido=pedido, metodo=metodo, valor=pedido.total, status=SP.PENDENTE.value,
                    tentativa=tentativa, chave_idempotencia=_referencia(pedido.id, tentativa))
    db.add(pag)
    db.commit()

    requisicao = RequisicaoCobranca(referencia_cliente=pag.chave_idempotencia,
                                    valor=str(pag.valor), metodo=metodo, simulacao=simulacao)
    try:
        resposta = obter_gateway().cobrar(requisicao)
    except GatewayIndisponivel as exc:
        _gravar_resposta(pag, None, f"GATEWAY_INDISPONIVEL: {exc}")
        auditoria.registrar(db, "PAGAMENTO_PENDENTE", "pagamento", pag.id, usuario_id,
                            depois={"pedidoId": pedido.id, "tentativa": tentativa}, request=request)
        db.commit()  # commit 2: segue PENDENTE, pedido segue aguardando
        return pag

    aplicar_resultado(db, pag, resposta, usuario_id, request)
    db.commit()  # commit 2: resultado do pagamento + efeitos no pedido
    return pag


def aplicar_resultado(db: Session, pag: Pagamento, resp: RespostaGateway,
                      usuario_id: int | None, request: Request | None) -> None:
    if pag.status != SP.PENDENTE.value:
        return
    pedido = pag.pedido
    _gravar_resposta(pag, resp)
    pag.referencia_externa = resp.referencia or pag.referencia_externa
    pag.processado_em = agora()

    if resp.status == SP.APROVADO.value:
        pag.status = SP.APROVADO.value
        auditoria.registrar(db, "PAGAMENTO_APROVADO", "pagamento", pag.id, usuario_id,
                            depois={"pedidoId": pedido.id, "valor": str(pag.valor)}, request=request)
        if not pedido_service.confirmar_pagamento(db, pedido, request):
            if pedido.status == StatusPedido.CANCELADO.value:
                estornar(db, pag, request)
        return

    # NEGADO ou NAO_ENCONTRADO (o gateway nunca recebeu a cobrança)
    pag.status = SP.NEGADO.value
    pag.motivo = resp.motivo or resp.status
    auditoria.registrar(db, "PAGAMENTO_NEGADO", "pagamento", pag.id, usuario_id,
                        depois={"pedidoId": pedido.id, "motivo": pag.motivo}, request=request)
    if (pedido.status == StatusPedido.AGUARDANDO_PAGAMENTO.value
            and len(pedido.pagamentos) >= settings.PAGAMENTO_MAX_TENTATIVAS
            and all(p.status != SP.PENDENTE.value for p in pedido.pagamentos)):
        pedido_service.cancelar(db, pedido, "Tentativas de pagamento esgotadas", None, request)


def estornar(db: Session, pag: Pagamento, request: Request | None = None) -> None:
    try:
        resp = obter_gateway().estornar(pag.chave_idempotencia)
    except GatewayIndisponivel:
        log.error("estorno do pagamento %s não confirmado; ficará para tratamento manual", pag.id)
        auditoria.registrar(db, "ESTORNO_PENDENTE", "pagamento", pag.id, None, request=request)
        return
    if resp.status == SP.ESTORNADO.value:
        pag.status = SP.ESTORNADO.value
        pag.processado_em = agora()
        auditoria.registrar(db, "PAGAMENTO_ESTORNADO", "pagamento", pag.id, None, request=request)


def reconciliar(db: Session, pag: Pagamento, usuario_id: int | None = None,
                request: Request | None = None) -> Pagamento:
    if pag.status != SP.PENDENTE.value:
        return pag
    try:
        resposta = obter_gateway().consultar(pag.chave_idempotencia)
    except GatewayIndisponivel:
        return pag  # continua pendente; o job tenta de novo
    aplicar_resultado(db, pag, resposta, usuario_id, request)
    db.commit()
    return pag


def reconciliar_pendentes(db: Session) -> int:
    pendentes = list(db.scalars(select(Pagamento).where(Pagamento.status == SP.PENDENTE.value)))
    for pag in pendentes:
        reconciliar(db, pag)
    return len(pendentes)


def localizar_por_referencia(db: Session, referencia_externa: str | None,
                             referencia_cliente: str | None) -> Pagamento | None:
    if referencia_cliente:
        pag = db.scalar(select(Pagamento).where(Pagamento.chave_idempotencia == referencia_cliente))
        if pag:
            return pag
    if referencia_externa:
        return db.scalar(select(Pagamento).where(Pagamento.referencia_externa == referencia_externa))
    return None
