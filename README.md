# Projeto Administrativo-Financeiro — Etapas 1, 2 e 3

Projeto desenvolvido para a disciplina de **Prática de Engenharia de Software**.

Na primeira etapa foi implementado um processador de notas fiscais em PDF utilizando **Agents de IA** e a API do **Google Gemini**.

O usuário envia uma nota fiscal pela interface web e o sistema:

1. extrai os dados da nota fiscal;
2. interpreta os produtos;
3. classifica o tipo de despesa;
4. devolve os dados em formato JSON na tela.

Na segunda etapa, após a extração, o sistema analisa os dados no banco de dados:

1. consulta se o **FORNECEDOR** existe;
2. consulta se o **FATURADO** existe;
3. consulta se a classificação da **DESPESA** existe;
4. mostra na tela o resultado da consulta (`EXISTE – ID: X` ou `NÃO EXISTE`);
5. cria o fornecedor, o faturado e a despesa que ainda não existirem;
6. cria o registro do movimento (contas a pagar) e suas parcelas;
7. informa ao usuário que o registro foi lançado com sucesso.

Também foram implementadas as funcionalidades de cadastro listadas no documento, seguindo a recomendação de layout:

| Funcionalidade | Tela |
|---|---|
| MANTER FORNECEDOR / MANTER CLIENTE (PESSOAS) | Clientes / Fornecedores |
| MANTER FATURADO (PESSOAS) | Faturados |
| MANTER TIPO DE DESPESA (CLASSIFICAÇÃO) | Tipos de Despesa |
| MANTER TIPO DE RECEITA (CLASSIFICAÇÃO) | Tipos de Receita |
| REGISTRAR CONTAS A PAGAR | Contas a Pagar |
| REGISTRAR CONTAS A RECEBER | Contas a Receber |

Em todas as telas:

- a tabela de registros inicia vazia;
- os dados são carregados pela **Busca** ou por **Todos**;
- **Todos** carrega somente registros com status `ATIVO`;
- clicar no título de uma coluna ordena a tabela por ela;
- a busca aceita mais de um termo (todos precisam ser encontrados);
- as ações da tabela são **Editar** e **Excluir** (lógico);
- no cadastro e na edição o campo `STATUS` fica oculto (o cadastro nasce `ATIVO`);
- **Excluir** altera o `STATUS` para `INATIVO` (nenhum registro é apagado);
- registros inativos aparecem na busca com a ação **Reativar**.

Contas a pagar e a receber podem ter uma ou mais classificações (tipos de despesa ou de receita) e uma ou mais parcelas, com datas de vencimento distintas.

Na terceira etapa foi implementada a **Consulta Inteligente (RAG)**: uma tela para digitar perguntas sobre as contas do banco de dados, com resposta elaborada pelo Gemini. Há duas formas de busca:

| Forma de busca | Como recupera as contas |
|---|---|
| **RAG Simples** | Procura as palavras da pergunta (sem acento e sem palavras comuns) no texto de cada conta: fornecedor/cliente, faturado, produtos, classificação, número da nota e datas. As 20 contas com mais palavras encontradas vão para o Gemini. |
| **RAG Embeddings (semântica)** | A pergunta vira um vetor (embedding) e é comparada com o vetor de cada conta por similaridade de cosseno. As 10 contas mais próximas vão para o Gemini. Encontra pelo sentido: "combustível para as máquinas" encontra notas de óleo diesel. |

A tela mostra a resposta do Gemini e as **fontes consultadas** (contas usadas, com a pontuação da busca simples ou a similaridade da semântica).

---

## Tecnologias utilizadas

- Python
- Flask
- JavaScript
- HTML
- CSS
- Google Gemini API
- python-dotenv
- SQLAlchemy
- PostgreSQL (Render) / SQLite (local)
- Bootstrap 5

---

## Arquitetura

O projeto utiliza três agentes principais.

