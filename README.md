<img src="./assets/header.svg" alt="StockFlow — controle de estoque com rastreabilidade" width="100%" />

# StockFlow

**API de estoque com painel web em português, construída para demonstrar regras de negócio, consistência de dados e testes de concorrência.**

Cadastre produtos, registre entradas e saídas e acompanhe o histórico de cada operação. O saldo só muda por movimentações: cada lançamento registra quantidade, preço unitário daquele momento e saldo resultante. A interface usa HTML, CSS e JavaScript locais; o backend usa FastAPI e SQLite.

Este é um projeto demonstrativo para execução em **localhost**, com exemplos fictícios. Não possui autenticação, permissões por usuário ou preparação para exposição pública.

## O que você pode experimentar

- Cadastrar produtos com SKU único, preço em centavos e estoque mínimo.
- Editar nome, preço de referência e estoque mínimo, preservando o SKU e os movimentos anteriores.
- Registrar entradas e saídas com motivo opcional; saídas acima do saldo são recusadas.
- Reenviar uma movimentação com o mesmo identificador sem duplicar o lançamento.
- Pesquisar por nome ou SKU, filtrar produtos zerados ou que precisam de reposição e navegar por páginas.
- Consultar indicadores do estoque e filtrar o histórico por tipo no painel; a API também aceita filtro por produto.
- Explorar uma referência da API gerada a partir do OpenAPI, sem serviços ou scripts externos.

## Executar localmente

Ambiente validado: **Python 3.12.14** e **SQLite 3.53.1**. O esquema usa tabelas `STRICT`, disponíveis a partir do SQLite 3.37. Todas as dependências Python, incluindo as de teste, estão fixadas em [requirements.txt](./requirements.txt).

Entre na pasta do projeto antes dos comandos abaixo.

### Linux e macOS

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m app.seed
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Windows — PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.seed
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

O comando `python -m app.seed` é opcional: adiciona **6 produtos e 12 movimentos fictícios** somente se o banco não contém produtos. Para começar vazio, pule essa etapa e use **Novo produto** no painel. Executar o comando novamente não substitui um catálogo existente. O servidor também cria o esquema na primeira inicialização.

Abra:

| Recurso | Endereço local |
| --- | --- |
| Painel | <http://127.0.0.1:8000/> |
| Referência da API | <http://127.0.0.1:8000/api-docs> |
| Esquema OpenAPI | <http://127.0.0.1:8000/api/openapi.json> |
| Verificação do banco | <http://127.0.0.1:8000/api/health> |

Use `Ctrl+C` para encerrar. O banco é criado em `data/stockflow.sqlite3` e não faz parte do código entregue. Para usar outro arquivo, defina `STOCKFLOW_DB_PATH` antes de executar o seed e o servidor:

```bash
export STOCKFLOW_DB_PATH=/caminho/local/stockflow.sqlite3
```

No PowerShell: `$env:STOCKFLOW_DB_PATH = "C:\caminho\local\stockflow.sqlite3"`.

## Regras que o projeto demonstra

**Saldo e histórico na mesma transação.** A aplicação inicia uma transação de escrita antes de consultar o saldo. Se a saída não puder ser atendida, nenhum movimento é criado. Se a gravação do movimento falhar, a alteração do saldo é desfeita. Duas saídas concorrentes não podem consumir as mesmas unidades.

**Reenvios identificados.** Cada movimento recebe um UUID em `request_id`. O primeiro envio retorna `201`; o reenvio com os mesmos dados retorna `200` e `replayed: true`. Reutilizar esse UUID com outros dados retorna `409`. A interface mantém o identificador quando o resultado de uma tentativa fica incerto e os dados do formulário permanecem iguais.

**Dinheiro sem ponto flutuante.** Preços unitários são inteiros em centavos: `2490` representa R$ 24,90. O total `inventory_value_cents` é uma string decimal, pois a soma pode ultrapassar a faixa exata de inteiros do JavaScript. A interface formata valores com `BigInt`. Esse indicador usa o preço atual do catálogo; é um valor de referência, sem cálculo contábil de custo, lucro ou tributos.

**Validação no servidor e no banco.** A API recusa quantidades fracionárias, números enviados como texto, campos desconhecidos, preços negativos e IDs fora do intervalo do SQLite. Restrições `CHECK`, chave estrangeira e SKU único reforçam o esquema. Pesquisas usam parâmetros SQL e tratam `%` e `_` como caracteres literais.

