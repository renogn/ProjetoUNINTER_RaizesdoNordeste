import asyncio
import logging
import time
import uuid
import warnings
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import exc as sa_exc
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, engine, get_db
from app.errors import registrar_handlers
from app.routers import (
    auditoria, auth, estoque, fidelidade, pagamentos, pedidos, produtos, promocoes, unidades, usuarios,
)
from app.services.gateway import obter_gateway

warnings.filterwarnings("ignore", category=sa_exc.SAWarning, message=".*Decimal objects natively.*")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")

TAGS = [
    {"name": "auth", "description": "Login, renovação e encerramento de sessão (JWT)."},
    {"name": "usuarios", "description": "Cadastro de clientes e da equipe; perfil e exclusão (LGPD)."},
    {"name": "unidades", "description": "Unidades da rede e cardápio por unidade."},
    {"name": "produtos", "description": "CRUD de produtos (itens do cardápio)."},
    {"name": "estoque", "description": "Entradas, saídas e consulta de estoque por unidade."},
    {"name": "pedidos", "description": "Criação (com pagamento MOCK), consulta, filtros por canal e status."},
    {"name": "pagamentos", "description": "Novas tentativas, consulta, webhook e reconciliação."},
    {"name": "promocoes", "description": "Campanhas e cupons cadastrados pelo GERENTE."},
    {"name": "fidelidade", "description": "Consentimento, saldo, histórico e simulação de resgate."},
    {"name": "auditoria", "description": "Log de ações sensíveis (GERENTE)."},
    {"name": "sistema", "description": "Saúde da aplicação."},
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app import seed
    from app.migracoes import migrar

    if settings.MIGRAR_AO_INICIAR:
        migrar(engine)
    db = SessionLocal()
    try:
        if settings.SEED_AO_INICIAR and seed.popular(db):
            log.info("Banco vazio: dados de exemplo carregados (senha padrão: %s)", seed.SENHA_PADRAO)
        else:
            seed.garantir_perfis(db)
            db.commit()
    finally:
        db.close()

    tarefa = None
    if settings.JOB_INTERVALO_SEGUNDOS > 0:
        from app.jobs import loop_periodico
        tarefa = asyncio.create_task(loop_periodico(settings.JOB_INTERVALO_SEGUNDOS))
    yield
    if tarefa:
        tarefa.cancel()


app = FastAPI(
    title=settings.APP_NOME,
    version=settings.APP_VERSAO,
    description=(
        "API de estudo da Raízes do Nordeste, rede fictícia de lanchonetes nordestinas. Fluxo principal: "
        "**pedido → pagamento MOCK → atualização de status**.\n\n"
        "Autentique em `POST /auth/login` e use o botão **Authorize** com o `accessToken`. "
        "Usuários de exemplo: gerente@rede.com, atendente@rede.com, totem@rede.com, "
        "cozinha@rede.com, maria@email.com (senha `Senha@123`).\n\n"
        "Todas as falhas seguem o mesmo JSON de erro (schema `Erro`)."
    ),
    openapi_tags=TAGS,
    lifespan=lifespan,
)

registrar_handlers(app)


@app.middleware("http")
async def trace_e_log(request: Request, call_next):
    request.state.trace_id = request.headers.get("X-Trace-Id") or str(uuid.uuid4())
    inicio = time.perf_counter()
    resposta = await call_next(request)
    duracao = (time.perf_counter() - inicio) * 1000
    resposta.headers["X-Trace-Id"] = request.state.trace_id
    log.info("%s %s -> %s (%.1f ms) trace=%s", request.method, request.url.path,
             resposta.status_code, duracao, request.state.trace_id)
    return resposta


for modulo in (auth, usuarios, unidades, produtos, estoque, pedidos, pagamentos, promocoes, fidelidade, auditoria):
    app.include_router(modulo.router)


@app.get("/health", tags=["sistema"], summary="Saúde da API, do banco e do gateway")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        banco = "OK"
    except Exception:
        banco = "INDISPONIVEL"
    circuito = obter_gateway().estado_circuito
    status = "OK" if banco == "OK" else "DEGRADADO"
    return JSONResponse({"status": status, "banco": banco, "gatewayPagamento": {"circuito": circuito},
                         "versao": settings.APP_VERSAO}, status_code=200 if banco == "OK" else 503)
