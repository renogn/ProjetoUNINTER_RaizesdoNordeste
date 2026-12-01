from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Any, Generic, TypeVar

from pydantic import (
    BaseModel, ConfigDict, EmailStr, Field, PlainSerializer, ValidationInfo, field_validator,
)
from pydantic.alias_generators import to_camel

from app.enums import (
    CanalPedido, FormaPagamento, MotivoEntrada, MotivoSaida, Perfil, SimulacaoPagamento,
    StatusPagamento, StatusPedido, TipoMovimentoEstoque, TipoMovimentoPontos, TipoPromocao,
)

# Tipos de saída
Dinheiro = Annotated[Decimal, PlainSerializer(lambda v: float(round(v, 2)), return_type=float)]
Quantidade = Annotated[Decimal, PlainSerializer(lambda v: float(v), return_type=float)]
def _iso_utc(v: datetime) -> str:
    if v.tzinfo is not None:
        v = v.astimezone(timezone.utc).replace(tzinfo=None)
    return v.isoformat(timespec="seconds") + "Z"


DataHora = Annotated[datetime, PlainSerializer(_iso_utc, return_type=str)]


class Schema(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


T = TypeVar("T")


class Pagina(Schema, Generic[T]):
    data: list[T]
    page: int
    limit: int
    total: int
    total_pages: int


class Erro(Schema):
    #Formato único de todas as respostas de erro.
    timestamp: str
    status: int
    codigo: str
    mensagem: str
    caminho: str
    detalhes: list[dict[str, str]] = []
    contexto: dict[str, Any] | None = None
    trace_id: str | None = None


def _senha_forte(valor: str) -> str:
    if len(valor) < 8 or not any(c.isalpha() for c in valor) or not any(c.isdigit() for c in valor):
        raise ValueError("A senha deve ter ao menos 8 caracteres, com letras e números.")
    return valor


# ---------------------------------------------------------------- auth

class LoginIn(Schema):
    email: EmailStr
    senha: str = Field(min_length=1)


class RefreshIn(Schema):
    refresh_token: str = Field(min_length=10)


class UsuarioResumo(Schema):
    id: int
    nome: str
    perfil: Perfil
    unidade_id: int | None = None


class TokenOut(Schema):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in: int
    usuario: UsuarioResumo | None = None


# ---------------------------------------------------------------- usuários

class UsuarioCadastroIn(Schema):
    nome: str = Field(min_length=2, max_length=120)
    email: EmailStr
    senha: str
    telefone: str | None = Field(default=None, max_length=20)
    aceite_termos: bool
    versao_termo: str = Field(min_length=1, max_length=20)

    _v_senha = field_validator("senha")(_senha_forte)

    @field_validator("aceite_termos")
    @classmethod
    def _aceite(cls, v: bool) -> bool:
        if not v:
            raise ValueError("É necessário aceitar os termos de uso (LGPD).")
        return v


class UsuarioInternoIn(Schema):
    nome: str = Field(min_length=2, max_length=120)
    email: EmailStr
    senha: str
    perfil: Perfil
    unidade_id: int | None = None

    _v_senha = field_validator("senha")(_senha_forte)


class UsuarioAtualizacaoIn(Schema):
    nome: str | None = Field(default=None, min_length=2, max_length=120)
    email: EmailStr | None = None
    telefone: str | None = Field(default=None, max_length=20)
    senha_atual: str | None = None
    nova_senha: str | None = None

    @field_validator("nova_senha")
    @classmethod
    def _nova(cls, v: str | None) -> str | None:
        return None if v is None else _senha_forte(v)


class UsuarioOut(Schema):
    id: int
    nome: str
    email: str
    telefone: str | None = None
    perfil: Perfil
    unidade_id: int | None = None
    ativo: bool
    criado_em: DataHora


# ---------------------------------------------------------------- unidades e produtos

class UnidadeOut(Schema):
    id: int
    nome: str
    endereco: str
    ativa: bool


class ItemCardapioOut(Schema):
    produto_id: int
    nome: str
    descricao: str | None
    preco: Dinheiro
    disponivel: bool
    motivo_indisponibilidade: str | None = None


class CardapioOut(Pagina[ItemCardapioOut]):
    unidade_id: int


class ProdutoUnidadeIn(Schema):
    preco: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    disponivel: bool = True


class ProdutoUnidadeOut(Schema):
    unidade_id: int
    produto_id: int
    preco: Dinheiro
    disponivel: bool


class ProdutoIn(Schema):
    nome: str = Field(min_length=2, max_length=120)
    descricao: str | None = Field(default=None, max_length=255)
    preco_base: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    ativo: bool = True


class ProdutoOut(Schema):
    id: int
    nome: str
    descricao: str | None
    preco_base: Dinheiro
    ativo: bool


# ---------------------------------------------------------------- estoque

class EntradaEstoqueIn(Schema):
    unidade_id: int
    insumo_id: int
    quantidade: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    motivo: MotivoEntrada = MotivoEntrada.REPOSICAO
    observacao: str | None = Field(default=None, max_length=255)


class SaidaEstoqueIn(Schema):
    unidade_id: int
    insumo_id: int
    quantidade: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    motivo: MotivoSaida
    observacao: str | None = Field(default=None, max_length=255)


class MovimentoRegistradoOut(Schema):
    movimento_id: int
    tipo: TipoMovimentoEstoque
    unidade_id: int
    insumo_id: int
    quantidade: Quantidade
    saldo_disponivel: Quantidade
    criado_em: DataHora


class EstoqueOut(Schema):
    unidade_id: int
    insumo_id: int
    insumo: str
    qtd_disponivel: Quantidade
    qtd_reservada: Quantidade
    qtd_minima: Quantidade
    abaixo_do_minimo: bool


class MovimentoEstoqueOut(Schema):
    id: int
    tipo: TipoMovimentoEstoque
    unidade_id: int
    insumo_id: int
    quantidade: Quantidade
    motivo: str | None
    pedido_id: int | None
    usuario_id: int | None
    criado_em: DataHora


# ---------------------------------------------------------------- pedidos

class ItemPedidoIn(Schema):
    produto_id: int = Field(gt=0)
    quantidade: int = Field(ge=1, le=99)


class PedidoIn(Schema):
    canal_pedido: CanalPedido = Field(description="Canal de origem do pedido. Obrigatório.")
    unidade_id: int | None = Field(default=None, gt=0)
    cliente_id: int | None = Field(default=None, gt=0)
    itens: list[ItemPedidoIn] = Field(min_length=1, max_length=50)
    forma_pagamento: FormaPagamento
    codigo_promocao: str | None = Field(default=None, max_length=30)
    pontos_para_resgate: int | None = Field(default=None, ge=100)
    simulacao_pagamento: SimulacaoPagamento = SimulacaoPagamento.APROVAR

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "canalPedido": "TOTEM",
                "unidadeId": 1,
                "clienteId": 5,
                "itens": [{"produtoId": 1, "quantidade": 2}],
                "formaPagamento": "MOCK",
            }
        }
    )

    @field_validator("pontos_para_resgate")
    @classmethod
    def _multiplo(cls, v: int | None) -> int | None:
        if v is not None and v % 100 != 0:
            raise ValueError("Deve ser múltiplo de 100.")
        return v


