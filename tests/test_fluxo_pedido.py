"""Fluxo crítico: pedido -> pagamento MOCK -> atualização de status."""
from decimal import Decimal

from sqlalchemy import select

from app.models import AuditoriaLog, EstoqueUnidade, Pedido
from tests.conftest import assert_erro, com_chave, pedido_maria


def _estoque(db, unidade_id, insumo_id):
    db.expire_all()
    e = db.get(EstoqueUnidade, (unidade_id, insumo_id))
    return Decimal(str(e.qtd_disponivel)), Decimal(str(e.qtd_reservada))


def test_fluxo_completo_totem_ate_entrega(client, db, h_totem, h_cozinha, h_atendente, h_maria):
    goma_antes, _ = _estoque(db, 1, 5)

    # 1. Totem cria o pedido para a cliente Maria (id 5); sem promoções cadastradas
    r = client.post("/pedidos", headers=com_chave(h_totem), json={
        "canalPedido": "TOTEM", "clienteId": 5,
        "itens": [{"produtoId": 1, "quantidade": 2}, {"produtoId": 3, "quantidade": 1}],
        "formaPagamento": "MOCK",
    })
    assert r.status_code == 201, r.text
    pedido = r.json()
    assert r.headers["Location"] == f"/pedidos/{pedido['id']}"
    assert pedido["canalPedido"] == "TOTEM"
    assert pedido["status"] == "EM_PREPARO"
    assert pedido["pagamento"]["status"] == "APROVADO"
    assert pedido["subtotal"] == 42.70          # 2 x 14,90 + 12,90
    assert pedido["desconto"] == 0.0
    assert pedido["total"] == 42.70
    assert pedido["atendenteId"] == 3            # conta de serviço do totem

    # Estoque baixado definitivamente (2 x 0,5 kg de goma) e sem reserva pendente
    goma_depois, reservado = _estoque(db, 1, 5)
    assert goma_antes - goma_depois == 1 and reservado == 0

    # 2. Cozinha vê o pedido na fila padrão e marca PRONTO
    fila = client.get("/pedidos", headers=h_cozinha).json()
    assert [p["id"] for p in fila["data"]] == [pedido["id"]]
    r = client.patch(f"/pedidos/{pedido['id']}/status", headers=h_cozinha, json={"status": "PRONTO"})
    assert r.status_code == 200 and r.json()["status"] == "PRONTO"

    # 3. Atendente entrega; Maria ganha pontos (1 por real, arredondado para baixo)
    saldo_antes = client.get("/fidelidade/saldo", headers=h_maria).json()["saldoPontos"]
    r = client.patch(f"/pedidos/{pedido['id']}/status", headers=h_atendente, json={"status": "ENTREGUE"})
    assert r.status_code == 200 and r.json()["status"] == "ENTREGUE"
    assert client.get("/fidelidade/saldo", headers=h_maria).json()["saldoPontos"] == saldo_antes + 42

    # 4. Histórico completo e auditoria registrada
    detalhe = client.get(f"/pedidos/{pedido['id']}", headers=h_maria).json()
    assert [(h["de"], h["para"]) for h in detalhe["historicoStatus"]] == [
        (None, "AGUARDANDO_PAGAMENTO"), ("AGUARDANDO_PAGAMENTO", "EM_PREPARO"),
        ("EM_PREPARO", "PRONTO"), ("PRONTO", "ENTREGUE"),
    ]
    acoes = set(db.scalars(select(AuditoriaLog.acao).where(AuditoriaLog.entidade_id == str(pedido["id"]))))
    assert {"PEDIDO_CRIADO", "PEDIDO_PAGO", "PEDIDO_STATUS_ALTERADO"} <= acoes


def test_canal_pedido_obrigatorio_e_validado(client, h_maria):
    corpo = pedido_maria()
    del corpo["canalPedido"]
    erro = assert_erro(client.post("/pedidos", headers=com_chave(h_maria), json=corpo), 422, "VALIDACAO_INVALIDA")
    assert erro["detalhes"] == [{"campo": "canalPedido", "mensagem": "Campo obrigatório."}]

    erro = assert_erro(client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(canalPedido="DRONE")),
                       422, "VALIDACAO_INVALIDA")
    assert "APP, TOTEM, BALCAO, PICKUP, WEB" in erro["detalhes"][0]["mensagem"]

    erro = assert_erro(client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(canalPedido=None)),
                       422, "VALIDACAO_INVALIDA")
    assert erro["detalhes"][0]["campo"] == "canalPedido"

    # Canal válido, mas não permitido para o perfil
    assert_erro(client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(canalPedido="BALCAO")),
                403, "CANAL_NAO_PERMITIDO")


