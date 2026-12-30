# Jarvis Security Scanner
# Performs basic system security audits: processes, network, files, integrity

import os
import subprocess
import json
import hashlib
import time
from pathlib import Path
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, asdict
from datetime import datetime

from loguru import logger
from config import get_settings


@dataclass
class SecurityFinding:
    """Represents a security finding."""
    severity: str  # CRITICAL, HIGH, MEDIUM, LOW, INFO
    category: str  # process, network, file, integrity, auth, config
    title: str
    description: str
    details: Dict[str, Any]
    timestamp: str
    remediation: str


class SecurityScanner:
    """System security auditor for macOS/Linux."""

    def __init__(self):
        self.settings = get_settings()
        self.findings: List[SecurityFinding] = []
        self.scan_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.is_macos = os.uname().sysname == "Darwin"
        self.is_linux = os.uname().sysname == "Linux"

    def add_finding(self, severity: str, category: str, title: str,
                    description: str, details: Dict = None, remediation: str = ""):
        """Add a security finding."""
        finding = SecurityFinding(
            severity=severity,
            category=category,
            title=title,
            description=description,
            details=details or {},
            timestamp=datetime.now().isoformat(),
            remediation=remediation
        )
        self.findings.append(finding)
        logger.warning(f"🔍 [{severity}] {category}: {title}")

    # ============================================================
    # PROCESS ANALYSIS
    # ============================================================

    def scan_processes(self) -> List[SecurityFinding]:
        """Scan for suspicious processes."""
        logger.info("🔄 Scansione processi sospetti...")
        findings = []

        try:
            # Get all processes with details
            if self.is_macos:
                result = subprocess.run(
                    ["ps", "aux", "-o", "pid,ppid,user,%cpu,%mem,command"],
                    capture_output=True, text=True, timeout=10
                )
            else:
                result = subprocess.run(
                    ["ps", "aux", "--forest"],
                    capture_output=True, text=True, timeout=10
                )

            if result.returncode != 0:
                logger.warning(f"ps command failed: {result.stderr}")
                return findings

            lines = result.stdout.strip().split('\n')[1:]  # Skip header
            suspicious_keywords = [
                'nc ', 'netcat', 'ncat', 'socat',
                'python -m http.server', 'php -S', 'ruby -run',
                'perl -MIO::Socket', 'bash -i', 'sh -i',
                'curl | sh', 'wget | sh', 'base64 -d',
                'openssl enc', 'gpg --decrypt',
                'meterpreter', 'cobaltstrike', 'empire',
                'mimikatz', 'sekurlsa', 'lsadump',
                'xmrig', 'cpuminer', 'minerd',
                'kdevtmpfsi', 'kinsing', 'watchdogs',
                'crond', 'cron.sh', 'systemd-networkd'
            ]

            for line in lines:
                parts = line.split(None, 5)
                if len(parts) >= 6:
                    pid, ppid, user, cpu, mem, cmd = parts[0], parts[1], parts[2], parts[3], parts[4], parts[5]
                    cmd_lower = cmd.lower()

                    for kw in suspicious_keywords:
                        if kw in cmd_lower:
                            self.add_finding(
                                severity="HIGH",
                                category="process",
                                title=f"Processo sospetto rilevato: {kw}",
                                description=f"Comando contiene pattern sospetto: {kw}",
                                details={"pid": pid, "ppid": ppid, "user": user, "cpu": cpu, "mem": mem, "command": cmd[:200]},
                                remediation="Verifica legittimità del processo. Uccidi se non autorizzato: kill -9 PID"
                            )
                            break

            # Check for processes running as root that shouldn't - AGGREGATED
            root_processes = []
            for line in lines:
                if line.strip().startswith('root') and 'ssh' not in line.lower():
                    parts = line.split(None, 5)
                    if len(parts) >= 6:
                        cmd = parts[5].lower()
                        system_procs = ['launchd', 'kernel', 'kernel_task', 'systemd', 'init', 'kthreadd',
                                       'migration', 'ksoftirqd', 'rcu_', 'watchdog', 'irq/', 'kworker']
                        if not any(sp in cmd for sp in system_procs):
                            root_processes.append({
                                "pid": parts[0],
                                "command": parts[5][:200]
                            })

            if root_processes:
                self.add_finding(
                    severity="MEDIUM",
                    category="process",
                    title=f"Processi root non standard: {len(root_processes)} trovati",
                    description=f"Trovati {len(root_processes)} processi root non di sistema",
                    details={"processes": root_processes[:20]},  # Limit to first 20
                    remediation="Verifica se i processi root sono legittimi per il sistema"
                )

            # High CPU/memory processes (potential cryptominers) - AGGREGATED
            high_cpu = []
            high_mem = []
            for line in lines:
                parts = line.split(None, 5)
                if len(parts) >= 6:
                    try:
                        cpu_val = float(parts[3])
                        mem_val = float(parts[4])
                        cmd = parts[5][:50]
                        if cpu_val > 80.0:
                            high_cpu.append({"pid": parts[0], "cpu": cpu_val, "command": cmd})
                        if mem_val > 80.0:
                            high_mem.append({"pid": parts[0], "mem": mem_val, "command": cmd})
                    except ValueError:
                        pass

            if high_cpu:
                self.add_finding(
                    severity="MEDIUM",
                    category="process",
                    title=f"Processi ad alto CPU: {len(high_cpu)} trovati (>80%)",
                    description=f"Trovati {len(high_cpu)} processi con CPU > 80%",
                    details={"processes": high_cpu[:10]},
                    remediation="Controlla se è un'attività legittima (build, encoding, mining)"
                )

            if high_mem:
                self.add_finding(
                    severity="MEDIUM",
                    category="process",
                    title=f"Processi ad alta memoria: {len(high_mem)} trovati (>80%)",
                    description=f"Trovati {len(high_mem)} processi con RAM > 80%",
                    details={"processes": high_mem[:10]},
                    remediation="Possibile memory leak o processo malevolo"
                )

        except subprocess.TimeoutExpired:
            logger.error("Timeout durante scansione processi")
        except Exception as e:
            logger.error(f"Errore scansione processi: {e}")

        return self.findings

    # ============================================================
    # NETWORK ANALYSIS
    # ============================================================

    def scan_network(self) -> List[SecurityFinding]:
        """Scan for suspicious network connections."""
        logger.info("🌐 Scansione connessioni di rete...")
        findings = []

        try:
            # Listening ports
            if self.is_macos:
                result = subprocess.run(
                    ["lsof", "-i", "-P", "-n"],
                    capture_output=True, text=True, timeout=10
                )
            else:
                result = subprocess.run(
                    ["ss", "-tulnp"],
                    capture_output=True, text=True, timeout=10
                )

            if result.returncode == 0:
                lines = result.stdout.strip().split('\n')[1:]
                suspicious_ports = {
                    4444: ("Metasploit default", "HIGH"),
                    5555: ("ADB/Backdoor comune", "HIGH"),
                    6666: ("IRC/Backdoor", "HIGH"),
                    6667: ("IRC", "HIGH"),
                    1234: ("Backdoor generico", "HIGH"),
                    31337: ("Back Orifice/Elite", "HIGH"),
                    1337: ("Backdoor generico", "HIGH"),
                    8080: ("Proxy/HTTP alt (verifica)", "MEDIUM"),
                    8888: ("Proxy/HTTP alt (verifica)", "MEDIUM"),
                    9999: ("Backdoor generico", "HIGH"),
                    4433: ("Cobalt Strike beacon", "HIGH"),
                    50050: ("Cobalt Strike", "HIGH"),
                    80: ("HTTP (verifica se intenzionale)", "MEDIUM"),
                    443: ("HTTPS (verifica se intenzionale)", "MEDIUM"),
                    22: ("SSH (verifica se intenzionale)", "MEDIUM"),
                    3389: ("RDP (verifica)", "MEDIUM"),
                    5900: ("VNC (verifica)", "MEDIUM")
                }

                found_ports = {}
                for line in lines:
                    for port, (desc, severity) in suspicious_ports.items():
                        if f":{port} " in line or f":{port}\n" in line:
                            if port not in found_ports:
                                found_ports[port] = {"desc": desc, "severity": severity, "lines": []}
                            found_ports[port]["lines"].append(line.strip()[:150])

                for port, info in found_ports.items():
                    self.add_finding(
                        severity=info["severity"],
                        category="network",
                        title=f"Porta sospetta in ascolto: {port} ({len(info['lines'])} processi)",
                        description=f"{info['desc']} - {len(info['lines'])} processi in ascolto",
                        details={"port": port, "process_count": len(info['lines']), "sample_lines": info['lines'][:5]},
                        remediation=f"Verifica se la porta {port} è intenzionale. Blocca se non autorizzata: sudo lsof -i :{port}"
                    )

            # Established connections to suspicious IPs
            if self.is_macos:
                result = subprocess.run(
                    ["netstat", "-an"],
                    capture_output=True, text=True, timeout=10
                )
            else:
                result = subprocess.run(
                    ["ss", "-tan"],
                    capture_output=True, text=True, timeout=10
                )

            if result.returncode == 0:
                for line in result.stdout.strip().split('\n'):
                    if 'ESTABLISHED' in line or 'ESTAB' in line:
                        # Check for connections to known bad ranges (simplified)
                        parts = line.split()
                        if len(parts) >= 5:
                            foreign = parts[4]
                            # Basic check for connections to suspicious ranges
                            if foreign.startswith(('10.', '192.168.', '172.16.', '172.17.', '172.18.',
                                                  '172.19.', '172.20.', '172.21.', '172.22.', '172.23.',
                                                  '172.24.', '172.25.', '172.26.', '172.27.', '172.28.',
                                                  '172.29.', '172.30.', '172.31.')):
                                # Internal - usually OK but log for awareness
                                pass

        except subprocess.TimeoutExpired:
            logger.error("Timeout durante scansione rete")
        except Exception as e:
            logger.error(f"Errore scansione rete: {e}")

        return self.findings

    # ============================================================
    # FILE SYSTEM ANALYSIS
    # ============================================================

    def scan_filesystem(self) -> List[SecurityFinding]:
        """Scan for suspicious files and persistence mechanisms."""
        logger.info("📁 Scansione filesystem...")
        findings = []

        # Startup items (macOS)
        if self.is_macos:
            startup_paths = [
                "/Library/LaunchDaemons",
                "/Library/LaunchAgents",
                "/System/Library/LaunchDaemons",
                "/System/Library/LaunchAgents",
                os.path.expanduser("~/Library/LaunchAgents"),
                "/Library/StartupItems",
                "/System/Library/StartupItems"
            ]
        else:
            startup_paths = [
                "/etc/init.d",
                "/etc/systemd/system",
                "/etc/cron.d",
                "/etc/cron.daily",
                "/etc/cron.hourly",
                "/etc/cron.weekly",
                "/etc/cron.monthly",
                "/var/spool/cron",
                os.path.expanduser("~/.config/autostart"),
                "/etc/xdg/autostart"
            ]

        for path in startup_paths:
            if os.path.exists(path):
                try:
                    for root, dirs, files in os.walk(path):
                        for f in files:
                            full_path = os.path.join(root, f)
                            # Check for suspicious content in startup scripts
                            if f.endswith(('.plist', '.sh', '.service', '.timer', '.desktop')):
                                try:
                                    with open(full_path, 'r', errors='ignore') as fp:
                                        content = fp.read()
                                        suspicious_patterns = [
                                            'curl', 'wget', 'nc ', 'netcat', 'bash -i', 'sh -i',
                                            'python -c', 'perl -e', 'ruby -e',
                                            'base64 -d', 'eval ', 'exec ',
                                            '/tmp/', '/var/tmp/', '/dev/shm/'
                                        ]
                                        for pattern in suspicious_patterns:
                                            if pattern in content:
                                                self.add_finding(
                                                    severity="HIGH",
                                                    category="file",
                                                    title=f"Pattern sospetto in file avvio: {f}",
                                                    description=f"File {full_path} contiene '{pattern}'",
                                                    details={"file": full_path, "pattern": pattern, "content_preview": content[:300]},
                                                    remediation=f"Ispeziona {full_path}. Rimuovi se non autorizzato."
                                                )
                                except Exception:
                                    pass
                except Exception as e:
                    logger.debug(f"Errore scansione {path}: {e}")

        # Check /tmp and /var/tmp for suspicious executables
        temp_dirs = ["/tmp", "/var/tmp", "/dev/shm"]
        for tmpdir in temp_dirs:
            if os.path.exists(tmpdir):
                try:
                    for f in os.listdir(tmpdir):
                        full_path = os.path.join(tmpdir, f)
                        if os.path.isfile(full_path) and os.access(full_path, os.X_OK):
                            # Check file age and size
                            stat = os.stat(full_path)
                            age_hours = (time.time() - stat.st_mtime) / 3600
                            if age_hours < 24 and stat.st_size > 1000:
                                self.add_finding(
                                    severity="MEDIUM",
                                    category="file",
                                    title=f"Eseguibile recente in {tmpdir}: {f}",
                                    description=f"File eseguibile creato {age_hours:.1f}h fa, {stat.st_size} bytes",
                                    details={"file": full_path, "size": stat.st_size, "age_hours": age_hours},
                                    remediation="Verifica origine. Possibile dropper malware."
                                )
                except Exception:
                    pass

        # Check for suspicious hidden files in home
        home = os.path.expanduser("~")
        suspicious_hidden = ['.ssh/authorized_keys', '.bashrc', '.zshrc', '.profile', '.bash_profile']
        for hidden in suspicious_hidden:
            path = os.path.join(home, hidden)
            if os.path.exists(path):
                try:
                    with open(path, 'r') as fp:
                        content = fp.read()
                        # Check for injected commands
                        if any(kw in content for kw in ['curl ', 'wget ', 'nc ', 'bash -i', 'sh -i', 'python -c']):
                            self.add_finding(
                                severity="HIGH",
                                category="file",
                                title=f"Comando sospetto in {hidden}",
                                description=f"File di configurazione shell contiene comandi potenzialmente malevoli",
                                details={"file": path, "content_preview": content[:500]},
                                remediation=f"Ispeziona {path}. Rimuovi righe non autorizzate."
                            )
                except Exception:
                    pass

        return self.findings

    # ============================================================
    # SYSTEM INTEGRITY
    # ============================================================

    def scan_integrity(self) -> List[SecurityFinding]:
        """Check system integrity (SIP, Gatekeeper, etc.)."""
        logger.info("🛡️  Verifica integrità sistema...")
        findings = []

        if self.is_macos:
            # Check SIP status
            try:
                result = subprocess.run(["csrutil", "status"], capture_output=True, text=True, timeout=5)
                if "enabled" not in result.stdout.lower():
                    self.add_finding(
                        severity="CRITICAL",
                        category="integrity",
                        title="SIP (System Integrity Protection) DISABILITATO",
                        description="SIP è disattivato - il sistema è vulnerabile a modifiche kernel",
                        details={"output": result.stdout.strip()},
                        remediation="Riattiva SIP: riavvia in Recovery Mode -> Terminale -> 'csrutil enable'"
                    )
            except Exception:
                pass

            # Check Gatekeeper
            try:
                result = subprocess.run(["spctl", "--status"], capture_output=True, text=True, timeout=5)
                if "enabled" not in result.stdout.lower():
                    self.add_finding(
                        severity="HIGH",
                        category="integrity",
                        title="Gatekeeper DISABILITATO",
                        description="Gatekeeper disattivato - app non firmate possono eseguire",
                        details={"output": result.stdout.strip()},
                        remediation="Riattiva: sudo spctl --master-enable"
                    )
            except Exception:
                pass

            # Check Firewall
            try:
                result = subprocess.run(["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"],
                                       capture_output=True, text=True, timeout=5)
                if "enabled" not in result.stdout.lower():
                    self.add_finding(
                        severity="MEDIUM",
                        category="integrity",
                        title="Firewall macOS DISABILITATO",
                        description="Application Firewall non attivo",
                        details={"output": result.stdout.strip()},
                        remediation="Attiva: System Settings -> Network -> Firewall"
                    )
            except Exception:
                pass

        # Check for rootkits (basic)
        if self.is_linux:
            try:
                # Check for common rootkit files
                rk_paths = [
                    "/usr/bin/ssh", "/usr/sbin/sshd",
                    "/bin/ps", "/bin/netstat", "/bin/ls", "/bin/find",
                    "/usr/bin/top", "/usr/bin/w", "/usr/bin/who"
                ]
                for rk in rk_paths:
                    if os.path.exists(rk):
                        # Check if file has been modified recently (simplified)
                        stat = os.stat(rk)
                        # Could compare with package manager database
                        pass
            except Exception:
                pass

        return self.findings

    # ============================================================
    # AUTHENTICATION / ACCESS LOGS
    # ============================================================

    def scan_auth_logs(self) -> List[SecurityFinding]:
        """Scan authentication logs for anomalies."""
        logger.info("🔐 Scansione log autenticazione...")
        findings = []

        log_paths = []
        if self.is_macos:
            log_paths = ["/var/log/system.log", "/var/log/auth.log", "/private/var/log/auth.log"]
        else:
            log_paths = ["/var/log/auth.log", "/var/log/secure", "/var/log/messages"]

        for log_path in log_paths:
            if os.path.exists(log_path):
                try:
                    # Read last 500 lines
                    result = subprocess.run(["tail", "-500", log_path],
                                           capture_output=True, text=True, timeout=5)
                    if result.returncode == 0:
                        lines = result.stdout.split('\n')
                        failed_count = 0
                        for line in lines:
                            line_lower = line.lower()
                            if any(kw in line_lower for kw in ['failed password', 'authentication failure',
                                                                'invalid user', 'connection closed',
                                                                'preauth', 'disconnected']):
                                failed_count += 1
                            if 'accepted password' in line_lower or 'session opened' in line_lower:
                                # Successful login - could check for unusual hours/locations
                                pass

                        if failed_count > 10:
                            self.add_finding(
                                severity="HIGH" if failed_count > 50 else "MEDIUM",
                                category="auth",
                                title=f"Tentativi falliti login: {failed_count} (ultime 500 righe)",
                                description="Possibile brute force o credential stuffing",
                                details={"failed_attempts": failed_count, "log_file": log_path},
                                remediation="Verifica IP sorgente. Considera fail2ban o blocco IP. Abilita 2FA."
                            )
                except Exception:
                    pass

        # Check sudo logs
        sudo_log = "/var/log/sudo.log" if self.is_macos else "/var/log/auth.log"
        if os.path.exists(sudo_log):
            try:
                result = subprocess.run(["grep", "sudo:", sudo_log],
                                       capture_output=True, text=True, timeout=5)
                if result.returncode == 0:
                    sudo_lines = result.stdout.strip().split('\n')
                    if len(sudo_lines) > 20:
                        self.add_finding(
                            severity="LOW",
                            category="auth",
                            title=f"Molti comandi sudo recenti: {len(sudo_lines)}",
                            description="Verifica se l'attività sudo è legittima",
                            details={"count": len(sudo_lines)},
                            remediation="Controlla /var/log/sudo.log per dettagli"
                        )
            except Exception:
                pass

        return self.findings

    # ============================================================
    # CONFIGURATION CHECKS
    # ============================================================

    def scan_config(self) -> List[SecurityFinding]:
        """Check security-related configurations."""
        logger.info("⚙️  Verifica configurazioni sicurezza...")
        findings = []

        # SSH config
        ssh_config = "/etc/ssh/sshd_config"
        if os.path.exists(ssh_config):
            try:
                with open(ssh_config, 'r') as f:
                    content = f.read()
                    issues = []
                    if "PermitRootLogin yes" in content or "PermitRootLogin without-password" in content:
                        issues.append("PermitRootLogin abilitato")
                    if "PasswordAuthentication yes" in content:
                        issues.append("PasswordAuthentication abilitato (dovrebbe essere no con chiavi)")
                    if "PermitEmptyPasswords yes" in content:
                        issues.append("PermitEmptyPasswords abilitato")
                    if "X11Forwarding yes" in content:
                        issues.append("X11Forwarding abilitato")
                    if "AllowAgentForwarding yes" in content:
                        issues.append("AllowAgentForwarding abilitato")

                    if issues:
                        self.add_finding(
                            severity="MEDIUM",
                            category="config",
                            title="Configurazione SSH insicura",
                            description="; ".join(issues),
                            details={"file": ssh_config, "issues": issues},
                            remediation="Modifica /etc/ssh/sshd_config e riavvia sshd"
                        )
            except Exception:
                pass

        # Check for world-writable files in sensitive locations
        sensitive_dirs = ["/etc", "/usr/bin", "/usr/sbin", "/bin", "/sbin"]
        for sdir in sensitive_dirs:
            try:
                result = subprocess.run(
                    ["find", sdir, "-type", "f", "-perm", "-o=w", "-maxdepth", "3"],
                    capture_output=True, text=True, timeout=10
                )
                if result.returncode == 0 and result.stdout.strip():
                    files = result.stdout.strip().split('\n')
                    self.add_finding(
                        severity="HIGH",
                        category="config",
                        title=f"File world-writable in {sdir}: {len(files)} trovati",
                        description="File modificabili da chiunque in directory di sistema",
                        details={"directory": sdir, "files": files[:10]},
                        remediation="Rimuovi permessi write per 'other': chmod o-w <file>"
                    )
            except Exception:
                pass

        return self.findings

    # ============================================================
    # MAIN SCAN ORCHESTRATOR
    # ============================================================

    def run_full_scan(self, detailed: bool = False) -> Dict[str, Any]:
        """Run all security scans and return summary.
        
        Args:
            detailed: If True, includes full findings list. If False, returns aggregated summary only.
        """
        logger.info(f"🚀 Avvio scansione sicurezza completa (ID: {self.scan_id})")
        self.findings = []

        start_time = time.time()

        # Run all scans
        self.scan_processes()
        self.scan_network()
        self.scan_filesystem()
        self.scan_integrity()
        self.scan_auth_logs()
        self.scan_config()

        elapsed = time.time() - start_time
        
        # Always compute aggregated summary
        severity_counts = {
            "CRITICAL": len([f for f in self.findings if f.severity == "CRITICAL"]),
            "HIGH": len([f for f in self.findings if f.severity == "HIGH"]),
            "MEDIUM": len([f for f in self.findings if f.severity == "MEDIUM"]),
            "LOW": len([f for f in self.findings if f.severity == "LOW"]),
            "INFO": len([f for f in self.findings if f.severity == "INFO"]),
        }
        
        # Count by category
        by_category = {}
        for f in self.findings:
            by_category[f.category] = by_category.get(f.category, 0) + 1
        
        # Build aggregated finding summaries
        finding_summaries = {}
        for f in self.findings:
            key = f"{f.severity}:{f.title}"
            if key not in finding_summaries:
                finding_summaries[key] = {
                    "severity": f.severity,
                    "category": f.category,
                    "title": f.title,
                    "description": f.description,
                    "remediation": f.remediation,
                    "count": 0,
                    "details_sample": f.details
                }
            finding_summaries[key]["count"] += 1
        
        summary = {
            "scan_id": self.scan_id,
            "timestamp": datetime.now().isoformat(),
            "duration_seconds": round(elapsed, 2),
            "platform": "macOS" if self.is_macos else "Linux",
            "total_findings": len(self.findings),
            "by_severity": severity_counts,
            "by_category": by_category,
            "finding_summaries": list(finding_summaries.values()) if not detailed else None,
            "findings": [asdict(f) for f in self.findings] if detailed else None
        }

        # Category breakdown (for backwards compatibility)
        for f in self.findings:
            summary["by_category"][f.category] = summary["by_category"].get(f.category, 0) + 1

        logger.success(f"✅ Scansione completata in {elapsed:.1f}s - {len(self.findings)} findings")
        return summary

    def run_quick_scan(self, detailed: bool = False) -> Dict[str, Any]:
        """Run quick scan (processes + network only).
        
        Args:
            detailed: If True, includes full findings list. If False, returns aggregated summary only.
        """
        logger.info(f"⚡ Scansione rapida (ID: {self.scan_id})")
        self.findings = []
        start_time = time.time()

        self.scan_processes()
        self.scan_network()

        elapsed = time.time() - start_time
        
        # Always compute aggregated summary
        severity_counts = {
            "CRITICAL": len([f for f in self.findings if f.severity == "CRITICAL"]),
            "HIGH": len([f for f in self.findings if f.severity == "HIGH"]),
            "MEDIUM": len([f for f in self.findings if f.severity == "MEDIUM"]),
            "LOW": len([f for f in self.findings if f.severity == "LOW"]),
        }
        
        # Count by category
        by_category = {}
        for f in self.findings:
            by_category[f.category] = by_category.get(f.category, 0) + 1
        
        # Build aggregated finding summaries (one per unique title)
        finding_summaries = {}
        for f in self.findings:
            key = f"{f.severity}:{f.title}"
            if key not in finding_summaries:
                finding_summaries[key] = {
                    "severity": f.severity,
                    "category": f.category,
                    "title": f.title,
                    "description": f.description,
                    "remediation": f.remediation,
                    "count": 0,
                    "details_sample": f.details
                }
            finding_summaries[key]["count"] += 1
        
        summary = {
            "scan_id": self.scan_id,
            "timestamp": datetime.now().isoformat(),
            "duration_seconds": round(elapsed, 2),
            "type": "quick",
            "total_findings": len(self.findings),
            "by_severity": severity_counts,
            "by_category": by_category,
            "finding_summaries": list(finding_summaries.values()) if not detailed else None,
            "findings": [asdict(f) for f in self.findings] if detailed else None
        }
        
        return summary

    def format_for_telegram(self, summary: Dict, max_findings: int = 5) -> str:
        """Format scan results for Telegram message."""
        severity_emoji = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🟡", "LOW": "🟢", "INFO": "🔵"}

        msg = f"🛡️ <b>Security Scan Report</b>\n"
        msg += f"🆔 Scan ID: <code>{summary['scan_id']}</code>\n"
        msg += f"⏱️ Durata: {summary['duration_seconds']}s\n"
        msg += f"🖥️ Piattaforma: {summary.get('platform', 'Sconosciuta')}\n\n"

        msg += f"<b>Riepilogo:</b>\n"
        for sev, count in summary['by_severity'].items():
            if count > 0:
                msg += f"  {severity_emoji.get(sev, '⚪')} {sev}: {count}\n"

        if summary.get('by_category'):
            msg += f"\n<b>Per categoria:</b>\n"
            for cat, count in summary['by_category'].items():
                msg += f"  • {cat}: {count}\n"

        # Show top findings
        findings = summary.get('findings', [])
        if findings:
            msg += f"\n<b>Top {min(max_findings, len(findings))} findings:</b>\n"
            for f in findings[:max_findings]:
                emoji = severity_emoji.get(f['severity'], '⚪')
                msg += f"\n{emoji} <b>[{f['severity']}] {f['title']}</b>\n"
                msg += f"   {f['description'][:150]}\n"
                if f.get('remediation'):
                    msg += f"   💡 <i>{f['remediation'][:100]}</i>\n"

        if len(findings) > max_findings:
            msg += f"\n... e altri {len(findings) - max_findings} findings. Usa /security_full per dettagli."

        return msg


# Standalone test
async def main():
    """Test function."""
    scanner = SecurityScanner()
    result = scanner.run_full_scan()
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())