class ItemPedidoOut(Schema):
    produto_id: int
    nome: str
    quantidade: int
    preco_unitario: Dinheiro
    desconto: Dinheiro
    subtotal: Dinheiro
    promocao_id: int | None = None


class PagamentoResumo(Schema):
    id: int
    status: StatusPagamento
    forma_pagamento: str
    valor: Dinheiro
    tentativa: int
    referencia_externa: str | None
    motivo: str | None = None
    processado_em: DataHora | None = None


class HistoricoOut(Schema):
    de: StatusPedido | None
    para: StatusPedido
    usuario_id: int | None
    em: DataHora


class PedidoOut(Schema):
    id: int
    codigo: str
    canal_pedido: CanalPedido
    status: StatusPedido
    unidade_id: int
    cliente_id: int | None
    atendente_id: int | None
    itens: list[ItemPedidoOut]
    subtotal: Dinheiro
    desconto: Dinheiro
    pontos_resgatados: int
    desconto_pontos: Dinheiro
    total: Dinheiro
    expira_em: DataHora | None = None
    motivo_cancelamento: str | None = None
    pagamento: PagamentoResumo | None = None
    criado_em: DataHora


class PedidoDetalheOut(PedidoOut):
    historico_status: list[HistoricoOut]
    pagamentos: list[PagamentoResumo]


class PedidoListaOut(Schema):
    id: int
    codigo: str
    canal_pedido: CanalPedido
    status: StatusPedido
    unidade_id: int
    cliente_id: int | None
    total: Dinheiro
    criado_em: DataHora


class StatusPedidoIn(Schema):
    status: StatusPedido
    motivo: str | None = Field(default=None, max_length=255)


class StatusPedidoOut(Schema):
    id: int
    status: StatusPedido
    atualizado_em: DataHora


# ---------------------------------------------------------------- pagamentos

class PagamentoIn(Schema):
    pedido_id: int = Field(gt=0)
    forma_pagamento: FormaPagamento
    simulacao_pagamento: SimulacaoPagamento = SimulacaoPagamento.APROVAR