### Agent1 — Extração

Responsável por receber a nota fiscal em PDF e extrair:

- Razão Social do fornecedor
- Nome Fantasia
- CNPJ
- Nome do faturado/destinatário
- CPF
- Número da Nota Fiscal
- Data de emissão
- Descrição dos produtos
- Parcelas
- Datas de vencimento e valores das parcelas
- Valor total

As parcelas são lidas do quadro **FATURA/DUPLICATAS** do DANFE. Nota à vista ou sem duplicatas retorna uma parcela única com o valor total e vencimento na data de emissão, então o JSON nunca mostra `quantidadeParcelas: 0` e fica igual ao que é gravado no banco.

### Agent2 — Classificação

Responsável por analisar os produtos extraídos pelo Agent1 e classificar a despesa conforme as categorias definidas pelo projeto.

Exemplos:

- INSUMOS AGRÍCOLAS
- MANUTENÇÃO E OPERAÇÃO
- RECURSOS HUMANOS
- SERVIÇOS OPERACIONAIS
- INFRAESTRUTURA E UTILIDADES
- ADMINISTRATIVAS
- SEGUROS E PROTEÇÃO
- IMPOSTOS E TAXAS
- INVESTIMENTOS

Caso os produtos não tenham informação suficiente para uma classificação confiável, nenhuma categoria é atribuída.

### Análise e lançamento (Etapa 2)

Implementados em `services/lancamento_service.py`:

- `analisar_dados`: consulta fornecedor (por CNPJ), faturado (por CPF) e classificação da despesa (pela descrição). Sem documento na nota, a pessoa é consultada pelo nome.
- `lancar_registro`: em uma única transação, cria o que não existir e registra o movimento com suas parcelas.

Caso falte razão social do fornecedor, nome do faturado, classificação da despesa ou valor total, nada é gravado e a tela informa o que não foi identificado.

### Agent3 — Consulta com RAG (Etapa 3)

Implementado em `agents/agent3/consulta_rag.py`, com a recuperação em `services/rag_service.py`. Segue as três etapas do RAG:

1. **Retrieval**: recupera as contas ativas relevantes, pela busca simples ou pela semântica;
2. **Augmentation**: injeta o texto das contas recuperadas no prompt, junto com a pergunta;
3. **Generation**: o Gemini escreve a resposta usando somente essas contas. Para somas e contagens ele usa a execução de código, o que evita erros de conta.

Os embeddings (`gemini-embedding-001`, 768 dimensões) ficam na tabela `embeddingmovimento`, que funciona como índice vetorial. Cada vetor guarda o hash do texto da conta: conta nova ou alterada é reindexada automaticamente na próxima busca semântica (ou pelo botão **Atualizar índice**).

---

## Banco de dados

Entidades afetadas (`database/modelos.py`):

| Tabela | Conteúdo gravado |
|---|---|
| `pessoas` | Tipo `CLIENTE-FORNECEDOR` (cliente/fornecedor) ou `FATURADO`, razão social, fantasia, CPF/CNPJ, status |
| `classificacao` | Tipo `DESPESA` ou `RECEITA`, descrição (ex.: `MANUTENÇÃO E OPERAÇÃO`), status |
| `movimentocontas` | Tipo `APAGAR` ou `ARECEBER`, número da nota, data de emissão, descrição, valor total, status, cliente/fornecedor e faturado |
| `parcelacontas` | Identificação (`ÚNICA` ou `1/2`, `2/2`...), data de vencimento, valor da parcela |
| `movimentocontas_classificacao` | Classificações do movimento (um movimento pode ter uma ou mais) |
| `embeddingmovimento` | Embedding (vetor) de cada movimento e hash do texto indexado, usados pela busca semântica |

Cadastros criados recebem status `ATIVO`. As tabelas são criadas automaticamente na inicialização da aplicação.

---

## Fluxo da aplicação

