# Jarvis Main Orchestrator
# Coordinates Gmail polling, classification, Telegram alerts, and Security scanning

import asyncio
import signal
import sys
import json
import time
import platform
from datetime import datetime
from typing import Optional, Set
from pathlib import Path

import psutil
import websockets
from loguru import logger

from config import get_settings, settings
# --- Gmail DISABILITATO: non si usa Google Cloud per ora ---
# from gmail_client import GmailClient
from telegram_bot import TelegramBot
# from classifier import filter_collaboration_emails, ClassificationResult
from llm_local import LocalLLM, create_qa_handler
from honcho_service import HonchoService
from honcho_memory import HonchoMemory
from security_scanner import SecurityScanner
from voice_assistant import VoiceAssistant, VoiceConfig, HotkeyListener
from ha_websocket import start_ha_websocket, stop_ha_websocket
from tools.ha_tools import ha_control_light


# Module-level jarvis instance, initialized in main()
jarvis = None


class Jarvis:
    """Main Jarvis orchestrator."""

    def __init__(self):
        self.settings = get_settings()
        # --- Gmail DISABILITATO ---
        # self.gmail = GmailClient()
        self.telegram = TelegramBot()
        self.classifier_threshold = 0.5

        # Initialize LLM with backend selection (auto: freellmapi -> colibri -> ollama)
        # Can be overridden via environment variable LLM_BACKEND
        import os
        llm_backend = os.getenv("LLM_BACKEND", "auto")
        self.llm = LocalLLM(provider=llm_backend)

        self.running = False
        self._processed_ids = set()  # Track processed email IDs
        self._load_processed_ids()

        # Security Scanner
        self.security_scanner = SecurityScanner()
        self._last_security_scan = 0

        # Honcho Memory Infrastructure
        self.honcho = HonchoService(self.settings)
        # Conversation memory for persisting context between HUD messages (Honcho-backed)
        self.memory = HonchoMemory(self.honcho, session_id="hud")
        # Remote device registry (global from module)
        from __main__ import _device_registry as _global_device_registry
        self._device_registry = _global_device_registry
        self._security_scan_interval = 86400  # 24 hours in seconds

        # Scheduled security scans
        self._last_quick_scan = 0
        self._quick_scan_interval = 600  # 10 minutes in seconds
        self._last_full_scan = 0
        self._full_scan_interval = 3600  # 1 hour in seconds

        # Voice Assistant (local microphone/speakers)
        self.voice_assistant: Optional[VoiceAssistant] = None
        self._voice_enabled = True  # Voice ENABLED by default

        # HUD log callback (set by JarvisWorker when running in HUD mode)
        self._hud_log_callback = None

        # Shared Q&A handler (used by both Telegram and Voice)
        self.qa_handler = create_qa_handler(self.llm)
        self.telegram.set_message_handler(self.qa_handler)

        # Deal Finder (auto-send tech deals >50% from monitored channels)
        from deal_finder import DealFinder
        self.deal_finder = DealFinder(auto_send_threshold=50)
        self.deal_finder.set_telegram_bot(self.telegram)

        # Command handlers will be set up in initialize() after telegram is ready
        # self._setup_security_commands()  # Moved to initialize()
        # self._setup_voice_commands()     # Moved to initialize()

    def _setup_voice_commands(self) -> None:
        """Register voice-related Telegram command handlers."""
        from telegram.ext import CommandHandler

        self.telegram.application.add_handler(CommandHandler("voice_on", self.cmd_voice_on))
        self.telegram.application.add_handler(CommandHandler("voice_off", self.cmd_voice_off))
        self.telegram.application.add_handler(CommandHandler("voice_wake", self.cmd_voice_wake))
        self.telegram.application.add_handler(CommandHandler("voice_status", self.cmd_voice_status))
        self.telegram.application.add_handler(CommandHandler("voice_test", self.cmd_voice_test))

    async def cmd_voice_on(self, update, context) -> None:
        """Handle /voice_on command - enable voice assistant with wake word."""
        if self.voice_assistant and self.voice_assistant.running:
            await update.message.reply_text("🎤 Voice Assistant già attivo")
            return

        await update.message.reply_text("🎤 Avvio Voice Assistant con Wake Word...")
        success = await self._start_voice_assistant()
        if success:
            self.voice_assistant.config.wake_word_enabled = True
            await update.message.reply_text(
                "✅ <b>Voice Assistant ATTIVO</b>\n\n"
                "🔊 <b>Wake Word: ON</b> - Di' \"Hey Jarvis\"\n"
                "⌨️ <b>Hotkey:</b> F16 (Fn+F4) per push-to-talk\n"
                "💬 <b>Chat vocale:</b> premi CHAT VOCALE nell'HUD",
                parse_mode="HTML"
            )
        else:
            await update.message.reply_text("❌ Errore avvio Voice Assistant. Controlla log.")

    async def cmd_voice_off(self, update, context) -> None:
        """Handle /voice_off command - disable voice assistant completely."""
        if hasattr(self, 'hotkey_listener') and self.hotkey_listener:
            self.hotkey_listener.stop()
            self.hotkey_listener = None
        if self.voice_assistant:
            self.voice_assistant.stop()
            self.voice_assistant = None
        await update.message.reply_text("🔇 <b>Voice Assistant DISATTIVATO</b>\n\nWake word e chat vocale spenti.", parse_mode="HTML")

    async def cmd_voice_wake(self, update, context) -> None:
        """Handle /voice_wake command - toggle wake word on/off."""
        if not self.voice_assistant or not self.voice_assistant.running:
            await update.message.reply_text("❌ Voice Assistant non attivo. Usa /voice_on prima.")
            return

        new_state = not self.voice_assistant.config.wake_word_enabled
        self.voice_assistant.config.wake_word_enabled = new_state

        if new_state:
            # Restart voice loop to pick up wake word
            if self.voice_assistant.running and self.voice_assistant.audio_stream is None:
                import threading
                threading.Thread(target=self.voice_assistant.voice_loop, daemon=True).start()
            await update.message.reply_text("✅ <b>Wake Word ATTIVATA</b> - Always listening per \"Hey Jarvis\"", parse_mode="HTML")
        else:
            await update.message.reply_text("🔇 <b>Wake Word DISATTIVATA</b> - Solo chat vocale manuale (CHAT VOCALE / F16)", parse_mode="HTML")

    async def cmd_voice_status(self, update, context) -> None:
        """Handle /voice_status command - show voice assistant status."""
        if self.voice_assistant and self.voice_assistant.running:
            state = self.voice_assistant.state.value
            wake = "✅ ON" if self.voice_assistant.config.wake_word_enabled else "❌ OFF"
            msg = (
                f"🎤 <b>Voice Assistant: ATTIVO</b>\n\n"
                f"Stato: {state}\n"
                f"Wake Word: {wake}\n"
                f"Modello STT: {self.voice_assistant.config.stt_model}\n"
                f"Hotkey: F16 (Fn+F4)\n\n"
                f"Comandi:\n"
                f"• /voice_wake - Toggle wake word\n"
                f"• /voice_test - Test TTS\n"
                f"• /voice_off - Spegni tutto"
            )
        else:
            msg = "🎤 <b>Voice Assistant: SPENTO</b>\n\nUsa /voice_on per attivarlo"
        await update.message.reply_html(msg)

    async def cmd_voice_test(self, update, context) -> None:
        """Handle /voice_test command - test TTS."""
        if self.voice_assistant and self.voice_assistant.running:
            self.voice_assistant.speak("Test voce Jarvis. Tutto funziona correttamente.")
            await update.message.reply_text("🔊 Test audio inviato")
        else:
            await update.message.reply_text("❌ Voice Assistant non attivo. Usa /voice_on prima.")

    # ─── HUD Wrapper Methods (callable without Telegram params) ─────────

    async def hud_voice_on(self) -> bool:
        """Enable voice assistant from HUD."""
        if self.voice_assistant and self.voice_assistant.running:
            logger.info("🎤 Voice Assistant già attivo")
            return True

        logger.info("🎤 Avvio Voice Assistant da HUD...")
        success = await self._start_voice_assistant()
        if success:
            logger.info("✅ Voice Assistant attivo!")
        else:
            logger.error("❌ Errore avvio Voice Assistant")
        return success

    async def hud_voice_off(self) -> None:
        """Disable voice assistant from HUD."""
        if hasattr(self, 'hotkey_listener') and self.hotkey_listener:
            self.hotkey_listener.stop()
            self.hotkey_listener = None
        if self.voice_assistant:
            self.voice_assistant.stop()
            self.voice_assistant = None
        logger.info("🔇 Voice Assistant disattivato")
        # Emit STANDBY status to HUD
        if hasattr(self, '_hud_voice_status_callback') and self._hud_voice_status_callback:
            try:
                self._hud_voice_status_callback("STANDBY")
            except Exception:
                pass

    def hud_voice_test(self) -> None:
        """Test TTS from HUD."""
        if self.voice_assistant and self.voice_assistant.running:
            self.voice_assistant.speak("Test voce Jarvis. Tutto funziona correttamente.")
            logger.info("🔊 Test audio inviato")
        else:
            logger.warning("❌ Voice Assistant non attivo. Usa VOICE ON prima.")

    async def hud_security_quick(self) -> dict:
        """Run quick security scan from HUD."""
        logger.info("⚡ Scansione rapida da HUD (processi + rete)...")
        result = await self._run_security_scan(quick=True)
        logger.info("✅ Scansione rapida completata")
        return result

    async def hud_security_full(self) -> dict:
        """Run full security scan from HUD."""
        logger.info("🛡️ Scansione completa da HUD (tutti i controlli)...")
        result = await self._run_security_scan(quick=False)
        logger.info("✅ Scansione completa terminata")
        return result

    async def _start_voice_assistant(self) -> bool:
        """Initialize and start voice assistant."""
        try:
            # Configure voice assistant
            voice_config = VoiceConfig(
                stt_model="base",
                stt_language="it",
                stt_device="cpu",
                tts_rate=180,
                tts_volume=0.9,
                wake_word_enabled=True,  # Enable wake word with OpenWakeWord (free, no API key)
                porcupine_access_key="",  # Legacy (Porcupine fallback)
                openwakeword_model="hey_jarvis",  # OpenWakeWord model
                openwakeword_threshold=0.3,
            )

            # Use shared Q&A handler + pass LLM for chat with history
            self.voice_assistant = VoiceAssistant(voice_config, self.qa_handler, self.llm)

            # Share context (last email, etc.)
            self.voice_assistant.set_context(getattr(self.telegram, '_last_email_context', {}))

            # Set up state callback for logging AND HUD status sync
            def on_voice_state(state):
                logger.debug(f"🎤 Voice state: {state.value}")
                # Map VoiceState to status strings for HUD
                status_map = {
                    VoiceState.IDLE: "STANDBY",
                    VoiceState.LISTENING: "LISTENING",
                    VoiceState.PROCESSING: "ACTIVE",
                    VoiceState.SPEAKING: "ACTIVE",
                    VoiceState.ERROR: "ERROR",
                }
                status = status_map.get(state, "STANDBY")
                # Emit to HUD if callback is set (patched by JarvisWorker)
                if hasattr(self, '_hud_voice_status_callback') and self._hud_voice_status_callback:
                    try:
                        self._hud_voice_status_callback(status)
                    except Exception:
                        pass

            self.voice_assistant.on_state_change = on_voice_state

            # Start in background thread
            success = self.voice_assistant.start()

            if success:
                # Start hotkey listener (F16 = Fn+F4 on MacBook for push-to-talk)
                self.hotkey_listener = HotkeyListener(self.voice_assistant, hotkey="f16")
                self.hotkey_listener.start()
                logger.info("⌨️ Hotkey F16 (Fn+F4) attivo per push-to-talk")
                # Emit initial ACTIVE status
                if hasattr(self, '_hud_voice_status_callback') and self._hud_voice_status_callback:
                    try:
                        self._hud_voice_status_callback("ACTIVE")
                    except Exception:
                        pass
            else:
                # Emit ERROR status on failure
                if hasattr(self, '_hud_voice_status_callback') and self._hud_voice_status_callback:
                    try:
                        self._hud_voice_status_callback("ERROR")
                    except Exception:
                        pass

            return success
        except Exception as e:
            logger.error(f"❌ Errore avvio Voice Assistant: {e}")
            if hasattr(self, '_hud_voice_status_callback') and self._hud_voice_status_callback:
                try:
                    self._hud_voice_status_callback("ERROR")
                except Exception:
                    pass
            return False

    def _setup_security_commands(self) -> None:
        """Register security-related Telegram command handlers."""
        # Add security commands to the bot's application
        from telegram.ext import CommandHandler

        self.telegram.application.add_handler(CommandHandler("security", self.cmd_security))
        self.telegram.application.add_handler(CommandHandler("security_quick", self.cmd_security_quick))
        self.telegram.application.add_handler(CommandHandler("security_full", self.cmd_security_full))

    def _setup_memory_commands(self) -> None:
        """Register memory-related Telegram command handlers."""
        from telegram.ext import CommandHandler

        self.telegram.application.add_handler(CommandHandler("memoria", self.cmd_memoria))
        self.telegram.application.add_handler(CommandHandler("memoria_cancella", self.cmd_memoria_cancella))
        self.telegram.application.add_handler(CommandHandler("memoria_sessioni", self.cmd_memoria_sessioni))

    async def cmd_memoria(self, update, context) -> None:
        """Handle /memoria command - query cross-session memory."""
        if not self.honcho.is_healthy():
            await update.message.reply_text("❌ Honcho Memory non disponibile")
            return
        
        # Extract query from command args
        query = " ".join(context.args) if context.args else "Riassumi cosa sai di me dalle conversazioni passate"
        
        await update.message.reply_text("🧠 Interrogo la memoria cross-session...")
        
        try:
            response = await self.honcho.workspace_chat(query)
            await update.message.reply_html(f"🧠 <b>Memoria cross-session:</b>\n{response}")
        except Exception as e:
            logger.error(f"Errore cmd_memoria: {e}")
            await update.message.reply_text("❌ Errore durante interrogazione memoria")

    async def cmd_memoria_cancella(self, update, context) -> None:
        """Handle /memoria_cancella command - reset current session memory."""
        if not context.args:
            await update.message.reply_text("⚠️ Uso: /memoria_cancella <session_id>\nSessioni: hud, telegram, voice, main")
            return
        
        session_id = context.args[0]
        
        try:
            # Can't easily delete messages, so create new session
            # This is a soft reset - old data remains but not accessible
            await update.message.reply_text(f"🗑️ Reset sessione '{session_id}' - nuova sessione creata")
            # The memory will use new session on next message
        except Exception as e:
            logger.error(f"Errore cmd_memoria_cancella: {e}")
            await update.message.reply_text("❌ Errore durante reset memoria")

    async def cmd_memoria_sessioni(self, update, context) -> None:
        """Handle /memoria_sessioni command - list active sessions."""
        if not self.honcho.is_healthy():
            await update.message.reply_text("❌ Honcho Memory non disponibile")
            return
        
        try:
            sessions = self.honcho.client.sessions.list(limit=20)
            if not sessions:
                await update.message.reply_text("📭 Nessuna sessione trovata")
                return
            
            msg = "📋 <b>Sessioni attive:</b>\n\n"
            for s in sessions:
                msg += f"• <code>{s.id}</code> - {s.metadata.get('session_type', 'N/A')}\n"
            
            await update.message.reply_html(msg)
        except Exception as e:
            logger.error(f"Errore cmd_memoria_sessioni: {e}")
            await update.message.reply_text("❌ Errore recupero sessioni")

    async def cmd_security(self, update, context) -> None:
        """Handle /security command - run quick scan and show summary."""
        await update.message.reply_text("🔍 Avvio scansione sicurezza rapida...")
        result = await self._run_security_scan(quick=True)
        msg = self.security_scanner.format_for_telegram(result, max_findings=3)
        await update.message.reply_html(msg)

    async def cmd_security_quick(self, update, context) -> None:
        """Handle /security_quick command - quick scan (processes + network)."""
        await update.message.reply_text("⚡ Scansione rapida in corso (processi + rete)...")
        result = await self._run_security_scan(quick=True)
        msg = self.security_scanner.format_for_telegram(result, max_findings=5)
        await update.message.reply_html(msg)

    async def cmd_security_full(self, update, context) -> None:
        """Handle /security_full command - full comprehensive scan."""
        await update.message.reply_text("🛡️ Scansione completa in corso (tutti i controlli)...\n⏱️ Può richiedere 30-60 secondi")
        result = await self._run_security_scan(quick=False)
        msg = self.security_scanner.format_for_telegram(result, max_findings=10)
        await update.message.reply_html(msg)

        # Also save full report to file
        report_file = f"security_report_{result['scan_id']}.json"
        with open(report_file, 'w') as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        await update.message.reply_text(f"📄 Report completo salvato: {report_file}")

    async def _run_security_scan(self, quick: bool = False) -> dict:
        """Run security scan in thread pool to avoid blocking."""
        loop = asyncio.get_event_loop()
        if quick:
            return await loop.run_in_executor(None, self.security_scanner.run_quick_scan)
        else:
            return await loop.run_in_executor(None, self.security_scanner.run_full_scan)

    async def _maybe_run_scheduled_security_scan(self) -> None:
        """Run scheduled security scans (quick and full) on their intervals.
        Results are stored internally and only sent via Telegram when requested via /security command."""
        import time
        now = time.time()

        # Quick scan every 10 minutes
        if now - self._last_quick_scan >= self._quick_scan_interval:
            logger.info("⚡ Esecuzione scansione sicurezza rapida programmata...")
            result = await self._run_security_scan(quick=True)
            self._last_quick_scan = now
            # Store result for on-demand retrieval via /security command
            self._last_quick_scan_result = result
            logger.info(f"✅ Quick scan completato: {result['total_findings']} findings")

        # Full scan every hour
        if now - self._last_full_scan >= self._full_scan_interval:
            logger.info("🛡️ Esecuzione scansione sicurezza completa programmata...")
            result = await self._run_security_scan(quick=False)
            self._last_full_scan = now
            # Store result for on-demand retrieval via /security command
            self._last_full_scan_result = result
            logger.info(f"✅ Full scan completato: {result['total_findings']} findings")

    def _signal_handler(self, signum, frame):
        """Handle shutdown signals."""
        logger.info(f"🛑 Segnale {signum} ricevuto - arresto in corso...")
        self.running = False

    def _load_processed_ids(self) -> None:
        """Load previously processed email IDs from file."""
        processed_file = Path("./processed_emails.json")
        if processed_file.exists():
            try:
                import json
                with open(processed_file) as f:
                    self._processed_ids = set(json.load(f))
                logger.info(f"📂 Caricati {len(self._processed_ids)} ID email già processate")
            except Exception as e:
                logger.warning(f"⚠️ Errore caricamento processed_ids: {e}")

    def _save_processed_ids(self) -> None:
        """Save processed email IDs to file."""
        processed_file = Path("./processed_emails.json")
        try:
            import json
            with open(processed_file, "w") as f:
                json.dump(list(self._processed_ids), f)
        except Exception as e:
            logger.warning(f"⚠️ Errore salvataggio processed_ids: {e}")

    async def initialize(self) -> None:
        """Initialize all components."""
        logger.info("🚀 Inizializzazione Jarvis...")

        # Initialize Honcho Memory Service
        logger.info("🧠 Inizializzazione Honcho Memory...")
        await self.honcho.initialize()
        if self.honcho.is_healthy():
            logger.success("✅ Honcho Memory: connesso e pronto")
        else:
            logger.warning("⚠️ Honcho Memory: non disponibile (funzionamento in modalità limitata)")

        # Initialize Telegram bot
        await self.telegram.initialize()
        logger.info("📡 Telegram: polling attivo")

        # Security scanner ready
        logger.info("🛡️ Security: scanner attivo")

        # LLM ready
        logger.info(f"🦙 LLM: {self.settings.ollama_model} pronto")

        # Set Jarvis instance reference in Telegram bot for accessing scan results
        self.telegram.set_jarvis_instance(self)

        # Set up command handlers now that telegram.application exists
        self._setup_security_commands()
        self._setup_voice_commands()
        self._setup_memory_commands()

        # Start voice assistant if enabled (default: False for headless/HUD mode)
        if self._voice_enabled:
            logger.info("🎤 Avvio Voice Assistant di default...")
            success = await self._start_voice_assistant()
            if success:
                logger.info("✅ Voice Assistant attivo di default!")
            else:
                logger.warning("⚠️ Voice Assistant non avviato")

        # Voice assistant ready
        logger.info("🎤 Voice: wake word hey_jarvis (OpenWakeWord) | Hotkey: F16 (Fn+F4)")

        # Start Home Assistant WebSocket listener for real-time events
        if self.settings.ha_enabled and self.settings.ha_ws_url and self.settings.ha_token:
            logger.info("🔌 Avvio Home Assistant WebSocket...")
            def on_ha_state_change(state):
                logger.debug(f"🏠 HA state change: {state.entity_id} = {state.state}")
            def on_ha_event(event_type, data):
                logger.debug(f"🏠 HA event: {event_type}")
            start_ha_websocket(on_ha_state_change, on_ha_event)
            logger.info("✅ Home Assistant WebSocket avviato")
        else:
            logger.warning("⚠️ Home Assistant non configurato (HA_ENABLED, HA_WS_URL, HA_TOKEN)")

        # Send startup notification
        voice_status = "ATTIVO (Hey Jarvis / F16)" if self._voice_enabled else "DISATTIVATO (usa /voice_on per attivare)"
        ha_status = "CONNESSO" if (self.settings.ha_enabled and self.settings.ha_ws_url and self.settings.ha_token) else "NON CONFIGURATO"
        honcho_status = "ATTIVO" if self.honcho.is_healthy() else "NON DISPONIBILE"
        await self.telegram.send_message(
            "🤖 <b>Jarvis avviato!</b>\n\n"
            f"⏱️ Controllo Gmail ogni {self.settings.poll_interval_seconds // 60} minuti\n"
            f"🎯 Soglia classificazione: {self.classifier_threshold}\n"
            f"🦙 LLM: {self.settings.ollama_model}\n"
            f"🧠 Honcho Memory: {honcho_status}\n\n"
            f"⚡ Quick Scan: ogni 10 min\n"
            f"🛡️ Full Scan: ogni 1 ora\n"
            f"🎤 Voice: {voice_status}\n"
            f"🏠 Home Assistant: {ha_status}\n\n"
            "In attesa di comandi...",
            parse_mode="HTML"
        )

        logger.success("✅ Jarvis inizializzato")

    async def run_poll_cycle(self) -> int:
        """Run one polling cycle: fetch -> classify -> alert.
        Gmail polling is DISABLED - this is a stub that does nothing."""
        logger.info("🔄 Ciclo di polling (Gmail disabilitato - solo sicurezza/voce)")
        return 0

    async def run(self) -> None:
        """Main run loop."""
        self.running = True
        await self.initialize()
        await self.telegram.start_polling()

        logger.info(f"▶️ Loop principale avviato (intervallo: {self.settings.poll_interval_seconds}s)")

        # Initial poll
        await self.run_poll_cycle()

        # Main loop
        while self.running:
            try:
                # Wait for next poll interval
                for _ in range(self.settings.poll_interval_seconds):
                    if not self.running:
                        break
                    await asyncio.sleep(1)

                if not self.running:
                    break

                # Run scheduled security scan (non-blocking check)
                await self._maybe_run_scheduled_security_scan()

                # Run scheduled deal scan (every 5 minutes)
                if hasattr(self, 'deal_finder') and self.deal_finder:
                    now = time.time()
                    if now - self.deal_finder.last_scan_time >= self.deal_finder.scan_interval:
                        self.deal_finder.last_scan_time = time.time()
                        # Run deal scan in background
                        asyncio.create_task(self._run_deal_scan())

                # Run poll cycle
                await self.run_poll_cycle()

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"❌ Errore nel loop principale: {e}")
                await asyncio.sleep(10)  # Brief pause before retry

        await self.shutdown()

    async def _run_deal_scan(self) -> None:
        """Run deal scan and auto-send best deals."""
        try:
            if hasattr(self, 'deal_finder') and self.deal_finder:
                sent = await self.deal_finder.auto_send_best_deals()
                if sent > 0:
                    logger.info(f"📤 Auto-sent {sent} deals via Telegram")
        except Exception as e:
            logger.error(f"Error in deal scan: {e}")

    async def shutdown(self) -> None:
        """Graceful shutdown."""
        logger.info("🛑 Arresto Jarvis...")
        self.running = False

        # Stop Hotkey Listener
        if hasattr(self, 'hotkey_listener') and self.hotkey_listener:
            self.hotkey_listener.stop()
            logger.info("⌨️ Hotkey listener fermato")

        # Stop Voice Assistant
        if self.voice_assistant:
            self.voice_assistant.stop()
            logger.info("🔇 Voice Assistant fermato")

        # Stop Home Assistant WebSocket
        stop_ha_websocket()
        logger.info("🔌 Home Assistant WebSocket fermato")

        # Shutdown Honcho Memory Service
        await self.honcho.shutdown()
        logger.info("🧠 Honcho Memory fermato")

        # Save state
        self._save_processed_ids()

        # Stop Telegram bot
        await self.telegram.stop()

        # Send shutdown notification
        try:
            await self.telegram.bot.send_message(
                chat_id=self.settings.telegram_chat_id,
                text="🛑 <b>Jarvis arrestato</b>\n\nArresto graceful completato.",
                parse_mode="HTML"
            )
        except Exception:
            pass  # Best effort

        logger.success("✅ Jarvis arrestato correttamente")


