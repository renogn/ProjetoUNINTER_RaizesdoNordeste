"""Demonstra o fluxo crítico contra a API rodando: pedido -> pagamento MOCK -> status.

Uso (com a API em execução):  python scripts/demo_fluxo.py [http://localhost:8000]
"""
import json
import sys
import uuid

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
SENHA = "Senha@123"


def mostrar(titulo: str, resposta: httpx.Response) -> dict:
    print(f"\n=== {titulo}\n{resposta.request.method} {resposta.request.url.path} -> {resposta.status_code}")
    corpo = resposta.json() if resposta.content else {}
    print(json.dumps(corpo, indent=2, ensure_ascii=False)[:1500])
    return corpo


def login(c: httpx.Client, email: str) -> dict:
    token = c.post("/auth/login", json={"email": email, "senha": SENHA}).json()["accessToken"]
    return {"Authorization": f"Bearer {token}"}


def chave(h: dict) -> dict:
    return {**h, "Idempotency-Key": str(uuid.uuid4())}


def main() -> None:
    with httpx.Client(base_url=BASE, timeout=30) as c:
        totem, cozinha = login(c, "totem@rede.com"), login(c, "cozinha@rede.com")
        atendente, maria = login(c, "atendente@rede.com"), login(c, "maria@email.com")

        # 1) Pedido aprovado ponta a ponta
        pedido = mostrar("1. Totem cria pedido (pagamento aprovado)", c.post("/pedidos", headers=chave(totem), json={
            "canalPedido": "TOTEM", "clienteId": 5,
            "itens": [{"produtoId": 1, "quantidade": 2}, {"produtoId": 3, "quantidade": 1}],
            "formaPagamento": "MOCK"}))
        url = f"/pedidos/{pedido['id']}/status"
        mostrar("2. Cozinha marca PRONTO", c.patch(url, headers=cozinha, json={"status": "PRONTO"}))
        mostrar("3. Atendente marca ENTREGUE", c.patch(url, headers=atendente, json={"status": "ENTREGUE"}))
        mostrar("4. Histórico do pedido", c.get(f"/pedidos/{pedido['id']}", headers=maria))

        # 2) Pagamento negado e nova tentativa
        erro = mostrar("5. Pedido com pagamento NEGADO (402)", c.post("/pedidos", headers=chave(maria), json={
            "canalPedido": "APP", "unidadeId": 1, "itens": [{"produtoId": 4, "quantidade": 1}],
            "formaPagamento": "MOCK", "simulacaoPagamento": "NEGAR"}))
        mostrar("6. Nova tentativa aprovada", c.post("/pagamentos", headers=chave(maria), json={
            "pedidoId": erro["contexto"]["pedidoId"], "formaPagamento": "MOCK"}))

        # 3) Gateway sem resposta -> pendente (o job reconcilia em até 30 s)
        mostrar("7. Gateway sem resposta: 202 PENDENTE", c.post("/pedidos", headers=chave(maria), json={
            "canalPedido": "WEB", "unidadeId": 1, "itens": [{"produtoId": 3, "quantidade": 1}],
            "formaPagamento": "MOCK", "simulacaoPagamento": "TIMEOUT"}))

        # 4) Erros padronizados
        mostrar("8. canalPedido ausente (422)", c.post("/pedidos", headers=chave(maria), json={
            "unidadeId": 1, "itens": [{"produtoId": 1, "quantidade": 1}], "formaPagamento": "MOCK"}))
        mostrar("9. Filtro por canal", c.get("/pedidos?canalPedido=TOTEM", headers=login(c, "gerente@rede.com")))


if __name__ == "__main__":
    main()
