# Jarvis - Assistente Personale Gmail → Telegram

> **Jarvis** monitora la tua Gmail (al momento disabilitato, attivabile aggiungendo a .env le credenziali richieste e decommentando il file "gmail_client.py"), puoi usare comandi personalizzabili su Telegram (comando /help in chat telegram per lista completa) e ti permette di fargli domande in linguaggio naturale usando un LLM cloud (FreeLLMAPI con Ollama come fallback) - **completamente gratuito**. Connesso con Home Assistant tramite token di accesso e websocket. HUD connessa a backend apribile da remoto con browser. Possibilità di controllo remoto di altri dispositivi con websocket.

## 📋 Installazione (linux/macOS)

### Configurazione ambiente
```bash
cd percorso/di/salvataggio/jarvis
python3 -m venv nomeambiente
source nomeambiente/bin/activate
pip install -r requirements.txt
```

### LLM (FreeLLMAPI, Ollama)

#### FreeLLMAPI
```bash
sudo apt update && sudo apt install -y docker.io docker-compose-plugin        # Solo se docker non installato 
curl -fsSL https://freellmapi.co/install.sh | bash                         # Solo se FreeLLMAPI non installato 
ssh -L 3001:localhost:3001 username@IP_del_server     # solo se uso su server/da dispositivi differenti, se no saltare passaggio. Se la porta è già occupata modificare il primo numero nel comando
```
Accedere sul browser **http://localhost:3001** e iscriversi con un nuovo account, o accedere a un account, poi andare su **Chiavi > + Aggiungi chiave > selezionare fornitore (es. groq) e inserire chiave api**. È consigliato inserire il maggior numero di chiavi possibile. 
Premere Chiave API unificata > copia

#### Ollama (fallback)
```bash
curl -fsSL https://ollama.com/install.sh | sh         # Solo se Ollama non installato
ollama pull llama3.2:3b
ollama serve
```

### Aggiungere credenziali
```bash
cp .env.example .env  # e modifica con le tue credenziali
```

### Avvio
```bash
python main.py    # con ambiente virtuale attivo
```


## 📋 Comandi Telegram

┌────────────────────────┬────────────────────────────────────────────––┐
│       Comando          │                  Descrizione                 │
├────────────────────────┼────────────────────────────────────────────––┤
│ /start                 │ Messaggio benvenuto                          │
├────────────────────────┼────────────────────────────────────────────–-┤
│ /help                  │ Messaggio di aiuto                           │
├────────────────────────┼────────────────────────────────────────────––┤
│ /status                │ Stato sistema (Gmail, Ollama, poll, email)   │
├────────────────────────┼────────────────────────────────────────────––┤
│ /latest                │ Ultima proposta ricevuta                     │
├────────────────────────┼────────────────────────────────────────────––┤
│ /chat                  │ Chat con LLM su telegram (con tools)         │
├────────────────────────┼────────────────────────────────────────────––┤
│ /chat_clear            │ Cancella storia chat                         │
├────────────────────────┼────────────────────────────────────────────––┤
│ /voice_on              │ Attiva Voice Assistant (wake word + hotkey)  │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /voice_off             │ Disattiva Voice Assistant                    │
├────────────────────────┼────────────────────────────────────────────––┤
│ /voice_status          │ Stato Voice Assistant                        │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /voice_test            │ Test TTS ("Test voce Jarvis...")             │
├────────────────────────┼────────────────────────────────────────────––┤
│ /security              │ Scan sicurezza rapido + summary              │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /security_quick        │ Scan rapido (processi + rete)                │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /security_full         │ Scan completo (tutti i controlli, salva JSON)│
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_device_list    │ Lista dispositivi remoti connessi            │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_device_discover│ Scansiona per agenti in rete                 │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_shell          │ Esegue comando shell su device remoto        │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_notify         │ Invia notifica desktop su device remoto      │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_sysinfo        │ Info sistema (CPU, RAM, disco) device remoto │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_screenshot     │ Cattura schermata device remoto (base64)     │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_clipboard      │ Legge/scrive clipboard device remoto         │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_read_file      │ Legge file da device remoto                  │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_write_file     │ Scrive file su device remoto                 │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_list_dir       │ Lista directory su device remoto             │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_adb            │ Comandi ADB (Android) su device remoto       │
├────────────────────────┼───────────────────────────────────────────––─┤
│ /remote_kdeconnect     │ Comandi KDE Connect su device remoto         │
└────────────────────────┴───────────────────────────────────────────––─┘

## Long-Lived access token di Home Assistant

Accedere al pannello web di Home Assistant. Premere sul nome utente in basso a sinistra > sicurezza > in fondo token di accesso a lunga durata > crea token > dare il nome (es. Jarvis) > copiare e incollare su .env.

