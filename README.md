# API Raízes do Nordeste

Projeto multidisciplinar desenvolvido durante o curso de Análise e Desenvolvimento de Sistemas da UNINTER focado na entrega back-end de uma API para **Raízes do Nordeste**, 
rede de lanchonetes de culinária nordestina, construída com **Python, FastAPI e SQLAlchemy**. A API cobre o fluxo crítico da rede, **pedido → pagamento → atualização de
status**, nos canais aplicativo, totem, balcão, retirada e site, além de cardápio por unidade, estoque, fidelidade, promoções e auditoria.

## Sumário

1. [Requisitos](#requisitos)
2. [Configurar as variáveis de ambiente](#configurar-as-variáveis-de-ambiente)
3. [Instalar as dependências](#instalar-as-dependências)
4. [Criar o banco: migrations e seed](#criar-o-banco-migrations-e-seed)
5. [Iniciar a API](#iniciar-a-api)
6. [Acessar a documentação (Swagger/OpenAPI)](#acessar-a-documentação-swaggeropenapi)
7. [Rodar os testes](#rodar-os-testes)
8. [Demonstrar o fluxo](#demonstrar-o-fluxo)
9. [Estrutura do projeto](#estrutura-do-projeto)

## Requisitos

| Item | Versão / detalhe |
|---|---|
| Linguagem | Python 3.11 ou superior |
| Banco de dados | SQLite, já incluído no Python: não exige instalação. PostgreSQL ou SQL Server também funcionam, trocando `DATABASE_URL` e instalando o driver correspondente (por exemplo `psycopg` ou `pyodbc`) |
| Dependências Python | Listadas em `requirements.txt` (tabela abaixo) |
| Opcional | Postman, para a coleção de testes; Node.js 18 ou superior, para rodar a coleção pela linha de comando com Newman |

| Dependência | Uso |
|---|---|
| `fastapi` | Framework da API e geração da documentação OpenAPI |
| `uvicorn[standard]` | Servidor HTTP |
| `sqlalchemy` | Acesso ao banco de dados (ORM) |
| `alembic` | Migrations do banco de dados |
| `pydantic[email]` | Validação dos dados de entrada e saída |
| `pyjwt` | Tokens de acesso (JWT) |
| `bcrypt` | Hash de senhas |
| `python-dotenv` | Leitura do arquivo `.env` |
| `httpx` | Cliente HTTP usado nos testes e nos scripts de demonstração |
| `pytest` | Testes automatizados |

## Configurar as variáveis de ambiente

As configurações são lidas de variáveis de ambiente. O jeito mais simples de defini-las é um arquivo `.env`
na raiz do projeto, criado a partir do modelo `.env.example`:

```bash
# Windows (PowerShell ou Prompt de Comando)
copy .env.example .env

# Linux/macOS
cp .env.example .env
```

Depois, edite o `.env` conforme necessário. Todas as variáveis são opcionais: sem o `.env`, valem os
valores padrão abaixo, que atendem à execução local. O `.env` é lido pela API e pelos comandos do Alembic.
Variáveis já definidas no sistema têm prioridade sobre o arquivo. O `.env` não deve ser versionado (já está
no `.gitignore`), porque guarda segredos.

| Variável | Padrão | Finalidade |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./restaurante.db` | Conexão com o banco de dados |
| `JWT_SECRET` | valor de desenvolvimento | Chave de assinatura dos tokens. **Troque fora do ambiente local** |
| `WEBHOOK_SECRET` | valor de desenvolvimento | Chave da assinatura das notificações da operadora de pagamento. **Troque fora do ambiente local** |
| `ACCESS_TOKEN_MINUTOS` | `30` | Validade do token de acesso |
| `REFRESH_TOKEN_DIAS` | `7` | Validade do token de renovação |
| `PEDIDO_EXPIRACAO_MINUTOS` | `15` | Prazo para pagamento do pedido |
| `PAGAMENTO_MAX_TENTATIVAS` | `3` | Tentativas de pagamento por pedido |
| `IDEMPOTENCIA_RETENCAO_HORAS` | `24` | Tempo de guarda das chaves de idempotência |
| `GATEWAY_MAX_RETRIES` | `2` | Novas tentativas por chamada à operadora |
| `GATEWAY_BACKOFF_BASE_SEGUNDOS` | `0.3` | Intervalo inicial entre tentativas |
| `GATEWAY_CB_LIMITE_FALHAS` | `5` | Falhas seguidas que suspendem as chamadas (circuit breaker) |
| `GATEWAY_CB_ABERTO_SEGUNDOS` | `30` | Duração da suspensão |
| `MOCK_ATRASO_TIMEOUT_SEGUNDOS` | `0.5` | Atraso da operadora simulada no cenário sem resposta |
| `JOB_INTERVALO_SEGUNDOS` | `30` | Intervalo da rotina de reconciliação e expiração (`0` desliga) |
| `MIGRAR_AO_INICIAR` | `1` | Aplica as migrations pendentes ao iniciar a API (`0` desliga) |
| `SEED_AO_INICIAR` | `1` | Carrega os dados iniciais ao iniciar a API, se o banco estiver vazio (`0` desliga) |

Para gerar um segredo forte: `python -c "import secrets; print(secrets.token_hex(32))"`.

## Instalar as dependências

Na raiz do projeto, crie um ambiente virtual, ative-o e instale as dependências:

```bash
python -m venv .venv

# Ativar o ambiente virtual
# Windows (PowerShell):        .venv\Scripts\Activate.ps1
# Windows (Prompt de Comando): .venv\Scripts\activate.bat
# Linux/macOS:                 source .venv/bin/activate

pip install -r requirements.txt
```

Os próximos comandos supõem o ambiente virtual ativo e a raiz do projeto como pasta atual.

## Criar o banco: migrations e seed

O esquema do banco é versionado com **Alembic**, na pasta `migrations/`. A migration inicial (`0001`) cria
todas as tabelas, chaves, índices e restrições `CHECK`. O **seed** carrega os dados iniciais: unidades,
cardápio, ficha técnica, estoque e usuários de exemplo.

**Passo a passo:**

```bash
alembic upgrade head      # cria o banco e aplica as migrations pendentes
python -m app.seed        # carrega os dados iniciais (não altera um banco que já tem dados)
```

**Automático:** com os valores padrão (`MIGRAR_AO_INICIAR=1` e `SEED_AO_INICIAR=1`), a própria API aplica as
migrations e o seed ao iniciar. Os dois comandos acima são opcionais, e úteis para preparar o banco antes da
primeira execução ou em ambientes onde esses ajustes ficam desligados.

Um banco criado por uma versão anterior da API, sem controle de migrations, é reconhecido na inicialização:
a API registra a versão `0001` sem recriar as tabelas e mantém os dados existentes.

### Dados iniciais (seed)

Usuários de exemplo, todos com a senha `Senha@123`:

| E-mail | Perfil | Observação |
|---|---|---|
| gerente@rede.com | GERENTE | Acesso total |
| atendente@rede.com | ATENDENTE | Unidade 1 (balcão) |
| totem@rede.com | ATENDENTE | Conta de serviço do totem, unidade 1 |
| cozinha@rede.com | COZINHA | Unidade 1 |
| maria@email.com | CLIENTE | Fidelidade aceita, 300 pontos |

Unidades: 1 Unidade Recife (matriz) e 2 Unidade Ponta Negra (Natal). Produtos: 1 Tapioca recheada,
2 Ovos mexidos, 3 Cuscuz com Salsicha e 4 Xícara de Café, com ficha técnica e estoque por unidade. A unidade 2
começa **sem café**, para demonstrar a indisponibilidade no cardápio. **Nenhuma promoção vem cadastrada**: o
gerente cria em `POST /promocoes`.

### Recriar o banco do zero

Pare a API (Ctrl + C), apague `restaurante.db` (e `restaurante.db-shm` / `restaurante.db-wal`, se existirem) e
inicie de novo. As migrations e o seed recriam tudo. Sem a inicialização automática, rode os dois comandos do
passo a passo.

### Alterar o modelo de dados

Depois de alterar `app/models.py`, gere e aplique uma nova migration:

```bash
alembic revision --autogenerate -m "descricao da mudanca"
alembic upgrade head
```

Revise o arquivo gerado em `migrations/versions/` antes de aplicá-lo.

## Iniciar a API

```bash
uvicorn app.main:app --reload
```

A API fica disponível em `http://localhost:8000`. Para outra porta ou para aceitar conexões de outras
máquinas: `uvicorn app.main:app --host 0.0.0.0 --port 8080`. O `--reload` reinicia a API a cada alteração no
código e é indicado só para desenvolvimento. Para parar, use **Ctrl + C** no terminal.

Para conferir se está no ar: `http://localhost:8000/health` responde o estado da API, do banco e da integração
de pagamento.

## Acessar a documentação (Swagger/OpenAPI)

| Endereço | Conteúdo |
|---|---|
| `http://localhost:8000/docs` | Swagger UI: documentação interativa, com exemplos e execução das requisições |
| `http://localhost:8000/redoc` | ReDoc: a mesma documentação em formato de leitura |
| `http://localhost:8000/openapi.json` | Especificação OpenAPI em JSON, para importar em outras ferramentas |

Para chamar rotas protegidas pelo Swagger:

1. Execute `POST /auth/login` com um dos usuários de exemplo e copie o `accessToken` da resposta.
2. Clique em **Authorize**, cole o token e confirme.
3. Nas rotas que exigem o cabeçalho `Idempotency-Key` (`POST /pedidos` e `POST /pagamentos`), informe um valor
   único por requisição, como um UUID.

## Rodar os testes

Há duas suítes: os testes automatizados (pytest) e a coleção do Postman com os cenários documentados.

### 1. Testes automatizados (pytest)

```bash
pytest -q
```

São 34 testes. Eles cobrem o fluxo completo, idempotência, os três desfechos de pagamento, reconciliação,
expiração, estoque insuficiente, transições de status, permissões, escopo por perfil, CRUD persistido,
fidelidade, webhook com HMAC, promoções, migrations e o formato do erro padrão. Os testes usam um banco SQLite
temporário próprio: não precisam da API rodando nem alteram o `restaurante.db`.

### 2. Coleção Postman (cenários documentados)

Arquivos na pasta `postman/`:

- `restaurante-api.postman_collection.json`: coleção com os cenários T01 a T13
- `restaurante-api.postman_environment.json`: ambiente **Raízes do Nordeste - Local** (`baseUrl = http://localhost:8000`)

**1. Preparar o banco.** Os cenários usam os dados iniciais (seed): usuários, cardápio e a unidade 2 sem café.
Recrie o banco como descrito em [Recriar o banco do zero](#recriar-o-banco-do-zero) e inicie a API.

**2. Importar no Postman.** Em **Import**, selecione os dois arquivos da pasta `postman/`. No canto superior direito,
escolha o ambiente **Raízes do Nordeste - Local**. Ele é opcional, porque a coleção já tem `baseUrl` como variável
própria, mas é por ele que se troca a URL ou a porta.

**3. Executar na ordem sugerida.** Rode a coleção inteira pelo **Runner** (botão **Run** na coleção), mantendo a
ordem das pastas. Os cenários dependem dos anteriores:

| Ordem | Pasta | Requisições | Depende de |
|---|---|---|---|
| 1 | 00 - Setup | Login GERENTE, Login COZINHA | seed aplicado |
| 2 | Auth | T01, T02, T03 | T01 gera o token do cliente usado depois |
| 3 | Produtos | T04 | token do GERENTE (Setup) |
| 4 | Pedidos | T05, T06 | T06 usa o pedido criado no T05 |
| 5 | Pagamento | T07, T08 | T08 paga o pedido recusado no T07 |
| 6 | Erros | T09, T10, T11, T12 | token do cliente (T01) |
| 7 | Auditoria | T13 | pedido do T05 e mudança de status do T06 |

Para executar uma requisição isolada, rode antes a pasta **00 - Setup** e o **T01**, e depois as requisições de
que ela depende.

**Tokens.** Não é preciso copiar token. As requisições de login gravam o `accessToken` em variáveis da coleção
(`tokenGerente`, `tokenCozinha`, `tokenCliente`), e cada requisição já usa o token do perfil certo na aba
**Authorization** (Bearer). Os IDs gerados (`pedidoId`, `pedidoRecusadoId`, `produtoCriadoId`) também são guardados
automaticamente. O cabeçalho `Idempotency-Key` usa `{{$guid}}`, então cada execução gera uma chave nova. O token
de acesso vale 30 minutos: se expirar, rode de novo o Setup e o T01.

**Resultado esperado:** 15 requisições e 47 verificações sem falha. A coleção pode ser rodada várias vezes
seguidas sobre o mesmo banco. Cada erro também é conferido contra o formato padrão (`timestamp`, `status`,
`codigo`, `mensagem`, `caminho`, `detalhes`, `contexto`, `traceId`).

Também é possível rodar pela linha de comando com o Newman (requer Node.js):

```bash
npx newman run postman/restaurante-api.postman_collection.json -e postman/restaurante-api.postman_environment.json
```

**Evidências.** A pasta `docs/evidencias/` tem um print do Swagger (`/docs`) para cada cenário (`T01.png` a
`T13.png`), com o request enviado e o response recebido. Os prints foram gerados num banco recém-criado, executando
os cenários na mesma ordem da coleção.

#### Cenários de teste

São 13 cenários: 6 positivos (T01, T04, T05, T06, T08, T13) e 7 negativos (T02, T03, T07, T09, T10, T11,
T12). Todos têm como pré-condição a API rodando com o seed aplicado.

| ID | Cenário | Endpoint | Pré-condição | Entrada | Esperado (status + pontos do response) | Evidência (nome na coleção) |
|---|---|---|---|---|---|---|
| T01 | Login válido | POST /auth/login | Seed aplicado (cliente `maria@email.com`) | Body: `{"email": "maria@email.com", "senha": "Senha@123"}` | **200** + `accessToken`, `refreshToken`, `tokenType: "Bearer"`, `expiresIn: 1800`, `usuario.perfil: "CLIENTE"` | Auth/T01 - Login válido; `docs/evidencias/T01.png` |
| T02 | Acesso sem token | GET /pedidos | Nenhuma | Sem cabeçalho `Authorization` | **401** + erro padrão com `codigo: "NAO_AUTENTICADO"` | Auth/T02 - Listar pedidos sem token; `docs/evidencias/T02.png` |
| T03 | Perfil sem permissão | POST /produtos | Cliente logado (T01) | Token CLIENTE; body: `{"nome": "Suco de Laranja", "descricao": "Copo 300 ml", "precoBase": 8.5, "ativo": true}` | **403** + erro padrão com `codigo: "ACESSO_NEGADO"` | Auth/T03 - CLIENTE tenta criar produto; `docs/evidencias/T03.png` |
| T04 | GERENTE cria produto | POST /produtos | Gerente logado (Setup) | Token GERENTE; mesmo body do T03 | **201** + `id`, `nome: "Suco de Laranja"`, `precoBase: 8.5`, `ativo: true`; cabeçalho `Location: /produtos/{id}` | Produtos/T04 - GERENTE cria produto; `docs/evidencias/T04.png` |
| T05 | Pedido válido com pagamento mock aprovado | POST /pedidos | Cliente logado (T01); produto 1 com estoque na unidade 1 | Cabeçalho `Idempotency-Key`; body: `{"canalPedido": "APP", "unidadeId": 1, "itens": [{"produtoId": 1, "quantidade": 2}], "formaPagamento": "MOCK", "simulacaoPagamento": "APROVAR"}` | **201** + `canalPedido: "APP"`, `total: 29.8`, `pagamento.status: "APROVADO"`, `status: "EM_PREPARO"`; cabeçalho `Location: /pedidos/{id}` | Pedidos/T05 - Criar pedido válido (pagamento aprovado); `docs/evidencias/T05.png` |
| T06 | Cozinha atualiza status do pedido | PATCH /pedidos/{id}/status | Pedido do T05 em `EM_PREPARO`; cozinha logada (Setup) | Path: `id` do T05; token COZINHA; body: `{"status": "PRONTO"}` | **200** + `id` do pedido, `status: "PRONTO"`, `atualizadoEm` | Pedidos/T06 - Cozinha atualiza status para PRONTO; `docs/evidencias/T06.png` |
| T07 | Pagamento mock recusado | POST /pedidos | Cliente logado (T01) | Cabeçalho `Idempotency-Key`; body: `{"canalPedido": "WEB", "unidadeId": 1, "itens": [{"produtoId": 3, "quantidade": 1}], "formaPagamento": "MOCK", "simulacaoPagamento": "NEGAR"}` | **402** + `codigo: "PAGAMENTO_NEGADO"`, `mensagem: "O pagamento foi negado pelo gateway."`, `contexto.pedidoStatus: "AGUARDANDO_PAGAMENTO"`, `contexto.tentativa: 1`, `contexto.tentativasRestantes: 2`, `contexto.motivo: "NEGADO_SIMULADO"` | Pagamento/T07 - Pagamento mock recusado; `docs/evidencias/T07.png` |
| T08 | Nova tentativa aprovada atualiza o status | POST /pagamentos | Pedido do T07 em `AGUARDANDO_PAGAMENTO` | Cabeçalho `Idempotency-Key`; body: `{"pedidoId": <pedido do T07>, "formaPagamento": "MOCK", "simulacaoPagamento": "APROVAR"}` | **201** + `status: "APROVADO"`, `tentativa: 2`, `pedido.status: "EM_PREPARO"` | Pagamento/T08 - Nova tentativa de pagamento aprovada; `docs/evidencias/T08.png` |
| T09 | Campo obrigatório ausente | POST /pedidos | Cliente logado (T01) | Cabeçalho `Idempotency-Key`; body sem `canalPedido`: `{"unidadeId": 1, "itens": [{"produtoId": 1, "quantidade": 1}], "formaPagamento": "MOCK"}` | **422** + `codigo: "VALIDACAO_INVALIDA"`; `detalhes`: `canalPedido` → "Campo obrigatório." | Erros/T09 - Pedido sem campo obrigatório (canalPedido); `docs/evidencias/T09.png` |
| T10 | Formato inválido (quantidade negativa) | POST /pedidos | Cliente logado (T01) | Cabeçalho `Idempotency-Key`; body: `{"canalPedido": "APP", "unidadeId": 1, "itens": [{"produtoId": 1, "quantidade": -1}], "formaPagamento": "MOCK"}` | **422** + `codigo: "VALIDACAO_INVALIDA"`; `detalhes`: `itens[0].quantidade` → "Deve ser maior ou igual a 1." | Erros/T10 - Pedido com quantidade negativa; `docs/evidencias/T10.png` |
| T11 | Pedido com produto inexistente | POST /pedidos | Cliente logado (T01) | Cabeçalho `Idempotency-Key`; body: `{"canalPedido": "APP", "unidadeId": 1, "itens": [{"produtoId": 99999, "quantidade": 1}], "formaPagamento": "MOCK"}` | **404** + `codigo: "RECURSO_NAO_ENCONTRADO"`, `mensagem: "Produto 99999 não encontrado."`, `detalhes[0].campo: "itens[0].produtoId"` | Erros/T11 - Pedido com produto inexistente; `docs/evidencias/T11.png` |
| T12 | Pedido com estoque insuficiente | POST /pedidos | Cliente logado (T01); seed com a unidade 2 sem pó de café | Cabeçalho `Idempotency-Key`; body: `{"canalPedido": "APP", "unidadeId": 2, "itens": [{"produtoId": 4, "quantidade": 1}], "formaPagamento": "MOCK"}` | **409** + `codigo: "ESTOQUE_INSUFICIENTE"`; `detalhes`: `itens[0].produtoId` → "Produto 4 indisponível na unidade 2 para a quantidade solicitada."; nenhum pedido criado | Erros/T12 - Pedido com estoque insuficiente; `docs/evidencias/T12.png` |
| T13 | Auditoria registra ações sensíveis | GET /auditoria | T05 e T06 executados; gerente logado (Setup) | Query: `entidade=pedido&entidadeId=<pedido do T05>`; token GERENTE | **200** + registros `PEDIDO_CRIADO`, `PEDIDO_PAGO` e `PEDIDO_STATUS_ALTERADO`, este com `usuarioId` da cozinha, `dadosAntes` `EM_PREPARO`, `dadosDepois` `PRONTO` e `traceId` | Auditoria/T13 - Auditoria registra ações do pedido; `docs/evidencias/T13.png` |

## Demonstrar o fluxo

Com a API rodando, em outro terminal:

```bash
python scripts/demo_fluxo.py
```

O script faz: pedido aprovado no totem → cozinha marca PRONTO → atendente marca ENTREGUE → histórico;
pagamento negado com nova tentativa; gateway sem resposta (202, reconciliado pelo job em até 30 s);
erro de `canalPedido` ausente; filtro por canal.

Pelo Swagger: faça `POST /auth/login`, copie o `accessToken`, clique em **Authorize** e chame
`POST /pedidos` com o cabeçalho `Idempotency-Key` (qualquer texto único, ex.: um UUID).

```json
{
  "canalPedido": "APP",
  "unidadeId": 1,
  "itens": [{ "produtoId": 1, "quantidade": 2 }],
  "formaPagamento": "MOCK",
  "simulacaoPagamento": "APROVAR"
}
```

`simulacaoPagamento` controla o gateway mock:

| Valor | Resultado |
|---|---|
| `APROVAR` (padrão) | 201, pedido `EM_PREPARO`, estoque baixado |
| `NEGAR` | 402, pedido segue `AGUARDANDO_PAGAMENTO`; nova tentativa em `POST /pagamentos` |
| `TIMEOUT` | 202, pagamento `PENDENTE`; resolvido pelo job, por `POST /pagamentos/{id}/reconciliar` ou pelo webhook |

### Promoções

Somente o GERENTE gerencia promoções (`POST/GET/PUT/DELETE /promocoes`). Sem `codigo`, a promoção é
automática; com `codigo`, vale quando o pedido envia `codigoPromocao`. `unidadeId`, `produtoId` e `canal`
vazios valem para todos. Cada item recebe no máximo uma promoção (maior `prioridade`; empate, maior desconto).

```json
{ "nome": "Totem: 10% na tapioca", "tipo": "PERCENTUAL", "valor": 10, "produtoId": 1,
  "canal": "TOTEM", "inicio": "2026-12-01", "fim": "2026-12-31", "prioridade": 1 }
```

Para simular o webhook do gateway: `python scripts/enviar_webhook.py PAG-{pedidoId}-T1 APROVADO`.

## Estrutura do projeto

```
app/
  main.py            inicialização, middleware de rastreio e log, rotina periódica, /health
  config.py          configurações (variáveis de ambiente e .env)
  database.py        conexão com o banco (SQLite com WAL e chaves estrangeiras) e sessão
  migracoes.py       aplicação das migrations na inicialização
  models.py          entidades do modelo de dados
  schemas.py         contrato JSON (camelCase), incluindo o schema de erro
  errors.py          padrão único de erro
  security.py        bcrypt, JWT e controle de acesso por perfil
  paginacao.py       paginação das listagens
  jobs.py            reconciliação de pagamentos pendentes e expiração de pedidos
  seed.py            dados iniciais (python -m app.seed)
  routers/           auth, usuarios, unidades, produtos, estoque, pedidos, pagamentos, promocoes, fidelidade, auditoria
  services/          pedido, pagamento, estoque, fidelidade, promocao, gateway, idempotencia, auditoria
migrations/          migrations do Alembic (versions/0001_esquema_inicial.py)
alembic.ini          configuração do Alembic
.env.example         modelo das variáveis de ambiente
scripts/             demo_fluxo.py, enviar_webhook.py
postman/             coleção e ambiente do Postman (cenários T01-T13)
docs/evidencias/     prints do Swagger de cada cenário
tests/               testes automatizados
```

## Como os requisitos foram atendidos

| Requisito | Implementação |
|---|---|
| Persistência | SQLite via SQLAlchemy, com esquema versionado por migrations (Alembic); CRUD real, constraints `CHECK`, FKs e índices por unidade/canal/status |
| Autenticação e perfis | JWT (30 min) + refresh token opaco com rotação (7 dias); perfis CLIENTE, ATENDENTE, COZINHA, GERENTE |
| Senha com hash | bcrypt; senha nunca é devolvida nem registrada em log |
| Erro padronizado | Um único JSON para todas as falhas, inclusive validação do FastAPI, 404 de rota e 500 |
| `canalPedido` | Enum obrigatório; ausente ou inválido → 422; inválido em filtro → 400; canal x perfil → 403 |
| Idempotência | `Idempotency-Key` em pedidos e pagamentos; chave derivada `PAG-{pedido}-T{n}` no gateway |
| Estoque | Reserva atômica com `UPDATE` condicional (sem venda acima do saldo, testado com 20 pedidos simultâneos) |
| Tolerância a falhas | Retry com backoff, circuit breaker, pagamento `PENDENTE`, reconciliação e webhook |
| Auditoria | Tabela somente de inserção com ator, ação, antes/depois, IP e `traceId`; `GET /auditoria` |
| LGPD | Consentimento versionado para fidelidade; exclusão de conta por anonimização |
| Documentação | Swagger gerado automaticamente, com exemplos e respostas de erro por rota |

## Limitações conhecidas

- A operadora de pagamento simulada guarda as cobranças em memória: reiniciar a API com um pagamento pendente
  faz a reconciliação marcá-lo como negado (`REFERENCIA_DESCONHECIDA`).
- O SQLite guarda decimais como REAL; os valores são arredondados na aplicação. Em produção, use PostgreSQL ou
  SQL Server, trocando `DATABASE_URL`.
- Cancelar um pedido já em preparo não devolve os insumos ao estoque automaticamente (entrada manual do gerente).
- Promoções aceitam só os tipos `PERCENTUAL` e `VALOR_FIXO` (sem "leve X, pague Y").