class PedidoStatusResumo(Schema):
    id: int
    status: StatusPedido


class PagamentoOut(Schema):
    id: int
    pedido_id: int
    status: StatusPagamento
    forma_pagamento: str
    valor: Dinheiro
    tentativa: int
    referencia_externa: str | None
    motivo: str | None = None
    processado_em: DataHora | None = None
    pedido: PedidoStatusResumo | None = None
    resposta_gateway: dict[str, Any] | None = None


class WebhookIn(Schema):
    referencia_externa: str | None = None
    referencia_cliente: str | None = None
    status: StatusPagamento
    motivo: str | None = None
    ocorrido_em: datetime | None = None


class WebhookOut(Schema):
    recebido: bool
    pagamento_id: int
    status: StatusPagamento


# ---------------------------------------------------------------- fidelidade

class ConsentimentoIn(Schema):
    aceito: bool
    versao_termo: str = Field(min_length=1, max_length=20)


class ContaResumo(Schema):
    id: int
    saldo_pontos: int


class ConsentimentoOut(Schema):
    aceito: bool
    versao_termo: str
    registrado_em: DataHora
    conta_fidelidade: ContaResumo | None


class SaldoOut(Schema):
    cliente_id: int
    saldo_pontos: int
    resgatavel_em_reais: Dinheiro
    consentimento_vigente: bool


class MovimentoPontosOut(Schema):
    id: int
    tipo: TipoMovimentoPontos
    pontos: int
    pedido_id: int | None
    criado_em: DataHora


class SimulacaoResgateOut(Schema):
    pontos: int
    desconto_equivalente: Dinheiro
    saldo_apos: int


# ---------------------------------------------------------------- promoções

class PromocaoIn(Schema):
    nome: str = Field(min_length=2, max_length=120)
    tipo: TipoPromocao
    valor: Decimal = Field(gt=0, max_digits=10, decimal_places=2,
                           description="Percentual (até 100) ou valor fixo em reais por unidade")
    codigo: str | None = Field(default=None, min_length=3, max_length=30, pattern=r"^[A-Z0-9_-]+$",
                               description="Cupom; vazio = promoção automática")
    unidade_id: int | None = Field(default=None, gt=0, description="Vazio = rede toda")
    produto_id: int | None = Field(default=None, gt=0, description="Vazio = todos os produtos")
    canal: CanalPedido | None = Field(default=None, description="Vazio = todos os canais")
    inicio: date
    fim: date
    prioridade: int = Field(default=0, ge=0, le=100)
    ativa: bool = True

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "nome": "Totem: 10% na tapioca", "tipo": "PERCENTUAL", "valor": 10,
                "produtoId": 1, "canal": "TOTEM", "inicio": "2026-12-01", "fim": "2026-12-31", "prioridade": 1,
            }
        }
    )

    # Validadores por campo, para o erro apontar o campo certo em "detalhes"
    @field_validator("valor")
    @classmethod
    def _valor(cls, v: Decimal, info: ValidationInfo) -> Decimal:
        if info.data.get("tipo") == TipoPromocao.PERCENTUAL and v > 100:
            raise ValueError("Promoção percentual aceita valor de até 100.")
        return v

    @field_validator("fim")
    @classmethod
    def _fim(cls, v: date, info: ValidationInfo) -> date:
        inicio = info.data.get("inicio")
        if inicio is not None and v < inicio:
            raise ValueError("fim deve ser igual ou posterior a inicio.")
        return v


class PromocaoOut(Schema):
    id: int
    nome: str
    tipo: TipoPromocao
    valor: Dinheiro
    codigo: str | None
    unidade_id: int | None
    produto_id: int | None
    canal: CanalPedido | None
    inicio: date
    fim: date
    prioridade: int
    ativa: bool


# ---------------------------------------------------------------- auditoria

class AuditoriaOut(Schema):
    id: int
    usuario_id: int | None
    acao: str
    entidade: str
    entidade_id: str | None
    dados_antes: str | None
    dados_depois: str | None
    ip: str | None
    trace_id: str | None
    criado_em: DataHora


# Respostas de erro documentadas no OpenAPI
def erros(*codigos: int) -> dict[int, dict]:
    descricoes = {
        400: "Parâmetro inválido ou cabeçalho obrigatório ausente",
        401: "Não autenticado",
        402: "Pagamento negado",
        403: "Sem permissão",
        404: "Não encontrado",
        409: "Conflito com regra de negócio",
        422: "Campos do body inválidos",
    }
    return {c: {"model": Erro, "description": descricoes.get(c, "Erro")} for c in codigos}
