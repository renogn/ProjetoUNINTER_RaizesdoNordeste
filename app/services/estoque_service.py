from collections import defaultdict
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.enums import TipoMovimentoEstoque as TM
from app.errors import conflito, nao_encontrado
from app.models import (
    CardapioUnidade, EstoqueUnidade, FichaTecnica, Insumo, ItemCardapio, MovimentoEstoque,
    Pedido, Unidade,
)


def necessidade_por_item(db: Session, item_ids: list[int]) -> dict[int, dict[int, Decimal]]:
    fichas = db.scalars(select(FichaTecnica).where(FichaTecnica.item_id.in_(item_ids)))
    resultado: dict[int, dict[int, Decimal]] = defaultdict(dict)
    for ficha in fichas:
        resultado[ficha.item_id][ficha.insumo_id] = Decimal(ficha.quantidade)
    return resultado


def necessidade_total(fichas: dict[int, dict[int, Decimal]], itens: dict[int, int]) -> dict[int, Decimal]:
    total: dict[int, Decimal] = defaultdict(Decimal)
    for item_id, qtd in itens.items():
        for insumo_id, por_porcao in fichas.get(item_id, {}).items():
            total[insumo_id] += por_porcao * qtd
    return dict(total)


def saldo_livre(db: Session, unidade_id: int, insumo_ids) -> dict[int, Decimal]:
    linhas = db.scalars(select(EstoqueUnidade).where(
        EstoqueUnidade.unidade_id == unidade_id, EstoqueUnidade.insumo_id.in_(list(insumo_ids))))
    return {e.insumo_id: Decimal(e.qtd_disponivel) - Decimal(e.qtd_reservada) for e in linhas}


def insumos_em_falta(db: Session, unidade_id: int, necessidades: dict[int, Decimal]) -> set[int]:
    livre = saldo_livre(db, unidade_id, necessidades.keys())
    return {i for i, qtd in necessidades.items() if livre.get(i, Decimal(0)) < qtd}


def reservar(db: Session, unidade_id: int, necessidades: dict[int, Decimal],
             pedido_id: int, usuario_id: int | None) -> bool:

    for insumo_id in sorted(necessidades):
        qtd = necessidades[insumo_id]
        resultado = db.execute(
            update(EstoqueUnidade)
            .where(
                EstoqueUnidade.unidade_id == unidade_id,
                EstoqueUnidade.insumo_id == insumo_id,
                # tolerância de 0,0005 evita erro de arredondamento do REAL no SQLite
                EstoqueUnidade.qtd_disponivel - EstoqueUnidade.qtd_reservada >= qtd - Decimal("0.0005"),
            )
            .values(qtd_reservada=func.round(EstoqueUnidade.qtd_reservada + qtd, 3))
            .execution_options(synchronize_session=False)
        )
        if resultado.rowcount == 0:
            return False
        db.add(MovimentoEstoque(unidade_id=unidade_id, insumo_id=insumo_id, pedido_id=pedido_id,
                                usuario_id=usuario_id, tipo=TM.RESERVA.value, quantidade=qtd,
                                motivo="PEDIDO"))
    return True


def _movimentos_do_pedido(db: Session, pedido_id: int) -> dict[str, dict[int, Decimal]]:
    linhas = db.execute(
        select(MovimentoEstoque.tipo, MovimentoEstoque.insumo_id, func.sum(MovimentoEstoque.quantidade))
        .where(MovimentoEstoque.pedido_id == pedido_id)
        .group_by(MovimentoEstoque.tipo, MovimentoEstoque.insumo_id)
    )
    por_tipo: dict[str, dict[int, Decimal]] = defaultdict(dict)
    for tipo, insumo_id, soma in linhas:
        por_tipo[tipo][insumo_id] = Decimal(str(soma))
    return por_tipo


def reserva_em_aberto(db: Session, pedido_id: int) -> dict[int, Decimal]:
    movs = _movimentos_do_pedido(db, pedido_id)
    if movs.get(TM.SAIDA.value) or movs.get(TM.LIBERACAO.value):
        return {}
    return movs.get(TM.RESERVA.value, {})


def confirmar_baixa(db: Session, pedido: Pedido, usuario_id: int | None = None) -> None:
    for insumo_id, qtd in reserva_em_aberto(db, pedido.id).items():
        db.execute(
            update(EstoqueUnidade)
            .where(EstoqueUnidade.unidade_id == pedido.unidade_id, EstoqueUnidade.insumo_id == insumo_id)
            .values(qtd_disponivel=func.round(EstoqueUnidade.qtd_disponivel - qtd, 3),
                    qtd_reservada=func.round(EstoqueUnidade.qtd_reservada - qtd, 3))
            .execution_options(synchronize_session=False)
        )
        db.add(MovimentoEstoque(unidade_id=pedido.unidade_id, insumo_id=insumo_id, pedido_id=pedido.id,
                                usuario_id=usuario_id, tipo=TM.SAIDA.value, quantidade=qtd, motivo="VENDA"))


