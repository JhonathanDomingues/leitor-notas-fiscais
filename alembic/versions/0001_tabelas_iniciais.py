"""tabelas iniciais

Revision ID: 0001
Revises:
Create Date: 2026-12-09 18:19:41.642649
"""
import sqlalchemy as sa

from alembic import op

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('notas',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('nome_arquivo', sa.String(length=255), nullable=False),
    sa.Column('content_type', sa.String(length=64), nullable=False),
    sa.Column('tamanho_bytes', sa.Integer(), nullable=False),
    sa.Column('storage_chave', sa.String(length=255), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('tentativas', sa.Integer(), nullable=False),
    sa.Column('erro', sa.Text(), nullable=True),
    sa.Column('origem_texto', sa.String(length=20), nullable=True),
    sa.Column('motor_ocr', sa.String(length=30), nullable=True),
    sa.Column('texto_extraido', sa.Text(), nullable=True),
    sa.Column('confianca', sa.Float(), nullable=True),
    sa.Column('confianca_ocr', sa.Float(), nullable=True),
    sa.Column('emissor_razao_social', sa.String(length=255), nullable=True),
    sa.Column('emissor_cnpj', sa.String(length=14), nullable=True),
    sa.Column('emissor_cnpj_valido', sa.Boolean(), nullable=True),
    sa.Column('data_emissao', sa.DateTime(), nullable=True),
    sa.Column('subtotal_centavos', sa.BigInteger(), nullable=True),
    sa.Column('desconto_centavos', sa.BigInteger(), nullable=True),
    sa.Column('total_centavos', sa.BigInteger(), nullable=True),
    sa.Column('forma_pagamento', sa.String(length=30), nullable=True),
    sa.Column('chave_acesso', sa.String(length=44), nullable=True),
    sa.Column('chave_acesso_valida', sa.Boolean(), nullable=True),
    sa.Column('modelo_documento', sa.String(length=20), nullable=True),
    sa.Column('categoria', sa.String(length=30), nullable=True),
    sa.Column('categoria_origem', sa.String(length=30), nullable=True),
    sa.Column('alertas', sa.JSON(), nullable=False),
    sa.Column('criado_em', sa.DateTime(timezone=True), nullable=False),
    sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=False),
    sa.Column('processado_em', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_notas_categoria', 'notas', ['categoria'], unique=False)
    op.create_index('ix_notas_data_emissao', 'notas', ['data_emissao'], unique=False)
    op.create_index('ix_notas_emissor_cnpj', 'notas', ['emissor_cnpj'], unique=False)
    op.create_index('ix_notas_sha256', 'notas', ['sha256'], unique=True)
    op.create_index('ix_notas_status', 'notas', ['status'], unique=False)

    op.create_table('itens_nota',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('nota_id', sa.String(length=36), nullable=False),
    sa.Column('ordem', sa.Integer(), nullable=False),
    sa.Column('numero', sa.Integer(), nullable=True),
    sa.Column('codigo', sa.String(length=20), nullable=True),
    sa.Column('descricao', sa.String(length=255), nullable=False),
    sa.Column('quantidade_milesimos', sa.BigInteger(), nullable=False),
    sa.Column('unidade', sa.String(length=10), nullable=True),
    sa.Column('valor_unitario_centavos', sa.BigInteger(), nullable=False),
    sa.Column('valor_total_centavos', sa.BigInteger(), nullable=False),
    sa.ForeignKeyConstraint(['nota_id'], ['notas.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_itens_nota_nota_id', 'itens_nota', ['nota_id'], unique=False)



def downgrade() -> None:
    op.drop_index('ix_itens_nota_nota_id', table_name='itens_nota')

    op.drop_table('itens_nota')
    op.drop_index('ix_notas_status', table_name='notas')
    op.drop_index('ix_notas_sha256', table_name='notas')
    op.drop_index('ix_notas_emissor_cnpj', table_name='notas')
    op.drop_index('ix_notas_data_emissao', table_name='notas')
    op.drop_index('ix_notas_categoria', table_name='notas')

    op.drop_table('notas')
