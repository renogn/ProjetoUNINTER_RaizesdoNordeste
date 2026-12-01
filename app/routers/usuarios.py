import secrets

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.database import agora, get_db
from app.enums import Perfil
from app.errors import AppError, conflito, nao_encontrado, validacao
from app.models import ConsentimentoLGPD, PerfilAcesso, TokenRefresh, Unidade, Usuario
from app.paginacao import Paginacao, envelope, paginar
from app.schemas import (
    Pagina, UsuarioAtualizacaoIn, UsuarioCadastroIn, UsuarioInternoIn, UsuarioOut, erros,
)
from app.security import exigir_perfis, hash_senha, usuario_atual, verificar_senha
from app.services import auditoria, fidelidade_service

router = APIRouter(prefix="/usuarios", tags=["usuarios"])


def _out(u: Usuario) -> dict:
    return UsuarioOut(id=u.id, nome=u.nome, email=u.email, telefone=u.telefone, perfil=u.perfil,
                      unidade_id=u.unidade_id, ativo=u.ativo, criado_em=u.criado_em
                      ).model_dump(mode="json", by_alias=True)


def _perfil_id(db: Session, perfil: Perfil) -> int:
    return db.scalar(select(PerfilAcesso.id).where(PerfilAcesso.nome == perfil.value))


def _email_livre(db: Session, email: str, exceto_id: int | None = None) -> None:
    existente = db.scalar(select(Usuario.id).where(Usuario.email == email))
    if existente is not None and existente != exceto_id:
        raise conflito("EMAIL_JA_CADASTRADO", "Este e-mail já está cadastrado.")


@router.post("", status_code=201, response_model=UsuarioOut, summary="Cadastrar cliente",
             responses=erros(409, 422))
def cadastrar_cliente(dados: UsuarioCadastroIn, request: Request, response: Response,
                      db: Session = Depends(get_db)):
    email = dados.email.lower()
    _email_livre(db, email)
    usuario = Usuario(perfil_id=_perfil_id(db, Perfil.CLIENTE), nome=dados.nome, email=email,
                      telefone=dados.telefone, senha_hash=hash_senha(dados.senha))
    db.add(usuario)
    db.flush()
    db.add(ConsentimentoLGPD(usuario_id=usuario.id, finalidade="TERMOS_USO",
                             versao_termo=dados.versao_termo, concedido=True))
    auditoria.registrar(db, "USUARIO_CADASTRADO", "usuario", usuario.id, usuario.id,
                        depois={"perfil": "CLIENTE"}, request=request)
    db.commit()
    response.headers["Location"] = f"/usuarios/{usuario.id}"
    return _out(usuario)


@router.post("/internos", status_code=201, response_model=UsuarioOut,
             summary="Cadastrar usuário da equipe (GERENTE)", responses=erros(401, 403, 404, 409, 422))
def cadastrar_interno(dados: UsuarioInternoIn, request: Request, response: Response,
                      gerente: Usuario = Depends(exigir_perfis(Perfil.GERENTE)),
                      db: Session = Depends(get_db)):
    if dados.perfil == Perfil.CLIENTE:
        raise validacao("perfil", "Use POST /usuarios para cadastrar clientes.")
    if dados.perfil in (Perfil.ATENDENTE, Perfil.COZINHA) and dados.unidade_id is None:
        raise validacao("unidadeId", "Campo obrigatório para ATENDENTE e COZINHA.")
    if dados.unidade_id is not None and db.get(Unidade, dados.unidade_id) is None:
        raise nao_encontrado("Unidade")
    email = dados.email.lower()
    _email_livre(db, email)
    usuario = Usuario(perfil_id=_perfil_id(db, dados.perfil), unidade_id=dados.unidade_id,
                      nome=dados.nome, email=email, senha_hash=hash_senha(dados.senha))
    db.add(usuario)
    db.flush()
    auditoria.registrar(db, "USUARIO_INTERNO_CADASTRADO", "usuario", usuario.id, gerente.id,
                        depois={"perfil": dados.perfil.value, "unidadeId": dados.unidade_id}, request=request)
    db.commit()
    response.headers["Location"] = f"/usuarios/{usuario.id}"
    return _out(usuario)


