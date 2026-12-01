from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import agora, get_db
from app.errors import AppError
from app.models import TokenRefresh, Usuario
from app.schemas import LoginIn, RefreshIn, TokenOut, erros
from app.security import (
    criar_access_token, hash_token, novo_refresh_token, usuario_atual, verificar_senha,
)
from app.services import auditoria

router = APIRouter(prefix="/auth", tags=["auth"])


def _emitir(db: Session, usuario: Usuario, com_usuario: bool) -> dict:
    token, hash_ = novo_refresh_token()
    db.add(TokenRefresh(usuario_id=usuario.id, hash_token=hash_,
                        expira_em=agora() + timedelta(days=settings.REFRESH_TOKEN_DIAS)))
    corpo = {
        "accessToken": criar_access_token(usuario),
        "refreshToken": token,
        "tokenType": "Bearer",
        "expiresIn": settings.ACCESS_TOKEN_MINUTOS * 60,
    }
    if com_usuario:
        corpo["usuario"] = {"id": usuario.id, "nome": usuario.nome,
                            "perfil": usuario.perfil.value, "unidadeId": usuario.unidade_id}
    return corpo


@router.post("/login", response_model=TokenOut, summary="Autenticar usuário",
             responses=erros(401, 422))
def login(dados: LoginIn, request: Request, db: Session = Depends(get_db)):
    usuario = db.scalar(select(Usuario).where(Usuario.email == dados.email.lower()))
    if usuario is None or not usuario.ativo or not verificar_senha(dados.senha, usuario.senha_hash):
        auditoria.registrar(db, "LOGIN_FALHA", "usuario", usuario.id if usuario else None,
                            depois={"email": dados.email}, request=request)
        db.commit()
        # Mensagem genérica: não revela se o e-mail existe
        raise AppError(401, "CREDENCIAIS_INVALIDAS", "E-mail ou senha inválidos.")
    corpo = _emitir(db, usuario, com_usuario=True)
    auditoria.registrar(db, "LOGIN_SUCESSO", "usuario", usuario.id, usuario.id, request=request)
    db.commit()
    return corpo


@router.post("/refresh", response_model=TokenOut, response_model_exclude_none=True,
             summary="Renovar tokens (rotação do refresh token)", responses=erros(401, 422))
def refresh(dados: RefreshIn, db: Session = Depends(get_db)):
    registro = db.scalar(select(TokenRefresh).where(TokenRefresh.hash_token == hash_token(dados.refresh_token)))
    if registro is None or registro.revogado:
        raise AppError(401, "TOKEN_INVALIDO", "Refresh token inválido ou revogado.")
    if registro.expira_em < agora():
        raise AppError(401, "TOKEN_EXPIRADO", "Refresh token expirado.")
    usuario = db.get(Usuario, registro.usuario_id)
    if usuario is None or not usuario.ativo:
        raise AppError(401, "TOKEN_INVALIDO", "Usuário inativo.")
    registro.revogado = True
    corpo = _emitir(db, usuario, com_usuario=False)
    db.commit()
    return corpo


@router.post("/logout", status_code=204, summary="Encerrar sessão (revoga o refresh token)",
             responses=erros(401, 422))
def logout(dados: RefreshIn, request: Request, usuario: Usuario = Depends(usuario_atual),
           db: Session = Depends(get_db)):
    registro = db.scalar(select(TokenRefresh).where(
        TokenRefresh.hash_token == hash_token(dados.refresh_token), TokenRefresh.usuario_id == usuario.id))
    if registro is not None:
        registro.revogado = True
    auditoria.registrar(db, "LOGOUT", "usuario", usuario.id, usuario.id, request=request)
    db.commit()
    return Response(status_code=204)
