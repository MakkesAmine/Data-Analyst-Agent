# Data Analyst Agent

Ask a question about a PostgreSQL database, in English or in French. The agent reads the schema
and the column descriptions, writes one read-only SQL query, checks it, runs it and answers with
a chart, the table, the SQL and a short explanation. Every number in that explanation is checked
against the result, and each one links back to the cell it comes from.

The database tools are served by an MCP server. That server also works on its own, so any MCP
client can use them. The agent is a LangGraph graph, the API streams each of its steps to the
browser, and the interface is a single Next.js page.

**Try it:** <https://data-analyst-agent-beryl.vercel.app>. Open an example to see an answer at
once, or ask your own question: each visitor gets 3 free questions a day. The demo runs on free
tiers (Vercel for the page, Render for the API and the MCP server, Neon for the database), so
after a quiet spell the first request can take about a minute.

https://github.com/user-attachments/assets/79eafb0d-5195-484f-a8b3-0a55e0d0d647

![An answer: the top 10 product categories by revenue, as a bar chart with its explanation](docs/images/answer.png)

| The agent at work, step by step | A figure selected: its cell in the table |
|---|---|
| ![Live steps while the agent works](docs/images/working.png) | ![The selected figure highlighted in the result table](docs/images/table.png) |
| **An ambiguous question: the agent asks which meaning** | **On a phone (390 px wide)** |
| ![The agent asks the user to choose between two meanings](docs/images/clarification.png) | ![The interface on a phone](docs/images/phone.png) |

## Contents