## Controllo remoto di un dispositivo

Jarvis permette di controllare dispositivi remoti (MacBook, PC Linux, Raspberry Pi, ecc.) tramite un agente Python che si connette via WebSocket al server Jarvis. **Non serve SSH** - tutto passa tramite WebSocket sul server centrale.

### Architettura

```
┌─────────────┐     WebSocket      ┌─────────────┐     WebSocket      ┌──────────────────┐
│  Telegram   │ ─────────────────▶ │   Jarvis    │ ─────────────────▶ │   Agente Remoto  │
│ (Controller)│    porta 9091      │   Server    │    porta 9091      │   (MacBook/PC)   │
└─────────────┘                    └─────────────┘                    └──────────────────┘
        ▲                                 │                                     │
        │                    ┌────────────┴────────────┐                        │
        │                    │     Device Registry     │                        │
        │                    │        (main.py)        │                        │
        │                    └─────────────────────────┘                        │
        └────────────────────────────────────────────────────────────────────––─┘
                              Risultato via WebSocket
```

### 1. Server Jarvis (già configurato)

Il server deve essere in esecuzione sulla macchina principale (es. Ubuntu server):
- **Porta WebSocket**: 9091 (HUD + Device Proxy)
- **Porta HTTP**: 9090 (file HUD)
- **IP**: raggiungibile dai dispositivi client (es. `192.168.178.79`)

Avvio:
```bash
cd /srv/dati/jarvis
source jarvis-env/bin/activate
python main.py
```

### 2. Agente Remoto (su ogni dispositivo da controllare)

#### Requisiti
- Python 3.10+
- `websockets` library (`pip install websockets`)

#### Installazione (MacOS / Linux / Raspberry Pi)
```bash
# Clona o copia la cartella jarvis-agent
mkdir -p ~/jarvis-agent
cd ~/jarvis-agent

# Copia remote_agent.py dal repo Jarvis (o clona tutto il repo)
# Opzione A: Dal repo Jarvis
cp /percorso/jarvis/tools/remote_agent.py .

# Opzione B: Scarica direttamente
curl -O https://raw.githubusercontent.com/tuo-repo/jarvis/main/tools/remote_agent.py

# Installa dipendenze
pip install websockets
```

#### Avvio agente
```bash
# Avvio base
python3 remote_agent.py --server ws://192.168.178.79:9091 --name "MacBook-Air-M1-di-MARCO"

# Con device_id persistente (salvato in ~/.jarvis_device_id)
python3 remote_agent.py --server ws://192.168.178.79:9091 --name "MacBook-Air-M1-di-MARCO" --persist-id
```

#### Opzioni agente
| Opzione | Descrizione | Default |
|---------|-------------|---------|
| `--server` | URL WebSocket server Jarvis | `ws://192.168.178.79:9091` |
| `--name` | Nome dispositivo (visibile in lista) | hostname |
| `--persist-id` | Salva/riusa device_id in `~/.jarvis_device_id` | false |
| `--device-id` | Forza device_id specifico | auto-generato |

#### Servizio systemd (Linux) / launchd (macOS) per avvio automatico

**Linux (systemd):**
```ini
# /etc/systemd/system/jarvis-agent.service
[Unit]
Description=Jarvis Remote Agent
After=network.target

[Service]
Type=simple
User=tuoutente
WorkingDirectory=/home/tuoutente/jarvis-agent
ExecStart=/home/tuoutente/jarvis-agent/venv/bin/python remote_agent.py --server ws://192.168.178.79:9091 --name "MacBook-Air-M1-di-MARCO" --persist-id
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now jarvis-agent
```

**macOS (launchd):**
```xml
<!-- ~/Library/LaunchAgents/com.user.jarvis-agent.plist -->
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.user.jarvis-agent</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/tuoutente/jarvis-agent/venv/bin/python</string>
        <string>/Users/tuoutente/jarvis-agent/remote_agent.py</string>
        <string>--server</string>
        <string>ws://192.168.178.79:9091</string>
        <string>--name</string>
        <string>MacBook-Air-M1-di-MARCO</string>
        <string>--persist-id</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/Users/tuoutente/jarvis-agent/agent.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/tuoutente/jarvis-agent/agent_error.log</string>
</dict>
</plist>
```

```bash
launchctl load ~/Library/LaunchAgents/com.user.jarvis-agent.plist
```

### 3. Comandi Telegram per controllo remoto

Una volta che l'agente è connesso (vedi `/remote_device_list`), puoi usare:

