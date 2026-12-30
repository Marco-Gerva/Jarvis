"""
Security Scan Tools for JARVIS Function Calling
Tool per eseguire scansioni di sicurezza via function calling.
"""

from .registry import tool
from security_scanner import SecurityScanner


@tool(
    name="security_quick_scan",
    description="Esegue una scansione di sicurezza rapida (processi + rete). Durata ~5-10s. Restituisce summary aggregato per default.",
    parameters={
        "type": "object",
        "properties": {
            "detailed": {"type": "boolean", "description": "Se true, include tutti i finding dettagliati. Default false per summary aggregato.", "default": False}
        },
        "required": []
    }
)
def security_quick_scan(detailed: bool = False) -> dict:
    """Esegue una scansione rapida: processi sospetti + connessioni di rete."""
    scanner = SecurityScanner()
    result = scanner.run_quick_scan(detailed=detailed)
    return result


@tool(
    name="security_full_scan",
    description="Esegue una scansione di sicurezza completa (processi, rete, filesystem, integrità, auth, config). Durata ~30-60s. Restituisce summary aggregato per default.",
    parameters={
        "type": "object",
        "properties": {
            "detailed": {"type": "boolean", "description": "Se true, include tutti i finding dettagliati. Default false per summary aggregato.", "default": False}
        },
        "required": []
    }
)
def security_full_scan(detailed: bool = False) -> dict:
    """Esegue una scansione completa di tutti i vettori di sicurezza."""
    scanner = SecurityScanner()
    result = scanner.run_full_scan(detailed=detailed)
    return result


@tool(
    name="security_scan_processes",
    description="Scansiona solo i processi sospetti (cryptominers, reverse shells, high CPU/mem, root processes).",
    parameters={
        "type": "object",
        "properties": {},
        "required": []
    }
)
def security_scan_processes() -> dict:
    """Scansiona solo i processi per anomalie."""
    scanner = SecurityScanner()
    scanner.scan_processes()
    return {
        "scan_id": scanner.scan_id,
        "timestamp": scanner.findings[0].timestamp if scanner.findings else "",
        "type": "processes_only",
        "total_findings": len(scanner.findings),
        "findings": [f.__dict__ for f in scanner.findings]
    }


@tool(
    name="security_scan_network",
    description="Scansiona solo le connessioni di rete sospette (porte aperte, connessioni established).",
    parameters={
        "type": "object",
        "properties": {},
        "required": []
    }
)
def security_scan_network() -> dict:
    """Scansiona solo la rete per anomalie."""
    scanner = SecurityScanner()
    scanner.scan_network()
    return {
        "scan_id": scanner.scan_id,
        "timestamp": scanner.findings[0].timestamp if scanner.findings else "",
        "type": "network_only",
        "total_findings": len(scanner.findings),
        "findings": [f.__dict__ for f in scanner.findings]
    }


@tool(
    name="security_scan_filesystem",
    description="Scansiona filesystem per file sospetti, startup items, temp files, config shell.",
    parameters={
        "type": "object",
        "properties": {},
        "required": []
    }
)
def security_scan_filesystem() -> dict:
    """Scansiona solo il filesystem per anomalie."""
    scanner = SecurityScanner()
    scanner.scan_filesystem()
    return {
        "scan_id": scanner.scan_id,
        "timestamp": scanner.findings[0].timestamp if scanner.findings else "",
        "type": "filesystem_only",
        "total_findings": len(scanner.findings),
        "findings": [f.__dict__ for f in scanner.findings]
    }


@tool(
    name="security_scan_integrity",
    description="Verifica integrità sistema (SIP, Gatekeeper, Firewall su macOS; rootkit check su Linux).",
    parameters={
        "type": "object",
        "properties": {},
        "required": []
    }
)
def security_scan_integrity() -> dict:
    """Verifica solo l'integrità del sistema."""
    scanner = SecurityScanner()
    scanner.scan_integrity()
    return {
        "scan_id": scanner.scan_id,
        "timestamp": scanner.findings[0].timestamp if scanner.findings else "",
        "type": "integrity_only",
        "total_findings": len(scanner.findings),
        "findings": [f.__dict__ for f in scanner.findings]
    }


@tool(
    name="security_scan_auth",
    description="Scansiona log autenticazione per tentativi falliti, brute force, sudo usage.",
    parameters={
        "type": "object",
        "properties": {},
        "required": []
    }
)
def security_scan_auth() -> dict:
    """Scansiona solo i log di autenticazione."""
    scanner = SecurityScanner()
    scanner.scan_auth_logs()
    return {
        "scan_id": scanner.scan_id,
        "timestamp": scanner.findings[0].timestamp if scanner.findings else "",
        "type": "auth_only",
        "total_findings": len(scanner.findings),
        "findings": [f.__dict__ for f in scanner.findings]
    }


@tool(
    name="security_scan_config",
    description="Verifica configurazioni sicurezza (SSH, world-writable files, permessi).",
    parameters={
        "type": "object",
        "properties": {},
        "required": []
    }
)
def security_scan_config() -> dict:
    """Verifica solo le configurazioni di sicurezza."""
    scanner = SecurityScanner()
    scanner.scan_config()
    return {
        "scan_id": scanner.scan_id,
        "timestamp": scanner.findings[0].timestamp if scanner.findings else "",
        "type": "config_only",
        "total_findings": len(scanner.findings),
        "findings": [f.__dict__ for f in scanner.findings]
    }


@tool(
    name="security_format_report",
    description="Formatta un risultato di scan per output leggibile (Telegram/console).",
    parameters={
        "type": "object",
        "properties": {
            "scan_result": {"type": "object", "description": "Risultato grezzo da un tool security_scan_*"},
            "max_findings": {"type": "integer", "description": "Massimo finding da mostrare (default 5)", "default": 5}
        },
        "required": ["scan_result"]
    }
)
def security_format_report(scan_result: dict, max_findings: int = 5) -> str:
    """Formatta un risultato di scan per output umano."""
    scanner = SecurityScanner()
    return scanner.format_for_telegram(scan_result, max_findings)
