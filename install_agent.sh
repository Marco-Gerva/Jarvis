#!/bin/bash
# Jarvis Remote Agent Installer
# Installs the Jarvis remote agent on a client device (Linux/macOS/Windows)

set -e

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
JARVIS_SERVER="${JARVIS_SERVER:-ws://192.168.178.79:9091}"
DEVICE_NAME="${DEVICE_NAME:-$(hostname)}"
INSTALL_DIR="${INSTALL_DIR:-$HOME/.jarvis-agent}"
PYTHON_CMD="${PYTHON_CMD:-python3}"

echo -e "${BLUE}╔══════════════════════════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║         Jarvis Remote Agent Installer v1.0                    ║${NC}"
echo -e "${BLUE}╚══════════════════════════════════════════════════════════════╝${NC}"
echo

# Check Python
if ! command -v $PYTHON_CMD &> /dev/null; then
    echo -e "${RED}❌ Python 3 non trovato. Installa Python 3.8+ prima.${NC}"
    exit 1
fi

PYTHON_VERSION=$($PYTHON_CMD --version 2>&1 | cut -d' ' -f2)
echo -e "${GREEN}✅ Python $PYTHON_VERSION trovato${NC}"

# Check/install websockets
echo -e "${YELLOW}📦 Installazione dipendenze Python...${NC}"
$PYTHON_CMD -m pip install --quiet --upgrade pip
$PYTHON_CMD -m pip install --quiet websockets

# Create install directory
mkdir -p "$INSTALL_DIR"
cd "$INSTALL_DIR"

# Download agent script
echo -e "${YELLOW}📥 Download agent script...${NC}"
AGENT_URL="https://raw.githubusercontent.com/tua-org/jarvis/main/tools/remote_agent.py"
if command -v curl &> /dev/null; then
    curl -fsSL "$AGENT_URL" -o remote_agent.py
elif command -v wget &> /dev/null; then
    wget -q "$AGENT_URL" -O remote_agent.py
else
    echo -e "${RED}❌ curl o wget richiesti${NC}"
    exit 1
fi

chmod +x remote_agent.py

# Create config file
cat > config.json << EOF
{
    "server_url": "$JARVIS_SERVER",
    "device_name": "$DEVICE_NAME",
    "token": "",
    "auto_start": true,
    "capabilities": ["shell", "filesystem", "notifications", "system_info"]
}
