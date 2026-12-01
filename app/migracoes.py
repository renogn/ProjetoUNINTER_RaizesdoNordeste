# Aplica as migrations do Alembic a partir da própria aplicação.
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

log = logging.getLogger("api.migracoes")

RAIZ = Path(__file__).resolve().parent.parent
REVISAO_INICIAL = "0001"


def config_alembic() -> Config:
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    cfg.attributes["configurar_log"] = False
    return cfg


def migrar(engine: Engine) -> None:
    cfg = config_alembic()
    tabelas = set(inspect(engine).get_table_names())
    if tabelas and "alembic_version" not in tabelas:
        # Banco criado antes das migrations: já tem o esquema inicial, então só registra a versão
        log.info("Banco existente sem controle de versão: registrando a revisão %s", REVISAO_INICIAL)
        command.stamp(cfg, REVISAO_INICIAL)
    command.upgrade(cfg, "head")
