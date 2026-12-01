from decimal import ROUND_DOWN, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.enums import TipoMovimentoPontos as TP
from app.errors import conflito
from app.models import ConsentimentoLGPD, ContaFidelidade, MovimentoPontos, Pedido

FINALIDADE = "FIDELIDADE"


def consentimento_vigente(db: Session, usuario_id: int) -> ConsentimentoLGPD | None:
    ultimo = db.scalar(
        select(ConsentimentoLGPD)
        .where(ConsentimentoLGPD.usuario_id == usuario_id, ConsentimentoLGPD.finalidade == FINALIDADE)
        .order_by(ConsentimentoLGPD.id.desc())
    )
    return ultimo if ultimo and ultimo.concedido else None


def conta(db: Session, usuario_id: int) -> ContaFidelidade | None:
    return db.scalar(select(ContaFidelidade).where(ContaFidelidade.usuario_id == usuario_id))


def exigir_conta_ativa(db: Session, usuario_id: int) -> ContaFidelidade:
    c = conta(db, usuario_id)
    if c is None or consentimento_vigente(db, usuario_id) is None:
        raise conflito("CONSENTIMENTO_AUSENTE",
                       "É necessário aceitar o programa de fidelidade para usar pontos.")
    return c


def registrar_consentimento(db: Session, usuario_id: int, aceito: bool, versao: str):
    registro = ConsentimentoLGPD(usuario_id=usuario_id, finalidade=FINALIDADE,
                                 versao_termo=versao, concedido=aceito)
    db.add(registro)
    c = conta(db, usuario_id)
    if aceito and c is None:
        c = ContaFidelidade(usuario_id=usuario_id, saldo_pontos=0)
        db.add(c)
    db.flush()
    return registro, c


def valor_em_reais(pontos: int) -> Decimal:
    blocos = pontos // settings.PONTOS_BLOCO_RESGATE
    return Decimal(blocos * settings.REAIS_POR_BLOCO).quantize(Decimal("0.01"))


def debitar(db: Session, c: ContaFidelidade, pontos: int, pedido_id: int) -> None:
    if pontos > c.saldo_pontos:
        raise conflito("SALDO_PONTOS_INSUFICIENTE", "Saldo de pontos insuficiente.",
                       contexto={"saldoPontos": c.saldo_pontos, "solicitado": pontos})
    c.saldo_pontos -= pontos
    db.add(MovimentoPontos(conta_id=c.id, pedido_id=pedido_id, tipo=TP.RESGATE.value, pontos=-pontos))


def estornar_resgate(db: Session, pedido: Pedido) -> None:
    if not pedido.cliente_id or not pedido.pontos_resgatados:
        return
    c = conta(db, pedido.cliente_id)
    if c is None:
        return
    ja_estornado = db.scalar(select(MovimentoPontos.id).where(
        MovimentoPontos.pedido_id == pedido.id, MovimentoPontos.tipo == TP.ESTORNO.value))
    if ja_estornado:
        return
    c.saldo_pontos += pedido.pontos_resgatados
    db.add(MovimentoPontos(conta_id=c.id, pedido_id=pedido.id, tipo=TP.ESTORNO.value,
                           pontos=pedido.pontos_resgatados))


def creditar_entrega(db: Session, pedido: Pedido) -> int:
    if not pedido.cliente_id:
        return 0
    c = conta(db, pedido.cliente_id)
    if c is None or consentimento_vigente(db, pedido.cliente_id) is None:
        return 0
    pontos = int((Decimal(pedido.total) * settings.PONTOS_POR_REAL).to_integral_value(rounding=ROUND_DOWN))
    if pontos <= 0:
        return 0
    c.saldo_pontos += pontos
    db.add(MovimentoPontos(conta_id=c.id, pedido_id=pedido.id, tipo=TP.ACUMULO.value, pontos=pontos))
    return pontos
