import uuid
from datetime import timedelta
from decimal import Decimal

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import agora
from app.enums import CanalPedido, Perfil, StatusPagamento, StatusPedido
from app.errors import AppError, acesso_negado, conflito, montar_erro, nao_encontrado, validacao
from app.models import CardapioUnidade, HistoricoStatusPedido, ItemCardapio, ItemPedido, Pedido, Unidade, Usuario
from app.schemas import PagamentoResumo, PedidoDetalheOut, PedidoIn, PedidoOut
from app.services import auditoria, estoque_service, fidelidade_service, idempotencia, promocao_service
from app.services.promocao_service import LinhaPreco

S = StatusPedido
SISTEMA = "SISTEMA"

# Máquina de estados: {de: {para: perfis autorizados}}
TRANSICOES: dict[S, dict[S, set]] = {
    S.AGUARDANDO_PAGAMENTO: {
        S.EM_PREPARO: {SISTEMA},
        S.CANCELADO: {Perfil.CLIENTE, Perfil.ATENDENTE, Perfil.GERENTE, SISTEMA},
    },
    S.EM_PREPARO: {
        S.PRONTO: {Perfil.COZINHA, Perfil.GERENTE},
        S.CANCELADO: {Perfil.CLIENTE, Perfil.ATENDENTE, Perfil.GERENTE},
    },
    S.PRONTO: {
        S.ENTREGUE: {Perfil.ATENDENTE, Perfil.GERENTE},
        S.CANCELADO: {Perfil.GERENTE},
    },
    S.ENTREGUE: {},
    S.CANCELADO: {},
}

# Canais que cada perfil pode usar ao criar pedido
CANAIS_POR_PERFIL: dict[Perfil, set[CanalPedido]] = {
    Perfil.CLIENTE: {CanalPedido.APP, CanalPedido.WEB, CanalPedido.PICKUP},
    Perfil.ATENDENTE: {CanalPedido.BALCAO, CanalPedido.TOTEM, CanalPedido.PICKUP},
    Perfil.GERENTE: set(CanalPedido),
}


# ---------------------------------------------------------------- serialização

def resumo_pagamento(pag) -> dict | None:
    if pag is None:
        return None
    return PagamentoResumo(
        id=pag.id, status=pag.status, forma_pagamento=pag.metodo, valor=pag.valor,
        tentativa=pag.tentativa, referencia_externa=pag.referencia_externa,
        motivo=pag.motivo, processado_em=pag.processado_em,
    ).model_dump(mode="json", by_alias=True)


def _dados_pedido(pedido: Pedido) -> dict:
    return dict(
        id=pedido.id, codigo=pedido.codigo, canal_pedido=pedido.canal_pedido, status=pedido.status,
        unidade_id=pedido.unidade_id, cliente_id=pedido.cliente_id, atendente_id=pedido.atendente_id,
        itens=[dict(produto_id=i.item_id, nome=i.item.nome, quantidade=i.quantidade,
                    preco_unitario=i.preco_unitario, desconto=i.desconto, subtotal=i.subtotal,
                    promocao_id=i.promocao_id) for i in pedido.itens],
        subtotal=pedido.subtotal, desconto=pedido.desconto, pontos_resgatados=pedido.pontos_resgatados,
        desconto_pontos=pedido.desconto_pontos, total=pedido.total,
        expira_em=pedido.expira_em if pedido.status == S.AGUARDANDO_PAGAMENTO.value else None,
        motivo_cancelamento=pedido.motivo_cancelamento, criado_em=pedido.criado_em,
    )


def serializar(pedido: Pedido, pagamento=None) -> dict:
    dados = _dados_pedido(pedido)
    dados["pagamento"] = resumo_pagamento(pagamento) if pagamento else (
        resumo_pagamento(pedido.pagamentos[-1]) if pedido.pagamentos else None)
    return PedidoOut.model_validate(dados).model_dump(mode="json", by_alias=True)


def serializar_detalhe(pedido: Pedido) -> dict:
    dados = _dados_pedido(pedido)
    dados["pagamento"] = resumo_pagamento(pedido.pagamentos[-1]) if pedido.pagamentos else None
    dados["historico_status"] = [
        dict(de=h.status_anterior, para=h.status_novo, usuario_id=h.usuario_id, em=h.criado_em)
        for h in pedido.historico
    ]
    dados["pagamentos"] = [resumo_pagamento(p) for p in pedido.pagamentos]
    return PedidoDetalheOut.model_validate(dados).model_dump(mode="json", by_alias=True)


# ---------------------------------------------------------------- acesso