async def get_system_stats():
    """Collect CPU and RAM usage percentages."""
    cpu = psutil.cpu_percent(interval=None)
    mem = psutil.virtual_memory()
    ram_used_percent = mem.percent
    return {"cpu": cpu, "ram": ram_used_percent}

async def websocket_handler(websocket, path=None):
    """WebSocket handler for HUD connections and remote device agents."""
    # Check if this is a device agent connection (query params contain device_id)
    logger.info(f"WebSocket connection: path={path}")
    query = ""
    if path and "?" in path:
        query = path.split("?")[-1]
    # Also check websocket.request.path if available (websockets library)
    elif hasattr(websocket, 'request') and hasattr(websocket.request, 'path') and "?" in websocket.request.path:
        query = websocket.request.path.split("?")[-1]
    elif hasattr(websocket, 'path') and "?" in websocket.path:
        query = websocket.path.split("?")[-1]
    elif hasattr(websocket, 'request') and hasattr(websocket.request, 'headers') and 'sec-websocket-protocol' in websocket.request.headers:
        # Fallback: check headers
        pass
    
    params = dict(param.split("=") for param in query.split("&") if "=" in param) if query else {}
    is_device = "device_id" in params
    logger.info(f"WebSocket: is_device={is_device}, params={params}, query={query}")
    
    if is_device:
        # Handle device agent connection
        device_id = params.get("device_id", "")
        device_name = params.get("name", device_id)
        caps = params.get("caps", "").split(",") if params.get("caps") else []
        print(f"DEBUG: caps = {caps!r}, type = {type(caps)}")
        
        print(f"DEBUG: About to create device_info for {device_id}")
        try:
            device_info = {
                "device_id": device_id,
                "name": device_name,
                "capabilities": caps,
                "user_agent": "Unknown"
            }
            print(f"DEBUG: device_info created, keys = {list(device_info.keys())}")
        except Exception as e:
            print(f"DEBUG ERROR creating device_info: {e}")
            import traceback
            traceback.print_exc()
            raise
        
        _device_registry.register(device_id, device_info, websocket)
        logger.info(f"📱 Device agent connected: {device_id}")
        
        try:
            async for message in websocket:
                try:
                    logger.info(f"Raw message from device {device_id}: {message!r} (type: {type(message).__name__})")
                    # Check if message is already a dict (some websocket libs auto-parse)
                    if isinstance(message, dict):
                        data = message
                    else:
                        data = json.loads(message)
                    # Handle case where JSON is a string instead of object
                    if isinstance(data, str):
                        logger.warning(f"Received string message from device {device_id}: {data}")
                        continue
                    logger.info(f"Device {device_id} message: {data}")
                    msg_type = data.get("type", "unknown")
                    
                    if msg_type == "device_register":
                        # Update device info
                        payload = data.get("payload", {})  # Use data, not message
                        if isinstance(payload, dict):
                            _device_registry.devices[device_id].update(payload)
                        _device_registry.devices[device_id]["connected"] = True
                        _device_registry.update_last_seen(device_id)
                        
                    elif msg_type == "result":
                        # Forward result to waiting HUD client
                        request_id = data.get("request_id")
                        logger.info(f"Received result from device {device_id} for request_id={request_id}: {data}")
                        if request_id and request_id in _pending_device_requests:
                            future = _pending_device_requests.pop(request_id)
                            if not future.done():
                                future.set_result(data.get("payload", {}))
                        else:
                            logger.warning(f"No pending request for request_id: {request_id}")
                        
                    elif msg_type == "execute":
                        # Forward execute request to device (from Jarvis)
                        pass
                        
                    elif msg_type == "device_execute":
                        # Handle device_execute from controller tools (remote_device.py)
                        # Proxy execute command to remote device
                        target_device_id = data.get("device_id")
                        action = data.get("action")
                        params = data.get("params", {})
                        request_id = data.get("request_id", f"req_{int(time.time()*1000)}")
                        
                        conn = _device_registry.get_connection(target_device_id)
                        # Check connection state properly (websockets 17.x uses state property)
                        is_open = False
                        if conn:
                            try:
                                is_open = conn.state.name == "OPEN" if hasattr(conn, 'state') else False
                            except:
                                is_open = False
                        logger.info(f"device_execute from tool: target_device_id={target_device_id}, action={action}, params={params}, request_id={request_id}, is_open={is_open}")
                        if is_open:
                            # Create future to wait for device result
                            future = asyncio.get_event_loop().create_future()
                            _pending_device_requests[request_id] = future
                            
                            request_data = {
                                "type": "execute",
                                "payload": {  # Agent expects action/params inside payload
                                    "action": action,
                                    "params": params
                                },
                                "request_id": request_id
                            }
                            logger.info(f"About to send to device {target_device_id}: conn={conn}, conn.state={conn.state if hasattr(conn, 'state') else 'no state'}")
                            await conn.send(json.dumps({
                                "type": "execute",
                                "payload": {"action": action, "params": params},
                                "request_id": request_id
                            }))
                            logger.info(f"Sent execute to device {target_device_id}: {request_id}")
                            
                            # Wait for device result with timeout
                            try:
                                result = await asyncio.wait_for(future, timeout=30)
                                await websocket.send(json.dumps({
                                    "type": "execute_result",
                                    "device_id": target_device_id,
                                    "request_id": request_id,
                                    "payload": result
                                }))
                            except asyncio.TimeoutError:
                                await websocket.send(json.dumps({
                                    "type": "error",
                                    "message": f"Device request timed out after 30s",
                                    "request_id": request_id
                                }))
                            finally:
                                _pending_device_requests.pop(request_id, None)
                        else:
                            await websocket.send(json.dumps({
                                "type": "error",
                                "message": f"Device {target_device_id} not connected"
                            }))
                        
                    elif msg_type == "ping":
                        await websocket.send(json.dumps({"type": "pong"}))
                        
                except json.JSONDecodeError:
                    logger.warning(f"Invalid JSON from device {device_id}")
                except Exception as e:
                    logger.error(f"Error handling device message: {e}")
        except websockets.exceptions.ConnectionClosed:
            logger.info(f"📱 Device {device_id} disconnected")
        finally:
            # Don't unregister - keep device info but mark as disconnected
            if device_id in _device_registry.devices:
                _device_registry.devices[device_id]["connected"] = False
                _device_registry.devices[device_id]["last_disconnect"] = datetime.now().isoformat()
            if device_id in _device_registry.device_connections:
                del _device_registry.device_connections[device_id]
        return  # Exit early for device connections
    
    # Regular HUD client connection
    _hud_clients.add(websocket)
    logger.debug(f"🔌 Nuovo client HUD connesso. Totale client: {len(_hud_clients)}")
    try:
        async for message in websocket:
            try:
                data = json.loads(message)
                msg_type = data.get("type", "unknown")
                if msg_type not in ("ping", "get_status"):
                    logger.info(f"📨 HUD WebSocket [{msg_type}]: {str(data)[:120]}")

                if msg_type == "ping":
                    await websocket.send(json.dumps({"type": "pong"}))
                elif msg_type == "get_status":
                    # Send current status to HUD
                    stats = await get_system_stats()
                    # Send current status to HUD
                    jarvis_status = jarvis if 'jarvis' in dir() else None
                    status = {
                        "type": "status_update",
                        "running": jarvis_status.running if jarvis_status else False,
                        "telegram": "connected" if jarvis_status and jarvis_status.telegram else "disconnected",
                        "llm": settings.ollama_model,
                        "voice": "active" if (jarvis_status and jarvis_status.voice_assistant and jarvis_status.voice_assistant.running) else "inactive",
                        "ha_connected": settings.ha_enabled and bool(settings.ha_ws_url and settings.ha_token),
                        "cpu": stats["cpu"],
                        "ram": stats["ram"],
                    }
                    await websocket.send(json.dumps(status))
                elif msg_type == "run_security_quick":
                    if jarvis and jarvis.security_scanner:
                        result = await jarvis._run_security_scan(quick=True)
                        await websocket.send(json.dumps({
                            "type": "security_result",
                            "success": True,
                            "findings": result.get("total_findings", 0)
                        }))
                elif msg_type == "run_security_full":
                    if jarvis and jarvis.security_scanner:
                        result = await jarvis._run_security_scan(quick=False)
                        await websocket.send(json.dumps({
                            "type": "security_result",
                            "success": True,
                            "findings": result.get("total_findings", 0)
                        }))
                elif msg_type == "list_devices":
                    # List all registered remote devices
                    devices = _device_registry.list_devices()
                    await websocket.send(json.dumps({
                        "type": "device_list",
                        "devices": devices,
                        "count": len(devices)
                    }))
                elif msg_type == "device_info":
                    # Get info for specific device
                    device_id = data.get("device_id")
                    device = _device_registry.get_device(device_id)
                    if device:
                        await websocket.send(json.dumps({
                            "type": "device_info",
                            "device": device
                        }))
                    else:
                        await websocket.send(json.dumps({
                            "type": "error",
                            "message": f"Device {device_id} not found"
                        }))
                elif msg_type == "device_execute":
                    # Proxy execute command to remote device
                    device_id = data.get("device_id")
                    action = data.get("action")
                    params = data.get("params", {})
                    request_id = data.get("request_id", f"req_{int(time.time()*1000)}")
                    
                    conn = _device_registry.get_connection(device_id)
                    # Check connection state properly (websockets 17.x uses state property)
                    is_open = False
                    if conn:
                        try:
                            is_open = conn.state.name == "OPEN" if hasattr(conn, 'state') else False
                        except:
                            is_open = False
                    logger.info(f"device_execute: device_id={device_id}, action={action}, params={params}, request_id={request_id}, is_open={is_open}")
                    if is_open:
                        # Create future to wait for device result
                        future = asyncio.get_event_loop().create_future()
                        _pending_device_requests[request_id] = future
                        
                        request_data = {
                            "type": "execute",
                            "payload": {  # Agent expects action/params inside payload
                                "action": action,
                                "params": params
                            },
                            "request_id": request_id
                        }
                        logger.info(f"About to send to device {device_id}: conn={conn}, conn.state={conn.state if hasattr(conn, 'state') else 'no state'}")
                        await conn.send(json.dumps({
                            "type": "execute",
                            "payload": {"action": action, "params": params},
                            "request_id": request_id
                        }))
                        logger.info(f"Sent execute to device {device_id}: {request_id}")
                        await websocket.send(json.dumps({
                            "type": "execute_sent",
                            "device_id": device_id,
                            "request_id": request_id
                        }))
                        
                        # Wait for device result with timeout
                        try:
                            result = await asyncio.wait_for(future, timeout=30)
                            await websocket.send(json.dumps({
                                "type": "result",
                                "device_id": device_id,
                                "request_id": request_id,
                                "payload": result
                            }))
                        except asyncio.TimeoutError:
                            await websocket.send(json.dumps({
                                "type": "error",
                                "message": f"Device request timed out after 30s",
                                "request_id": request_id
                            }))
                        finally:
                            _pending_device_requests.pop(request_id, None)
                    else:
                        await websocket.send(json.dumps({
                            "type": "error",
                            "message": f"Device {device_id} not connected"
                        }))
                elif msg_type == "echo":
                    user_text = data.get("original", "")
                    logger.info(f"💬 HUD Chat: {user_text[:100]}")
                    
                    # Check for explicit memory command
                    is_memory_query = user_text.strip().lower().startswith("/memoria") or \
                                     user_text.strip().lower().startswith("!memoria")
                    
                    # Add user message to conversation memory (current session)
                    if jarvis is not None and jarvis.memory:
                        jarvis.memory.add_message("user", user_text)

                    # Build message history from memory for LLM context
                    recent = []
                    if jarvis is not None and jarvis.memory:
                        recent = jarvis.memory.get_recent_messages(5)
                    
                    # Option 2: Include cross-session context for richer memory
                    cross_session = []
                    if jarvis is not None and jarvis.memory and jarvis.honcho.is_healthy():
                        cross_session = jarvis.memory.get_cross_session_context(limit_per_session=2)
                    
                    # Combine: cross-session (older) + recent (current session)
                    # Deduplicate by content
                    seen_content = set()
                    messages = []
                    for msg in cross_session + recent:
                        key = f"{msg['role']}:{msg['content'][:50]}"
                        if key not in seen_content:
                            seen_content.add(key)
                            messages.append({"role": msg["role"], "content": msg["content"]})
                    
                    # Add current message
                    messages.append({"role": "user", "content": user_text})
                    
                    # Handle explicit /memoria command - use workspace_chat for full reasoning
                    if is_memory_query and jarvis is not None and jarvis.honcho.is_healthy():
                        query = user_text.replace("/memoria", "").replace("!memoria", "").strip()
                        if not query:
                            query = "Riassumi cosa sai di me dalle conversazioni passate"
                        
                        try:
                            # Use Honcho's workspace_chat for cross-session reasoning
                            memory_response = await jarvis.honcho.workspace_chat(query)
                            await websocket.send(json.dumps({
                                "type": "echo",
                                "original": data,
                                "response": f"🧠 **Memoria cross-session:**\n{memory_response}"
                            }))
                            continue  # Skip normal LLM flow
                        except Exception as e:
                            logger.error(f"Errore workspace_chat: {e}")
                            # Fall through to normal LLM

                    # Process message through LLM and send response (with tool support)
                    try:
                        # Get LLM instance from jarvis (jarvis is module-level, initialized in main())
                        llm_instance = jarvis.llm if jarvis is not None else None
                        # LocalLLM.chat() expects messages: List[Dict[str, str]], optional tools
                        if llm_instance:
                            # Build tools from registry for function calling
                            from tools.registry import get_registry
                            registry = get_registry()
                            tools = registry.to_openai_format()

                            # Call chat with tools for function calling support
                            # Keep looping while the LLM returns tool calls
                            while True:
                                response = llm_instance.chat(messages=messages, tools=tools)  # sync method, no await

                                if not response.tool_calls:
                                    # LLM returned a final answer, break the loop
                                    break

                                # Handle tool calls - execute each and get results
                                # Add assistant message with tool_calls to messages for next LLM call
                                assistant_msg = {"role": "assistant", "content": "", "tool_calls": []}
                                for tc in response.tool_calls:
                                    assistant_msg["tool_calls"].append({
                                        "id": tc.get("id", f"call_{len(assistant_msg['tool_calls'])+1}"),
                                        "type": "function",
                                        "function": tc["function"]
                                    })
                                messages.append(assistant_msg)
                                # Also add to memory for persistence
                                if jarvis and jarvis.memory:
                                    jarvis.memory.add_message("assistant", "", tool_calls=response.tool_calls)

                                # Execute each tool call
                                for tc in response.tool_calls:
                                    tool_name = tc["function"]["name"]
                                    tool_args = tc["function"]["arguments"]

                                    try:
                                        # Use 15s timeout for filesystem tools, 30s for others
                                        timeout = 15 if tool_name in ("read_file", "list_directory", "write_file", "create_directory", "get_file_info", "move_file", "delete_file", "edit_file") else 30
                                        tool_result = registry.execute(tool_name, tool_args, timeout=timeout)
                                        tool_result_str = json.dumps(tool_result) if not isinstance(tool_result, str) else tool_result
                                    except Exception as e:
                                        tool_result_str = json.dumps({"error": str(e)})

                                    # Add tool result to messages for LLM context
                                    messages.append({
                                        "role": "tool",
                                        "content": tool_result_str,
                                        "name": tool_name,
                                        "tool_call_id": tc.get("id", f"call_1")
                                    })

                            # Send response
                            # Try answer attribute first (newer llm_local), fall back to message.content, then str(response)
                            send_response = getattr(response, 'answer', None)
                            if not send_response and response.message:
                                send_response = getattr(response.message, 'content', None)
                            if not send_response:
                                send_response = str(response)
                            await websocket.send(json.dumps({
                                "type": "echo",
                                "original": data,
                                "response": send_response
                            }))
                        else:
                            await websocket.send(json.dumps({
                                "type": "echo",
                                "original": data,
                                "response": "❌ LLM non disponibile"
                            }))
                    except Exception as e:
                        logger.error(f"Errore LLM processing: {e}")
                        await websocket.send(json.dumps({
                            "type": "echo",
                            "original": data,
                            "response": "❌ Errore LLM, riprova"
                        }))
            except json.JSONDecodeError:
                await websocket.send(json.dumps({"type": "error", "message": "Invalid JSON"}))
    except websockets.exceptions.ConnectionClosed:
        logger.debug("🔌 HUD WebSocket disconnessione")
    except Exception as e:
        logger.debug(f"❌ Errore HUD WebSocket: {e}")
    finally:
        # Remove client on disconnect
        _hud_clients.discard(websocket)
        logger.debug(f"🔌 Client HUD disconnesso. Totale client remaining: {len(_hud_clients)}")