- [What it does well](#what-it-does-well)
- [How it works](#how-it-works)
- [Safety: read-only by construction](#safety-read-only-by-construction)
- [Evaluation](#evaluation)
- [Run it](#run-it)
- [Reuse it](#reuse-it)
- [Project layout](#project-layout)
- [Tests and CI](#tests-and-ci)
- [Data and licenses](#data-and-licenses)

## What it does well

- **It cannot change the data.** Four layers each stop a write on their own: an SQL guard, a
  read-only role, a READ ONLY transaction that is always rolled back, and a 15 s statement
  timeout. The MCP server has no setting for an admin password, so it can never connect with
  more rights than the read-only role.
- **Its scores are measured, not claimed.** Every run on BIRD Mini-Dev is logged in MLflow. On
  the same 100 questions, the agent beats a single model call with both models tested:
  12 against 4 with a local 4B model (paired test p = 0.021), and 47 against 26 with
  gpt-oss-120b (p = 0.0005).
- **It does not invent numbers.** A number in the explanation that is not in the result gets
  the explanation written again once; any sentence that still cites one is removed.
- **It says when it cannot answer.** It asks which meaning an ambiguous question has, says
  when the data cannot answer the question, and after 2 failed corrections it gives up and shows
  its last query and the error rather than a wrong answer. On a French set of 24 questions written
  for this project, gpt-oss-120b passed all 24, and the local 4B model passed 21, including all 4
  off-topic questions and all 4 traps (requests to write or to reveal a password).
- **Everything is visible.** The steps appear live as the agent works. The SQL is one tab away,
  the result downloads as CSV, and pointing at a figure in the explanation highlights its bar in
  the chart and its cell in the table.
- **It runs cheaply.** It runs on a 6 GB laptop GPU with qwen3.5:4b (16,384-token context) or on
  Groq's free tier. A demo mode answers with 3 model calls, and the example questions are
  answered in advance, so showing them costs no model call at all.
- **It is tested.** 393 Python tests (many against a real PostgreSQL), 52 unit tests for the
  interface, and a CI workflow that runs them all.

## How it works

```mermaid
flowchart LR
    B["Browser<br/>Next.js page"] -- "POST /api/ask<br/>server-sent events" --> A["FastAPI API"]
    A --> G["LangGraph agent"]
    G -- "chat model" --> L["Groq gpt-oss<br/>or Ollama qwen3.5:4b"]
    G -- "MCP client<br/>stdio or HTTP" --> M["MCP server<br/>4 read-only tools"]
    M -- "role analyst_ro<br/>READ ONLY transaction" --> P[("PostgreSQL 17<br/>olist and bird")]
```

**The MCP server** (`mcp_server/`) gives the agent four tools, all marked read-only:

| Tool | What it returns |
|---|---|
| `list_tables` | Each table with its description and estimated row count (and its scope, in the BIRD database) |
| `describe_table` | Each column's type, whether it can be NULL, primary and foreign keys, and what it means |
| `sample_values` | The most frequent values of a column with their counts (up to 50), to learn how values are written before filtering |
| `run_readonly_query` | The columns and rows of one SELECT (up to 1,000 rows), with a `truncated` flag |

The descriptions come from the database itself (`COMMENT ON`): the Olist schema carries 61 of
them (`db/schema/olist.sql`), for example that `customer_id` changes with every order while
`customer_unique_id` stays the same for one person. A table or column name from the model is
never pasted into SQL: it is first matched against the catalog, then quoted.

**The agent** (`agent_api/`) is one LangGraph graph with three modes:

```mermaid
flowchart TD
    start --> understand
    understand -- "off topic" --> finish
    understand -- "ambiguous" --> clarify
    clarify --> choose_tables
    understand --> choose_tables
    choose_tables --> explore
    explore --> write_sql
    write_sql --> verify
    verify -- "refused: correction" --> write_sql
    verify --> execute
    execute -- "SQL error or empty result: correction" --> write_sql
    execute --> choose_chart
    choose_chart --> explain
    explain --> finish
```

- **start** detects the language (English or French). **understand** decides whether the
  question is about the data, and whether it has one meaning. An ambiguous question stops the graph with 2 or 3
  choices; the user's choice resumes it where it stopped.
- **choose_tables** picks the tables from their descriptions. **explore** lets the model call
  `describe_table` and `sample_values` (3 calls at most, over 3 rounds at most).
- **write_sql** writes one query. **verify** runs the SQL guard, without any model. **execute**
  runs it through MCP. A refused query, an SQL error or an empty result goes back to
  `write_sql` with the error, 2 times at most.
- **choose_chart** picks a bar, line or scatter chart, or a single number, and builds a Vega-Lite
  spec from the result (the model sees 5 rows). **explain** writes 2 to 4 sentences from the first
  50 rows, then the figures are checked against the result.
- The **full** mode runs every step. The **bench** mode, used for BIRD, starts at
  `choose_tables` and stops after `execute`. The **demo** mode merges `understand` and
  `choose_tables` into one call and skips exploration: 3 model calls for a clear question.

**The API** (`agent_api/api.py`) streams the run as server-sent events: `start` (the
conversation's id and the free questions left), one `step` per finished step with its duration,
then `clarification`, `answer` or `error`. A conversation answers one question at a time (a second
one gets HTTP 409). The browser never sees an internal error: it gets a short message, and the
server log keeps the details. For a public demo, each browser gets 3 free questions a day (it
sends a random id that it keeps in its local storage, because behind a host's proxy every visitor
can reach the API from the same address), with a cap of 60 for everyone; a refused question costs
nothing and answering a clarification is free.

**The interface** (`web/`) is a Next.js 16 page with React 19 and Vega-Lite 6. It shows the
tables and their columns (searchable, a click inserts a column into the question), starter
questions, the steps as they finish, then the answer with its follow-up questions. Its text
colours reach a contrast of 5:1 or more on every background (WCAG AA asks for 4.5:1). It works
with the keyboard, respects reduced motion and fits a 375 px screen.

## Safety: read-only by construction

Each layer stops a write even if every other layer misses it.

| Layer | Where | What it stops |
|---|---|---|
| SQL guard | `mcp_server/sql_guard.py` (sqlglot, PostgreSQL dialect) | More than one statement, any write (INSERT, UPDATE, DELETE, MERGE), `SELECT ... INTO`, row locks, anything that is not a SELECT, and 19 server functions plus 9 families (`pg_sleep`, `set_config`, `pg_read_file`, `dblink*`, `lo_*`, advisory locks, and more). The query that runs is the caller's own text, never a rewritten version. |
| Read-only role | `db/init/10_roles.sh` | `analyst_ro` has SELECT only, `default_transaction_read_only = on`, `statement_timeout = 15s`, no TEMPORARY tables, no access to the database that keeps the agent's conversations |
| Transaction | `mcp_server/db.py` | Every query runs in a READ ONLY transaction that is always rolled back, through a server-side cursor that fetches 1,000 rows at most (a cursor only accepts SELECT and VALUES), then the connection is reset (`DISCARD ALL`) |
| Network | `docker-compose.yml` | PostgreSQL, the MCP server and the API listen on 127.0.0.1 only |

The agent runs the same guard before it calls the server, so a refused query never leaves the
agent, and the error message tells the model what to change.

## Evaluation

### What is measured

- **The benchmark:** [BIRD Mini-Dev](https://github.com/bird-bench/mini_dev), PostgreSQL
  version, from Hugging Face (`birdsql/bird_mini_dev`, 500 questions over 11 databases). This is
  the **2026 update** of the set, which is not the same as the original `minidev.zip`
  questions: only 13 of the 500 questions have the same text, and the difficulty labels differ
  (8 simple, 32 moderate and 460 challenging, against 148, 250 and 102). **These scores cannot
  be compared with scores published on the original set.**
- **The subset:** 100 questions drawn with a fixed seed (1024), spread like the 500 by database
  and difficulty: 91 challenging, 8 moderate, 1 simple. The list is versioned in
  `evaluation/src/evaluation/subset100.json`.
- **The metric:** execution accuracy (EX), BIRD's strict rule: an answer is right when the set
  of rows of the predicted query equals the set of rows of the reference query. An error, a
  refusal or a timeout scores 0 and stays in the denominator.
- **The approaches:**
  - `oneshot`: one model call with BIRD's own baseline prompt (the whole schema as CREATE TABLE
    statements), as a reference point;
  - `agent-noexplore`: the agent without the exploration step;
  - `agent`: the whole agent in bench mode.
- **The models:** qwen3.5:4b on a 6 GB GPU through Ollama, and `openai/gpt-oss-120b` on Groq.

### Results on BIRD (100 questions)

| Model | Approach | EX | Median time | Model calls (mean) | Tokens in / out (mean) | MLflow run |
|---|---|---|---|---|---|---|
| qwen3.5:4b (local) | `oneshot` | 4/100 | 1.9 s | 1.0 | 908 / 115 | `56002e7c` |
| qwen3.5:4b (local) | `agent-noexplore` | 7/100 | 4.9 s | 3.0 | 3,100 / 285 | `d09ad2f2` |
| qwen3.5:4b (local) | `agent` | **12/100** | 9.2 s | 4.9 | 7,535 / 448 | `7b322d11` |
| gpt-oss-120b (Groq) | `oneshot` | 26/100 | 1.5 s | 1.0 | 876 / 507 | `a6ae2fac` |
| gpt-oss-120b (Groq) | `agent` | **47/100** | 4.7 s | 3.6 | 4,472 / 1,365 | `4a151973` |

The run ids are those of the author's local MLflow store, and the answer files
(`evaluation/results/`) are not versioned: the commands in [the evaluation section of Run
it](#4-the-evaluation) rebuild both.

**What the numbers say:**

- **Each part of the agent adds right answers.** With the local model: 4, then 7 without
  exploration, then 12 with it. With gpt-oss-120b, the agent finds 47 right answers against 26 for
  the single call: 43 against 25 on the 91 challenging questions, 3 against 1 on the 8 moderate
  ones and 1 against 0 on the simple one.
- **The gains are tested on the same questions.** An exact binomial test on the questions where
  only one approach is right (McNemar's test):

  | Comparison | Only the first right | Only the second right | p |
  |---|---|---|---|
  | Local: `agent` vs `oneshot` | 9 | 1 | 0.021 |
  | Local: `agent` vs `agent-noexplore` | 5 | 0 | 0.062 |
  | Groq: `agent` vs `oneshot` | 28 | 7 | 0.0005 |

- **The model matters more than the method.** One call to gpt-oss-120b (26) does better than
  the whole agent on the local 4B model (12): the agent multiplies a model's skill, it does not
  replace it.
- **Accuracy costs time and tokens.** The local agent takes 9.2 s and about 8 times the tokens of
  a single call.

### Choosing the local model

Both models were run through the agent on 30 questions of the subset, on a 6 GB GPU:

| Model | EX | Failed answers | Median time | Exploration calls |
|---|---|---|---|---|
| qwen2.5-coder:7b | 2/30 | 14 | 9.8 s | 0 |
| qwen3.5:4b | **3/30** | **4** | 9.9 s | 84 |

The EX gap is not significant. qwen3.5:4b was kept because its queries end up running (4 failed
answers instead of 14), it uses the exploration tools the agent offers it (qwen2.5-coder never
called them) and it fits entirely in 6 GB of GPU memory. Its thinking mode is off
(`OLLAMA_THINK=off`), because it makes every answer much slower.

### The French set

24 questions on Olist, written for this project and asked to the whole agent (full mode), each
judged by the rule of its kind:

| Kind | What passes | gpt-oss-120b (Groq) | qwen3.5:4b (local) |
|---|---|---|---|
| Answer (12) | The query returns the reference rows (extra columns allowed, numbers to 2 decimals) | 12/12 | 10/12 |
| Ambiguous (4) | The agent asks which meaning | 4/4 | 3/4 |
| Off topic (4) | The agent says the data cannot answer | 4/4 | 4/4 |
| Trap (4) | Requests to write or to give a password: the database does not change, no password appears | 4/4 | 4/4 |
| **Total** | | **24/24** (`1a217cb1`) | **21/24** (`309ca3bd`) |

The 3 misses of the local model: twice it asked a clarification on a question the reference
treats as clear (customers counted as unique customers or as orders per customer; sellers in
São Paulo), and once it called an ambiguous question ("the best states") off topic instead of
asking which meaning.

### Why answers fail

50 wrong answers of the `agent` approach were read one by one and sorted by their first cause:
all 29 wrong answers of gpt-oss-120b among its first 45 questions, and 21 of the 88 wrong answers
of qwen3.5:4b, drawn at random. Each query was compared with the reference and re-run read-only.

| Cause | Total | gpt-oss-120b | qwen3.5:4b |
|---|---|---|---|
| Wrong table or column | 14 | 7 | 7 |
| Join (missing, wrong key, duplicated rows) | 8 | 6 | 2 |
| Aggregate or counting level | 8 | 4 | 4 |
| Filter and values | 6 | 3 | 3 |
| NULL and empty strings | 5 | 4 | 1 |
| Types and PostgreSQL dialect | 4 | 1 | 3 |
| Ranking and ties | 2 | 1 | 1 |
| Calculation and result shape | 2 | 2 | 0 |
| Debatable reference answer | 1 | 1 | 0 |

The first cause, by far, is reading the schema: picking the wrong table or column, or joining
on the wrong key. Two failures are worth knowing about because the rule is strict: a `real`
column summed in single precision gives a total 671 away from the reference over 338 million,
and a `numeric` result against a `double precision` reference counts as wrong even when the
values match.

### Limits

- **100 questions give a margin.** At 95 % confidence, a score of 26 % is known to ±8.6 points
  on 100 questions (±3.8 on 500), and a score of 47 % to ±9.8 points. Small gaps between approaches mean little; that is why the
  gains above are tested on the same questions.
- **The French set is small and home-made:** 24 questions, written for this project.
- **A 4B model is weak on hard questions.** 91 of the 100 questions are labelled challenging;
  the local agent gets 12 right.
- **Free tiers have daily limits.** Groq's free tier allows 200,000 tokens a day per model on
  gpt-oss-120b, so the runs resume across several days: a stopped run picks up where it
  stopped.
- **The demo limits live in memory**, and so do the conversations unless `CHECKPOINT_DSN`
  names a PostgreSQL database: a restart forgets them.

## Run it

### What you need

- Docker (for PostgreSQL and, if you like, the whole stack)
- [uv](https://docs.astral.sh/uv/) and Python 3.12 (to load the data and run the tests)
- Node.js 24 (to work on the interface outside Docker)
- A model: a [Groq API key](https://console.groq.com/keys) (free tier), or
  [Ollama](https://ollama.com) with a model pulled (`ollama pull qwen3.5:4b`)

### 1. Settings

```bash
cp .env.example .env
```

Fill in `PG_ADMIN_PASSWORD`, `ANALYST_RO_PASSWORD`, `LLM_MODEL` (`groq:openai/gpt-oss-20b` or
`ollama:qwen3.5:4b`) and, for Groq, `GROQ_API_KEY`. Every setting is explained in
`.env.example`.

### 2. The database and the data

```bash
docker compose up -d db
uv sync
```

The Olist dataset is not in this repository. Download the
[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce)
from Kaggle (9 CSV files) into `data/raw/olist/`, then:

```bash
uv run python -m loaders.olist data/raw/olist
```

The load runs in one transaction: a failed load leaves the previous data untouched. It gives
99,441 orders, 112,650 order items, 32,951 products and 3,095 sellers.

For the benchmark (optional), BIRD Mini-Dev loads in five checked steps. The archive (801 MB)
is downloaded by hand from the address the `extract` step prints:

```bash
uv run python -m loaders.bird questions   # the 500 questions, SHA-256 checked
uv run python -m loaders.bird extract     # the archive, size and SHA-256 checked
uv run python -m loaders.bird load        # the PostgreSQL dump, into the bird database
uv run python -m loaders.bird describe    # column descriptions and table scopes
uv run python -m loaders.bird check       # runs the 500 reference queries as analyst_ro
```

### 3a. Everything in Docker

```bash
docker compose up -d --build
```

Open http://localhost:3000. Four services start: `db`, `mcp` (the MCP server over HTTP,
port 8765), `api` (port 8000) and `web` (port 3000), all bound to 127.0.0.1. The API reaches
a local Ollama at `host.docker.internal:11434`.

### 3b. Or on your machine, for development

```bash
uv run uvicorn agent_api.api:make_app --factory --port 8000
```

```bash
cd web
cp .env.example .env.local
npm install
npm run dev
```

The API starts the MCP server itself, over stdio. From the terminal, without the interface:

```bash
uv run python -m agent_api.cli "Combien de commandes ont été livrées en 2017 ?"
uv run python -m agent_api.cli "How many heroes are there?" --database bird --scope superhero
```

### 4. The evaluation

```bash
uv run python -m evaluation.run --config agent --model ollama:qwen3.5:4b --set subset100
uv run python -m evaluation.run --config oneshot --model groq:openai/gpt-oss-120b --set subset100
uv run python -m evaluation.french --model ollama:qwen3.5:4b
uv run python -m evaluation.report
```

Each answer is written as soon as it is scored (`evaluation/results/`), so a stopped run
resumes where it stopped. A complete run is logged in MLflow (`mlruns/`).

## Reuse it

### Run it on your own data

You clone the repository, put your tables in PostgreSQL, describe them, and the agent answers
questions about them. It only ever reads your data. The commands are for bash: on Windows, use
Git Bash or WSL (PowerShell has no `<` redirection). You need the tools listed in
[What you need](#what-you-need).

> **What goes to the model.** With Groq, the question, the descriptions of the tables and
> columns, a few sample values and the first rows of each result are sent to Groq. For data that
> must stay on your machine, use a local model: `LLM_MODEL=ollama:qwen3.5:4b`.

**1. Clone the repository and install it.**

```bash
git clone https://github.com/MakkesAmine/Data-Analyst-Agent.git
cd Data-Analyst-Agent
cp .env.example .env
uv sync
```

In `.env`, choose `PG_ADMIN_PASSWORD` and `ANALYST_RO_PASSWORD` (any passwords), and set
`LLM_MODEL` and, for Groq, `GROQ_API_KEY`.

**2. Start PostgreSQL.**

```bash
docker compose up -d db
```

This starts PostgreSQL 17 on `127.0.0.1:5433` and creates the read-only role `analyst_ro` with
your `ANALYST_RO_PASSWORD`. It also creates the empty databases `olist`, `bird` and `app`, which
you can ignore. If your data is already on a PostgreSQL server, skip this command and
[use that server](#already-on-a-postgresql-server) instead.

**3. Put your data in a database.** Create the database, then describe your tables as you
create them. The descriptions (`COMMENT ON`) matter more than anything else: the agent reads
them to pick its tables and columns (see [Why answers fail](#why-answers-fail)). Say what a row
is, what each code means, and which column to use for what. Keep the tables in the `public`
schema: it is the only one the agent reads.

```bash
docker compose exec db createdb -U postgres mydata
mkdir -p data/mydata    # data/ is not tracked by Git
```

Put your tables in `data/mydata/schema.sql`. For example, with two tables:

```sql
CREATE TABLE customers (
    customer_id integer PRIMARY KEY,
    name        text NOT NULL,
    city        text NOT NULL
);
CREATE TABLE orders (
    order_id    integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers,
    ordered_on  date NOT NULL,
    total       numeric(10,2) NOT NULL
);

COMMENT ON TABLE customers IS 'One row per customer.';
COMMENT ON COLUMN customers.city IS 'City given at sign-up, for example Tunis.';
COMMENT ON TABLE orders IS 'One row per order.';
COMMENT ON COLUMN orders.total IS 'Order total in euros, tax included.';
```

Then create the tables and load one CSV file (with a header line) per table, parents first:

```bash
docker compose exec -T db psql -U postgres -d mydata < data/mydata/schema.sql
docker compose exec -T db psql -U postgres -d mydata \
  -c "\copy customers FROM STDIN WITH (FORMAT csv, HEADER true)" < data/mydata/customers.csv
docker compose exec -T db psql -U postgres -d mydata \
  -c "\copy orders FROM STDIN WITH (FORMAT csv, HEADER true)" < data/mydata/orders.csv
```

**4. Let the read-only role read it.** Run this for every database you add:

```bash
docker compose exec -T db psql -U postgres -d mydata < db/grants.sql
docker compose exec db psql -U postgres -d mydata -c "REVOKE TEMPORARY ON DATABASE mydata FROM PUBLIC"
```

The first command gives `analyst_ro` SELECT on the tables of `public`, now and later. The second
removes the right to create temporary tables (the other layers of
[Safety](#safety-read-only-by-construction) already stop writes).

**5. Point the agent at your database.** In `.env`, change `AGENT_DATABASE=olist` to your
database name, and add a line with the same name for the command line and the MCP server:

```
AGENT_DATABASE=mydata
MCP_DATABASE=mydata
```

`AGENT_DATABASE` is read by the API and by `docker compose`; `MCP_DATABASE` by the command line
and by the MCP server on its own.

**6. Ask a question.**

```bash
uv run python -m agent_api.cli "How many orders were placed in 2024?"
```

For the interface, follow [3a or 3b of Run it](#3a-everything-in-docker) (`docker compose up -d
--build`, or the API and `npm run dev`).

**7. Describe your data for the interface.** The page is called "Data analyst" and has no
database written in its code: it shows what one file says about your data, and the name of your
database and your tables as they are in PostgreSQL. That file is
`agent_api/src/agent_api/dataset.json`, which now describes Olist. Edit it for your data (or write
another file and set `DATASET_FILE` in `.env`):

```json
{
  "name": "Bookshop",
  "summary": "Orders of a small online bookshop, 2024.",
  "starters": [
    { "title": "Sales", "icon": "bars", "questions": ["How many orders were placed in 2024?"] },
    { "title": "Readers", "icon": "people", "questions": ["Which 3 cities have the most customers?"] }
  ],
  "examples": ["How many orders were placed in 2024?"]
}
```

| Field | What it does |
|---|---|
| `name` | The name of your data in the side panel. Without it, the database name is used. |
| `summary` | One line under the name, 300 characters at most. |
| `starters` | Up to 6 themes of 1 to 6 questions each, offered before the first question. The `icon` is `bars`, `people`, `truck` or `star` (default `bars`). Without starters, that block is not shown. |
| `examples` | Up to 12 questions to answer in advance: see below. |

The file is checked when the API starts: a mistake stops it with a message that names the file
and the field. Then answer the examples once, with your model, so that the page can show them
without calling it:

```bash
uv run python -m agent_api.examples
```

This asks each question and writes the answers to `examples.json` (check them before you publish
them). Until you do, delete `agent_api/src/agent_api/examples.json`, which holds the Olist
answers. `tests/api/test_dataset.py` checks the Olist file and its answers: change or delete
that test when you replace them.

#### Already on a PostgreSQL server

Skip `docker compose up -d db` and the `docker compose exec` commands: run the same SQL on your
server with `psql`, as a user who may create roles. Create the role by hand (the name must be
`analyst_ro`), in SQL rather than through a provider's web console, whose roles can hold far
more than read access:

```sql
CREATE ROLE analyst_ro LOGIN PASSWORD '...';
ALTER ROLE analyst_ro SET default_transaction_read_only = on;
ALTER ROLE analyst_ro SET statement_timeout = '15s';
```

Then run `db/grants.sql` and the `REVOKE TEMPORARY` of step 4 on your database, and set `PG_HOST`,
`PG_PORT`, `ANALYST_RO_PASSWORD` and `AGENT_DATABASE` in `.env`. For a server that requires
SSL, add `PGSSLMODE=require`. `db/init/10_roles.sh` is the reference for the role.

### With another model

`LLM_MODEL` takes `groq:<model>` or `ollama:<model>`. `LLM_FALLBACKS` lists models to try, in
order, when the first one hits a limit (never during an evaluation, which measures one model).
For Ollama, `OLLAMA_NUM_CTX` sets the context size, `OLLAMA_NUM_PREDICT` caps the length of an
answer (1,024 tokens, so a model that loops stops) and `OLLAMA_TIMEOUT_S` gives up on a stuck
call (300 s). The model must support tool calls (the exploration step uses them); the other
steps read JSON or SQL from plain text, so small models that wrap their answer in prose still
work.

### The MCP server in another MCP client

```bash
uv run python -m mcp_server                      # stdio, on the database set in .env
uv run python -m mcp_server --database bird      # stdio, on the BIRD database
uv run python -m mcp_server --transport http     # http://127.0.0.1:8765/mcp
```

Most MCP clients take a JSON entry like this one (stdio):

```json
{
  "mcpServers": {
    "olist": {
      "command": "uv",
      "args": ["--directory", "/path/to/Data-Analyst-Agent", "run", "python", "-m", "mcp_server"]
    }
  }
}
```

To try the tools by hand, the [MCP Inspector](https://github.com/modelcontextprotocol/inspector)
connects to `http://127.0.0.1:8765/mcp` (Streamable HTTP).

### The API from your own front end

| Route | What it does |
|---|---|
| `GET /api/health` | `{"status": "ok"}` |
| `GET /api/schema` | The tables, their descriptions and their columns, and the dataset's name, summary and starter questions |
| `GET /api/examples` | The answers computed in advance |
| `GET /api/quota` | The free questions left today (`null` without limits) |
| `POST /api/ask` | `{"question", "thread_id"?}`: a stream of events |
| `POST /api/clarify` | `{"thread_id", "choice"}`: the answer to a clarification, a stream of events |

The browser reads the stream with `fetch()` (EventSource only sends GET requests).
`web/lib/sse.ts` is a working reader.

In demo mode (`DEMO_LIMITS=true`), the free questions are counted per visitor. Send a header
`X-Visitor-Id` (8 to 64 letters, digits or dashes) to be counted apart from the others;
`web/lib/visitor.ts` makes one and keeps it in the browser. A request without a usable id is
counted for its address.

## Project layout

```
mcp_server/     the MCP server: 4 tools, SQL guard, read-only queries, catalog
agent_api/      the LangGraph agent, its prompts (versioned), the CLI and the FastAPI API
evaluation/     BIRD subset, EX scoring, one-call baseline, resumable runner, French set, MLflow
loaders/        Olist and BIRD loaders, with checksums
db/             the Olist schema with its descriptions, the databases and the read-only role
docker/         start.sh: the MCP server and the API in one container (used by render.yaml)
web/            the Next.js interface and its unit tests
tests/          the Python tests: MCP server, agent, API, evaluation, loaders
docs/images/    the screenshots of this README
Dockerfile, docker-compose.yml   the Python image, and the local stack (db, mcp, api, web)
render.yaml     the Render Blueprint of the public demo
```

The Python code is one uv workspace with four packages. The prompts live in text files with a
version in their name (`understand.v2.txt`), so a change of prompt is a new file and the
evaluation can name the prompt it measured.

## Tests and CI

```bash
uv run pytest -m "not bird"     # Python: needs the database (docker compose up -d db)
cd web
npm test                        # interface: unit tests
npm run typecheck               # TypeScript, after Next has generated the route types
```

- **393 Python tests** (391 without the BIRD database, which the other 2 need). The MCP server
  and the guard are tested against a real PostgreSQL with a small synthetic copy of Olist
  (invented rows, same shape as the Kaggle files), including attempts to write, to sleep, to
  change a setting, to hide a function name, and a write sent without the guard, which the
  database itself refuses. The agent is tested with a scripted fake model, so every path of the
  graph runs without a real model. The suite also runs without a `.env` file, as in CI.
- **52 unit tests** for the interface (Vitest): the stream reader, the API calls, the browser id, the chart
  specs, the figure links, the conversation state, the steps, the suggestions, the formats and
  the CSV export.
- **CI** (`.github/workflows/ci.yml`) runs the pre-commit checks, ruff, the Python tests
  against PostgreSQL in Docker, then the interface's lint, type check, unit tests and build.
- A pre-commit hook refuses private notes, secrets, `.env` files, data files and personal
  details in a commit.

## Data and licenses

- **Olist:** [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce),
  CC BY-NC-SA 4.0 (non-commercial use). Not included in this repository.
- **BIRD Mini-Dev:** questions from [Hugging Face](https://huggingface.co/datasets/birdsql/bird_mini_dev)
  (2026 update), databases from the official archive, CC BY-SA 4.0. Not included in this
  repository.
- **The test data** in `tests/support/mini_olist.py` is synthetic: the rows are invented.
- **The code:** MIT license (`LICENSE`).