def verificar_escopo(pedido: Pedido, usuario: Usuario) -> None:
    perfil = usuario.perfil
    if perfil == Perfil.GERENTE:
        return
    if perfil == Perfil.CLIENTE and pedido.cliente_id == usuario.id:
        return
    if perfil in (Perfil.ATENDENTE, Perfil.COZINHA) and pedido.unidade_id == usuario.unidade_id:
        return
    raise nao_encontrado("Pedido")


def obter(db: Session, pedido_id: int, usuario: Usuario) -> Pedido:
    pedido = db.get(Pedido, pedido_id)
    if pedido is None:
        raise nao_encontrado("Pedido")
    verificar_escopo(pedido, usuario)
    return pedido


def registrar_status(db: Session, pedido: Pedido, novo: S, usuario_id: int | None) -> None:
    anterior = pedido.status
    pedido.status = novo.value
    pedido.atualizado_em = agora()
    db.add(HistoricoStatusPedido(pedido_id=pedido.id, usuario_id=usuario_id,
                                 status_anterior=anterior, status_novo=novo.value))


# ---------------------------------------------------------------- criação

def _resolver_contexto(db: Session, dados: PedidoIn, usuario: Usuario) -> tuple[int, int | None, int | None]:
    perfil = usuario.perfil
    if perfil not in CANAIS_POR_PERFIL:
        raise acesso_negado("Seu perfil não pode criar pedidos.")
    if dados.canal_pedido not in CANAIS_POR_PERFIL[perfil]:
        permitidos = ", ".join(sorted(c.value for c in CANAIS_POR_PERFIL[perfil]))
        raise AppError(403, "CANAL_NAO_PERMITIDO",
                       f"O canal {dados.canal_pedido.value} não é permitido para o perfil {perfil.value}. "
                       f"Canais permitidos: {permitidos}.")

    if perfil == Perfil.CLIENTE:
        if dados.cliente_id is not None and dados.cliente_id != usuario.id:
            raise acesso_negado("Um cliente só pode criar pedidos para si mesmo.")
        if dados.unidade_id is None:
            raise validacao("unidadeId", "Campo obrigatório para pedidos de cliente.")
        return dados.unidade_id, usuario.id, None

    unidade_id = dados.unidade_id
    if perfil == Perfil.ATENDENTE:
        if unidade_id is not None and unidade_id != usuario.unidade_id:
            raise acesso_negado("O atendente só pode criar pedidos na própria unidade.")
        unidade_id = usuario.unidade_id
    if unidade_id is None:
        raise validacao("unidadeId", "Campo obrigatório.")

    cliente_id = dados.cliente_id
    if cliente_id is not None:
        cliente = db.get(Usuario, cliente_id)
        if cliente is None or not cliente.ativo or cliente.perfil != Perfil.CLIENTE:
            raise nao_encontrado("Cliente")
    return unidade_id, cliente_id, usuario.id


def _montar_linhas(db: Session, unidade_id: int, dados: PedidoIn) -> list[LinhaPreco]:
    quantidades: dict[int, int] = {}
    for item in dados.itens:  # itens repetidos são somados
        quantidades[item.produto_id] = quantidades.get(item.produto_id, 0) + item.quantidade

    linhas, indisponiveis = [], []
    for indice, (produto_id, qtd) in enumerate(quantidades.items()):
        if db.get(ItemCardapio, produto_id) is None:
            raise AppError(404, "RECURSO_NAO_ENCONTRADO", f"Produto {produto_id} não encontrado.",
                           [{"campo": f"itens[{indice}].produtoId", "mensagem": "Produto inexistente."}])
        entrada = db.get(CardapioUnidade, (unidade_id, produto_id))
        if entrada is None or not entrada.disponivel or not entrada.item.ativo:
            indisponiveis.append({"campo": f"itens[{indice}].produtoId",
                                  "mensagem": f"Produto {produto_id} indisponível na unidade {unidade_id}."})
            continue
        linhas.append(LinhaPreco(produto_id=produto_id, quantidade=qtd,
                                 preco_unitario=Decimal(entrada.preco).quantize(Decimal("0.01"))))
    if indisponiveis:
        raise conflito("ITEM_INDISPONIVEL", "Um ou mais produtos não estão disponíveis na unidade.",
                       detalhes=indisponiveis)
    return linhas