| Campo | Limite |
| --- | --- |
| SKU | 2–32 caracteres; letras ASCII, números, ponto, hífen e sublinhado; normalizado para maiúsculas |
| Nome | 2–100 caracteres após remover espaços nas extremidades |
| Preço unitário | 0–100.000.000 centavos |
| Estoque mínimo | 0–1.000.000 unidades |
| Quantidade por movimento | 1–1.000.000 unidades inteiras |
| Saldo por produto | 0–1.000.000.000 unidades |
| Observação | Até 500 caracteres |
| Página da API | Até 100 registros por resposta |

Produtos começam com saldo zero. SKU, saldo e histórico não têm endpoints de edição direta; também não há exclusão de produtos ou movimentos. O filtro de reposição inclui produtos zerados e considera `saldo <= estoque mínimo`.

## API em poucos passos

Exemplo com `curl` em um shell Bash, depois de iniciar o servidor:

```bash
curl -X POST http://127.0.0.1:8000/api/products \
  -H 'Content-Type: application/json' \
  --data '{"sku":"EXEMPLO-01","name":"Produto de demonstração","unit_price_cents":2490,"min_stock":3}'
```

Use o `id` devolvido no cadastro e gere um UUID por operação. O UUID abaixo é apenas um exemplo público, sem função de credencial:

```bash
curl -X POST http://127.0.0.1:8000/api/movements \
  -H 'Content-Type: application/json' \
  --data '{"request_id":"e2a1113b-f943-4fe8-8ee7-6abe7a2b780c","product_id":1,"kind":"in","quantity":10,"note":"Entrada de demonstração"}'
```

Se o produto criado recebeu outro ID, substitua `product_id`. Para uma nova operação, gere outro UUID; para repetir a mesma tentativa, mantenha o UUID e o corpo.

| Método e caminho | Uso |
| --- | --- |
| `GET /api/summary` | Indicadores do catálogo e estoque |
| `GET /api/products` | Busca, filtro de saldo e paginação |
| `POST /api/products` | Cadastro com saldo zero |
| `GET /api/products/{id}` | Consulta de um produto |
| `PATCH /api/products/{id}` | Nome, preço e estoque mínimo |
| `GET /api/movements` | Histórico com filtros e paginação |
| `POST /api/movements` | Entrada ou saída idempotente |

Erros de domínio e validação seguem o formato `{"error":{"code":"...","message":"..."}}`; erros de validação também incluem `fields`. Conflitos de saldo, SKU ou idempotência usam `409`, entradas inválidas usam `422` e banco temporariamente ocupado usa `503` com `Retry-After: 1`.

## Testes e decisões

```bash
.venv/bin/python -B -m pytest -q
```

No Windows, substitua o executável por `.\.venv\Scripts\python.exe`.

Os testes cobrem regras do domínio, integração HTTP da aplicação, validação, idempotência, rollback, leitura consistente e disputas entre duas conexões independentes. Os cenários de concorrência verificam tanto duas saídas sobre o mesmo saldo quanto duas tentativas com o mesmo UUID.

- [Arquitetura e decisões](./docs/ARCHITECTURE.md)
- [Validação executada e seus limites](./docs/VALIDATION.md)
- [Saída real da suíte](./docs/test-output.txt)

## Limites da demonstração

O uso previsto é local e individual. Não há autenticação, autorização por usuário, TLS, limites de requisições, observabilidade operacional ou implantação configurada. Restrições de origem, hosts permitidos e cabeçalhos de segurança reduzem situações específicas; não substituem controle de acesso. Um cliente local sem cabeçalho `Origin` pode usar a API.

SQLite serializa escritas. O projeto trata espera por bloqueio e comprova dois cenários concorrentes, sem pretender oferecer resultados de carga ou escala distribuída. Não há migrações entre versões de esquema, sistema de backups, múltiplos depósitos, reservas, unidades fracionárias ou integração comercial. Nomes atuais dos produtos aparecem no histórico; preço e saldo de cada lançamento são preservados.

## Tecnologias e referências

FastAPI, Pydantic, Starlette, Uvicorn, SQLite, pytest e httpx2; frontend sem framework e sem CDN. Consulte [o ciclo de vida do FastAPI](https://fastapi.tiangolo.com/advanced/events/), [o cliente de testes do Starlette](https://starlette.dev/testclient/), [validação estrita do Pydantic](https://docs.pydantic.dev/latest/concepts/strict_mode/), [transações do SQLite](https://www.sqlite.org/lang_transaction.html) e [isolamento do SQLite](https://www.sqlite.org/isolation.html).

**Licença:** a licença de redistribuição deste projeto ainda não foi definida. As dependências mantêm suas próprias licenças e atribuições.
