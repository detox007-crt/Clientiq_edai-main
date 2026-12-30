# ClientIQ

ClientIQ is a CRM and customer-success application that combines account data, customer communications, analytics, and AI-assisted search in one interface. It includes a FastAPI backend, a browser-based frontend, a TiDB-compatible relational database, and an optional Pinecone-backed document search pipeline.

## What it does

- Manage client accounts, contacts, contracts, opportunities, support tickets, emails, meetings, and calls.
- Ask natural-language questions about CRM records and customer communications.
- Route questions through a LangGraph workflow with compliance, SQL, retrieval, analytics, sentiment, churn-risk, recommendations, knowledge-graph, and citation agents as needed.
- Search indexed communications and contract text using BGE embeddings, Pinecone similarity search, and BM25 reranking.
- View account health, revenue, churn risk, sentiment, and relationship graph data.
- Generate customer-aware email drafts and send them through configured SMTP after reviewing and confirming the recipient.
- Use the meeting-intelligence and voice assistant endpoints.
- Manage users, roles, CRM records, and audit history through the admin interface.

The repository includes synthetic data generators for local demos. The generated records are sample data, not real customer data.

## Screenshots

| Dashboard | AI assistant | Client profile |
| --- | --- | --- |
| ![ClientIQ dashboard](demo/dashboard.png) | ![AI assistant](demo/Ai_assistant_page.png) | ![Client profile](demo/client_page.png) |

| Login | Knowledge graph | Admin panel |
| --- | --- | --- |
| ![Login page](demo/login_page.png) | ![Knowledge graph](demo/knowledge_graph_page.png) | ![Admin panel](demo/admin_panel.png) |

## Architecture

```text
Browser UI
    │
    ▼
FastAPI REST API ───── JWT authentication and role permissions
    │
    ▼
LangGraph query workflow
  ├── Supervisor and compliance
  ├── CRM SQL and analytics ───────── SQLAlchemy ── TiDB
  ├── Document retrieval ──────────── BGE embeddings ── Pinecone
  │                                   └─ BM25 reranking
  ├── Sentiment, churn risk, recommendations, and graph analysis
  └── Citations and response synthesis ──────────── Groq API
```

The supervisor selects agents based on the request. A query does not need to run every agent. The frontend is served by FastAPI from the `frontend/` directory.

## Technology

| Area | Implementation |
| --- | --- |
| API | FastAPI, Uvicorn, Pydantic |
| Agent orchestration | LangChain and LangGraph |
| Relational data | TiDB / MySQL protocol, SQLAlchemy, aiomysql |
| Document search | Pinecone, BAAI/bge-small-en-v1.5, BM25 reranking |
| Language model | Groq chat completions API |
| Churn prediction | scikit-learn Random Forest |
| Sentiment | VADER and TextBlob |
| Knowledge graph | NetworkX with frontend graph visualization |
| Frontend | HTML, CSS, JavaScript, Chart.js |
| Sample data | Python generators using Faker and project templates

## Requirements

- Docker with the Docker Compose plugin, for the included TiDB and API containers.
- A Groq API key for LLM-powered assistant and response-generation features.
- A Pinecone API key for document indexing and retrieval.
- SMTP settings from an email provider if you want ClientIQ to send approved drafts.
- Python 3.10 or newer if running the backend directly on your machine.

The API can start while external services are unavailable, but its health endpoint reports a degraded state and features that depend on those services will not work. The embedding model is downloaded on first use, so the first indexing or retrieval run needs network access.

## Quick start with Docker Compose

Run these commands from the repository root. Copy the example environment file, then add your Groq and Pinecone credentials if you want to use those features:

```powershell
Copy-Item .env.example .env
```

On macOS or Linux, use `cp .env.example .env` instead. Edit `.env` and set at least `APP_SECRET_KEY` to a private local value. Set `GROQ_API_KEY` and `PINECONE_API_KEY` for AI generation and document search. To send email from ClientIQ, also set the `SMTP_*` values supplied by your email provider.

Start TiDB and initialize its schema before starting the API:

```bash
docker compose up -d tidb
docker compose run --rm tidb-init
docker compose up --build -d clientiq-api
```

Load the synthetic demo records and, if Pinecone is configured, index the communications and contract documents. Indexing updates both Pinecone and the local BM25 corpus used for lexical retrieval:

```bash
docker compose exec clientiq-api python -m data_generation.seed_all
docker compose exec clientiq-api python -m data_generation.embed_and_index
```

