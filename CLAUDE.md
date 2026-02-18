# CLAUDE.md — TradingAutomation

This file documents the codebase structure, conventions, and development workflows for AI assistants working in this repository.

---

## Project Overview

**TradingAutomation** is an algorithmic trading demonstration project for the "Taming Nifty" YouTube channel. It implements a **Nifty Strangle** options-selling strategy with two broker integrations (Definedge Integrate and Dhan), MongoDB for state persistence, Slack for notifications, Docker for containerization, and Azure Container Apps for cloud deployment.

---

## Repository Structure

```
TradingAutomation/
├── .github/
│   └── workflows/
│       └── deploy-trading-bot.yml    # CI/CD: GitHub Actions → Azure Container App Job
├── CodeSamples/                      # Educational/tutorial Python examples
│   ├── sample.py                     # Basic calculator demo
│   └── Interactive_wallet.py         # Interactive digital wallet simulation
├── Definedge/                        # Definedge Integrate broker implementation
│   ├── definedge.py                  # Fetch historical OHLC data (tutorial)
│   ├── mongo.py                      # MongoDB CRUD operations (tutorial)
│   └── strangle.py                   # Strangle strategy (Definedge + MongoDB + Slack)
├── Dhan/                             # Dhan broker implementation
│   └── strangle_dhan.py              # Strangle strategy (in-memory, no persistence)
├── strangle/                         # Production deployment package
│   ├── strangle.py                   # Production strangle bot (mirrors Definedge/strangle.py)
│   ├── requirements.txt              # Pinned Python dependencies
│   └── Dockerfile                    # Docker image for Azure Container App
├── .gitignore                        # Standard Python gitignore
├── README.md                         # Brief project intro
└── Youtube - Strategy for Automation.docx  # Strategy documentation
```

---

## Strategy: Nifty Strangle

The core trading strategy implemented across all broker variants:

| Parameter | Definedge (`strangle/`) | Dhan |
|---|---|---|
| Underlying | Nifty 50 | NIFTY |
| Strike selection | ATM ± 50 points (1 OTM) | OTM_count=1 via Tradehull |
| Quantity (lots) | 65 | 75 |
| Stop Loss | -1000 INR | -1000 INR |
| Target | +2000 INR | +2000 INR |
| Market entry time | 09:20 IST | 07:20 IST (note: different) |
| Market exit time | 15:00 IST | 15:00 IST |
| Poll interval | 10 seconds | No explicit sleep |
| Persistence | MongoDB Atlas | In-memory dict only |
| Notifications | Slack | Console print |

### Strategy Logic (state machine loop)
1. Wait until market open time
2. If no active strategy → `create_strangle()`: fetch ATM, select strikes, record entry
3. If active strategy:
   - `running_pnl < stop_loss` → exit (Stop Loss Hit)
   - `running_pnl > target` → exit (Target Achieved)
   - `current_time >= 15:00` → exit (Market Close)
   - `running_pnl > max_pnl_reached` → update max PnL, raise stop loss dynamically
   - `running_pnl < min_pnl_reached` → update min PnL tracker

### PnL Calculation
```python
pnl = (entry_price - exit_price) * quantity
net_pnl = pnl - 0.002 * abs(pnl)  # 0.2% brokerage deduction
```

---

## Broker Integrations

### Definedge Integrate (`tamingnifty` wrapper)
- Library: `tamingnifty==1.0.9` (wraps `pyintegrate==1.2.0`)
- Key functions used:
  - `connect_definedge.login_to_integrate()` — authenticate with TOTP
  - `connect_definedge.fetch_ltp(connection, exchange, symbol)` — get last traded price
  - `connect_definedge.get_index_option_symbol(strike, option_type)` — resolve option symbol + expiry
- Authentication: API token + API secret + TOTP (via `pyotp`)

### Dhan (`Dhan_Tradehull`)
- Library: `Dhan_Tradehull` (not in requirements.txt; install separately)
- Key functions used:
  - `Tradehull(client_code, token_id)` — initialize client
  - `tsl.get_ltp_data(names=[symbol])` — get LTP
  - `tsl.OTM_Strike_Selection(Underlying, Expiry, OTM_count)` — select OTM strikes

---

## Environment Variables

All secrets are loaded via `python-dotenv` from a `.env` file (never committed — excluded in `.gitignore`).

| Variable | Used By | Description |
|---|---|---|
| `CONNECTION_STRING` | Definedge strangle, strangle/ | MongoDB Atlas connection URI |
| `slack_token` | Definedge strangle, strangle/ | Slack bot OAuth token |
| `INTEGRATE_API_TOKEN` | Dockerfile ENV | Definedge API token |
| `INTEGRATE_API_SECRET` | Dockerfile ENV | Definedge API secret |
| `TOTP` | Dockerfile ENV | TOTP secret for 2FA |
| `client_code` | Dhan | Dhan client code |
| `token_id` | Dhan | Dhan API token |

### Local `.env` file example
```
CONNECTION_STRING=mongodb+srv://user:pass@cluster.mongodb.net/
slack_token=xoxb-...
INTEGRATE_API_TOKEN=your_token
INTEGRATE_API_SECRET=your_secret
TOTP=your_totp_secret
client_code=your_dhan_client_code
token_id=your_dhan_token
```

> **Security note**: `Definedge/mongo.py` contains a hardcoded MongoDB connection string with credentials — this is a tutorial-only file. Never hardcode credentials in production code; always use environment variables.

---

## Dependencies

All dependencies are pinned in `strangle/requirements.txt`. Key packages:

| Package | Version | Purpose |
|---|---|---|
| `tamingnifty` | 1.0.9 | Definedge Integrate wrapper |
| `pyintegrate` | 1.2.0 | Definedge Integrate API client |
| `pymongo` | 4.16.0 | MongoDB Atlas client |
| `slack_sdk` | 3.39.0 | Slack notifications |
| `python-dotenv` | 1.2.1 | `.env` file loading |
| `pyotp` | 2.9.0 | TOTP generation for 2FA |
| `pandas` | 2.3.3 | Data manipulation (historical data) |
| `numpy` | 2.4.1 | Numerical operations |
| `python-dateutil` | 2.9.0 | Date/time parsing |

Install dependencies:
```bash
pip install -r strangle/requirements.txt
```

---

## Docker / Containerization

The `strangle/` directory is the production deployment unit.

### Dockerfile details
- Base image: `python:3.11.8-slim`
- Timezone: `Asia/Calcutta` (IST)
- Environment variables injected at runtime (not baked in)
- Entry point: `python src/strangle.py`

### Build locally
```bash
docker build -t strangle-bot ./strangle
docker run --env-file .env strangle-bot
```

---

## CI/CD: GitHub Actions

**Workflow file**: `.github/workflows/deploy-trading-bot.yml`

**Trigger**: Push to `main` branch

**Pipeline steps**:
1. Checkout code
2. Authenticate with Azure (`azure/login@v1`)
3. Log in to Azure Container Registry (ACR)
4. Build Docker image tagged `strangle-bot:<run_number>` from `./strangle`
5. Push image to ACR
6. Update Azure Container App Job with the new image

### Required GitHub Secrets
| Secret | Description |
|---|---|
| `AZURE_CREDENTIALS` | Azure service principal JSON |
| `AZURE_CONTAINER_REGISTRY` | ACR login server URL |
| `ACR_USERNAME` | ACR username |
| `ACR_PASSWORD` | ACR password |
| `AZURE_CONTAINER_APP_NAME` | Container App Job name |
| `AZURE_RESOURCE_GROUP` | Azure resource group name |

---

## MongoDB Schema

The `TradingSystems.strangle` collection stores one document per strategy run:

```python
{
    'instrument_name': str,        # e.g., "Nifty Strangle"
    'quantity': int,               # number of lots (65 for Definedge)
    'strategy_state': str,         # "active" | "Exited"
    'entry_date': str,             # YYYY-MM-DD
    'exit_date': str,              # YYYY-MM-DD
    'entry_time': str,             # HH:MM
    'exit_time': str,              # HH:MM (empty until exit)
    'stop_loss': float,            # initial -1000, adjusted dynamically
    'target': float,               # 2000
    'call_option_symbol': str,     # e.g., "NIFTY24DEC24500CE"
    'put_option_symbol': str,      # e.g., "NIFTY24DEC24400PE"
    'expiry': str,                 # option expiry date
    'strangle_entry_price': float, # combined premium at entry
    'strangle_exit_price': float,  # combined premium at exit
    'running_pnl': float,          # live updated PnL
    'exit_reason': str,            # "Stop Loss Hit" | "Target Achieved" | "Market Close"
    'pnl': float,                  # gross PnL
    'net_pnl': float,              # after 0.2% brokerage
    'max_pnl_reached': float,      # high watermark for trailing stop
    'min_pnl_reached': float       # low watermark tracker
}
```

---

## Code Conventions

- **Python version**: 3.11
- **Style**: No formal linter configured; follow PEP 8
- **Secrets**: Always use `os.getenv()` with `python-dotenv`; never hardcode credentials
- **Notification pattern**: Use `util.notify(message, slack_channel=..., slack_client=...)` for all operational messages in Definedge scripts
- **Trading loop**: Infinite `while True` with `sleep(10)` polling; `break` on strategy completion
- **State management**: Definedge version uses MongoDB for persistence (survives restarts); Dhan version uses an in-memory dict (does not survive restarts)
- **No tests**: There are no automated tests in this repository

---

## Key Files at a Glance

| File | Purpose | Run Directly? |
|---|---|---|
| `strangle/strangle.py` | Production strangle bot (Definedge) | Yes (requires `.env`) |
| `Definedge/strangle.py` | Development/reference strangle bot | Yes (requires `.env`) |
| `Dhan/strangle_dhan.py` | Dhan strangle bot (in-memory) | Yes (requires `.env`) |
| `Definedge/definedge.py` | Tutorial: fetch OHLC historical data | Edit tokens first |
| `Definedge/mongo.py` | Tutorial: MongoDB CRUD demo | Yes (hardcoded creds - demo only) |
| `CodeSamples/sample.py` | Tutorial: Python basics (calculator) | Yes |
| `CodeSamples/Interactive_wallet.py` | Tutorial: Wallet simulation | Yes |

---

## Development Workflow

1. Create a `.env` file with broker credentials and MongoDB URI
2. Install dependencies: `pip install -r strangle/requirements.txt`
3. Run the bot locally: `python strangle/strangle.py`
4. Test with paper/simulation credentials before live trading
5. Push to `main` to trigger automatic build and deployment to Azure

### Branch strategy
- `main` — triggers CI/CD deployment to Azure
- Feature branches — for development before merging to `main`

---

## Important Warnings for AI Assistants

- **Never commit `.env` files** — they are gitignored; credentials must stay out of version control
- **`Definedge/mongo.py` has hardcoded credentials** — this is intentional for tutorial purposes; do not refactor it unless asked
- **The Dhan version has no sleep** in its loop — it will run at CPU speed if left without a `sleep()` call
- **Strategy quantities are real lot sizes** (65/75 lots of Nifty options) — changes to quantity have significant financial impact
- **Stop loss and target are hardcoded** in INR; confirm with the user before modifying
- **The `strangle/strangle.py` and `Definedge/strangle.py` files are nearly identical** — changes to one should typically be mirrored in the other
- **No test suite exists** — validate logic changes manually before deployment
