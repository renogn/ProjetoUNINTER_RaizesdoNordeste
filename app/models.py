"""Modelos ORM, seguindo o diagrama entidade-relacionamento do projeto."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index,
    Integer, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, agora
from app.enums import (
    CanalPedido, Perfil, StatusPagamento, StatusPedido, TipoMovimentoEstoque,
    TipoMovimentoPontos, TipoPromocao, valores,
)

DINHEIRO = Numeric(10, 2)
QUANTIDADE = Numeric(12, 3)


def _check_enum(coluna: str, enum_cls, nome: str) -> CheckConstraint:
    lista = ", ".join(f"'{v}'" for v in valores(enum_cls))
    return CheckConstraint(f"{coluna} IN ({lista})", name=nome)


# ---------------------------------------------------------------- unidades e usuários

class Unidade(Base):
    __tablename__ = "unidade"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120))
    cnpj: Mapped[str] = mapped_column(String(18), unique=True)
    endereco: Mapped[str] = mapped_column(String(255))
    ativa: Mapped[bool] = mapped_column(Boolean, default=True)


class PerfilAcesso(Base):
    __tablename__ = "perfil"
    __table_args__ = (_check_enum("nome", Perfil, "ck_perfil_nome"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(20), unique=True)


class Usuario(Base):
    __tablename__ = "usuario"
    id: Mapped[int] = mapped_column(primary_key=True)
    perfil_id: Mapped[int] = mapped_column(ForeignKey("perfil.id"))
    unidade_id: Mapped[int | None] = mapped_column(ForeignKey("unidade.id"))
    nome: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    telefone: Mapped[str | None] = mapped_column(String(20))
    senha_hash: Mapped[str] = mapped_column(String(100))
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    anonimizado_em: Mapped[datetime | None] = mapped_column(DateTime)

    perfil_rel: Mapped[PerfilAcesso] = relationship(lazy="joined")

    @property
    def perfil(self) -> Perfil:
        return Perfil(self.perfil_rel.nome)


class TokenRefresh(Base):
    __tablename__ = "token_refresh"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"), index=True)
    hash_token: Mapped[str] = mapped_column(String(64), unique=True)
    expira_em: Mapped[datetime] = mapped_column(DateTime)
    revogado: Mapped[bool] = mapped_column(Boolean, default=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


# ---------------------------------------------------------------- cardápio e estoque

class ItemCardapio(Base):
    __tablename__ = "item_cardapio"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120))
    descricao: Mapped[str | None] = mapped_column(String(255))
    preco_base: Mapped[Decimal] = mapped_column(DINHEIRO)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)

    ficha: Mapped[list["FichaTecnica"]] = relationship(lazy="selectin")


class CardapioUnidade(Base):
    __tablename__ = "cardapio_unidade"
    __table_args__ = (CheckConstraint("preco >= 0", name="ck_cardapio_preco"),)
    unidade_id: Mapped[int] = mapped_column(ForeignKey("unidade.id"), primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("item_cardapio.id"), primary_key=True)
    preco: Mapped[Decimal] = mapped_column(DINHEIRO)
    disponivel: Mapped[bool] = mapped_column(Boolean, default=True)

    item: Mapped[ItemCardapio] = relationship(lazy="joined")


class Insumo(Base):
    __tablename__ = "insumo"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120), unique=True)
    unidade_medida: Mapped[str] = mapped_column(String(10))


class FichaTecnica(Base):
    __tablename__ = "ficha_tecnica"
    __table_args__ = (CheckConstraint("quantidade > 0", name="ck_ficha_qtd"),)
    item_id: Mapped[int] = mapped_column(ForeignKey("item_cardapio.id"), primary_key=True)
    insumo_id: Mapped[int] = mapped_column(ForeignKey("insumo.id"), primary_key=True)
    quantidade: Mapped[Decimal] = mapped_column(QUANTIDADE)


class EstoqueUnidade(Base):
    #Estoque próprio de cada unidade. Livre para venda = qtd_disponivel - qtd_reservada.
    __tablename__ = "estoque_unidade"
    __table_args__ = (
        CheckConstraint("qtd_disponivel >= 0", name="ck_estoque_disponivel"),
        CheckConstraint("qtd_reservada >= 0", name="ck_estoque_reservada_min"),
        CheckConstraint("qtd_reservada <= qtd_disponivel", name="ck_estoque_reservada_max"),
    )
    unidade_id: Mapped[int] = mapped_column(ForeignKey("unidade.id"), primary_key=True)
    insumo_id: Mapped[int] = mapped_column(ForeignKey("insumo.id"), primary_key=True)
    qtd_disponivel: Mapped[Decimal] = mapped_column(QUANTIDADE, default=0)
    qtd_reservada: Mapped[Decimal] = mapped_column(QUANTIDADE, default=0)
    qtd_minima: Mapped[Decimal] = mapped_column(QUANTIDADE, default=0)

    insumo: Mapped[Insumo] = relationship(lazy="joined")


class MovimentoEstoque(Base):
    __tablename__ = "movimento_estoque"
    __table_args__ = (
        # FK composta: o movimento só pode apontar para o estoque da própria unidade
        ForeignKeyConstraint(
            ["unidade_id", "insumo_id"],
            ["estoque_unidade.unidade_id", "estoque_unidade.insumo_id"],
        ),
        _check_enum("tipo", TipoMovimentoEstoque, "ck_movimento_tipo"),
        CheckConstraint("quantidade > 0", name="ck_movimento_qtd"),
        Index("ix_movimento_unidade_insumo", "unidade_id", "insumo_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    unidade_id: Mapped[int] = mapped_column(Integer)
    insumo_id: Mapped[int] = mapped_column(Integer)
    pedido_id: Mapped[int | None] = mapped_column(ForeignKey("pedido.id"), index=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    tipo: Mapped[str] = mapped_column(String(12))
    quantidade: Mapped[Decimal] = mapped_column(QUANTIDADE)
    motivo: Mapped[str | None] = mapped_column(String(30))
    observacao: Mapped[str | None] = mapped_column(String(255))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class Promocao(Base):
    __tablename__ = "promocao"
    __table_args__ = (
        _check_enum("tipo", TipoPromocao, "ck_promocao_tipo"),
        CheckConstraint("valor > 0", name="ck_promocao_valor"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    unidade_id: Mapped[int | None] = mapped_column(ForeignKey("unidade.id"))  # nulo = rede toda
    produto_id: Mapped[int | None] = mapped_column(ForeignKey("item_cardapio.id"))  # nulo = todos
    codigo: Mapped[str | None] = mapped_column(String(30), unique=True)  # nulo = automática
    nome: Mapped[str] = mapped_column(String(120))
    tipo: Mapped[str] = mapped_column(String(12))
    valor: Mapped[Decimal] = mapped_column(DINHEIRO)
    canal: Mapped[str | None] = mapped_column(String(10))  # nulo = todos os canais
    inicio: Mapped[date] = mapped_column(Date)
    fim: Mapped[date] = mapped_column(Date)
    prioridade: Mapped[int] = mapped_column(Integer, default=0)
    cumulativa: Mapped[bool] = mapped_column(Boolean, default=False)
    ativa: Mapped[bool] = mapped_column(Boolean, default=True)


# ---------------------------------------------------------------- pedidos e pagamentos

class Pedido(Base):
    __tablename__ = "pedido"
    __table_args__ = (
        _check_enum("canal_pedido", CanalPedido, "ck_pedido_canal"),
        _check_enum("status", StatusPedido, "ck_pedido_status"),
        CheckConstraint("total >= 0", name="ck_pedido_total"),
        Index("ix_pedido_unidade_status", "unidade_id", "status"),
        Index("ix_pedido_canal_status", "canal_pedido", "status"),
        Index("ix_pedido_status_expira", "status", "expira_em"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(30), unique=True)
    unidade_id: Mapped[int] = mapped_column(ForeignKey("unidade.id"))
    cliente_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"), index=True)
    atendente_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))
    canal_pedido: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(25))
    forma_pagamento: Mapped[str] = mapped_column(String(10))
    subtotal: Mapped[Decimal] = mapped_column(DINHEIRO)
    desconto: Mapped[Decimal] = mapped_column(DINHEIRO, default=0)
    pontos_resgatados: Mapped[int] = mapped_column(Integer, default=0)
    desconto_pontos: Mapped[Decimal] = mapped_column(DINHEIRO, default=0)
    total: Mapped[Decimal] = mapped_column(DINHEIRO)
    chave_idempotencia: Mapped[str] = mapped_column(String(80))
    expira_em: Mapped[datetime | None] = mapped_column(DateTime)
    motivo_cancelamento: Mapped[str | None] = mapped_column(String(255))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, onupdate=agora)

    itens: Mapped[list["ItemPedido"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="ItemPedido.id"
    )
    historico: Mapped[list["HistoricoStatusPedido"]] = relationship(
        lazy="selectin", order_by="HistoricoStatusPedido.id"
    )
    pagamentos: Mapped[list["Pagamento"]] = relationship(
        lazy="selectin", order_by="Pagamento.tentativa", back_populates="pedido"
    )


class ItemPedido(Base):
    __tablename__ = "item_pedido"
    __table_args__ = (CheckConstraint("quantidade > 0", name="ck_item_pedido_qtd"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("pedido.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("item_cardapio.id"))
    promocao_id: Mapped[int | None] = mapped_column(ForeignKey("promocao.id"))
    quantidade: Mapped[int] = mapped_column(Integer)
    preco_unitario: Mapped[Decimal] = mapped_column(DINHEIRO)  # snapshot do preço na compra
    desconto: Mapped[Decimal] = mapped_column(DINHEIRO, default=0)
    subtotal: Mapped[Decimal] = mapped_column(DINHEIRO)

    item: Mapped[ItemCardapio] = relationship(lazy="joined")


class HistoricoStatusPedido(Base):
    __tablename__ = "historico_status_pedido"
    id: Mapped[int] = mapped_column(primary_key=True)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("pedido.id"), index=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"))  # nulo = sistema
    status_anterior: Mapped[str | None] = mapped_column(String(25))
    status_novo: Mapped[str] = mapped_column(String(25))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class Pagamento(Base):
    #Desacoplado: aponta para o pedido; o pedido não guarda dados do gateway.
    __tablename__ = "pagamento"
    __table_args__ = (
        _check_enum("status", StatusPagamento, "ck_pagamento_status"),
        UniqueConstraint("pedido_id", "tentativa", name="uq_pagamento_tentativa"),
        Index("ix_pagamento_status", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("pedido.id"), index=True)
    metodo: Mapped[str] = mapped_column(String(10))
    valor: Mapped[Decimal] = mapped_column(DINHEIRO)
    status: Mapped[str] = mapped_column(String(10))
    tentativa: Mapped[int] = mapped_column(Integer)
    chave_idempotencia: Mapped[str] = mapped_column(String(40), unique=True)  # referência enviada ao gateway
    referencia_externa: Mapped[str | None] = mapped_column(String(60), index=True)
    motivo: Mapped[str | None] = mapped_column(String(60))
    payload_resposta: Mapped[str | None] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    processado_em: Mapped[datetime | None] = mapped_column(DateTime)

    pedido: Mapped[Pedido] = relationship(back_populates="pagamentos")


# ---------------------------------------------------------------- fidelidade e LGPD

class ConsentimentoLGPD(Base):
    __tablename__ = "consentimento_lgpd"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"), index=True)
    finalidade: Mapped[str] = mapped_column(String(30))  # TERMOS_USO, FIDELIDADE
    versao_termo: Mapped[str] = mapped_column(String(20))
    concedido: Mapped[bool] = mapped_column(Boolean)
    registrado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class ContaFidelidade(Base):
    __tablename__ = "conta_fidelidade"
    __table_args__ = (CheckConstraint("saldo_pontos >= 0", name="ck_conta_saldo"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuario.id"), unique=True)
    saldo_pontos: Mapped[int] = mapped_column(Integer, default=0)
    criada_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class MovimentoPontos(Base):
    __tablename__ = "movimento_pontos"
    __table_args__ = (_check_enum("tipo", TipoMovimentoPontos, "ck_mov_pontos_tipo"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    conta_id: Mapped[int] = mapped_column(ForeignKey("conta_fidelidade.id"), index=True)
    pedido_id: Mapped[int | None] = mapped_column(ForeignKey("pedido.id"))
    tipo: Mapped[str] = mapped_column(String(10))
    pontos: Mapped[int] = mapped_column(Integer)  # positivo = crédito, negativo = débito
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


# ---------------------------------------------------------------- auditoria e idempotência

class AuditoriaLog(Base):
    #Somente inserção: não há rota de edição ou exclusão.
    __tablename__ = "auditoria_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuario.id"), index=True)
    acao: Mapped[str] = mapped_column(String(40), index=True)
    entidade: Mapped[str] = mapped_column(String(40))
    entidade_id: Mapped[str | None] = mapped_column(String(40))
    dados_antes: Mapped[str | None] = mapped_column(Text)
    dados_depois: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(String(45))
    trace_id: Mapped[str | None] = mapped_column(String(36))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)


class Idempotencia(Base):
    __tablename__ = "idempotencia"
    __table_args__ = (UniqueConstraint("chave", "escopo", name="uq_idempotencia"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    chave: Mapped[str] = mapped_column(String(80))
    escopo: Mapped[str] = mapped_column(String(80))
    hash_payload: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int | None] = mapped_column(Integer)  # nulo = em processamento
    resposta: Mapped[str | None] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
    expira_em: Mapped[datetime] = mapped_column(DateTime)