def test_filtro_por_canal_e_status(client, h_maria, h_atendente, h_gerente):
    client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(canalPedido="APP"))
    client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(canalPedido="WEB"))
    client.post("/pedidos", headers=com_chave(h_atendente),
                json={"canalPedido": "BALCAO", "itens": [{"produtoId": 3, "quantidade": 1}], "formaPagamento": "MOCK"})
    client.post("/pedidos", headers=com_chave(h_maria),
                json=pedido_maria(canalPedido="APP", simulacaoPagamento="NEGAR"))

    r = client.get("/pedidos?canalPedido=APP", headers=h_gerente).json()
    assert r["total"] == 2 and {p["canalPedido"] for p in r["data"]} == {"APP"}

    r = client.get("/pedidos?canalPedido=APP&status=AGUARDANDO_PAGAMENTO", headers=h_gerente).json()
    assert r["total"] == 1 and r["data"][0]["status"] == "AGUARDANDO_PAGAMENTO"

    r = client.get("/pedidos?canalPedido=BALCAO", headers=h_maria).json()
    assert r["total"] == 0  # cliente só enxerga os próprios pedidos

    r = client.get("/pedidos?page=1&limit=2", headers=h_gerente).json()
    assert (r["page"], r["limit"], r["total"], r["totalPages"], len(r["data"])) == (1, 2, 4, 2, 2)

    assert_erro(client.get("/pedidos?canalPedido=DRONE", headers=h_gerente), 400, "PARAMETRO_INVALIDO")
    assert_erro(client.get("/pedidos?limit=500", headers=h_gerente), 400, "PARAMETRO_INVALIDO")


def test_idempotencia_do_pedido(client, db, h_maria):
    headers = com_chave(h_maria, "chave-fixa-123")
    primeiro = client.post("/pedidos", headers=headers, json=pedido_maria())
    assert primeiro.status_code == 201

    repetido = client.post("/pedidos", headers=headers, json=pedido_maria())
    assert repetido.status_code == 200
    assert repetido.headers["Idempotent-Replayed"] == "true"
    assert repetido.json()["id"] == primeiro.json()["id"]
    assert db.scalar(select(Pedido.id).where(Pedido.id > primeiro.json()["id"])) is None

    assert_erro(client.post("/pedidos", headers=headers, json=pedido_maria(itens=[{"produtoId": 3, "quantidade": 1}])),
                422, "IDEMPOTENCY_KEY_CONFLITO")
    assert_erro(client.post("/pedidos", headers=h_maria, json=pedido_maria()), 400, "IDEMPOTENCY_KEY_AUSENTE")


def test_pagamento_negado_e_nova_tentativa(client, h_maria):
    r = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(simulacaoPagamento="NEGAR"))
    erro = assert_erro(r, 402, "PAGAMENTO_NEGADO")
    ctx = erro["contexto"]
    assert ctx["pedidoStatus"] == "AGUARDANDO_PAGAMENTO"
    assert (ctx["tentativa"], ctx["tentativasRestantes"], ctx["motivo"]) == (1, 2, "NEGADO_SIMULADO")

    r = client.post("/pagamentos", headers=com_chave(h_maria),
                    json={"pedidoId": ctx["pedidoId"], "formaPagamento": "MOCK"})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "APROVADO" and r.json()["tentativa"] == 2
    assert r.json()["pedido"] == {"id": ctx["pedidoId"], "status": "EM_PREPARO"}


