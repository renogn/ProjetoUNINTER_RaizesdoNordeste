"""Padrão único de erro da API e os handlers que o aplicam a todas as falhas."""
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.database import agora

log = logging.getLogger("api.erros")


class AppError(Exception):
    """Erro de negócio ou de acesso, convertido no JSON padrão pelo handler."""

    def __init__(
        self,
        status: int,
        codigo: str,
        mensagem: str,
        detalhes: list[dict[str, str]] | None = None,
        contexto: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(mensagem)
        self.status = status
        self.codigo = codigo
        self.mensagem = mensagem
        self.detalhes = detalhes or []
        self.contexto = contexto
        self.headers = headers


# Atalhos usados pelos serviços
def nao_encontrado(recurso: str = "Recurso") -> AppError:
    return AppError(404, "RECURSO_NAO_ENCONTRADO", f"{recurso} não encontrado.")


def acesso_negado(mensagem: str = "Seu perfil não tem permissão para esta ação.") -> AppError:
    return AppError(403, "ACESSO_NEGADO", mensagem)


def conflito(codigo: str, mensagem: str, detalhes=None, contexto=None) -> AppError:
    return AppError(409, codigo, mensagem, detalhes, contexto)


def validacao(campo: str, mensagem: str) -> AppError:
    return AppError(
        422, "VALIDACAO_INVALIDA", "Um ou mais campos são inválidos.",
        [{"campo": campo, "mensagem": mensagem}],
    )


def montar_erro(
    request: Request, status: int, codigo: str, mensagem: str,
    detalhes: list | None = None, contexto: dict | None = None,
) -> dict:
    return {
        "timestamp": agora().isoformat(timespec="seconds") + "Z",
        "status": status,
        "codigo": codigo,
        "mensagem": mensagem,
        "caminho": request.url.path,
        "detalhes": detalhes or [],
        "contexto": contexto,
        "traceId": getattr(request.state, "trace_id", None),
    }


def _campo(loc: tuple) -> str:
    """('body', 'itens', 0, 'produtoId') -> 'itens[0].produtoId'."""
    partes = [p for p in loc if p not in ("body", "query", "path", "header")]
    saida = ""
    for parte in partes:
        if isinstance(parte, int):
            saida += f"[{parte}]"
        else:
            saida += ("." if saida else "") + str(parte)
    return saida or str(loc[0]) if loc else ""


# Mensagens do Pydantic traduzidas para o padrão da API ({chave} vem do ctx do erro)
_TRADUCOES = {
    "missing": "Campo obrigatório.",
    "greater_than_equal": "Deve ser maior ou igual a {ge}.",
    "greater_than": "Deve ser maior que {gt}.",
    "less_than_equal": "Deve ser menor ou igual a {le}.",
    "less_than": "Deve ser menor que {lt}.",
    "multiple_of": "Deve ser múltiplo de {multiple_of}.",
    "string_too_short": "Deve ter ao menos {min_length} caractere(s).",
    "string_too_long": "Deve ter no máximo {max_length} caractere(s).",
    "string_pattern_mismatch": "Formato inválido.",
    "too_short": "Deve ter ao menos {min_length} item(ns).",
    "too_long": "Deve ter no máximo {max_length} item(ns).",
    "int_parsing": "Deve ser um número inteiro.",
    "int_type": "Deve ser um número inteiro.",
    "int_from_float": "Deve ser um número inteiro.",
    "float_parsing": "Deve ser um número.",
    "float_type": "Deve ser um número.",
    "decimal_parsing": "Deve ser um número.",
    "decimal_type": "Deve ser um número.",
    "decimal_max_places": "Deve ter no máximo {decimal_places} casa(s) decimal(is).",
    "decimal_max_digits": "Deve ter no máximo {max_digits} dígito(s).",
    "bool_parsing": "Deve ser verdadeiro ou falso.",
    "bool_type": "Deve ser verdadeiro ou falso.",
    "string_type": "Deve ser um texto.",
    "list_type": "Deve ser uma lista.",
    "model_attributes_type": "Deve ser um objeto JSON.",
    "dict_type": "Deve ser um objeto JSON.",
    "date_parsing": "Data inválida (use AAAA-MM-DD).",
    "date_from_datetime_parsing": "Data inválida (use AAAA-MM-DD).",
    "datetime_parsing": "Data e hora inválidas (use ISO 8601).",
    "datetime_from_date_parsing": "Data e hora inválidas (use ISO 8601).",
}


def _mensagem(err: dict) -> str:
    tipo = err.get("type", "")
    ctx = err.get("ctx", {}) or {}
    if tipo == "enum":
        esperado = str(ctx.get("expected", ""))
        esperado = esperado.replace("'", "").replace(" or ", ", ")
        return f"Valor inválido. Valores aceitos: {esperado}."
    if tipo in _TRADUCOES:
        try:
            return _TRADUCOES[tipo].format(**ctx)
        except (KeyError, IndexError):
            return "Valor inválido."
    msg = str(err.get("msg", "Valor inválido."))
    if tipo == "value_error" and "email" in msg.lower():
        return "E-mail inválido."
    return msg.removeprefix("Value error, ")


def registrar_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError):
        return JSONResponse(
            montar_erro(request, exc.status, exc.codigo, exc.mensagem, exc.detalhes, exc.contexto),
            status_code=exc.status,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validacao(request: Request, exc: RequestValidationError):
        erros = exc.errors()
        if any(e.get("type") == "json_invalid" for e in erros):
            return JSONResponse(
                montar_erro(request, 400, "REQUISICAO_MALFORMADA", "O corpo da requisição não é um JSON válido."),
                status_code=400,
            )
        detalhes = [{"campo": _campo(tuple(e.get("loc", ()))), "mensagem": _mensagem(e)} for e in erros]
        # Body inválido -> 422; query, path ou cabeçalho inválido -> 400
        if any(e.get("loc", ("",))[0] == "body" for e in erros):
            return JSONResponse(
                montar_erro(request, 422, "VALIDACAO_INVALIDA", "Um ou mais campos são inválidos.", detalhes),
                status_code=422,
            )
        return JSONResponse(
            montar_erro(request, 400, "PARAMETRO_INVALIDO", "Um ou mais parâmetros são inválidos.", detalhes),
            status_code=400,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        mapa = {
            401: ("NAO_AUTENTICADO", "Autenticação necessária."),
            403: ("ACESSO_NEGADO", "Acesso negado."),
            404: ("RECURSO_NAO_ENCONTRADO", "Recurso não encontrado."),
            405: ("METODO_NAO_PERMITIDO", "Método não permitido para esta rota."),
        }
        codigo, mensagem = mapa.get(exc.status_code, ("ERRO_HTTP", str(exc.detail)))
        return JSONResponse(
            montar_erro(request, exc.status_code, codigo, mensagem),
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def _interno(request: Request, exc: Exception):
        log.exception("Erro interno não tratado (traceId=%s)", getattr(request.state, "trace_id", None))
        return JSONResponse(
            montar_erro(request, 500, "ERRO_INTERNO", "Erro interno inesperado."),
            status_code=500,
        )
