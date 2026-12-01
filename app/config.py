import os
from pathlib import Path

from dotenv import load_dotenv

# Carrega o .env da raiz do projeto, se existir. Variáveis já definidas no sistema têm prioridade.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _int(nome: str, padrao: int) -> int:
    return int(os.getenv(nome, padrao))


def _float(nome: str, padrao: float) -> float:
    return float(os.getenv(nome, padrao))


class Settings:
    APP_NOME = "API Raízes do Nordeste"
    APP_VERSAO = "0.1.0"

    DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./restaurante.db")

    # Segurança
    JWT_SECRET = os.getenv("JWT_SECRET", "troque-este-segredo-em-producao-0123456789abcdef")
    JWT_ALGORITMO = "HS256"
    ACCESS_TOKEN_MINUTOS = _int("ACCESS_TOKEN_MINUTOS", 30)
    REFRESH_TOKEN_DIAS = _int("REFRESH_TOKEN_DIAS", 7)

    # Regras de negócio confirmadas
    PEDIDO_EXPIRACAO_MINUTOS = _int("PEDIDO_EXPIRACAO_MINUTOS", 15)
    PAGAMENTO_MAX_TENTATIVAS = _int("PAGAMENTO_MAX_TENTATIVAS", 3)
    IDEMPOTENCIA_RETENCAO_HORAS = _int("IDEMPOTENCIA_RETENCAO_HORAS", 24)

    # Fidelidade: 1 ponto por R$ 1,00; cada 100 pontos = R$ 5,00
    PONTOS_POR_REAL = 1
    PONTOS_BLOCO_RESGATE = 100
    REAIS_POR_BLOCO = 5

    # Gateway de pagamento mock e resiliência
    GATEWAY_MAX_RETRIES = _int("GATEWAY_MAX_RETRIES", 2)
    GATEWAY_BACKOFF_BASE_SEGUNDOS = _float("GATEWAY_BACKOFF_BASE_SEGUNDOS", 0.3)
    GATEWAY_CB_LIMITE_FALHAS = _int("GATEWAY_CB_LIMITE_FALHAS", 5)
    GATEWAY_CB_ABERTO_SEGUNDOS = _int("GATEWAY_CB_ABERTO_SEGUNDOS", 30)
    MOCK_ATRASO_TIMEOUT_SEGUNDOS = _float("MOCK_ATRASO_TIMEOUT_SEGUNDOS", 0.5)
    WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "segredo-webhook-mock")
    WEBHOOK_TOLERANCIA_SEGUNDOS = 300

    # Job de reconciliação/expiração (0 desliga, usado nos testes)
    JOB_INTERVALO_SEGUNDOS = _int("JOB_INTERVALO_SEGUNDOS", 30)

    # Aplica as migrations pendentes na inicialização
    MIGRAR_AO_INICIAR = os.getenv("MIGRAR_AO_INICIAR", "1") == "1"

    # Carrega dados de exemplo na inicialização se o banco estiver vazio
    SEED_AO_INICIAR = os.getenv("SEED_AO_INICIAR", "1") == "1"


settings = Settings()