def criar(db: Session, dados: PedidoIn, usuario: Usuario, chave: str, request: Request) -> tuple[int, dict]:
    from app.services import pagamento_service  # import tardio evita ciclo

    escopo = f"POST /pedidos:usuario={usuario.id}"
    hash_atual = idempotencia.hash_payload(dados.model_dump(mode="json"))
    reenvio = idempotencia.verificar(db, chave, escopo, hash_atual)
    if reenvio is not None:
        return reenvio.status_code, reenvio

    unidade_id, cliente_id, atendente_id = _resolver_contexto(db, dados, usuario)
    unidade = db.get(Unidade, unidade_id)
    if unidade is None or not unidade.ativa:
        raise nao_encontrado("Unidade")

    linhas = _montar_linhas(db, unidade_id, dados)

    # Estoque: checagem prévia para mensagem detalhada; a reserva atômica abaixo garante a regra
    fichas = estoque_service.necessidade_por_item(db, [l.produto_id for l in linhas])
    necessidades = estoque_service.necessidade_total(fichas, {l.produto_id: l.quantidade for l in linhas})
    em_falta = estoque_service.insumos_em_falta(db, unidade_id, necessidades)
    if em_falta:
        detalhes = [
            {"campo": f"itens[{i}].produtoId",
             "mensagem": f"Produto {l.produto_id} indisponível na unidade {unidade_id} para a quantidade solicitada."}
            for i, l in enumerate(linhas) if em_falta & set(fichas.get(l.produto_id, {}))
        ]
        raise conflito("ESTOQUE_INSUFICIENTE", "Estoque insuficiente para um ou mais itens.", detalhes)

    promocao_service.aplicar(db, unidade_id, dados.canal_pedido.value, linhas, dados.codigo_promocao)
    subtotal = sum((l.bruto for l in linhas), Decimal("0.00"))
    desconto = sum((l.desconto for l in linhas), Decimal("0.00"))

    pontos = dados.pontos_para_resgate or 0
    desconto_pontos = Decimal("0.00")
    conta = None
    if pontos:
        if cliente_id is None:
            raise validacao("pontosParaResgate", "Resgate de pontos exige um cliente identificado.")
        conta = fidelidade_service.exigir_conta_ativa(db, cliente_id)
        desconto_pontos = fidelidade_service.valor_em_reais(pontos)
        if desconto_pontos > subtotal - desconto:
            raise validacao("pontosParaResgate", "O desconto dos pontos não pode exceder o total do pedido.")
    total = subtotal - desconto - desconto_pontos

    pedido = Pedido(
        codigo=f"TMP-{uuid.uuid4().hex}", unidade_id=unidade_id, cliente_id=cliente_id,
        atendente_id=atendente_id, canal_pedido=dados.canal_pedido.value,
        status=S.AGUARDANDO_PAGAMENTO.value, forma_pagamento=dados.forma_pagamento.value,
        subtotal=subtotal, desconto=desconto, pontos_resgatados=pontos, desconto_pontos=desconto_pontos,
        total=total, chave_idempotencia=chave,
        expira_em=agora() + timedelta(minutes=settings.PEDIDO_EXPIRACAO_MINUTOS),
        itens=[ItemPedido(item_id=l.produto_id, promocao_id=l.promocao_id, quantidade=l.quantidade,
                          preco_unitario=l.preco_unitario, desconto=l.desconto, subtotal=l.subtotal)
               for l in linhas],
    )
    db.add(pedido)
    db.flush()
    pedido.codigo = f"PED-{pedido.criado_em:%Y%m%d}-{pedido.id:06d}"

    if not estoque_service.reservar(db, unidade_id, necessidades, pedido.id, usuario.id):
        db.rollback()
        raise conflito("ESTOQUE_INSUFICIENTE", "Estoque insuficiente para um ou mais itens.")
    if conta is not None:
        fidelidade_service.debitar(db, conta, pontos, pedido.id)

    db.add(HistoricoStatusPedido(pedido_id=pedido.id, usuario_id=usuario.id,
                                 status_anterior=None, status_novo=S.AGUARDANDO_PAGAMENTO.value))
    auditoria.registrar(db, "PEDIDO_CRIADO", "pedido", pedido.id, usuario.id,
                        depois={"canalPedido": pedido.canal_pedido, "total": str(total),
                                "unidadeId": unidade_id}, request=request)
    registro_idem = idempotencia.reservar(db, chave, escopo, hash_atual)
    try:
        db.commit()  # commit 1: pedido + reserva de estoque + chave de idempotência
    except IntegrityError:
        db.rollback()
        raise AppError(409, "REQUISICAO_EM_PROCESSAMENTO",
                       "Uma requisição com esta Idempotency-Key já está em processamento.")

    pagamento = pagamento_service.processar_tentativa(
        db, pedido, dados.forma_pagamento.value, dados.simulacao_pagamento.value, usuario.id, request)

    status_code, corpo = resposta_pagamento(db, pedido, pagamento, request)
    idempotencia.concluir(registro_idem, status_code, corpo)
    db.commit()
    return status_code, corpo