| Comando | Descrizione | Esempio |
|---------|-------------|---------|
| `/remote_device_list` | Lista dispositivi connessi | `/remote_device_list` |
| `/remote_device_discover` | Scansiona per agenti in rete | `/remote_device_discover` |
| `/remote_shell` | Esegue comando shell | `/remote_shell device_id=abc123 command="ls -la"` |
| `/remote_notify` | Invia notifica desktop | `/remote_notify device_id=abc123 message="Ciao!" title="Jarvis"` |
| `/remote_sysinfo` | Info sistema (CPU, RAM, disco) | `/remote_sysinfo device_id=abc123` |
| `/remote_screenshot` | Cattura schermata (base64) | `/remote_screenshot device_id=abc123` |
| `/remote_clipboard` | Legge/scrive clipboard | `/remote_clipboard device_id=abc123 action=get` |
| `/remote_read_file` | Legge file remoto | `/remote_read_file device_id=abc123 path="/etc/hosts"` |
| `/remote_write_file` | Scrive file remoto | `/remote_write_file device_id=abc123 path="/tmp/test.txt" content="test"` |
| `/remote_list_dir` | Lista directory | `/remote_list_dir device_id=abc123 path="/home/user"` |
| `/remote_adb` | Comandi ADB (Android) | `/remote_adb device_id=abc123 command="devices"` |
| `/remote_kdeconnect` | Comandi KDE Connect | `/remote_kdeconnect device_id=abc123 command="--list-devices"` |

### 4. Esempi pratici

```bash
# Lista dispositivi
/remote_device_list

# Esegui comando
/remote_shell device_id="e693fd88-0de1-4224-b367-80948739a88a" command="df -h"

# Info sistema
/remote_sysinfo device_id="e693fd88-0de1-4224-b367-80948739a88a"

# Notifica
/remote_notify device_id="e693fd88-0de1-4224-b367-80948739a88a" message="Backup completato" title="Jarvis"

# Screenshot (ritorna base64, apri con visualizzatore immagini)
/remote_screenshot device_id="e693fd88-0de1-4224-b367-80948739a88a"

# Clipboard
/remote_clipboard device_id="e693fd88-0de1-4224-b367-80948739a88a" action=get
/remote_clipboard device_id="e693fd88-0de1-4224-b367-80948739a88a" action=set content="testo da incollare"

# ADB (se Android connesso via USB)
/remote_adb device_id="e693fd88-0de1-4224-b367-80948739a88a" command="shell pm list packages"

# KDE Connect (se configurato)
/remote_kdeconnect device_id="e693fd88-0de1-4224-b367-80948739a88a" command="--send-sms --destination '+39XXXXXXXXXX' --message 'Test da Jarvis'"
```

### 5. Capabilities per dispositivo

L'agente rileva automaticamente le capacità disponibili:
- `shell` - Esecuzione comandi (sempre)
- `filesystem` - Read/write/list file (sempre)
- `notifications` - `notify-send` (Linux) / `osascript` (macOS)
- `screenshot` - `screencapture` (macOS) / `gnome-screenshot` / `scrot` / `maim` (Linux)
- `clipboard` - `pbpaste`/`pbcopy` (macOS) / `xclip`/`wl-copy` (Linux)
- `system_info` - `psutil` (sempre)
- `adb` - Se `adb` in PATH e device connesso
- `kdeconnect` - Se `kdeconnect-cli` in PATH

### 6. Risoluzione problemi

**Agente non si connette:**
- Verifica IP server corretto (`ws://192.168.178.79:9091`)
- Firewall: porta 9091 aperta su server
- Log agente: `tail -f ~/jarvis-agent/agent.log`

**Comando non torna risposta:**
- Verifica che device sia in `/remote_device_list` (stato "connected")
- Timeout default 30s, aumenta se comando lento

**Device ID cambia ogni riavvio:**
- Usa `--persist-id` per salvare in `~/.jarvis_device_id`

**Permessi macOS:**
- Notifiche: System Settings > Notifiche > Terminal > Allow
- Screenshot: System Settings > Privacy > Screen Recording > Terminal
- Accessibility: System Settings > Privacy > Accessibility > Terminal (per alcuni comandi)

## Roadmap

- [x] Setup iniziale del bot Telegram
- [x] HUD collegata a backend
- [x] Connessione con Home Assitant
- [x] Memoria per agenti con repo Honcho (https://github.com/plastic-labs/honcho)
- [x] Tools per controllo luci/filesystem
- [x] Controllo filesystem controllato
- [x] Controllo terminale di altri dispositivi da remoto (senza ssh)
- [ ] Inserimeno voce con Elevenlabs
- [ ] Integrazione con gmail

📋 Licenza

MIT License - Usa, modifica, condividi liberamente.