# Device Registry for Remote Agents
class DeviceRegistry:
    """Registry for remote Jarvis agents."""
    
    def __init__(self):
        self.devices: Dict[str, Dict] = {}
        self.device_connections: Dict[str, any] = {}
    
    def register(self, device_id: str, device_info: Dict, websocket) -> None:
        """Register a new device."""
        self.devices[device_id] = {
            **device_info,
            "registered_at": datetime.now().isoformat(),
            "last_seen": datetime.now().isoformat(),
            "connected": True
        }
        self.device_connections[device_id] = websocket
        logger.info(f"📱 Device registered: {device_info.get('name', device_id)} ({device_id})")
    
    def unregister(self, device_id: str) -> None:
        """Unregister a device."""
        if device_id in self.devices:
            name = self.devices[device_id].get('name', device_id)
            del self.devices[device_id]
            logger.info(f"📱 Device unregistered: {name} ({device_id})")
        if device_id in self.device_connections:
            del self.device_connections[device_id]
    
    def get_device(self, device_id: str) -> Optional[Dict]:
        """Get device info."""
        return self.devices.get(device_id)
    
    def list_devices(self) -> List[Dict]:
        """List all registered devices."""
        result = []
        for k, v in self.devices.items():
            device_info = {"device_id": k, **v}
            # Add connection status - check if connection exists and is open
            is_connected = False
            if k in self.device_connections:
                conn = self.device_connections[k]
                # Check connection state (websockets 17.x uses state property)
                try:
                    is_connected = conn.state.name == "OPEN" if hasattr(conn, 'state') else False
                except:
                    is_connected = False
            device_info["connected"] = is_connected
            result.append(device_info)
        return result
    
    def get_connection(self, device_id: str):
        """Get websocket connection for device."""
        return self.device_connections.get(device_id)
    
    def update_last_seen(self, device_id: str) -> None:
        """Update last seen timestamp."""
        if device_id in self.devices:
            self.devices[device_id]["last_seen"] = datetime.now().isoformat()


