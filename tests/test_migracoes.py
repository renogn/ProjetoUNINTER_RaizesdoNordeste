# Migrations: o esquema criado pelo Alembic deve ser o mesmo dos modelos.
from sqlalchemy import create_engine, inspect, text

from app import models  # noqa: F401
from app.database import Base
from app.migracoes import REVISAO_INICIAL, migrar


def _versao(engine) -> str:
    with engine.connect() as conexao:
        return conexao.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def _engine_temporario(tmp_path, nome: str):
    import app.database as database

    url = f"sqlite:///{tmp_path / nome}"
    return url, database.criar_engine(url)


def test_migration_cria_todas_as_tabelas(tmp_path, monkeypatch):
    url, engine = _engine_temporario(tmp_path, "novo.db")
    monkeypatch.setattr("app.database.engine", engine)
    monkeypatch.setattr("app.config.settings.DATABASE_URL", url)

    migrar(engine)

    tabelas = set(inspect(engine).get_table_names())
    assert set(Base.metadata.tables) <= tabelas
    assert _versao(engine) == REVISAO_INICIAL
    with engine.connect() as conexao:
        sql = conexao.execute(text("SELECT sql FROM sqlite_master WHERE name = 'pedido'")).scalar_one()
    assert "ck_pedido_canal" in sql  # restrições CHECK também vêm da migration

    migrar(engine)  # rodar de novo não faz nada
    assert _versao(engine) == REVISAO_INICIAL


def test_banco_antigo_sem_versao_e_reconhecido(tmp_path, monkeypatch):
    url, engine = _engine_temporario(tmp_path, "antigo.db")
    monkeypatch.setattr("app.database.engine", engine)
    monkeypatch.setattr("app.config.settings.DATABASE_URL", url)
    Base.metadata.create_all(engine)  # como os bancos criados antes das migrations

    migrar(engine)

    assert _versao(engine) == REVISAO_INICIAL
