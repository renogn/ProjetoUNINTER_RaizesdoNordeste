"""Enums do domínio. Os valores são gravados como texto e validados por CHECK no banco."""
from enum import Enum


class CanalPedido(str, Enum):
    APP = "APP"
    TOTEM = "TOTEM"
    BALCAO = "BALCAO"
    PICKUP = "PICKUP"
    WEB = "WEB"


class StatusPedido(str, Enum):
    AGUARDANDO_PAGAMENTO = "AGUARDANDO_PAGAMENTO"
    EM_PREPARO = "EM_PREPARO"
    PRONTO = "PRONTO"
    ENTREGUE = "ENTREGUE"
    CANCELADO = "CANCELADO"


class StatusPagamento(str, Enum):
    PENDENTE = "PENDENTE"
    APROVADO = "APROVADO"
    NEGADO = "NEGADO"
    ESTORNADO = "ESTORNADO"


class FormaPagamento(str, Enum):
    MOCK = "MOCK"


class SimulacaoPagamento(str, Enum):
    APROVAR = "APROVAR"
    NEGAR = "NEGAR"
    TIMEOUT = "TIMEOUT"


class Perfil(str, Enum):
    CLIENTE = "CLIENTE"
    ATENDENTE = "ATENDENTE"
    COZINHA = "COZINHA"
    GERENTE = "GERENTE"


class TipoMovimentoEstoque(str, Enum):
    ENTRADA = "ENTRADA"
    SAIDA = "SAIDA"
    RESERVA = "RESERVA"
    LIBERACAO = "LIBERACAO"
    AJUSTE = "AJUSTE"


class MotivoEntrada(str, Enum):
    REPOSICAO = "REPOSICAO"
    DEVOLUCAO = "DEVOLUCAO"
    AJUSTE = "AJUSTE"


class MotivoSaida(str, Enum):
    PERDA = "PERDA"
    VENCIMENTO = "VENCIMENTO"
    AJUSTE = "AJUSTE"


class TipoMovimentoPontos(str, Enum):
    ACUMULO = "ACUMULO"
    RESGATE = "RESGATE"
    ESTORNO = "ESTORNO"


class TipoPromocao(str, Enum):
    PERCENTUAL = "PERCENTUAL"
    VALOR_FIXO = "VALOR_FIXO"


def valores(enum_cls) -> list[str]:
    return [e.value for e in enum_cls]
