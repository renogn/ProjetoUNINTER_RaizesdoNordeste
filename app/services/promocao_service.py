from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.database import agora
from app.enums import TipoPromocao
from app.errors import conflito
from app.models import Promocao

CENTAVO = Decimal("0.01")


@dataclass
class LinhaPreco:
    produto_id: int
    quantidade: int
    preco_unitario: Decimal
    desconto: Decimal = Decimal("0.00")
    promocao_id: int | None = None

    @property
    def bruto(self) -> Decimal:
        return (self.preco_unitario * self.quantidade).quantize(CENTAVO)

    @property
    def subtotal(self) -> Decimal:
        return self.bruto - self.desconto


def _desconto(promo: Promocao, linha: LinhaPreco) -> Decimal:
    if promo.tipo == TipoPromocao.PERCENTUAL.value:
        valor = linha.bruto * Decimal(promo.valor) / Decimal(100)
    else:
        valor = Decimal(promo.valor) * linha.quantidade
    return min(valor, linha.bruto).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def aplicar(db: Session, unidade_id: int, canal: str, linhas: list[LinhaPreco],
            codigo: str | None) -> None:
    hoje = agora().date()
    candidatas = list(db.scalars(select(Promocao).where(
        Promocao.ativa.is_(True),
        Promocao.inicio <= hoje, Promocao.fim >= hoje,
        or_(Promocao.unidade_id.is_(None), Promocao.unidade_id == unidade_id),
        or_(Promocao.canal.is_(None), Promocao.canal == canal),
        or_(Promocao.codigo.is_(None), Promocao.codigo == (codigo or "")),
    )))
    if codigo and not any(p.codigo == codigo for p in candidatas):
        raise conflito("PROMOCAO_INVALIDA", "Código de promoção inválido, expirado ou não aplicável.")

    for linha in linhas:
        elegiveis = [p for p in candidatas if p.produto_id in (None, linha.produto_id)]
        if not elegiveis:
            continue
        melhor = max(elegiveis, key=lambda p: (p.prioridade, _desconto(p, linha)))
        linha.desconto = _desconto(melhor, linha)
        linha.promocao_id = melhor.id