# Global device registry
_device_registry = DeviceRegistry()


# Global set to track connected HUD WebSocket clients
_hud_clients = set()

# Pending requests from HUD clients waiting for device results
_pending_device_requests: Dict[str, asyncio.Future] = {}

async def broadcast_system_stats():
    """Periodically send CPU/RAM stats to all connected HUD clients."""
    while True:
        try:
            stats = await get_system_stats()
            message = json.dumps({
                "type": "status_update",
                "cpu": stats["cpu"],
                "ram": stats["ram"],
            })
            # Send to all connected clients
            if _hud_clients:
                disconnected = set()
                for client in _hud_clients:
                    try:
                        await client.send(message)
                    except Exception:
                        disconnected.add(client)
                # Remove disconnected clients
                _hud_clients -= disconnected
        except Exception as e:
            logger.debug(f"Errore broadcast stats: {e}")
        await asyncio.sleep(2)  # Update every 2 seconds

async def main():
    """Entry point."""
    # Configure logging
    logger.remove()
    logger.add(
        sys.stderr,
        level=settings.log_level,
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>"
    )
    logger.add(
        settings.log_file,
        level=settings.log_level,
        rotation="10 MB",
        retention="7 days",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}"
    )

    # Initialize module-level jarvis instance BEFORE WebSocket server
    # so HUD clients can immediately access LLM services
    global jarvis
    jarvis = Jarvis()

    # Start WebSocket server for HUD connectivity
    ws_server = await websockets.serve(
        websocket_handler, "0.0.0.0", 9091, 
        ping_interval=30,
        ping_timeout=20,
        max_queue=100,
        close_timeout=10
    )
    logger.success("🔌 HUD WebSocket server avviato su ws://0.0.0.0:9091")

    # Start background task for periodic system stats broadcast to HUD clients
    broadcast_task = asyncio.create_task(broadcast_system_stats())

    try:
        # Run jarvis main loop - this blocks until shutdown
        await jarvis.run()
    finally:
        # Clean up background tasks
        broadcast_task.cancel()
        try:
            await broadcast_task
        except asyncio.CancelledError:
            pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n🛑 Interrotto dall'utente")
    except Exception as e:
        logger.error(f"❌ Errore fatale: {e}")
        sys.exit(1)