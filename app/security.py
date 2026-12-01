#Hash de senha (bcrypt), JWT de acesso, refresh token opaco e dependências de permissão.
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.enums import Perfil
from app.errors import AppError, acesso_negado
from app.models import Usuario

_bearer = HTTPBearer(auto_error=False, description="Access token JWT obtido em POST /auth/login")


def hash_senha(senha: str) -> str:
    return bcrypt.hashpw(senha.encode(), bcrypt.gensalt()).decode()


def verificar_senha(senha: str, senha_hash: str) -> bool:
    try:
        return bcrypt.checkpw(senha.encode(), senha_hash.encode())
    except ValueError:
        return False


def criar_access_token(usuario: Usuario) -> str:
    instante = datetime.now(timezone.utc)  # JWT exige instante com fuso
    payload = {
        "sub": str(usuario.id),
        "perfil": usuario.perfil.value,
        "unidadeId": usuario.unidade_id,
        "type": "access",
        "iat": int(instante.timestamp()),
        "exp": instante + timedelta(minutes=settings.ACCESS_TOKEN_MINUTOS),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITMO)


def novo_refresh_token() -> tuple[str, str]:
    #Retorna (token em claro para o cliente, hash SHA-256 para o banco).
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _decodificar(token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITMO])
    except jwt.ExpiredSignatureError:
        raise AppError(401, "TOKEN_EXPIRADO", "O token de acesso expirou.",
                       headers={"WWW-Authenticate": "Bearer"})
    except jwt.InvalidTokenError:
        raise AppError(401, "TOKEN_INVALIDO", "Token de acesso inválido.",
                       headers={"WWW-Authenticate": "Bearer"})
    if payload.get("type") != "access":
        raise AppError(401, "TOKEN_INVALIDO", "Token de acesso inválido.")
    return payload


def usuario_atual(
    request: Request,
    credenciais: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Usuario:
    if credenciais is None:
        raise AppError(401, "NAO_AUTENTICADO", "Autenticação necessária.",
                       headers={"WWW-Authenticate": "Bearer"})
    payload = _decodificar(credenciais.credentials)
    usuario = db.get(Usuario, int(payload["sub"]))
    if usuario is None or not usuario.ativo:
        raise AppError(401, "TOKEN_INVALIDO", "Usuário do token não está ativo.")
    request.state.usuario_id = usuario.id
    return usuario


def exigir_perfis(*perfis: Perfil):
    #Dependência que libera a rota só para os perfis informados.

    def _verificar(usuario: Usuario = Depends(usuario_atual)) -> Usuario:
        if usuario.perfil not in perfis:
            raise acesso_negado()
        return usuario

    return _verificar
