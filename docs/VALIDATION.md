# Validação executada

Registro de execução em **27 de novembro de 2026**, em ambiente Linux local. Os dados usados são fictícios e os bancos de teste são temporários.

## Ambiente

| Componente | Versão executada |
| --- | --- |
| Python | 3.12.14 |
| SQLite | 3.53.1 |
| FastAPI | 0.165.0 |
| Starlette | 1.10.0 |
| Pydantic | 2.14.4 |
| Uvicorn | 0.54.0 |
| pytest | 9.2.0 |
| httpx2 | 2.16.2 |

As dependências foram instaladas em um ambiente virtual isolado, fora dos arquivos do projeto. `python -m pip check` retornou `No broken requirements found.`. O arquivo `requirements.txt` registra as versões diretas e transitivas efetivamente instaladas. O cliente `httpx2` segue a recomendação da [documentação oficial do Starlette](https://starlette.dev/testclient/).

## Suíte automatizada

Comando, a partir da raiz do projeto e com as dependências instaladas:

```bash
python -B -m pytest -q
```

Resultado real:

```text
..........................                                               [100%]
26 passed in 0.73s
```

Não houve warnings nessa execução. A saída original está em [test-output.txt](./test-output.txt); os casos estão em [tests/test_inventory.py](../tests/test_inventory.py).

| Área | Comportamento verificado |
| --- | --- |
| Cadastro e edição | SKU normalizado e único, saldo inicial zero, campos permitidos e preservação de SKU |
| Tipos e limites | Recusa de booleanos, números como texto, valores fracionários ou negativos, campos extras, nulos explícitos e IDs maiores que `2^63−1` |
| Entradas e saídas | Atualização de saldo, histórico, preço capturado e rejeição de saldo negativo ou superior ao limite |
| Reenvios | Mesmo UUID e corpo não duplica; UUID com corpo diferente gera conflito; preço original é mantido |
| Concorrência | Duas saídas competindo pelo mesmo saldo: uma aceita e uma recusada; duas tentativas idênticas: um lançamento e um reenvio |
| Atomicidade | Falha de inserção do movimento desfaz a alteração prévia do saldo |
| Banco ocupado | Timeout de escrita convertido em `503`, com `Retry-After` e sem mutação parcial |
| Consultas | Busca parametrizada, caracteres de wildcard literais, filtros, paginação e resumo |
| Precisão | Valor agregado maior que `2^53` preservado como string decimal exata |
| Fronteiras HTTP | Origem externa recusada, escrita não JSON recusada, hosts permitidos e cabeçalhos |
| Demonstração e contrato | Seed em banco vazio, segunda execução sem duplicar e esquema OpenAPI |

Os testes de API usam o `TestClient` dentro de um gerenciador de contexto para executar a inicialização da aplicação. Os testes de concorrência usam SQLite real em arquivos temporários e duas conexões independentes, sem simular o resultado da transação.

## Verificação com servidor HTTP real

Foi iniciado um processo Uvicorn em `127.0.0.1`, com porta temporária e banco isolado. Um cliente HTTP local verificou:

- Seed pela CLI: 6 produtos e 12 movimentos fictícios.
- `/api/health`, `/`, `/api-docs` e `/api/openapi.json`: resposta `200`.
- CSS, dois scripts JavaScript e favicon: resposta `200` e tipos de conteúdo adequados.
- Páginas com CSP local; scripts e folhas de estilo apontam para arquivos locais, sem CDN.
- Resumo do seed: 6 produtos, 64 unidades, 2 produtos no mínimo ou abaixo, 12 movimentos e `inventory_value_cents: "193800"`.
- Cadastro `201`, entrada `201`, reenvio `200` sem duplicar, saída excessiva `409` e saldo final preservado em 4 unidades.
- ID superior ao intervalo INTEGER do SQLite: `422`, sem erro `500`.
- Contrato `422` da listagem de produtos apontando para a resposta de erro efetivamente usada.

O processo foi encerrado e o banco temporário removido. A saída com data, versões e resultados está em [http-output.txt](./http-output.txt).

## Interface

```text
node --check app/static/app.js       → código 0
node --check app/static/api-docs.js  → código 0
```

Uma conferência estrutural verificou IDs únicos, destinos dos labels, seletores literais usados pelos scripts e existência dos ativos locais. A leitura do código confirmou apresentação de dados com `textContent`/`createElement`, parsing de preços com `BigInt` e preservação do identificador de uma tentativa sem alteração dos campos.

Essas verificações não executam a interação em navegador. Não foi realizada revisão visual, teste de navegação por teclado, auditoria de acessibilidade ou teste completo de ponta a ponta da interface. A aplicação usa recursos modernos, como `dialog`, `fetch`, `BigInt` e `crypto`.

## Alcance dos resultados

Os resultados comprovam os cenários descritos neste ambiente. Não medem carga sustentada, vários processos distribuídos, recuperação após queda de energia, migrações, restauração de backup ou implantação pública. Windows e macOS têm instruções de execução, mas não foram ambientes de teste desta entrega. Não foi realizado pentest ou auditoria de segurança; o serviço continua sendo uma demonstração local sem autenticação.