Open the application at [http://localhost:8000](http://localhost:8000). Interactive API documentation is at [http://localhost:8000/api/docs](http://localhost:8000/api/docs), and API health is at [http://localhost:8000/api/health](http://localhost:8000/api/health).

To follow the API logs or stop the stack:

```bash
docker compose logs -f clientiq-api
docker compose down
```

The database data is stored in the `tidb-data` Docker volume, and the BM25 corpus is stored in `clientiq-lexical`. To remove the containers and data volumes, use `docker compose down -v`.

## Run the backend locally

You can run the API with Python while keeping TiDB in Docker. Start and initialize TiDB as shown above, then create a virtual environment and install the pinned dependencies:

```powershell
py -3.10 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

For macOS or Linux, activate with `source .venv/bin/activate`. Make sure `.env` points to the local database (`TIDB_HOST=localhost`, `TIDB_PORT=4000`), then seed data and start the API:

```bash
python -m data_generation.seed_all
python -m data_generation.embed_and_index
uvicorn backend.api.main:app --reload --host 127.0.0.1 --port 8000
```

The indexing step requires a configured Pinecone account and API key. It creates the local BM25 file at `data/lexical/lexical_index.json` as well as the Pinecone vectors. If you are only setting up the database and interface, you can skip it; document retrieval will not have indexed content until indexing succeeds.

## Demo accounts

The data seeder creates these local demonstration accounts:

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@clientiq.demo` | `admin123` |
| Manager | `manager@clientiq.demo` | `manager123` |
| Analyst | `analyst@clientiq.demo` | `analyst123` |
| Viewer | `viewer@clientiq.demo` | `viewer123` |

These credentials are for a local seeded demo only. Do not use them for a deployed instance.

## API overview

Protected routes use a bearer token returned by `POST /api/auth/login`. The complete request and response schemas are available in the interactive API docs.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/auth/login` | Authenticate and receive a JWT |
| `GET` | `/api/auth/me` | Get the authenticated user profile |
| `POST` | `/api/query/` | Run a natural-language CRM or document query |
| `GET` | `/api/query/intents` | List supported query intents and agent routes |
| `GET` | `/api/clients/` | List client accounts |
| `GET` | `/api/clients/{company_id}` | Get an account profile |
| `GET` | `/api/analytics/overview` | Get dashboard metrics |
| `GET` | `/api/analytics/churn-risk` | Get churn-risk data |
| `GET` | `/api/analytics/revenue-trend` | Get revenue trend data |
| `GET` | `/api/analytics/sentiment-timeline` | Get sentiment history |
| `GET` | `/api/analytics/health-distribution` | Get account health distribution |
| `GET` | `/api/graph/` | Get knowledge-graph data |
| `GET` | `/api/admin/audit-logs` | Read audit history, subject to permissions |
| `POST` | `/api/assistants/meeting-intelligence` | Analyze meeting information |
| `POST` | `/api/assistants/email-draft` | Draft an email |
| `POST` | `/api/assistants/email-send` | Send a reviewed email through configured SMTP |
| `POST` | `/api/assistants/voice` | Use the voice assistant endpoint |
| `GET` | `/api/health` | Check database and LLM connectivity |

Client account routes also expose contacts, meetings, contracts, tickets, emails, and calls. The admin API includes user and role management and CRM record entry.

## Repository layout

```text
backend/
  agents/          Query agents and orchestration components
  api/             FastAPI application and route modules
  database/        SQLAlchemy models, connection, and schema.sql
  graph/           LangGraph workflow, state, and intent routing
  ml/              Churn and sentiment models
  rag/             Chunking, embeddings, Pinecone, and hybrid retrieval
  services/        Authentication, permissions, analytics, audit, and LLM client
  utils/           Settings, logging, and helpers
data_generation/   Synthetic CRM data and Pinecone indexing scripts
demo/              Screenshots used in this README
frontend/          HTML pages, JavaScript, and styles served by FastAPI
models/            Local churn model artifacts (when generated or present)
tests/             API, retrieval, routing, security, and workflow contract tests
Dockerfile
docker-compose.yml
requirements.txt
```

## Configuration

Configuration is loaded from environment variables and `.env`. The available variables and defaults are documented in [`.env.example`](.env.example). Key settings include:

| Variable | Used for |
| --- | --- |
| `APP_SECRET_KEY` | Signing authentication tokens |
| `TIDB_HOST`, `TIDB_PORT`, `TIDB_USER`, `TIDB_PASSWORD`, `TIDB_DATABASE` | Database connection |
| `GROQ_API_KEY`, `GROQ_MODEL`, `GROQ_BASE_URL` | Hosted language model |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` | Outbound email server |
| `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`, `SMTP_USE_SSL`, `SMTP_USE_STARTTLS` | Email sender and TLS settings |
| `PINECONE_API_KEY`, `PINECONE_INDEX_NAME` | Vector index and document retrieval |
| `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION` | Local text embeddings |
| `CHUNK_SIZE`, `CHUNK_OVERLAP`, `TOP_K_RESULTS` | Retrieval behavior |

Email delivery is disabled until SMTP host and sender settings are configured. The assistant requires a reviewed draft and a final confirmation before calling the mail server. For local TiDB, the example uses `localhost:4000`. Docker Compose configures the API container to connect to the `tidb` service on the Compose network.
