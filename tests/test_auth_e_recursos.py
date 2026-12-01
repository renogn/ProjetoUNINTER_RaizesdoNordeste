"""Autenticação, permissões, CRUD com persistência, estoque, fidelidade, webhook e padrão de erro."""
import hashlib
import hmac
import json
import time

from app.config import settings
from tests.conftest import assert_erro, com_chave, pedido_maria


# ---------------------------------------------------------------- autenticação e permissões

def test_login_invalido_e_rotas_protegidas(client, h_maria):
    assert_erro(client.post("/auth/login", json={"email": "maria@email.com", "senha": "errada"}),
                401, "CREDENCIAIS_INVALIDAS")
    assert_erro(client.post("/auth/login", json={"email": "ninguem@email.com", "senha": "x"}),
                401, "CREDENCIAIS_INVALIDAS")
    assert_erro(client.get("/usuarios/me"), 401, "NAO_AUTENTICADO")
    assert_erro(client.get("/usuarios/me", headers={"Authorization": "Bearer abc.def.ghi"}), 401, "TOKEN_INVALIDO")
    assert_erro(client.get("/usuarios", headers=h_maria), 403, "ACESSO_NEGADO")
    assert client.get("/usuarios/me", headers=h_maria).json()["perfil"] == "CLIENTE"


