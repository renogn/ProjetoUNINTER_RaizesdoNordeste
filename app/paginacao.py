import math
from dataclasses import dataclass

from fastapi import Query
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session


@dataclass
class Paginacao:
    page: int = Query(1, ge=1, description="Página (começa em 1)")
    limit: int = Query(10, ge=1, le=100, description="Itens por página (máximo 100)")

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


def paginar(db: Session, consulta: Select, pag: Paginacao) -> tuple[list, dict]:
    total = db.scalar(select(func.count()).select_from(consulta.order_by(None).subquery())) or 0
    itens = list(db.scalars(consulta.offset(pag.offset).limit(pag.limit)).unique())
    meta = {
        "page": pag.page,
        "limit": pag.limit,
        "total": total,
        "totalPages": math.ceil(total / pag.limit) if total else 0,
    }
    return itens, meta


def envelope(dados: list, meta: dict) -> dict:
    return {"data": dados, **meta}
