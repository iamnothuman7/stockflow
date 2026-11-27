# Arquitetura e decisões

## Objetivo e fronteira

StockFlow é uma demonstração local de catálogo e movimentos de estoque. O exercício central é manter saldo e histórico coerentes diante de entrada inválida, falha de gravação, reenvio e concorrência. A aplicação não representa um sistema comercial implantado.

| Camada | Responsabilidade | Arquivos |
| --- | --- | --- |
| Interface | Formulários, busca, filtros, paginação e apresentação dos estados da API | `app/static/` |
| HTTP | Rotas, contratos de resposta, limites de origem e tradução de erros | `app/main.py` |
| Contratos | Tipos estritos, limites e campos aceitos | `app/schemas.py` |
| Domínio | Regras do saldo, idempotência, consultas e resumo | `app/service.py`, `app/errors.py` |
| Persistência | Conexões, transações e integridade relacional | `app/database.py`, `app/schema.sql` |

O serviço não depende de FastAPI. Rotas síncronas usam conexões SQLite curtas, criadas e encerradas em cada operação; nenhuma conexão é compartilhada entre threads. O frontend utiliza `fetch` para caminhos da mesma origem e recebe apenas JSON. Nomes e observações são inseridos no DOM como texto, sem interpretar HTML.

## Modelo de dados

`products` contém SKU único, nome, preço unitário atual, estoque mínimo, saldo e datas. `movements` guarda um UUID único da operação, referência ao produto, direção, quantidade, preço unitário capturado no lançamento, saldo resultante, observação e data.

O saldo materializado em `products` permite consultas simples. Uma movimentação aceita atualiza esse saldo e insere o lançamento na mesma transação. Não há endpoint para editar o saldo ou apagar histórico. O nome exibido no histórico vem do cadastro atual; ele não é um retrato histórico. Preço unitário e saldo do lançamento são retratos históricos.

## Fronteira transacional

Para cada movimentação:

1. Abrir conexão e executar `BEGIN IMMEDIATE`, adquirindo a transação de escrita antes de ler o saldo.
2. Consultar `request_id`. Se já existir, comparar os dados normalizados: retornar o original para reenvio igual ou recusar reutilização diferente.
3. Carregar o produto e verificar o novo saldo, incluindo os limites inferior e superior.
4. Atualizar saldo e data do produto; inserir o lançamento com preço e saldo capturados.
5. Confirmar as duas alterações juntas. Qualquer exceção desfaz a transação.

A exclusividade de escrita do SQLite faz a segunda operação aguardar e observar o saldo já confirmado pela primeira. A configuração WAL permite leituras concorrentes enquanto existe um escritor, mas não cria vários escritores simultâneos. O tempo padrão de espera é cinco segundos; bloqueios persistentes produzem `503` e `Retry-After: 1`.

Listagens, seus totais e o resumo são lidos dentro de uma transação de leitura. Assim, cada resposta usa uma visão consistente dos dados. Respostas separadas podem refletir instantes diferentes.

O teste de rollback injeta uma falha de inserção mediante um trigger temporário no banco isolado de teste. Esse trigger não pertence ao esquema da aplicação. Os testes concorrentes usam duas conexões e uma barreira de sincronização; eles verificam dois conflitos concretos, sem constituir ensaio de carga.

Referências: [transações](https://www.sqlite.org/lang_transaction.html), [isolamento](https://www.sqlite.org/isolation.html) e [WAL](https://www.sqlite.org/wal.html), documentação oficial do SQLite.

## Idempotência e limites

O UUID identifica uma tentativa lógica de movimentação. A comparação usa `product_id`, `kind`, `quantity` e `note` após validação. O preço não integra o corpo do pedido: é capturado no primeiro lançamento, e o reenvio devolve esse registro original mesmo que o preço do catálogo tenha mudado.

A interface preserva o UUID de uma tentativa incerta enquanto os dados não mudam. A API também funciona com clientes próprios. Um novo UUID com dados iguais é uma nova operação; deduplicação por conteúdo não é uma regra do projeto.

## Valores e validação

Preços são inteiros em centavos em todas as gravações. O valor do estoque soma `saldo × preço atual` com inteiros Python e é serializado como string decimal. Isso evita tanto estouro de `SUM` do SQLite quanto arredondamento no consumidor JavaScript. O frontend usa `BigInt` para apresentar centavos e para converter o preço digitado. O total é uma referência de catálogo, sem método de custeio contábil.

Contratos Pydantic recusam campos desconhecidos e tipos coercivos em entradas numéricas. Identificadores são limitados a `1..2^63−1`, quantidade a um milhão e saldo a um bilhão de unidades por produto. O banco usa tabelas `STRICT`, `CHECK`, unicidade e chave estrangeira como segunda barreira. Consultas usam parâmetros; os nomes de coluna no `PATCH` vêm de uma lista fixa, nunca de texto recebido do cliente.

## Fronteira de segurança

O servidor deve escutar somente em `127.0.0.1`. Hosts HTTP aceitos são `localhost` e `127.0.0.1`. Escritas exigem JSON e recusam origem de navegador diferente ou `Sec-Fetch-Site: cross-site`. Arquivos locais e uma CSP restritiva evitam dependências de CDN e scripts inline. Essas medidas são verificáveis no código, mas não fornecem autenticação nem protegem de outros processos locais autorizados a abrir conexões.

Não há usuário, senha, sessão, permissão por objeto, TLS ou rate limit. O projeto não deve ser exposto à rede sem decisões adicionais sobre identidade, autorização, transporte, limite de corpo, monitoramento, backups e implantação. Este documento não é um relatório de auditoria ou pentest.

## Escolhas deliberadas

- **SQL explícito:** duas tabelas e consultas curtas tornam as transações e os parâmetros fáceis de revisar. Um ORM não era necessário ao escopo.
- **SQLite local:** instalação simples e banco descartável para demonstração. Escritas são serializadas; escalar exigiria nova avaliação.
- **Sem exclusão de produtos ou movimentos:** evita apagar a trilha da demonstração. Correções de saldo podem ser representadas por novos movimentos com uma observação.
- **Esquema versão 1:** `PRAGMA user_version` detecta versão desconhecida, sem implementar migrações automáticas.
- **Seed conservador:** só inicia em catálogo vazio e nunca limpa dados. Cada movimento é atômico, mas o lote inteiro do seed não é uma transação única; uma interrupção pode deixar exemplos parciais.
- **Documentação local:** a página `/api-docs` lê o OpenAPI da aplicação e renderiza a referência sem serviço externo.