def resposta_pagamento(db: Session, pedido: Pedido, pagamento, request: Request) -> tuple[int, dict]:
    db.refresh(pedido)
    if pagamento.status == StatusPagamento.APROVADO.value:
        return 201, serializar(pedido, pagamento)
    if pagamento.status == StatusPagamento.PENDENTE.value:
        return 202, serializar(pedido, pagamento)
    restantes = max(settings.PAGAMENTO_MAX_TENTATIVAS - pagamento.tentativa, 0)
    if pedido.status == S.CANCELADO.value:
        restantes = 0
    return 402, montar_erro(
        request, 402, "PAGAMENTO_NEGADO", "O pagamento foi negado pelo gateway.",
        contexto={"pedidoId": pedido.id, "pedidoStatus": pedido.status, "pagamentoId": pagamento.id,
                  "tentativa": pagamento.tentativa, "tentativasRestantes": restantes,
                  "motivo": pagamento.motivo},
    )


# ---------------------------------------------------------------- transições

def confirmar_pagamento(db: Session, pedido: Pedido, request: Request | None = None) -> bool:
    if pedido.status != S.AGUARDANDO_PAGAMENTO.value:
        return False
    estoque_service.confirmar_baixa(db, pedido)
    registrar_status(db, pedido, S.EM_PREPARO, None)
    auditoria.registrar(db, "PEDIDO_PAGO", "pedido", pedido.id, None,
                        antes={"status": S.AGUARDANDO_PAGAMENTO.value},
                        depois={"status": S.EM_PREPARO.value}, request=request)
    return True


def cancelar(db: Session, pedido: Pedido, motivo: str, usuario_id: int | None,
             request: Request | None = None) -> None:
    from app.services import pagamento_service

    if pedido.status == S.CANCELADO.value:
        return
    anterior = pedido.status
    estoque_service.liberar(db, pedido, usuario_id)
    fidelidade_service.estornar_resgate(db, pedido)
    for pag in pedido.pagamentos:
        if pag.status == StatusPagamento.APROVADO.value:
            pagamento_service.estornar(db, pag, request)
    pedido.motivo_cancelamento = motivo
    registrar_status(db, pedido, S.CANCELADO, usuario_id)
    auditoria.registrar(db, "PEDIDO_CANCELADO", "pedido", pedido.id, usuario_id,
                        antes={"status": anterior}, depois={"status": S.CANCELADO.value, "motivo": motivo},
                        request=request)


def atualizar_status(db: Session, pedido_id: int, novo: S, motivo: str | None,
                     usuario: Usuario, request: Request) -> Pedido:
    pedido = obter(db, pedido_id, usuario)
    atual = S(pedido.status)
    permitidas = TRANSICOES[atual]
    if novo not in permitidas:
        do_perfil = [s.value for s, perfis in permitidas.items() if usuario.perfil in perfis]
        raise conflito(
            "TRANSICAO_STATUS_INVALIDA",
            f"Não é possível alterar o pedido de {atual.value} para {novo.value}.",
            contexto={"statusAtual": atual.value, "statusSolicitado": novo.value,
                      "transicoesPermitidas": do_perfil},
        )
    if usuario.perfil not in permitidas[novo]:
        raise acesso_negado(f"O perfil {usuario.perfil.value} não pode mover o pedido para {novo.value}.")

    if novo == S.CANCELADO:
        if not motivo:
            raise validacao("motivo", "Campo obrigatório para cancelamento.")
        cancelar(db, pedido, motivo, usuario.id, request)
    else:
        registrar_status(db, pedido, novo, usuario.id)
        if novo == S.ENTREGUE:
            fidelidade_service.creditar_entrega(db, pedido)
        auditoria.registrar(db, "PEDIDO_STATUS_ALTERADO", "pedido", pedido.id, usuario.id,
                            antes={"status": atual.value}, depois={"status": novo.value}, request=request)
    db.commit()
    return pedido


def expirar_vencidos(db: Session) -> int:
    vencidos = list(db.scalars(select(Pedido).where(
        Pedido.status == S.AGUARDANDO_PAGAMENTO.value, Pedido.expira_em < agora())))
    for pedido in vencidos:
        cancelar(db, pedido, "Prazo de pagamento expirado", None)
    db.commit()
    return len(vencidos)
