"""Esquema inicial: todas as tabelas, chaves, índices e restrições CHECK do modelo de dados.

Revision ID: 0001
Revises: 
Create Date: 2026-11-30 21:41:04.014970

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0001'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('idempotencia',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('chave', sa.String(length=80), nullable=False),
    sa.Column('escopo', sa.String(length=80), nullable=False),
    sa.Column('hash_payload', sa.String(length=64), nullable=False),
    sa.Column('status_code', sa.Integer(), nullable=True),
    sa.Column('resposta', sa.Text(), nullable=True),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.Column('expira_em', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('chave', 'escopo', name='uq_idempotencia')
    )
    op.create_table('insumo',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('nome', sa.String(length=120), nullable=False),
    sa.Column('unidade_medida', sa.String(length=10), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('nome')
    )
    op.create_table('item_cardapio',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('nome', sa.String(length=120), nullable=False),
    sa.Column('descricao', sa.String(length=255), nullable=True),
    sa.Column('preco_base', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('ativo', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('perfil',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('nome', sa.String(length=20), nullable=False),
    sa.CheckConstraint("nome IN ('CLIENTE', 'ATENDENTE', 'COZINHA', 'GERENTE')", name='ck_perfil_nome'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('nome')
    )
    op.create_table('unidade',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('nome', sa.String(length=120), nullable=False),
    sa.Column('cnpj', sa.String(length=18), nullable=False),
    sa.Column('endereco', sa.String(length=255), nullable=False),
    sa.Column('ativa', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('cnpj')
    )
    op.create_table('cardapio_unidade',
    sa.Column('unidade_id', sa.Integer(), nullable=False),
    sa.Column('item_id', sa.Integer(), nullable=False),
    sa.Column('preco', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('disponivel', sa.Boolean(), nullable=False),
    sa.CheckConstraint('preco >= 0', name='ck_cardapio_preco'),
    sa.ForeignKeyConstraint(['item_id'], ['item_cardapio.id'], ),
    sa.ForeignKeyConstraint(['unidade_id'], ['unidade.id'], ),
    sa.PrimaryKeyConstraint('unidade_id', 'item_id')
    )
    op.create_table('estoque_unidade',
    sa.Column('unidade_id', sa.Integer(), nullable=False),
    sa.Column('insumo_id', sa.Integer(), nullable=False),
    sa.Column('qtd_disponivel', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('qtd_reservada', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('qtd_minima', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.CheckConstraint('qtd_disponivel >= 0', name='ck_estoque_disponivel'),
    sa.CheckConstraint('qtd_reservada <= qtd_disponivel', name='ck_estoque_reservada_max'),
    sa.CheckConstraint('qtd_reservada >= 0', name='ck_estoque_reservada_min'),
    sa.ForeignKeyConstraint(['insumo_id'], ['insumo.id'], ),
    sa.ForeignKeyConstraint(['unidade_id'], ['unidade.id'], ),
    sa.PrimaryKeyConstraint('unidade_id', 'insumo_id')
    )
    op.create_table('ficha_tecnica',
    sa.Column('item_id', sa.Integer(), nullable=False),
    sa.Column('insumo_id', sa.Integer(), nullable=False),
    sa.Column('quantidade', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.CheckConstraint('quantidade > 0', name='ck_ficha_qtd'),
    sa.ForeignKeyConstraint(['insumo_id'], ['insumo.id'], ),
    sa.ForeignKeyConstraint(['item_id'], ['item_cardapio.id'], ),
    sa.PrimaryKeyConstraint('item_id', 'insumo_id')
    )
    op.create_table('promocao',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('unidade_id', sa.Integer(), nullable=True),
    sa.Column('produto_id', sa.Integer(), nullable=True),
    sa.Column('codigo', sa.String(length=30), nullable=True),
    sa.Column('nome', sa.String(length=120), nullable=False),
    sa.Column('tipo', sa.String(length=12), nullable=False),
    sa.Column('valor', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('canal', sa.String(length=10), nullable=True),
    sa.Column('inicio', sa.Date(), nullable=False),
    sa.Column('fim', sa.Date(), nullable=False),
    sa.Column('prioridade', sa.Integer(), nullable=False),
    sa.Column('cumulativa', sa.Boolean(), nullable=False),
    sa.Column('ativa', sa.Boolean(), nullable=False),
    sa.CheckConstraint("tipo IN ('PERCENTUAL', 'VALOR_FIXO')", name='ck_promocao_tipo'),
    sa.CheckConstraint('valor > 0', name='ck_promocao_valor'),
    sa.ForeignKeyConstraint(['produto_id'], ['item_cardapio.id'], ),
    sa.ForeignKeyConstraint(['unidade_id'], ['unidade.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('codigo')
    )
    op.create_table('usuario',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('perfil_id', sa.Integer(), nullable=False),
    sa.Column('unidade_id', sa.Integer(), nullable=True),
    sa.Column('nome', sa.String(length=120), nullable=False),
    sa.Column('email', sa.String(length=160), nullable=False),
    sa.Column('telefone', sa.String(length=20), nullable=True),
    sa.Column('senha_hash', sa.String(length=100), nullable=False),
    sa.Column('ativo', sa.Boolean(), nullable=False),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.Column('anonimizado_em', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['perfil_id'], ['perfil.id'], ),
    sa.ForeignKeyConstraint(['unidade_id'], ['unidade.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('usuario', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_usuario_email'), ['email'], unique=True)

    op.create_table('auditoria_log',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('usuario_id', sa.Integer(), nullable=True),
    sa.Column('acao', sa.String(length=40), nullable=False),
    sa.Column('entidade', sa.String(length=40), nullable=False),
    sa.Column('entidade_id', sa.String(length=40), nullable=True),
    sa.Column('dados_antes', sa.Text(), nullable=True),
    sa.Column('dados_depois', sa.Text(), nullable=True),
    sa.Column('ip', sa.String(length=45), nullable=True),
    sa.Column('trace_id', sa.String(length=36), nullable=True),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['usuario_id'], ['usuario.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('auditoria_log', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_auditoria_log_acao'), ['acao'], unique=False)
        batch_op.create_index(batch_op.f('ix_auditoria_log_criado_em'), ['criado_em'], unique=False)
        batch_op.create_index(batch_op.f('ix_auditoria_log_usuario_id'), ['usuario_id'], unique=False)

    op.create_table('consentimento_lgpd',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('usuario_id', sa.Integer(), nullable=False),
    sa.Column('finalidade', sa.String(length=30), nullable=False),
    sa.Column('versao_termo', sa.String(length=20), nullable=False),
    sa.Column('concedido', sa.Boolean(), nullable=False),
    sa.Column('registrado_em', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['usuario_id'], ['usuario.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('consentimento_lgpd', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_consentimento_lgpd_usuario_id'), ['usuario_id'], unique=False)

    op.create_table('conta_fidelidade',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('usuario_id', sa.Integer(), nullable=False),
    sa.Column('saldo_pontos', sa.Integer(), nullable=False),
    sa.Column('criada_em', sa.DateTime(), nullable=False),
    sa.CheckConstraint('saldo_pontos >= 0', name='ck_conta_saldo'),
    sa.ForeignKeyConstraint(['usuario_id'], ['usuario.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('usuario_id')
    )
    op.create_table('pedido',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('codigo', sa.String(length=30), nullable=False),
    sa.Column('unidade_id', sa.Integer(), nullable=False),
    sa.Column('cliente_id', sa.Integer(), nullable=True),
    sa.Column('atendente_id', sa.Integer(), nullable=True),
    sa.Column('canal_pedido', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=25), nullable=False),
    sa.Column('forma_pagamento', sa.String(length=10), nullable=False),
    sa.Column('subtotal', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('desconto', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('pontos_resgatados', sa.Integer(), nullable=False),
    sa.Column('desconto_pontos', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('total', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('chave_idempotencia', sa.String(length=80), nullable=False),
    sa.Column('expira_em', sa.DateTime(), nullable=True),
    sa.Column('motivo_cancelamento', sa.String(length=255), nullable=True),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.Column('atualizado_em', sa.DateTime(), nullable=False),
    sa.CheckConstraint("canal_pedido IN ('APP', 'TOTEM', 'BALCAO', 'PICKUP', 'WEB')", name='ck_pedido_canal'),
    sa.CheckConstraint("status IN ('AGUARDANDO_PAGAMENTO', 'EM_PREPARO', 'PRONTO', 'ENTREGUE', 'CANCELADO')", name='ck_pedido_status'),
    sa.CheckConstraint('total >= 0', name='ck_pedido_total'),
    sa.ForeignKeyConstraint(['atendente_id'], ['usuario.id'], ),
    sa.ForeignKeyConstraint(['cliente_id'], ['usuario.id'], ),
    sa.ForeignKeyConstraint(['unidade_id'], ['unidade.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('codigo')
    )
    with op.batch_alter_table('pedido', schema=None) as batch_op:
        batch_op.create_index('ix_pedido_canal_status', ['canal_pedido', 'status'], unique=False)
        batch_op.create_index(batch_op.f('ix_pedido_cliente_id'), ['cliente_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pedido_criado_em'), ['criado_em'], unique=False)
        batch_op.create_index('ix_pedido_status_expira', ['status', 'expira_em'], unique=False)
        batch_op.create_index('ix_pedido_unidade_status', ['unidade_id', 'status'], unique=False)

    op.create_table('token_refresh',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('usuario_id', sa.Integer(), nullable=False),
    sa.Column('hash_token', sa.String(length=64), nullable=False),
    sa.Column('expira_em', sa.DateTime(), nullable=False),
    sa.Column('revogado', sa.Boolean(), nullable=False),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['usuario_id'], ['usuario.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('hash_token')
    )
    with op.batch_alter_table('token_refresh', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_token_refresh_usuario_id'), ['usuario_id'], unique=False)

    op.create_table('historico_status_pedido',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('pedido_id', sa.Integer(), nullable=False),
    sa.Column('usuario_id', sa.Integer(), nullable=True),
    sa.Column('status_anterior', sa.String(length=25), nullable=True),
    sa.Column('status_novo', sa.String(length=25), nullable=False),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['pedido_id'], ['pedido.id'], ),
    sa.ForeignKeyConstraint(['usuario_id'], ['usuario.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('historico_status_pedido', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_historico_status_pedido_pedido_id'), ['pedido_id'], unique=False)

    op.create_table('item_pedido',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('pedido_id', sa.Integer(), nullable=False),
    sa.Column('item_id', sa.Integer(), nullable=False),
    sa.Column('promocao_id', sa.Integer(), nullable=True),
    sa.Column('quantidade', sa.Integer(), nullable=False),
    sa.Column('preco_unitario', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('desconto', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('subtotal', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.CheckConstraint('quantidade > 0', name='ck_item_pedido_qtd'),
    sa.ForeignKeyConstraint(['item_id'], ['item_cardapio.id'], ),
    sa.ForeignKeyConstraint(['pedido_id'], ['pedido.id'], ),
    sa.ForeignKeyConstraint(['promocao_id'], ['promocao.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('item_pedido', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_item_pedido_pedido_id'), ['pedido_id'], unique=False)

    op.create_table('movimento_estoque',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('unidade_id', sa.Integer(), nullable=False),
    sa.Column('insumo_id', sa.Integer(), nullable=False),
    sa.Column('pedido_id', sa.Integer(), nullable=True),
    sa.Column('usuario_id', sa.Integer(), nullable=True),
    sa.Column('tipo', sa.String(length=12), nullable=False),
    sa.Column('quantidade', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('motivo', sa.String(length=30), nullable=True),
    sa.Column('observacao', sa.String(length=255), nullable=True),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.CheckConstraint("tipo IN ('ENTRADA', 'SAIDA', 'RESERVA', 'LIBERACAO', 'AJUSTE')", name='ck_movimento_tipo'),
    sa.CheckConstraint('quantidade > 0', name='ck_movimento_qtd'),
    sa.ForeignKeyConstraint(['pedido_id'], ['pedido.id'], ),
    sa.ForeignKeyConstraint(['unidade_id', 'insumo_id'], ['estoque_unidade.unidade_id', 'estoque_unidade.insumo_id'], ),
    sa.ForeignKeyConstraint(['usuario_id'], ['usuario.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('movimento_estoque', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_movimento_estoque_pedido_id'), ['pedido_id'], unique=False)
        batch_op.create_index('ix_movimento_unidade_insumo', ['unidade_id', 'insumo_id'], unique=False)

    op.create_table('movimento_pontos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('conta_id', sa.Integer(), nullable=False),
    sa.Column('pedido_id', sa.Integer(), nullable=True),
    sa.Column('tipo', sa.String(length=10), nullable=False),
    sa.Column('pontos', sa.Integer(), nullable=False),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.CheckConstraint("tipo IN ('ACUMULO', 'RESGATE', 'ESTORNO')", name='ck_mov_pontos_tipo'),
    sa.ForeignKeyConstraint(['conta_id'], ['conta_fidelidade.id'], ),
    sa.ForeignKeyConstraint(['pedido_id'], ['pedido.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('movimento_pontos', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_movimento_pontos_conta_id'), ['conta_id'], unique=False)

    op.create_table('pagamento',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('pedido_id', sa.Integer(), nullable=False),
    sa.Column('metodo', sa.String(length=10), nullable=False),
    sa.Column('valor', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('tentativa', sa.Integer(), nullable=False),
    sa.Column('chave_idempotencia', sa.String(length=40), nullable=False),
    sa.Column('referencia_externa', sa.String(length=60), nullable=True),
    sa.Column('motivo', sa.String(length=60), nullable=True),
    sa.Column('payload_resposta', sa.Text(), nullable=True),
    sa.Column('criado_em', sa.DateTime(), nullable=False),
    sa.Column('processado_em', sa.DateTime(), nullable=True),
    sa.CheckConstraint("status IN ('PENDENTE', 'APROVADO', 'NEGADO', 'ESTORNADO')", name='ck_pagamento_status'),
    sa.ForeignKeyConstraint(['pedido_id'], ['pedido.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('chave_idempotencia'),
    sa.UniqueConstraint('pedido_id', 'tentativa', name='uq_pagamento_tentativa')
    )
    with op.batch_alter_table('pagamento', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pagamento_pedido_id'), ['pedido_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pagamento_referencia_externa'), ['referencia_externa'], unique=False)
        batch_op.create_index('ix_pagamento_status', ['status'], unique=False)



def downgrade() -> None:
    with op.batch_alter_table('pagamento', schema=None) as batch_op:
        batch_op.drop_index('ix_pagamento_status')
        batch_op.drop_index(batch_op.f('ix_pagamento_referencia_externa'))
        batch_op.drop_index(batch_op.f('ix_pagamento_pedido_id'))

    op.drop_table('pagamento')
    with op.batch_alter_table('movimento_pontos', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_movimento_pontos_conta_id'))

    op.drop_table('movimento_pontos')
    with op.batch_alter_table('movimento_estoque', schema=None) as batch_op:
        batch_op.drop_index('ix_movimento_unidade_insumo')
        batch_op.drop_index(batch_op.f('ix_movimento_estoque_pedido_id'))

    op.drop_table('movimento_estoque')
    with op.batch_alter_table('item_pedido', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_item_pedido_pedido_id'))

    op.drop_table('item_pedido')
    with op.batch_alter_table('historico_status_pedido', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_historico_status_pedido_pedido_id'))

    op.drop_table('historico_status_pedido')
    with op.batch_alter_table('token_refresh', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_token_refresh_usuario_id'))

    op.drop_table('token_refresh')
    with op.batch_alter_table('pedido', schema=None) as batch_op:
        batch_op.drop_index('ix_pedido_unidade_status')
        batch_op.drop_index('ix_pedido_status_expira')
        batch_op.drop_index(batch_op.f('ix_pedido_criado_em'))
        batch_op.drop_index(batch_op.f('ix_pedido_cliente_id'))
        batch_op.drop_index('ix_pedido_canal_status')

    op.drop_table('pedido')
    op.drop_table('conta_fidelidade')
    with op.batch_alter_table('consentimento_lgpd', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_consentimento_lgpd_usuario_id'))

    op.drop_table('consentimento_lgpd')
    with op.batch_alter_table('auditoria_log', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_auditoria_log_usuario_id'))
        batch_op.drop_index(batch_op.f('ix_auditoria_log_criado_em'))
        batch_op.drop_index(batch_op.f('ix_auditoria_log_acao'))

    op.drop_table('auditoria_log')
    with op.batch_alter_table('usuario', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_usuario_email'))

    op.drop_table('usuario')
    op.drop_table('promocao')
    op.drop_table('ficha_tecnica')
    op.drop_table('estoque_unidade')
    op.drop_table('cardapio_unidade')
    op.drop_table('unidade')
    op.drop_table('perfil')
    op.drop_table('item_cardapio')
    op.drop_table('insumo')
    op.drop_table('idempotencia')