@router.get("/me", response_model=UsuarioOut, summary="Consultar meu perfil", responses=erros(401))
def meu_perfil(usuario: Usuario = Depends(usuario_atual)):
    return _out(usuario)


@router.patch("/me", response_model=UsuarioOut, summary="Atualizar meu perfil",
              responses=erros(401, 409, 422))
def atualizar_perfil(dados: UsuarioAtualizacaoIn, request: Request,
                     usuario: Usuario = Depends(usuario_atual), db: Session = Depends(get_db)):
    usuario = db.merge(usuario)
    alterados = dados.model_dump(exclude_unset=True)
    if "nova_senha" in alterados:
        if not dados.senha_atual or not verificar_senha(dados.senha_atual, usuario.senha_hash):
            raise AppError(422, "VALIDACAO_INVALIDA", "Um ou mais campos são inválidos.",
                           [{"campo": "senhaAtual", "mensagem": "Senha atual incorreta."}])
        usuario.senha_hash = hash_senha(dados.nova_senha)
        db.execute(update(TokenRefresh).where(TokenRefresh.usuario_id == usuario.id).values(revogado=True))
    if dados.email is not None:
        _email_livre(db, dados.email.lower(), usuario.id)
        usuario.email = dados.email.lower()
    if dados.nome is not None:
        usuario.nome = dados.nome
    if "telefone" in alterados:
        usuario.telefone = dados.telefone
    auditoria.registrar(db, "USUARIO_ATUALIZADO", "usuario", usuario.id, usuario.id,
                        depois={"campos": sorted(k for k in alterados if k != "senha_atual")}, request=request)
    db.commit()
    return _out(usuario)


@router.delete("/me", status_code=204, summary="Excluir minha conta (anonimização LGPD)",
               responses=erros(401, 403))
def excluir_conta(request: Request, usuario: Usuario = Depends(exigir_perfis(Perfil.CLIENTE)),
                  db: Session = Depends(get_db)):
    usuario = db.merge(usuario)
    usuario.nome = "Usuário anonimizado"
    usuario.email = f"anonimo-{usuario.id}@anonimizado.local"
    usuario.telefone = None
    usuario.senha_hash = hash_senha(secrets.token_urlsafe(24))
    usuario.ativo = False
    usuario.anonimizado_em = agora()
    db.execute(update(TokenRefresh).where(TokenRefresh.usuario_id == usuario.id).values(revogado=True))
    if fidelidade_service.consentimento_vigente(db, usuario.id):
        fidelidade_service.registrar_consentimento(db, usuario.id, False, "EXCLUSAO_CONTA")
    auditoria.registrar(db, "USUARIO_ANONIMIZADO", "usuario", usuario.id, usuario.id, request=request)
    db.commit()
    return Response(status_code=204)


@router.get("", response_model=Pagina[UsuarioOut], summary="Listar usuários (GERENTE)",
            responses=erros(400, 401, 403))
def listar(pag: Paginacao = Depends(), perfil: Perfil | None = None, unidade_id: int | None = Query(None, alias="unidadeId"),
           ativo: bool | None = None, q: str | None = Query(None, max_length=100),
           _: Usuario = Depends(exigir_perfis(Perfil.GERENTE)), db: Session = Depends(get_db)):
    consulta = select(Usuario).join(PerfilAcesso).order_by(Usuario.id)
    if perfil is not None:
        consulta = consulta.where(PerfilAcesso.nome == perfil.value)
    if unidade_id is not None:
        consulta = consulta.where(Usuario.unidade_id == unidade_id)
    if ativo is not None:
        consulta = consulta.where(Usuario.ativo.is_(ativo))
    if q:
        consulta = consulta.where(or_(Usuario.nome.ilike(f"%{q}%"), Usuario.email.ilike(f"%{q}%")))
    itens, meta = paginar(db, consulta, pag)
    return envelope([_out(u) for u in itens], meta)