def test_tres_negativas_cancelam_pedido_e_liberam_estoque(client, db, h_maria):
    _, reservado_antes = _estoque(db, 1, 5)
    erro = assert_erro(client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(simulacaoPagamento="NEGAR")),
                       402, "PAGAMENTO_NEGADO")
    pedido_id = erro["contexto"]["pedidoId"]
    assert _estoque(db, 1, 5)[1] == reservado_antes + 1  # reserva mantida enquanto aguarda

    tentativa = {"pedidoId": pedido_id, "formaPagamento": "MOCK", "simulacaoPagamento": "NEGAR"}
    assert_erro(client.post("/pagamentos", headers=com_chave(h_maria), json=tentativa), 402, "PAGAMENTO_NEGADO")
    erro = assert_erro(client.post("/pagamentos", headers=com_chave(h_maria), json=tentativa), 402, "PAGAMENTO_NEGADO")
    assert erro["contexto"]["pedidoStatus"] == "CANCELADO"
    assert erro["contexto"]["tentativasRestantes"] == 0
    assert _estoque(db, 1, 5)[1] == reservado_antes  # reserva liberada

    assert_erro(client.post("/pagamentos", headers=com_chave(h_maria), json=tentativa),
                409, "PEDIDO_NAO_AGUARDANDO_PAGAMENTO")


def test_timeout_fica_pendente_e_reconciliacao_aprova(client, h_maria, h_gerente):
    r = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(simulacaoPagamento="TIMEOUT"))
    assert r.status_code == 202, r.text
    pedido = r.json()
    assert pedido["status"] == "AGUARDANDO_PAGAMENTO"
    assert pedido["pagamento"]["status"] == "PENDENTE"
    assert pedido["expiraEm"] is not None

    assert_erro(client.post("/pagamentos", headers=com_chave(h_maria),
                            json={"pedidoId": pedido["id"], "formaPagamento": "MOCK"}),
                409, "PAGAMENTO_PENDENTE_EXISTENTE")

    r = client.post(f"/pagamentos/{pedido['pagamento']['id']}/reconciliar", headers=h_gerente)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APROVADO"
    assert r.json()["pedido"]["status"] == "EM_PREPARO"
    assert r.json()["respostaGateway"]["status"] == "APROVADO"  # payload visível só para GERENTE


def test_job_reconcilia_pendentes_e_expira_vencidos(client, db, h_maria):
    from datetime import timedelta

    from app.database import agora
    from app.jobs import executar_ciclo

    pendente = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(simulacaoPagamento="TIMEOUT")).json()
    negado = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria(simulacaoPagamento="NEGAR")).json()
    negado_id = negado["contexto"]["pedidoId"]

    # Simula o prazo de 15 min vencido para o pedido negado
    p = db.get(Pedido, negado_id)
    p.expira_em = agora() - timedelta(minutes=1)
    db.commit()

    resultado = executar_ciclo()
    assert resultado == {"pagamentosVerificados": 1, "pedidosExpirados": 1}
    assert client.get(f"/pedidos/{pendente['id']}", headers=h_maria).json()["status"] == "EM_PREPARO"
    detalhe = client.get(f"/pedidos/{negado_id}", headers=h_maria).json()
    assert detalhe["status"] == "CANCELADO"
    assert detalhe["motivoCancelamento"] == "Prazo de pagamento expirado"


def test_estoque_insuficiente_nao_cria_pedido(client, db, h_maria):
    # Unidade 2 está sem café: aparece indisponível no cardápio
    cardapio = client.get("/unidades/2/cardapio").json()
    cafe = next(i for i in cardapio["data"] if i["produtoId"] == 4)
    assert cafe["disponivel"] is False and cafe["motivoIndisponibilidade"] == "ESTOQUE_ESGOTADO"

    total_antes = db.query(Pedido).count()
    erro = assert_erro(client.post("/pedidos", headers=com_chave(h_maria),
                                   json=pedido_maria(unidadeId=2, itens=[{"produtoId": 1, "quantidade": 1},
                                                                         {"produtoId": 4, "quantidade": 1}])),
                       409, "ESTOQUE_INSUFICIENTE")
    assert erro["detalhes"] == [{"campo": "itens[1].produtoId",
                                 "mensagem": "Produto 4 indisponível na unidade 2 para a quantidade solicitada."}]
    assert db.query(Pedido).count() == total_antes

    # Quantidade acima do saldo na unidade 1 (150 ovos / 2 por porção = 75 porções)
    assert_erro(client.post("/pedidos", headers=com_chave(h_maria),
                            json=pedido_maria(itens=[{"produtoId": 2, "quantidade": 76}])), 409, "ESTOQUE_INSUFICIENTE")
    assert client.post("/pedidos", headers=com_chave(h_maria),
                       json=pedido_maria(itens=[{"produtoId": 2, "quantidade": 75}])).status_code == 201
    assert_erro(client.post("/pedidos", headers=com_chave(h_maria),
                            json=pedido_maria(itens=[{"produtoId": 2, "quantidade": 1}])), 409, "ESTOQUE_INSUFICIENTE")