def liberar(db: Session, pedido: Pedido, usuario_id: int | None = None) -> None:
    for insumo_id, qtd in reserva_em_aberto(db, pedido.id).items():
        db.execute(
            update(EstoqueUnidade)
            .where(EstoqueUnidade.unidade_id == pedido.unidade_id, EstoqueUnidade.insumo_id == insumo_id)
            .values(qtd_reservada=func.round(EstoqueUnidade.qtd_reservada - qtd, 3))
            .execution_options(synchronize_session=False)
        )
        db.add(MovimentoEstoque(unidade_id=pedido.unidade_id, insumo_id=insumo_id, pedido_id=pedido.id,
                                usuario_id=usuario_id, tipo=TM.LIBERACAO.value, quantidade=qtd,
                                motivo="CANCELAMENTO"))


def _linha_estoque(db: Session, unidade_id: int, insumo_id: int, criar: bool) -> EstoqueUnidade:
    if db.get(Unidade, unidade_id) is None:
        raise nao_encontrado("Unidade")
    if db.get(Insumo, insumo_id) is None:
        raise nao_encontrado("Insumo")
    linha = db.get(EstoqueUnidade, (unidade_id, insumo_id))
    if linha is None:
        if not criar:
            raise conflito("ESTOQUE_INSUFICIENTE", "Não há estoque deste insumo na unidade.")
        linha = EstoqueUnidade(unidade_id=unidade_id, insumo_id=insumo_id,
                               qtd_disponivel=Decimal(0), qtd_reservada=Decimal(0), qtd_minima=Decimal(0))
        db.add(linha)
        db.flush()
    return linha


def registrar_entrada(db: Session, unidade_id: int, insumo_id: int, quantidade: Decimal,
                      motivo: str, observacao: str | None, usuario_id: int) -> tuple[MovimentoEstoque, Decimal]:
    linha = _linha_estoque(db, unidade_id, insumo_id, criar=True)
    linha.qtd_disponivel = Decimal(linha.qtd_disponivel) + quantidade
    mov = MovimentoEstoque(unidade_id=unidade_id, insumo_id=insumo_id, usuario_id=usuario_id,
                           tipo=TM.ENTRADA.value, quantidade=quantidade, motivo=motivo, observacao=observacao)
    db.add(mov)
    db.flush()
    return mov, Decimal(linha.qtd_disponivel)


def registrar_saida(db: Session, unidade_id: int, insumo_id: int, quantidade: Decimal,
                    motivo: str, observacao: str | None, usuario_id: int) -> tuple[MovimentoEstoque, Decimal]:
    linha = _linha_estoque(db, unidade_id, insumo_id, criar=False)
    livre = Decimal(linha.qtd_disponivel) - Decimal(linha.qtd_reservada)
    if quantidade > livre:
        raise conflito(
            "ESTOQUE_INSUFICIENTE", "A saída excede o saldo livre do insumo.",
            contexto={"saldoLivre": float(livre), "solicitado": float(quantidade)},
        )
    linha.qtd_disponivel = Decimal(linha.qtd_disponivel) - quantidade
    mov = MovimentoEstoque(unidade_id=unidade_id, insumo_id=insumo_id, usuario_id=usuario_id,
                           tipo=TM.SAIDA.value, quantidade=quantidade, motivo=motivo, observacao=observacao)
    db.add(mov)
    db.flush()
    return mov, Decimal(linha.qtd_disponivel)


def cardapio_com_disponibilidade(db: Session, unidade_id: int,
                                 entradas: list[CardapioUnidade]) -> list[dict]:
    fichas = necessidade_por_item(db, [e.item_id for e in entradas])
    insumos = {i for f in fichas.values() for i in f}
    livre = saldo_livre(db, unidade_id, insumos)
    saida = []
    for entrada in entradas:
        item: ItemCardapio = entrada.item
        motivo = None
        if not item.ativo:
            motivo = "PRODUTO_INATIVO"
        elif not entrada.disponivel:
            motivo = "INDISPONIVEL_NA_UNIDADE"
        elif any(livre.get(i, Decimal(0)) < q for i, q in fichas.get(item.id, {}).items()):
            motivo = "ESTOQUE_ESGOTADO"
        saida.append({
            "produtoId": item.id, "nome": item.nome, "descricao": item.descricao,
            "preco": entrada.preco, "disponivel": motivo is None, "motivoIndisponibilidade": motivo,
        })
    return saida
