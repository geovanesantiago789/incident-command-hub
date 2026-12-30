# Incident Command Hub — SRE Operations & SLO Error Budget Dashboard

[![CI](https://github.com/geovanesantiago789/incident-command-hub/actions/workflows/ci.yml/badge.svg)](https://github.com/geovanesantiago789/incident-command-hub/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Full--Stack-009688?logo=fastapi&logoColor=white)
![Frontend](https://img.shields.io/badge/UI-Responsive%20SPA%20%2B%20SVG%20Telemetry-6366F1)
![Security](https://img.shields.io/badge/Security-Strict%20CSP%20%7C%20RFC7807-blue)
![Tests](https://img.shields.io/badge/Pytest-100%25%20Passing-2EA44F)

## 1. Problema de Negócio e Diferenciais Técnicos

Durante incidentes críticos em produção, equipes de **SRE (Site Reliability Engineering) e Plataforma** perdem minutos preciosos alternando entre gráficos de monitoramento, canais de chat e editores de texto para responder três perguntas fundamentais:
1. Qual serviço está queimando seu **Error Budget mensal de SLO** em ritmo de alerta crítico?
2. Qual o estado atual de resposta (`OPEN`, `ACKNOWLEDGED`, `MITIGATED`, `RESOLVED`), quem é o *Incident Commander* e quais são nossos tempos reais de **MTTA** e **MTTR**?
3. Como consolidar toda a linha do tempo em um **Postmortem *Blameless*** estruturado sem trabalho manual?

O **Incident Command Hub** entrega um cockpit operacional web completo e interativo:

- **Motor Real de SLO & Multi-Window Burn Rate (Google SRE Workbook):** Calcula disponibilidade de 30 dias, percentual restante do *Error Budget* e taxa de queima horária (*Burn Rate*), classificando automaticamente serviços acima dos limiares clássicos do Google (`>= 14.4x` = *Critical Page* e `>= 6.0x` = *Fast Burn Warning*).
- **Máquina de Estados Estrita com Cálculo Automático de MTTA & MTTR:** Garante transições válidas no ciclo de vida do incidente, exige registro formal de **Análise de Causa Raiz (RCA)** antes do encerramento (`RESOLVED`) e mantém trilha de auditoria cronológica imutável.
- **Gerador Automático de Postmortem Markdown:** Com um clique, compila métricas de impacto em SLO, MTTA/MTTR, RCA, timeline UTC e checklist preventivo, permitindo copiar ou baixar o arquivo `.md`.
- **Dashboard Responsivo Zero-CDN com Strict Content-Security-Policy (CSP):** Interface SPA moderna (Dark/Light theme, filtros instantâneos e gráfico vetorial SVG dinâmico) operando sob `Content-Security-Policy: script-src 'self'` — zero dependência de CDNs externas e proteção nativa contra XSS inline.
- **Simulador Chaos / Degradação + Webhook Autenticado para Alertmanager:** Permite simular picos de erro ao vivo pela interface ou ingerir alertas externos autenticados via `X-Alert-Token` (`hmac.compare_digest`).

---

## 2. Stack e Arquitetura

- **Backend:** Python 3.12+, FastAPI, SQLAlchemy 2.0 + SQLite, Pydantic v2 (`pydantic-settings`)
- **Frontend:** HTML5 Semântico, CSS Custom Properties (Dark/Light Mode), Vanilla ES6+ Modular + Gráfico Vetorial SVG dinâmico
- **Segurança:** Cabeçalhos `Content-Security-Policy (script-src 'self')`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, sanitização de entradas, comparação constante de tokens e erros RFC 7807 (`application/problem+json`)
- **Qualidade:** Pytest + FastAPI TestClient + Ruff (`flake8-bandit`)

### Arquitetura Full-Stack e Fluxo Operacional

```mermaid
flowchart TB
    Browser["Cockpit Web SPA\n(Dark/Light + SVG Burn Chart + Strict CSP)"] <-->|"REST JSON (/api/v1/*)"| API["FastAPI Application\nSecurity Headers & RFC 7807"]
    AlertMgr["Prometheus / Alertmanager\n(X-Alert-Token)"] -->|"POST /api/v1/alerts/ingest"| API
    API --> SLO["Motor SLO & Error Budget\n(Limiares Google SRE 6x / 14.4x)"]
    API --> Lifecycle["Máquina de Estados de Incidentes\n(OPEN -> ACK -> MITIGATED -> RESOLVED)"]
    API --> PM["Gerador Automático\nPostmortem Markdown (.md)"]
    SLO & Lifecycle & PM <--> DB[("SQLite / SQLAlchemy 2.0\nServices, Incidents & Audit Timeline")]
```

---

## 3. Instalação e Execução Local

### Pré-requisitos
- Python **3.12+**

### Passo a passo (Windows PowerShell)

```powershell
# 1. Acesse o diretório do projeto
git clone https://github.com/geovanesantiago789/incident-command-hub.git
cd incident-command-hub

# 2. Crie e ative o ambiente virtual
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Instale as dependências fixadas
pip install -r requirements.txt

# 4. Gere seu arquivo .env local com token seguro para webhooks externos
Copy-Item .env.example .env
$token = python -c "import secrets; print(secrets.token_urlsafe(32))"
(Get-Content .env) -replace 'CHANGE_ME_GENERATE_STRONG_ALERT_INGEST_TOKEN', $token | Set-Content .env

# 5. Inicie a aplicação web
uvicorn app.main:get_asgi_app --factory --reload --port 8080
```

Abra no navegador: **`http://127.0.0.1:8080`**  
Documentação OpenAPI / Swagger UI: **`http://127.0.0.1:8080/docs`**

> Ao iniciar pela primeira vez com `AUTO_SEED_DEMO_DATA=true`, o sistema popula automaticamente 5 microsserviços e incidentes realistas para exploração imediata.

### Executando Testes e Análise Estática

```powershell
pytest -v
ruff check .
```

---

## 4. Funcionalidades Interativas e Endpoints

| Método | Rota | Descrição |
| :--- | :--- | :--- |
| `GET` | `/` | Interface web interativa completa (Dashboard SRE) |
| `GET` | `/health` | Verificação de saúde da API e banco SQLite |
| `GET` | `/api/v1/dashboard/overview` | KPIs globais (MTTA, MTTR, Error Budget) e matriz de SLO por serviço |
| `GET` | `/api/v1/incidents` | Lista e filtra incidentes por `status`, `severity` e busca textual |
| `POST` | `/api/v1/incidents` | Declara novo incidente de produção e inicia auditoria de timeline |
| `POST` | `/api/v1/incidents/{id}/transitions` | Executa transição validada de estado e registra RCA no encerramento |
| `POST` | `/api/v1/incidents/{id}/notes` | Adiciona nota técnica na linha do tempo cronológica |
| `GET` | `/api/v1/incidents/{id}/postmortem` | Gera documento Postmortem *Blameless* completo em Markdown |
| `POST` | `/api/v1/simulate/spike` | Simula pico de *Burn Rate* (`> 14.4x`) e abre incidente correlacionado |
| `POST` | `/api/v1/alerts/ingest` | Endpoint autenticado (`X-Alert-Token`) para integração com Alertmanager |

---

## 5. Estrutura do Projeto

```text
incident-command-hub/
├── app/
│   ├── api/            # Rotas REST do dashboard, ciclo de vida, simulação e webhooks
│   ├── core/           # Configuração (.env) e tratamento de erros RFC 7807
│   ├── db/             # Sessão transacional SQLAlchemy 2.0
│   ├── models/         # Entidades ORM (MonitoredService, Incident, IncidentTimelineEntry)
│   ├── schemas/        # Contratos Pydantic v2 com sanitização de texto
│   ├── services/       # Motor matemático de SLO, máquina de estados, seed e Postmortem
│   ├── static/         # Frontend SPA (index.html, styles.css, app.js compatível com Strict CSP)
│   └── main.py         # Application Factory, middlewares de segurança e servidor estático
├── tests/              # Testes unitários e de integração ponta a ponta
├── .env.example        # Modelo de variáveis de ambiente
├── pyproject.toml      # Configuração do Pytest e Ruff
└── requirements.txt    # Dependências com versões fixadas
```