def test_produto_inexistente_ou_indisponivel(client, h_maria, h_gerente):
    assert_erro(client.post("/pedidos", headers=com_chave(h_maria),
                            json=pedido_maria(itens=[{"produtoId": 999, "quantidade": 1}])),
                404, "RECURSO_NAO_ENCONTRADO")
    client.put("/unidades/1/produtos/4", headers=h_gerente, json={"preco": 3.0, "disponivel": False})
    assert_erro(client.post("/pedidos", headers=com_chave(h_maria),
                            json=pedido_maria(itens=[{"produtoId": 4, "quantidade": 1}])),
                409, "ITEM_INDISPONIVEL")


def test_regras_de_transicao_de_status(client, h_maria, h_cozinha, h_atendente, h_gerente):
    pedido = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria()).json()
    url = f"/pedidos/{pedido['id']}/status"

    erro = assert_erro(client.patch(url, headers=h_cozinha, json={"status": "ENTREGUE"}),
                       409, "TRANSICAO_STATUS_INVALIDA")
    assert erro["contexto"]["transicoesPermitidas"] == ["PRONTO"]
    assert_erro(client.patch(url, headers=h_atendente, json={"status": "PRONTO"}), 403, "ACESSO_NEGADO")
    assert_erro(client.patch(url, headers=h_maria, json={"status": "PRONTO"}), 403, "ACESSO_NEGADO")
    assert_erro(client.patch(url, headers=h_gerente, json={"status": "EM_PREPARO"}), 409, "TRANSICAO_STATUS_INVALIDA")
    assert_erro(client.patch(url, headers=h_gerente, json={"status": "ATRASADO"}), 422, "VALIDACAO_INVALIDA")

    client.patch(url, headers=h_cozinha, json={"status": "PRONTO"})
    assert_erro(client.patch(url, headers=h_maria, json={"status": "CANCELADO", "motivo": "x"}), 403, "ACESSO_NEGADO")
    client.patch(url, headers=h_atendente, json={"status": "ENTREGUE"})
    assert_erro(client.patch(url, headers=h_gerente, json={"status": "PRONTO"}), 409, "TRANSICAO_STATUS_INVALIDA")


def test_cliente_cancela_pedido_pago_com_estorno(client, db, h_maria):
    pedido = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria()).json()
    goma_antes, _ = _estoque(db, 1, 5)
    url = f"/pedidos/{pedido['id']}/status"

    assert_erro(client.patch(url, headers=h_maria, json={"status": "CANCELADO"}), 422, "VALIDACAO_INVALIDA")
    r = client.patch(url, headers=h_maria, json={"status": "CANCELADO", "motivo": "Desisti"})
    assert r.status_code == 200 and r.json()["status"] == "CANCELADO"

    detalhe = client.get(f"/pedidos/{pedido['id']}", headers=h_maria).json()
    assert detalhe["pagamentos"][0]["status"] == "ESTORNADO"
    # Após a baixa, devolução física ao estoque é entrada manual do gerente
    assert _estoque(db, 1, 5)[0] == goma_antes


def test_escopo_de_acesso_aos_pedidos(client, h_maria, h_gerente):
    pedido = client.post("/pedidos", headers=com_chave(h_maria), json=pedido_maria()).json()
    r = client.post("/usuarios", json={"nome": "João Silva", "email": "joao@email.com", "senha": "Senha@456",
                                       "aceiteTermos": True, "versaoTermo": "2026-11"})
    assert r.status_code == 201
    h_joao = {"Authorization": "Bearer " + client.post(
        "/auth/login", json={"email": "joao@email.com", "senha": "Senha@456"}).json()["accessToken"]}

    assert_erro(client.get(f"/pedidos/{pedido['id']}", headers=h_joao), 404, "RECURSO_NAO_ENCONTRADO")
    assert_erro(client.patch(f"/pedidos/{pedido['id']}/status", headers=h_joao,
                             json={"status": "CANCELADO", "motivo": "x"}), 404, "RECURSO_NAO_ENCONTRADO")
    assert client.get(f"/pedidos/{pedido['id']}", headers=h_gerente).status_code == 200
