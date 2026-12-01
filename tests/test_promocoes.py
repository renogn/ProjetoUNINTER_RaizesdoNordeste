"""Promoções: nenhuma pré-cadastrada; o GERENTE cria e o pedido aplica."""
from datetime import date, timedelta

from tests.conftest import assert_erro, com_chave, pedido_maria

HOJE = date.today()


def _promo(**extra) -> dict:
    corpo = {"nome": "Teste", "tipo": "PERCENTUAL", "valor": 10,
             "inicio": str(HOJE - timedelta(days=1)), "fim": str(HOJE + timedelta(days=30))}
    corpo.update(extra)
    return corpo


def test_nenhuma_promocao_pre_cadastrada(client, h_gerente, h_maria):
    assert client.get("/promocoes", headers=h_gerente).json()["total"] == 0
    r = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria())
    assert r.json()["desconto"] == 0.0


def test_somente_gerente_gerencia_promocoes(client, h_atendente, h_maria):
    assert_erro(client.post("/promocoes", headers=h_atendente, json=_promo()), 403, "ACESSO_NEGADO")
    assert_erro(client.get("/promocoes", headers=h_maria), 403, "ACESSO_NEGADO")
    assert_erro(client.post("/promocoes", json=_promo()), 401, "NAO_AUTENTICADO")


def test_promocao_automatica_por_canal_e_produto(client, h_gerente, h_totem, h_maria):
    r = client.post("/promocoes", headers=h_gerente,
                    json=_promo(nome="Totem 10% na tapioca", produtoId=1, canal="TOTEM", prioridade=1))
    assert r.status_code == 201 and r.headers["Location"] == f"/promocoes/{r.json()['id']}"
    promo_id = r.json()["id"]

    # Vale no totem para o produto 1
    pedido = client.post("/pedidos", headers=com_chave(h_totem), json={
        "canalPedido": "TOTEM", "itens": [{"produtoId": 1, "quantidade": 2}, {"produtoId": 3, "quantidade": 1}],
        "formaPagamento": "MOCK"}).json()
    assert (pedido["subtotal"], pedido["desconto"], pedido["total"]) == (42.7, 2.98, 39.72)
    assert pedido["itens"][0]["promocaoId"] == promo_id and pedido["itens"][1]["promocaoId"] is None

    # Não vale em outro canal
    assert client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria()).json()["desconto"] == 0.0

    # Desativada, deixa de valer; pedidos antigos mantêm o desconto
    assert client.delete(f"/promocoes/{promo_id}", headers=h_gerente).status_code == 204
    novo = client.post("/pedidos", headers=com_chave(h_totem), json={
        "canalPedido": "TOTEM", "itens": [{"produtoId": 1, "quantidade": 1}], "formaPagamento": "MOCK"}).json()
    assert novo["desconto"] == 0.0
    assert client.get(f"/pedidos/{pedido['id']}", headers=h_gerente).json()["desconto"] == 2.98


def test_cupom_e_prioridade(client, h_gerente, h_maria):
    client.post("/promocoes", headers=h_gerente, json=_promo(nome="5% geral", valor=5, prioridade=0))
    r = client.post("/promocoes", headers=h_gerente,
                    json=_promo(nome="R$ 1 no café", tipo="VALOR_FIXO", valor=1, codigo="CAFE1", produtoId=4,
                                prioridade=5))
    assert r.status_code == 201

    itens = [{"produtoId": 4, "quantidade": 2}]
    sem_cupom = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(itens=itens)).json()
    assert sem_cupom["desconto"] == 0.3  # só a automática de 5%

    com_cupom = client.post("/pedidos", headers=com_chave(h_maria),
                            json=pedido_maria(itens=itens, codigoPromocao="CAFE1")).json()
    assert (com_cupom["desconto"], com_cupom["total"]) == (2.0, 4.0)  # cupom tem prioridade maior

    assert_erro(client.post("/pedidos", headers=com_chave(h_maria),
                            json=pedido_maria(itens=itens, codigoPromocao="NAOEXISTE")), 409, "PROMOCAO_INVALIDA")


def test_validacoes_e_atualizacao(client, h_gerente):
    erro = assert_erro(client.post("/promocoes", headers=h_gerente, json=_promo(valor=150)),
                       422, "VALIDACAO_INVALIDA")
    assert erro["detalhes"][0]["campo"] == "valor"
    erro = assert_erro(client.post("/promocoes", headers=h_gerente,
                                   json=_promo(inicio=str(HOJE), fim=str(HOJE - timedelta(days=1)))),
                       422, "VALIDACAO_INVALIDA")
    assert erro["detalhes"][0]["campo"] == "fim"
    assert_erro(client.post("/promocoes", headers=h_gerente, json=_promo(produtoId=999)),
                404, "RECURSO_NAO_ENCONTRADO")
    assert_erro(client.post("/promocoes", headers=h_gerente, json=_promo(canal="DRONE")),
                422, "VALIDACAO_INVALIDA")

    pid = client.post("/promocoes", headers=h_gerente, json=_promo(codigo="NATAL")).json()["id"]
    assert_erro(client.post("/promocoes", headers=h_gerente, json=_promo(codigo="NATAL")),
                409, "CODIGO_PROMOCAO_JA_EXISTE")

    r = client.put(f"/promocoes/{pid}", headers=h_gerente, json=_promo(codigo="NATAL", valor=15))
    assert r.status_code == 200 and r.json()["valor"] == 15.0
    assert client.get(f"/promocoes/{pid}", headers=h_gerente).json()["valor"] == 15.0
    assert client.get("/promocoes?vigentes=true", headers=h_gerente).json()["total"] == 1
    assert_erro(client.get("/promocoes/999", headers=h_gerente), 404, "RECURSO_NAO_ENCONTRADO")