def test_token_expirado(client):
    import jwt
    from datetime import datetime, timedelta, timezone

    vencido = jwt.encode({"sub": "5", "type": "access", "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
                         settings.JWT_SECRET, algorithm="HS256")
    assert_erro(client.get("/usuarios/me", headers={"Authorization": f"Bearer {vencido}"}), 401, "TOKEN_EXPIRADO")


def test_refresh_com_rotacao_e_logout(client):
    login = client.post("/auth/login", json={"email": "maria@email.com", "senha": "Senha@123"}).json()
    assert login["tokenType"] == "Bearer" and login["usuario"]["perfil"] == "CLIENTE"

    novo = client.post("/auth/refresh", json={"refreshToken": login["refreshToken"]})
    assert novo.status_code == 200 and "usuario" not in novo.json()
    # o refresh antigo foi revogado na rotação
    assert_erro(client.post("/auth/refresh", json={"refreshToken": login["refreshToken"]}), 401, "TOKEN_INVALIDO")

    h = {"Authorization": f"Bearer {novo.json()['accessToken']}"}
    assert client.post("/auth/logout", headers=h, json={"refreshToken": novo.json()["refreshToken"]}).status_code == 204
    assert_erro(client.post("/auth/refresh", json={"refreshToken": novo.json()["refreshToken"]}), 401, "TOKEN_INVALIDO")


def test_cadastro_de_cliente_e_senha_com_hash(client, db):
    from app.models import Usuario

    corpo = {"nome": "Paula Lima", "email": "Paula@Email.com", "senha": "Segura123",
             "aceiteTermos": True, "versaoTermo": "2026-11"}
    r = client.post("/usuarios", json=corpo)
    assert r.status_code == 201 and r.headers["Location"] == f"/usuarios/{r.json()['id']}"
    assert r.json()["email"] == "paula@email.com" and "senha" not in r.json()

    salvo = db.get(Usuario, r.json()["id"])
    assert salvo.senha_hash.startswith("$2") and "Segura123" not in salvo.senha_hash

    assert_erro(client.post("/usuarios", json=corpo), 409, "EMAIL_JA_CADASTRADO")
    erro = assert_erro(client.post("/usuarios", json={**corpo, "email": "x@y.com", "senha": "curta"}),
                       422, "VALIDACAO_INVALIDA")
    assert erro["detalhes"][0]["campo"] == "senha"
    assert_erro(client.post("/usuarios", json={**corpo, "email": "z@y.com", "aceiteTermos": False}),
                422, "VALIDACAO_INVALIDA")


def test_gerente_cadastra_equipe(client, h_gerente, h_atendente):
    corpo = {"nome": "Rui Chapeiro", "email": "rui@rede.com", "senha": "Temp@1234", "perfil": "COZINHA", "unidadeId": 2}
    r = client.post("/usuarios/internos", headers=h_gerente, json=corpo)
    assert r.status_code == 201 and r.json()["perfil"] == "COZINHA" and r.json()["unidadeId"] == 2
    assert_erro(client.post("/usuarios/internos", headers=h_atendente, json={**corpo, "email": "a@b.com"}),
                403, "ACESSO_NEGADO")
    assert_erro(client.post("/usuarios/internos", headers=h_gerente,
                            json={**corpo, "email": "c@d.com", "unidadeId": None}), 422, "VALIDACAO_INVALIDA")
    lista = client.get("/usuarios?perfil=COZINHA", headers=h_gerente).json()
    assert lista["total"] == 2


def test_exclusao_de_conta_anonimiza(client, h_maria):
    assert client.delete("/usuarios/me", headers=h_maria).status_code == 204
    assert_erro(client.get("/usuarios/me", headers=h_maria), 401, "TOKEN_INVALIDO")
    assert_erro(client.post("/auth/login", json={"email": "maria@email.com", "senha": "Senha@123"}),
                401, "CREDENCIAIS_INVALIDAS")


# ---------------------------------------------------------------- produtos e cardápio (CRUD real)

def test_crud_de_produtos_persistido(client, h_gerente, h_maria):
    novo = {"nome": "Milkshake", "descricao": "Chocolate 400 ml", "precoBase": 18.5, "ativo": True}
    r = client.post("/produtos", headers=h_gerente, json=novo)
    assert r.status_code == 201
    pid = r.json()["id"]
    assert client.get(f"/produtos/{pid}").json()["precoBase"] == 18.5

    r = client.put(f"/produtos/{pid}", headers=h_gerente, json={**novo, "precoBase": 19.9})
    assert r.status_code == 200 and r.json()["precoBase"] == 19.9

    lista = client.get("/produtos?sort=-precoBase&limit=2").json()
    assert lista["data"][0]["nome"] == "Milkshake" and lista["totalPages"] == 3

    assert client.delete(f"/produtos/{pid}", headers=h_gerente).status_code == 204
    assert client.get(f"/produtos/{pid}").json()["ativo"] is False
    assert_erro(client.post("/produtos", headers=h_maria, json=novo), 403, "ACESSO_NEGADO")
    assert_erro(client.get("/produtos/9999"), 404, "RECURSO_NAO_ENCONTRADO")
    assert_erro(client.post("/produtos", headers=h_gerente, json={**novo, "precoBase": -1}),
                422, "VALIDACAO_INVALIDA")

    r = client.put(f"/unidades/1/produtos/{pid}", headers=h_gerente, json={"preco": 21.0, "disponivel": True})
    assert r.status_code == 201
    assert client.put(f"/unidades/1/produtos/{pid}", headers=h_gerente, json={"preco": 22.0}).status_code == 200


def test_unidades_e_cardapio(client):
    unidades = client.get("/unidades").json()
    assert unidades["total"] == 2
    assert client.get("/unidades/1").json()["nome"] == "Unidade Recife (matriz)"
    assert_erro(client.get("/unidades/99"), 404, "RECURSO_NAO_ENCONTRADO")
    assert_erro(client.get("/unidades/abc"), 400, "PARAMETRO_INVALIDO")
    cardapio = client.get("/unidades/2/cardapio?apenasDisponiveis=true").json()
    assert cardapio["unidadeId"] == 2 and all(i["disponivel"] for i in cardapio["data"])
    assert 4 not in [i["produtoId"] for i in cardapio["data"]]


# ---------------------------------------------------------------- estoque

def test_entrada_e_saida_de_estoque(client, h_gerente, h_cozinha):
    r = client.post("/estoque/entradas", headers=h_gerente,
                    json={"unidadeId": 2, "insumoId": 8, "quantidade": 5, "motivo": "REPOSICAO", "observacao": "NF 1"})
    assert r.status_code == 201 and r.json()["saldoDisponivel"] == 5.0

    cardapio = client.get("/unidades/2/cardapio").json()
    assert next(i for i in cardapio["data"] if i["produtoId"] == 4)["disponivel"] is True

    r = client.post("/estoque/saidas", headers=h_gerente,
                    json={"unidadeId": 2, "insumoId": 8, "quantidade": 1.5, "motivo": "PERDA"})
    assert r.status_code == 201 and r.json()["saldoDisponivel"] == 3.5
    assert_erro(client.post("/estoque/saidas", headers=h_gerente,
                            json={"unidadeId": 2, "insumoId": 8, "quantidade": 100, "motivo": "PERDA"}),
                409, "ESTOQUE_INSUFICIENTE")
    assert_erro(client.post("/estoque/entradas", headers=h_gerente,
                            json={"unidadeId": 2, "insumoId": 8, "quantidade": 0}), 422, "VALIDACAO_INVALIDA")

    # Cozinha consulta só a própria unidade (1), mesmo pedindo a 2
    estoque = client.get("/estoque?unidadeId=2", headers=h_cozinha).json()
    assert {e["unidadeId"] for e in estoque["data"]} == {1}
    assert_erro(client.get("/estoque", headers=h_gerente), 422, "VALIDACAO_INVALIDA")

    movs = client.get("/estoque/movimentos?unidadeId=2&insumoId=8", headers=h_gerente).json()
    assert [m["tipo"] for m in movs["data"]] == ["SAIDA", "ENTRADA"]
    assert_erro(client.get("/estoque/movimentos", headers=h_cozinha), 403, "ACESSO_NEGADO")


# ---------------------------------------------------------------- fidelidade e promoções

def test_resgate_de_pontos_e_estorno_no_cancelamento(client, h_maria):
    assert client.get("/fidelidade/saldo", headers=h_maria).json()["saldoPontos"] == 300
    assert client.get("/fidelidade/simulacao-resgate?pontos=200", headers=h_maria).json() == {
        "pontos": 200, "descontoEquivalente": 10.0, "saldoApos": 100}
    assert_erro(client.get("/fidelidade/simulacao-resgate?pontos=150", headers=h_maria), 400, "PARAMETRO_INVALIDO")
    assert_erro(client.get("/fidelidade/simulacao-resgate?pontos=400", headers=h_maria),
                409, "SALDO_PONTOS_INSUFICIENTE")

    r = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(pontosParaResgate=200))
    assert r.status_code == 201
    assert (r.json()["descontoPontos"], r.json()["total"]) == (10.0, 19.8)
    assert client.get("/fidelidade/saldo", headers=h_maria).json()["saldoPontos"] == 100

    client.patch(f"/pedidos/{r.json()['id']}/status", headers=h_maria, json={"status": "CANCELADO", "motivo": "teste"})
    assert client.get("/fidelidade/saldo", headers=h_maria).json()["saldoPontos"] == 300
    tipos = [m["tipo"] for m in client.get("/fidelidade/historico", headers=h_maria).json()["data"]]
    assert tipos[:2] == ["ESTORNO", "RESGATE"]


