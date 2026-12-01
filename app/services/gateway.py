import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Protocol

from app.config import settings
from app.database import agora

log = logging.getLogger("api.gateway")


@dataclass
class RequisicaoCobranca:
    referencia_cliente: str
    valor: str
    moeda: str = "BRL"
    metodo: str = "MOCK"
    simulacao: str = "APROVAR"


@dataclass
class RespostaGateway:
    referencia: str | None
    status: str  # APROVADO, NEGADO, ESTORNADO, NAO_ENCONTRADO
    motivo: str | None = None
    processado_em: str | None = None
    bruto: dict = field(default_factory=dict)


class GatewayIndisponivel(Exception):
    """Timeout, erro de rede ou circuito aberto: o resultado é indeterminado."""


class GatewayPagamento(Protocol):
    def cobrar(self, req: RequisicaoCobranca) -> RespostaGateway: ...
    def consultar(self, referencia_cliente: str) -> RespostaGateway: ...
    def estornar(self, referencia_cliente: str) -> RespostaGateway: ...


class GatewayMock:

    def __init__(self, atraso_timeout: float | None = None):
        self._registros: dict[str, dict] = {}
        self._lock = threading.Lock()
        self.atraso_timeout = (settings.MOCK_ATRASO_TIMEOUT_SEGUNDOS
                               if atraso_timeout is None else atraso_timeout)

    def _resposta(self, reg: dict) -> RespostaGateway:
        return RespostaGateway(reg["referencia"], reg["status"], reg["motivo"],
                               reg["processadoEm"], dict(reg))

    def cobrar(self, req: RequisicaoCobranca) -> RespostaGateway:
        with self._lock:
            reg = self._registros.get(req.referencia_cliente)
            if reg is None:  # idempotente: a mesma referência nunca cobra duas vezes
                negar = req.simulacao == "NEGAR"
                reg = {
                    "referencia": f"mock_{uuid.uuid4().hex[:8]}",
                    "referenciaCliente": req.referencia_cliente,
                    "valor": req.valor,
                    "status": "NEGADO" if negar else "APROVADO",
                    "motivo": "NEGADO_SIMULADO" if negar else None,
                    "processadoEm": agora().isoformat(timespec="seconds") + "Z",
                    "simulacao": req.simulacao,
                }
                self._registros[req.referencia_cliente] = reg
        if reg["simulacao"] == "TIMEOUT":
            time.sleep(self.atraso_timeout)
            raise GatewayIndisponivel("Tempo de resposta do gateway excedido (simulado).")
        return self._resposta(reg)

    def consultar(self, referencia_cliente: str) -> RespostaGateway:
        reg = self._registros.get(referencia_cliente)
        if reg is None:
            return RespostaGateway(None, "NAO_ENCONTRADO", "REFERENCIA_DESCONHECIDA")
        return self._resposta(reg)

    def estornar(self, referencia_cliente: str) -> RespostaGateway:
        with self._lock:
            reg = self._registros.get(referencia_cliente)
            if reg is None:
                return RespostaGateway(None, "NAO_ENCONTRADO", "REFERENCIA_DESCONHECIDA")
            if reg["status"] == "APROVADO":
                reg["status"] = "ESTORNADO"
                reg["processadoEm"] = agora().isoformat(timespec="seconds") + "Z"
        return self._resposta(reg)


class GatewayResiliente:

    def __init__(self, interno: GatewayPagamento, max_retries: int | None = None,
                 backoff_base: float | None = None, limite_falhas: int | None = None,
                 aberto_segundos: int | None = None):
        self.interno = interno
        self.max_retries = settings.GATEWAY_MAX_RETRIES if max_retries is None else max_retries
        self.backoff_base = (settings.GATEWAY_BACKOFF_BASE_SEGUNDOS
                             if backoff_base is None else backoff_base)
        self.limite_falhas = settings.GATEWAY_CB_LIMITE_FALHAS if limite_falhas is None else limite_falhas
        self.aberto_segundos = (settings.GATEWAY_CB_ABERTO_SEGUNDOS
                                if aberto_segundos is None else aberto_segundos)
        self._falhas_seguidas = 0
        self._aberto_ate = 0.0
        self._lock = threading.Lock()

    @property
    def estado_circuito(self) -> str:
        return "ABERTO" if time.monotonic() < self._aberto_ate else "FECHADO"

    def _executar(self, nome: str, func, *args) -> RespostaGateway:
        if self.estado_circuito == "ABERTO":
            raise GatewayIndisponivel("Circuit breaker aberto: gateway temporariamente ignorado.")
        ultimo_erro: Exception | None = None
        for tentativa in range(self.max_retries + 1):
            try:
                resposta = func(*args)
                with self._lock:
                    self._falhas_seguidas = 0
                return resposta
            except GatewayIndisponivel as exc:
                ultimo_erro = exc
                log.warning("gateway %s falhou (tentativa %d/%d): %s",
                            nome, tentativa + 1, self.max_retries + 1, exc)
                if tentativa < self.max_retries:
                    time.sleep(self.backoff_base * (2 ** tentativa))
        with self._lock:
            self._falhas_seguidas += 1
            if self._falhas_seguidas >= self.limite_falhas:
                self._aberto_ate = time.monotonic() + self.aberto_segundos
                log.error("circuit breaker ABERTO por %ss", self.aberto_segundos)
        raise GatewayIndisponivel(str(ultimo_erro))

    def cobrar(self, req: RequisicaoCobranca) -> RespostaGateway:
        return self._executar("cobrar", self.interno.cobrar, req)

    def consultar(self, referencia_cliente: str) -> RespostaGateway:
        return self._executar("consultar", self.interno.consultar, referencia_cliente)

    def estornar(self, referencia_cliente: str) -> RespostaGateway:
        return self._executar("estornar", self.interno.estornar, referencia_cliente)


_gateway: GatewayResiliente | None = None


def obter_gateway() -> GatewayResiliente:
    global _gateway
    if _gateway is None:
        _gateway = GatewayResiliente(GatewayMock())
    return _gateway


def definir_gateway(gateway: GatewayResiliente) -> None:
    global _gateway
    _gateway = gateway
