import os
import tempfile
import uuid

# Configura o ambiente de teste antes de importar a aplicação
_DB = os.path.join(tempfile.mkdtemp(), "teste.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_DB}"
os.environ["JOB_INTERVALO_SEGUNDOS"] = "0"
os.environ["SEED_AO_INICIAR"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import seed  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.gateway import GatewayMock, GatewayResiliente, definir_gateway  # noqa: E402

SENHA = seed.SENHA_PADRAO


@pytest.fixture()
def db():
    sessao = SessionLocal()
    yield sessao
    sessao.close()


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    sessao = SessionLocal()
    seed.popular(sessao)
    sessao.close()
    definir_gateway(GatewayResiliente(GatewayMock(atraso_timeout=0), max_retries=1, backoff_base=0,
                                      limite_falhas=50, aberto_segundos=1))
    with TestClient(app) as c:
        yield c


def token(client, email: str) -> str:
    r = client.post("/auth/login", json={"email": email, "senha": SENHA})
    assert r.status_code == 200, r.text
    return r.json()["accessToken"]


def auth(client, email: str, idem: bool = False) -> dict:
    h = {"Authorization": f"Bearer {token(client, email)}"}
    if idem:
        h["Idempotency-Key"] = str(uuid.uuid4())
    return h


@pytest.fixture()
def h_gerente(client):
    return auth(client, "gerente@rede.com")


@pytest.fixture()
def h_atendente(client):
    return auth(client, "atendente@rede.com")


@pytest.fixture()
def h_totem(client):
    return auth(client, "totem@rede.com")


@pytest.fixture()
def h_cozinha(client):
    return auth(client, "cozinha@rede.com")


@pytest.fixture()
def h_maria(client):
    return auth(client, "maria@email.com")


def com_chave(headers: dict, chave: str | None = None) -> dict:
    return {**headers, "Idempotency-Key": chave or str(uuid.uuid4())}


def pedido_maria(itens=None, **extra) -> dict:
    corpo = {"canalPedido": "APP", "unidadeId": 1,
             "itens": itens or [{"produtoId": 1, "quantidade": 2}], "formaPagamento": "MOCK"}
    corpo.update(extra)
    return corpo


CAMPOS_ERRO = {"timestamp", "status", "codigo", "mensagem", "caminho", "detalhes", "contexto", "traceId"}


def assert_erro(resposta, status: int, codigo: str) -> dict:
    assert resposta.status_code == status, resposta.text
    corpo = resposta.json()
    assert set(corpo) == CAMPOS_ERRO, corpo
    assert corpo["status"] == status
    assert corpo["codigo"] == codigo, corpo
    return corpo
