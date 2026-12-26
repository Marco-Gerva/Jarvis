# Jarvis - Assistente Personale Gmail → Telegram

> **Jarvis** monitora la tua Gmail per proposte di collaborazione YouTube, te le inoltra su Telegram e ti permette di farle domande in linguaggio naturale usando un LLM locale (Ollama) - **completamente gratuito**.

## 🛠️ Lavori recenti (dic 2026)

Durante questa sessione sono stati effettuati i seguenti interventi:

### 🔧 Fix tecnici principali

1. **`websockets` module installato** - Installato `websockets==13.1` su `jarvis_env`
   - Risolveva: `ModuleNotFoundError: No module named 'websockets'`

2. **`LocalLLM` keyword mismatch fix** - Corretto `main.py` da `backend` a `provider`
   - Risolveva: `TypeError: LocalLLM.__init__() got an unexpected keyword argument 'backend'`

3. **Config HA variables added** - Aggiunte 4 variabili su `config.py`
   - `ha_url`, `ha_token`, `ha_ws_url`, `ha_enabled`

4. **Home Assistant integration** - Credenziali `.env` completate
   - `HA_URL`, `HA_TOKEN`, `HA_WS_URL`, `HA_ENABLED=true`

5. **Home Assistant tool integration** - Tool `ha_control_light` importato
   - Tool per controllo luci Home Assistant

6. **AmazonScraperAPI client** - Aggiunto su `deal_finder.py`
   - 1000 free credits, poi $0.90/1k requests
   - Per verifica prezzi Amazon

7. **Telegram tool integration** - Tool registrati
   - `deal_scan_now`, `deal_get_alerts`

### 🛠️ Strumenti sviluppati o modificati

- **`deal_finder.py`**: Client AmazonScraperAPI, Deal model con campi verification, DealFinder con metodi discovery
- **`main.py`**: Import `ha_control_light`, configurazione HA
- **`config.py`**: Variabili `ha_*` aggiunte
- **`.env`**: Credenziali HA e Telegram aggiunte
- **`ha_websocket.py`**: Già presente con WebSocket listener
- **`tools/ha_tools.py`**: Tool esistenti per HA

### 📋 Stato attuale

- ✅ JARVIS si avvia senza errori
- ✅ LLM init (freellmapi) funzionante
- ✅ Home Assistant WebSocket integrato
- ✅ `ha_control_light` tool disponibile
- ✅ Tool Telegram (`deal_scan_now`, `deal_get_alerts`) registrati
- ⏳ Comando "accendi luce cucina" pending (richiede discovery entity_id)

### 📋 Stato dell'installazione

- **`.env`** - Credenziali HA e Telegram completate
- **`.gitignore`** - Esiste

### 📋 Installazione

```bash
cd /Users/Marco/jarvis
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
ollama pull llama3.2:3b
ollama serve
cp .env.example .env  # e modifica con le tue credenziali
./run.sh

📋 Comandi Telegram

┌──────────────────┬────────────────────────────────────────────┐
│     Comando      │                Descrizione                 │
├──────────────────┼────────────────────────────────────────────┤
│ /start           │ Messaggio benvenuto                        │
├──────────────────┼────────────────────────────────────────────┤
│ /status          │ Stato sistema (Gmail, Ollama, poll, email) │
├──────────────────┼────────────────────────────────────────────┤
│ /latest          │ Ultima proposta ricevuta                   │
├──────────────────┼────────────────────────────────────────────┤
│ /deal scan_now   │ Scanna offerte Telegram (API-only)         │
├──────────────────┼────────────────────────────────────────────┤
│ /deal get_alerts │ Ottieni alert formattati                   │
└──────────────────┴────────────────────────────────────────────┘

🛠️ Comandi voce (via Telegram)

- "accendi luce cucina" - Accende luce cucina ( discovery + tool call)
- Altri comandi voce come da main.py

🛠️ Roadmap

- [ ] Comando voce "accendi luce cucina" completamente funzionante
- [ ] Integrazione AmazonScraperAPI con credenziali reali
- [ ] Dashboard web locale
- [ ] Plugin system per nuove fonti
- [ ] Analisi sentiment + priorità automatica

📋 Licenza

MIT License - Usa, modifica, condividi liberamente.

Creato con Claude Code - Sessione del 21/12/2026