```text
Usuário
   ↓
Upload da Nota Fiscal
   ↓
Flask
   ↓
Agent1
   ↓
Gemini
   ↓
Dados extraídos
   ↓
Agent2
   ↓
Gemini
   ↓
Classificação da despesa
   ↓
Consulta no banco (fornecedor, faturado, despesa)
   ↓
Resultado da consulta na tela
   ↓
Criação dos cadastros inexistentes + movimento + parcelas
   ↓
"Registro lançado com sucesso."
```

```text
Consulta Inteligente (RAG)

Pergunta + forma de busca
   ↓
Agent3
   ↓
Retrieval: busca simples (palavras) ou semântica (embedding da pergunta × índice vetorial)
   ↓
Augmentation: prompt = regras + contas recuperadas + pergunta
   ↓
Generation: Gemini escreve a resposta
   ↓
Resposta + fontes consultadas na tela
```

---

## Como executar

### 1. Clone o repositório

```bash
git clone https://github.com/Matheusv1007/projeto-administrativo-financeiro.git
```

### 2. Entre na pasta

```bash
cd projeto-administrativo-financeiro
```

### 3. Crie e ative o ambiente virtual

```bash
python -m venv .venv
.venv\Scripts\activate
```

### 4. Instale as dependências

```bash
pip install -r requirements.txt
```

### 5. Configure o `.env`

Crie um arquivo `.env` na raiz do projeto:

```env
APP_USERNAME=professor
APP_PASSWORD=SUA_SENHA_AQUI
SECRET_KEY=UMA_CHAVE_ALEATORIA_LONGA
GEMINI_MODEL=gemini-3.5-flash-lite
DATABASE_URL=
```

Sem `DATABASE_URL`, a aplicação usa o arquivo SQLite local `financeiro.db`.

Na aplica&ccedil;&atilde;o web, a chave Gemini &eacute; informada pelo
usu&aacute;rio depois do login. Ela &eacute; usada apenas durante a
requisi&ccedil;&atilde;o e n&atilde;o &eacute; armazenada pelo sistema.

Para executar diretamente os scripts de teste pelo terminal,
adicione tamb&eacute;m `GEMINI_API_KEY` ao `.env` local.

### 6. Execute

```bash
python app.py
```

Acesse no navegador:

```text
http://127.0.0.1:5000
```

### 7. Testes

```bash
python -m unittest tests.test_app
```

### 8. Notas fiscais de teste

Lança 200 notas fictícias de compra (fornecedores, faturados, classificações e parcelas) no banco configurado em `DATABASE_URL` (sem ela, no SQLite local). Rodar de novo não duplica as notas.

```bash
python -m scripts.gerar_notas_teste
python -m scripts.gerar_notas_teste --quantidade 50 --semente 7
```

### 9. Índice da busca semântica

A busca semântica indexa sozinha as contas pendentes, mas o plano gratuito do Gemini aceita 100 embeddings por minuto. Para indexar muitas contas de uma vez, use o script, que espera o limite e continua (precisa de `GEMINI_API_KEY` no `.env`):

```bash
python -m scripts.indexar_embeddings
```

---

## Deploy no Render

1. No Render, crie um **PostgreSQL** (New → PostgreSQL).
2. Copie a **Internal Database URL** do banco.
3. No serviço web, em **Environment**, adicione `DATABASE_URL` com essa URL.
4. Faça o deploy da branch atualizada. As tabelas são criadas na primeira inicialização.
5. Para popular e indexar o banco do Render, rode `scripts.gerar_notas_teste` e `scripts.indexar_embeddings` localmente com `DATABASE_URL` apontando para a **External Database URL**.

A tela principal mostra o **código da última atualização no GitHub** (hash do commit em execução, com link para o commit). No Render ele vem da variável `RENDER_GIT_COMMIT`, definida automaticamente a cada deploy; localmente é lido com `git rev-parse HEAD`.