def test_consentimento_obrigatorio_para_fidelidade(client, h_maria):
    client.put("/fidelidade/consentimento", headers=h_maria, json={"aceito": False, "versaoTermo": "2026-11"})
    assert_erro(client.get("/fidelidade/saldo", headers=h_maria), 409, "CONSENTIMENTO_AUSENTE")
    assert_erro(client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(pontosParaResgate=100)),
                409, "CONSENTIMENTO_AUSENTE")
    r = client.put("/fidelidade/consentimento", headers=h_maria, json={"aceito": True, "versaoTermo": "2026-12"})
    assert r.status_code == 200 and r.json()["contaFidelidade"]["saldoPontos"] == 300


# ---------------------------------------------------------------- webhook do gateway

def _assinar(corpo: bytes, ts: str | None = None) -> dict:
    ts = ts or str(int(time.time()))
    assinatura = hmac.new(settings.WEBHOOK_SECRET.encode(), f"{ts}.".encode() + corpo, hashlib.sha256).hexdigest()
    return {"X-Timestamp": ts, "X-Signature": assinatura, "Content-Type": "application/json"}


def test_webhook_confirma_pagamento_pendente(client, h_maria):
    pedido = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(simulacaoPagamento="TIMEOUT")).json()
    corpo = json.dumps({"referenciaCliente": f"PAG-{pedido['id']}-T1", "referenciaExterna": "mock_webhook01",
                        "status": "APROVADO"}).encode()

    assert_erro(client.post("/pagamentos/webhook", content=corpo,
                            headers={**_assinar(corpo), "X-Signature": "0" * 64}), 401, "NAO_AUTENTICADO")
    assert_erro(client.post("/pagamentos/webhook", content=corpo, headers=_assinar(corpo, ts="1000")),
                401, "NAO_AUTENTICADO")

    r = client.post("/pagamentos/webhook", content=corpo, headers=_assinar(corpo))
    assert r.status_code == 200 and r.json()["status"] == "APROVADO"
    assert client.get(f"/pedidos/{pedido['id']}", headers=h_maria).json()["status"] == "EM_PREPARO"

    # repetido: idempotente
    assert client.post("/pagamentos/webhook", content=corpo, headers=_assinar(corpo)).json()["status"] == "APROVADO"


# ---------------------------------------------------------------- padrão de erro e saúde

def test_padrao_de_erro_em_falhas_diversas(client, h_maria):
    assert_erro(client.post("/pedidos", headers={**com_chave(h_maria), "Content-Type": "application/json"},
                            content=b"{json quebrado"), 400, "REQUISICAO_MALFORMADA")
    assert_erro(client.get("/rota-inexistente"), 404, "RECURSO_NAO_ENCONTRADO")
    assert_erro(client.delete("/unidades/1"), 405, "METODO_NAO_PERMITIDO")
    erro = assert_erro(client.post("/pedidos", headers=com_chave(h_maria), json={"itens": []}),
                       422, "VALIDACAO_INVALIDA")
    assert {d["campo"] for d in erro["detalhes"]} == {"canalPedido", "itens", "formaPagamento"}
    r = client.get("/usuarios/me")
    assert r.json()["traceId"] == r.headers["X-Trace-Id"]


def test_health_e_auditoria(client, h_gerente, h_maria):
    assert client.get("/health").json()["status"] == "OK"
    client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria())
    log = client.get("/auditoria?acao=PEDIDO_CRIADO", headers=h_gerente).json()
    assert log["total"] == 1 and log["data"][0]["usuarioId"] == 5
    assert_erro(client.get("/auditoria", headers=h_maria), 403, "ACESSO_NEGADO")
    # senhas nunca aparecem no log
    todos = client.get("/auditoria?limit=100", headers=h_gerente).json()["data"]
    assert not any("Senha@123" in (a["dadosDepois"] or "") for a in todos)
