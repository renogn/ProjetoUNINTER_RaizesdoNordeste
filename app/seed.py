from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import Perfil
from app.models import (
    CardapioUnidade, ConsentimentoLGPD, ContaFidelidade, EstoqueUnidade, FichaTecnica, Insumo,
    ItemCardapio, MovimentoPontos, PerfilAcesso, Unidade, Usuario,
)
from app.security import hash_senha

SENHA_PADRAO = "Senha@123"
D = Decimal


def garantir_perfis(db: Session) -> None:
    existentes = set(db.scalars(select(PerfilAcesso.nome)))
    for perfil in Perfil:
        if perfil.value not in existentes:
            db.add(PerfilAcesso(nome=perfil.value))
    db.flush()


def popular(db: Session) -> bool:
    garantir_perfis(db)
    if db.scalar(select(Unidade.id).limit(1)) is not None:
        db.commit()
        return False

    perfis = {p.nome: p.id for p in db.scalars(select(PerfilAcesso))}

    u1 = Unidade(nome="Unidade Recife (matriz)", cnpj="11.111.111/0001-11",
                 endereco="Rua da Aurora, 100 - Recife/PE", ativa=True)
    u2 = Unidade(nome="Unidade Ponta Negra", cnpj="22.222.222/0001-22",
                 endereco="Av. Engenheiro Roberto Freire, 2000 - Natal/RN", ativa=True)
    db.add_all([u1, u2])
    db.flush()

    senha = hash_senha(SENHA_PADRAO)
    usuarios = [
        Usuario(nome="Gerente Rede", email="gerente@rede.com", perfil_id=perfis["GERENTE"], senha_hash=senha),
        Usuario(nome="Ana Atendente", email="atendente@rede.com", perfil_id=perfis["ATENDENTE"],
                unidade_id=u1.id, senha_hash=senha),
        Usuario(nome="Totem Centro 01", email="totem@rede.com", perfil_id=perfis["ATENDENTE"],
                unidade_id=u1.id, senha_hash=senha),
        Usuario(nome="Carlos Cozinha", email="cozinha@rede.com", perfil_id=perfis["COZINHA"],
                unidade_id=u1.id, senha_hash=senha),
        Usuario(nome="Maria Souza", email="maria@email.com", perfil_id=perfis["CLIENTE"],
                telefone="+5584999990000", senha_hash=senha),
    ]
    db.add_all(usuarios)
    db.flush()
    maria = usuarios[-1]
    db.add_all([
        ConsentimentoLGPD(usuario_id=maria.id, finalidade="TERMOS_USO", versao_termo="2026-11", concedido=True),
        ConsentimentoLGPD(usuario_id=maria.id, finalidade="FIDELIDADE", versao_termo="2026-11", concedido=True),
    ])
    conta = ContaFidelidade(usuario_id=maria.id, saldo_pontos=300)
    db.add(conta)
    db.flush()
    db.add(MovimentoPontos(conta_id=conta.id, tipo="ACUMULO", pontos=300))

    insumos = {
        "pao": Insumo(nome="Pão francês", unidade_medida="un"),
        "ovo": Insumo(nome="Ovo de galinha", unidade_medida="un"),
        "queijo": Insumo(nome="Queijo mussarela", unidade_medida="kg"),
        "presunto": Insumo(nome="Presunto", unidade_medida="kg"),
        "goma": Insumo(nome="Goma de tapioca", unidade_medida="kg"),
        "flocao": Insumo(nome="Flocos de milho", unidade_medida="kg"),
        "salsicha": Insumo(nome="Salsicha", unidade_medida="kg"),
        "cafe": Insumo(nome="Pó de café", unidade_medida="kg"),
    }
    db.add_all(insumos.values())
    db.flush()

    produtos = {
        "tapioca": ItemCardapio(nome="Tapioca recheada", descricao="Tapioca recheada com queijo mussarela e presunto",
                                 preco_base=D("14.90")),
        "ovo": ItemCardapio(nome="Ovos mexidos", descricao="Porção individual", preco_base=D("5.00")),
        "cuscuz": ItemCardapio(nome="Cuscuz com Salsicha", descricao="Cuscuz acompanhado de salsicha", preco_base=D("12.90")),
        "cafe": ItemCardapio(nome="Xícara de Café", descricao="100ml de café preto",
                               preco_base=D("3.00")),
    }
    db.add_all(produtos.values())
    db.flush()

    fichas = [
        ("tapioca", "goma", "0.500"), ("tapioca", "queijo", "0.060"), ("tapioca", "presunto", "0.060"),
        ("ovo", "ovo", "2"), 
        ("cuscuz", "flocao", "0.300"), ("cuscuz", "salsicha", "0.100"), 
        ("cafe", "cafe", "0.008")
    ]
    db.add_all(FichaTecnica(item_id=produtos[p].id, insumo_id=insumos[i].id, quantidade=D(q)) for p, i, q in fichas)

    estoque = {
        u1.id: {"pao": "50", "ovo": "150", "queijo": "6", "presunto": "6", "goma": "50", "flocao": "30", "salsicha": "10", "cafe": "2"},
        u2.id: {"pao": "40", "ovo": "100", "queijo": "6", "presunto": "6", "goma": "30", "flocao": "20", "salsicha": "10", "cafe": "0"},
    }
    for unidade_id, itens in estoque.items():
        for chave, qtd in itens.items():
            db.add(EstoqueUnidade(unidade_id=unidade_id, insumo_id=insumos[chave].id,
                                  qtd_disponivel=D(qtd), qtd_reservada=D(0), qtd_minima=D("2")))

    for unidade in (u1, u2):
        for produto in produtos.values():
            db.add(CardapioUnidade(unidade_id=unidade.id, item_id=produto.id, preco=produto.preco_base))

    # Nenhuma promoção é criada aqui: o GERENTE cadastra pelo endpoint /promocoes
    db.commit()
    return True


if __name__ == "__main__":
    # Uso: python -m app.seed  (depois de alembic upgrade head)
    from app.database import SessionLocal

    sessao = SessionLocal()
    try:
        if popular(sessao):
            print(f"Dados iniciais carregados. Senha dos usuários de exemplo: {SENHA_PADRAO}")
        else:
            print("O banco já tem dados; nada foi alterado.")
    finally:
        sessao.close()
