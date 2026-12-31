# Jarvis Telegram Bot
# Handles sending messages and receiving commands via polling

import asyncio
import json
from typing import Optional, Callable, Dict, Any, List
from datetime import datetime
from pathlib import Path

from telegram import Update, Bot
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.error import TelegramError

from loguru import logger
from config import get_settings
from deal_finder import get_deal_finder


class TelegramBot:
    """Telegram bot with polling for commands and Q&A."""

    def __init__(self):
        self.settings = get_settings()
        self.bot: Optional[Bot] = None
        self.application: Optional[Application] = None
        self.message_handler: Optional[Callable] = None
        self._last_email_context: Optional[Dict[str, Any]] = None

        # Chat sessions per user
        self._chat_sessions: Dict[int, List[Dict]] = {}  # chat_id -> history

        # Reference to Jarvis instance for accessing scan results
        self._jarvis_instance = None

    def set_jarvis_instance(self, jarvis_instance):
        """Set reference to Jarvis instance for accessing scan results."""
        self._jarvis_instance = jarvis_instance

    async def initialize(self) -> None:
        """Initialize the bot and application."""
        self.bot = Bot(token=self.settings.telegram_bot_token)
        self.application = Application.builder().token(self.settings.telegram_bot_token).build()

        # Register handlers
        self.application.add_handler(CommandHandler("start", self.cmd_start))
        self.application.add_handler(CommandHandler("help", self.cmd_help))
        self.application.add_handler(CommandHandler("status", self.cmd_status))
        self.application.add_handler(CommandHandler("latest", self.cmd_latest))
        self.application.add_handler(CommandHandler("chat", self.cmd_chat))
        self.application.add_handler(CommandHandler("chat_clear", self.cmd_chat_clear))
        self.application.add_handler(CommandHandler("chat_end", self.cmd_chat_end))
        # Deal finder commands
        self.application.add_handler(CommandHandler("deals", self.cmd_deals))
        self.application.add_handler(CommandHandler("deals_scan", self.cmd_deals_scan))
        self.application.add_handler(CommandHandler("deals_config", self.cmd_deals_config))
        self.application.add_handler(CommandHandler("deals_threshold", self.cmd_deals_threshold))
        self.application.add_handler(CommandHandler("deals_auto", self.cmd_deals_auto))
        # Deal finder window mapping commands
        self.application.add_handler(CommandHandler("deals_windows", self.cmd_deals_windows))
        self.application.add_handler(CommandHandler("deals_map", self.cmd_deals_map))
        self.application.add_handler(CommandHandler("deals_unmap", self.cmd_deals_unmap))
        # Security commands
        self.application.add_handler(CommandHandler("security", self.cmd_security))
        self.application.add_handler(CommandHandler("security_quick", self.cmd_security_quick))
        self.application.add_handler(CommandHandler("security_full", self.cmd_security_full))
        # Remote device commands
        self.application.add_handler(CommandHandler("remote_device_list", self.cmd_remote_device_list))
        self.application.add_handler(CommandHandler("remote_device_discover", self.cmd_remote_device_discover))
        self.application.add_handler(CommandHandler("remote_shell", self.cmd_remote_shell))
        self.application.add_handler(CommandHandler("remote_notify", self.cmd_remote_notify))
        self.application.add_handler(CommandHandler("remote_sysinfo", self.cmd_remote_sysinfo))
        self.application.add_handler(CommandHandler("remote_fs_read", self.cmd_remote_fs_read))
        self.application.add_handler(CommandHandler("remote_fs_write", self.cmd_remote_fs_write))
        self.application.add_handler(CommandHandler("remote_fs_list", self.cmd_remote_fs_list))
        self.application.add_handler(CommandHandler("remote_screenshot", self.cmd_remote_screenshot))
        self.application.add_handler(CommandHandler("remote_adb", self.cmd_remote_adb))
        self.application.add_handler(CommandHandler("remote_kdeconnect", self.cmd_remote_kdeconnect))
        self.application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_message))

        logger.success("✅ Telegram Bot inizializzato")

    async def start_polling(self) -> None:
        """Start polling for updates."""
        if not self.application:
            await self.initialize()

        logger.info("🤖 Avvio polling Telegram...")
        await self.application.initialize()
        await self.application.start()
        await self.application.updater.start_polling(
            drop_pending_updates=True,
            allowed_updates=Update.ALL_TYPES
        )
        logger.success("✅ Polling attivo - Bot in ascolto")

    async def stop(self) -> None:
        """Stop the bot."""
        if self.application:
            await self.application.updater.stop()
            await self.application.stop()
            await self.application.shutdown()
        logger.info("🛑 Telegram Bot fermato")

    def set_message_handler(self, handler: Callable[[str, Dict[str, Any]], str]) -> None:
        """Set custom handler for user messages (for Q&A)."""
        self.message_handler = handler

    def set_email_context(self, email: Dict[str, Any]) -> None:
        """Store the latest email for Q&A context."""
        self._last_email_context = email

    # ===== Command Handlers =====

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle /start command."""
        welcome = (
            "🤖 <b>Jarvis attivo!</b>\n\n"
            "Monitoro la tua Gmail per proposte di collaborazione YouTube "
            "e te le inoltro qui.\n\n"
            "<b>Comandi:</b>\n"
            "• /help - Mostra questo messaggio\n"
            "• /status - Stato del sistema\n"
            "• /latest - Ultima email collaborazione\n"
            "• /chat - <b>Nuova chat AI con function calling</b> 🤖\n"
            "• /chat_clear - Cancella storia chat\n"
            "• /chat_end - Chiudi sessione chat\n"
            "• /voice_on - Attiva Voice Assistant (wake word + hotkey)\n"
            "• /voice_off - Disattiva Voice Assistant\n"
            "• /voice_status - Stato Voice Assistant\n"
            '• /voice_test - Test TTS ("Test voce Jarvis...")\n'
            "• /security - Scan sicurezza rapido + summary\n"
            "• /security_quick - Scan rapido (processi + rete)\n"
            "• /security_full - Scan completo (tutti i controlli, salva JSON)\n\n"
            "Puoi anche farmi domande sull'ultima proposta ricevuta, es:\n"
            "<i>\"Chi ha mandato l'email?\"</i>\n"
            "<i>\"Qual è il budget proposto?\"</i>\n"
            "<i>\"Riassumi la proposta\"</i>"
        )
        await update.message.reply_html(welcome)

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle /help command."""
        await self.cmd_start(update, context)

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle /status command."""
        status = (
            "📊 <b>Stato Jarvis</b>\n\n"
            f"✅ Gmail: Connessa\n"
            f"✅ Telegram: Attivo\n"
            f"✅ Ollama: {self.settings.ollama_model} su {self.settings.ollama_host}\n"
            f"⏱️ Polling: Ogni {self.settings.poll_interval_seconds // 60} min\n"
            f"📧 Ultimo controllo: {datetime.now().strftime('%H:%M:%S')}"
        )
        if self._last_email_context:
            status += f"\n📨 Ultima email: {self._last_email_context.get('subject', 'N/A')[:50]}"
        await update.message.reply_html(status)

    async def cmd_latest(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle /latest command - resend last collaboration email."""
        if not self._last_email_context:
            await update.message.reply_text("📭 Nessuna email collaborazione recente.")
            return

        await self._send_email_to_chat(update.message.chat_id, self._last_email_context)

    async def cmd_chat(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle /chat command - start AI chat session with function calling."""
        chat_id = update.message.chat_id

        # Initialize chat session
        self._chat_sessions[chat_id] = [
            {"role": "system", "content": "Sei Jarvis, un assistente AI avanzato. Rispondi in italiano, in modo conciso e utile. Tono professionale ma amichevole. Usa gli strumenti disponibili quando necessario."}
        ]

        # Add email context if available
        if self._last_email_context and self._last_email_context.get("subject"):
            email_prompt = f"""Contesto email corrente:
- Mittente: {self._last_email_context.get('from', 'Sconosciuto')}
- Oggetto: {self._last_email_context.get('subject', 'Senza oggetto')}
- Anteprima: {self._last_email_context.get('snippet', '')}
"""
            self._chat_sessions[chat_id].append({"role": "system", "content": email_prompt})

        welcome = (
            "💬 <b>CHAT AI ATTIVA</b>\n\n"
            "Ora puoi chattare con Jarvis usando function calling!\n\n"
            "<b>Esempi:</b>\n"
            "• <i>\"Che ore sono?\"</i> → get_current_time\n"
            "• <i>\"Come va il sistema?\"</i> → get_system_stats\n"
            "• <i>\"Leggi config.py\"</i> → read_file\n"
            "• <i>\"Elenca file in jarvis\"</i> → list_directory\n"
            "• <i>\"Crea file test.txt con: Hello\"</i> → write_file\n"
            "• <i>\"Modifica test.txt: Hello→Ciao\"</i> → edit_file\n"
            "• <i>\"Elimina test.txt\"</i> → delete_file (richiede conferma)\n\n"
            "<b>Comandi chat:</b>\n"
            "• <code>/chat_clear</code> - Cancella storia\n"
            "• <code>/chat_end</code> - Chiudi sessione\n\n"
            "Scrivi un messaggio per iniziare! 🤖"
        )

        await update.message.reply_html(welcome)

    async def cmd_chat_clear(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Clear chat history."""
        chat_id = update.message.chat_id
        if chat_id in self._chat_sessions:
            # Keep only system prompt
            self._chat_sessions[chat_id] = [self._chat_sessions[chat_id][0]]
            await update.message.reply_text("🗑️ Storia chat cancellata. Continua pure!")
        else:
            await update.message.reply_text("ℹ️ Nessuna sessione chat attiva. Usa /chat per iniziare.")

    async def cmd_chat_end(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """End chat session."""
        chat_id = update.message.chat_id
        if chat_id in self._chat_sessions:
            del self._chat_sessions[chat_id]
            await update.message.reply_text("👋 Sessione chat terminata. Usa /chat per ricominciare.")
        else:
            await update.message.reply_text("ℹ️ Nessuna sessione chat attiva.")

    # ===== Deal Finder Commands =====

    async def cmd_deals(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Scan for deals and send best ones."""
        await update.message.reply_text("🔍 Scansione offerte in corso...")
        try:
            from deal_finder import get_deal_alerts
            alerts = get_deal_alerts()
            if alerts:
                for alert in alerts:
                    await update.message.reply_html(alert)
            else:
                await update.message.reply_text("📭 Nessuna offerta trovata al momento.")
        except Exception as e:
            logger.error(f"Error scanning deals: {e}")
            await update.message.reply_text("❌ Errore durante la scansione.")

    async def cmd_deals_scan(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Force a deal scan and show results."""
        await update.message.reply_text("🔍 Scansione forzata in corso...")
        try:
            from deal_finder import scan_deals_now
            deals = scan_deals_now()
            if deals:
                msg = f"🔍 <b>Scan completato</b>\n\nTrovate {len(deals)} offerte:\n\n"
                for i, deal in enumerate(deals[:10], 1):
                    msg += f"{i}. <b>{deal['product']}</b> - {deal['discount_pct']}% OFF\n"
                    msg += f"   💰 {deal['discounted_price']:.2f}€ ({deal['discount_pct']}% OFF)\n"
                    msg += f"   🔗 <a href=\"{deal['url']}\">Link</a>\n"
                    msg += f"   📢 {deal['channel']}\n\n"
                await update.message.reply_html(msg)
            else:
                await update.message.reply_text("📭 Nessuna offerta trovata.")
        except Exception as e:
            logger.error(f"Error scanning deals: {e}")
            await update.message.reply_text("❌ Errore durante la scansione.")

    async def cmd_deals_config(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show current deal finder configuration."""
        try:
            from deal_finder import get_deal_finder
            finder = get_deal_finder()
            config_msg = (
                f"⚙️ <b>Configurazione Deal Finder</b>\n\n"
                f"📊 <b>Soglia minimo sconto:</b> {get_deal_finder().min_discount_pct}%\n"
                f"💰 <b>Prezzo massimo:</b> {get_deal_finder().max_price}€\n"
                f"🚀 <b>Auto-invio soglia:</b> {get_deal_finder().auto_send_threshold}%\n"
                f"🤖 <b>Auto-invio:</b> {'✅ Attivo' if get_deal_finder().auto_send_enabled else '❌ Disattivo'}\n"
                f"📁 <b>Categorie attive:</b> {', '.join(get_deal_finder().enabled_categories) if get_deal_finder().enabled_categories else 'Tutte'}\n"
                f"⏱️ <b>Intervallo scan:</b> {get_deal_finder().scan_interval//60} min\n"
                f"📺 <b>Canali monitorati:</b> {len(get_deal_finder().channel_cache)} trovati"
            )
            await update.message.reply_html(config_msg)
        except Exception as e:
            logger.error(f"Error getting config: {e}")
            await update.message.reply_text("❌ Errore lettura configurazione.")

    async def cmd_deals_threshold(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Set minimum discount threshold."""
        if not context.args:
            await update.message.reply_text(
                "📊 <b>Soglia sconto minima</b>\n\n"
                "Uso: <code>/deals_threshold <percentuale></code>\n"
                "Esempio: <code>/deals_threshold 30</code> (solo offerte >30%)\n\n"
                f"Attuale: {get_deal_finder().min_discount_pct}%",
                parse_mode="HTML"
            )
            return
        try:
            threshold = int(context.args[0])
            if threshold < 5 or threshold > 90:
                await update.message.reply_text("❌ Percentuale deve essere tra 5 e 90")
                return
            finder = get_deal_finder()
            finder.min_discount_pct = threshold
            await update.message.reply_text(f"✅ Soglia minima aggiornata: {threshold}%")
        except ValueError:
            await update.message.reply_text("❌ Inserisci un numero valido")

    async def cmd_deals_auto(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Toggle auto-send of best deals."""
        finder = get_deal_finder()
        if not context.args:
            status = "✅ ATTIVO" if finder.auto_send_enabled else "❌ DISATTIVO"
            await update.message.reply_html(
                f"🤖 <b>Auto-invio offerte</b>\n\n"
                f"Stato: {status}\n"
                f"Soglia auto-invio: {finder.auto_send_threshold}%\n\n"
                "Uso: <code>/deals_auto on</code> o <code>/deals_auto off</code>\n"
                "Oppure: <code>/deals_auto 50</code> (cambia soglia al 50%)"
            )
            return

        arg = context.args[0].lower()
        if arg in ['on', 'true', 'yes', '1']:
            finder.auto_send_enabled = True
            await update.message.reply_text("✅ Auto-invio ATTIVATO")
        elif arg in ['off', 'false', 'no', '0']:
            finder.auto_send_enabled = False
            await update.message.reply_text("❌ Auto-invio DISATTIVATO")
        else:
            try:
                threshold = int(arg)
                if 10 <= threshold <= 90:
                    get_deal_finder().auto_send_threshold = threshold
                    await update.message.reply_text(f"✅ Soglia auto-invio aggiornata: {threshold}%")
                else:
                    await update.message.reply_text("❌ Soglia deve essere tra 10 e 90")
            except ValueError:
                await update.message.reply_text("❌ Usa: on, off, o una percentuale (es. 50)")

    # ===== Deal Finder Window Mapping Commands =====

    async def cmd_deals_map(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Map a window index to a channel name."""
        if not context.args or len(context.args) < 2:
            await update.message.reply_text(
                "📋 <b>Mapping finestra → canale</b>\n\n"
                "Uso: <code>/deals_map <indice_finestra> <nome_canale></code>\n\n"
                "Esempi:\n"
                "<code>/deals_map 1 \"morethanhardware - offerte pc\"</code>\n"
                "<code>/deals_map 2 \"hardware&offerte by saddytech\"</code>\n\n"
                "Per vedere le finestre disponibili usa <code>/deals_windows</code>",
                parse_mode="HTML"
            )
            return

        try:
            window_idx = int(context.args[0])
            channel_name = " ".join(context.args[1:])

            finder = get_deal_finder()
            finder.set_window_channel(window_idx, channel_name)

            await update.message.reply_html(
                f"✅ <b>Mapping creato</b>\n\n"
                f"Finestra <code>{window_idx}</code> → <b>{channel_name}</b>\n\n"
                f"Il Deal Finder ora scannerà questa finestra per il canale <b>{channel_name}</b>."
            )
        except ValueError:
            await update.message.reply_text("❌ Indice finestra deve essere un numero.")
        except Exception as e:
            logger.error(f"Error mapping window: {e}")
            await update.message.reply_text("❌ Errore durante il mapping.")

    async def cmd_deals_unmap(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Remove a window-to-channel mapping."""
        if not context.args:
            await update.message.reply_text(
                "📋 <b>Rimuovi mapping</b>\n\n"
                "Uso: <code>/deals_unmap <indice_finestra></code>\n\n"
                "Esempio: <code>/deals_unmap 1</code>",
                parse_mode="HTML"
            )
            return

        try:
            window_idx = int(context.args[0])
            finder = get_deal_finder()
            finder.remove_window_channel(window_idx)
            await update.message.reply_text(f"✅ Mapping per finestra <code>{context.args[0]}</code> rimosso.", parse_mode="HTML")
        except ValueError:
            await update.message.reply_text("❌ Indice finestra deve essere un numero.")
        except Exception as e:
            logger.error(f"Error removing mapping: {e}")
            await update.message.reply_text("❌ Errore durante la rimozione.")

    async def cmd_deals_windows(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """List all available Telegram windows with their mappings."""
        from screen_reader import find_telegram_windows
        from deal_finder import get_deal_finder

        windows = find_telegram_windows()
        finder = get_deal_finder()

        if not windows:
            await update.message.reply_text("📭 Nessuna finestra Telegram trovata.")
            return

        msg = "🖥️ <b>Finestre Telegram disponibili:</b>\n\n"

        for i, w in enumerate(windows):
            mapped = ""
            if i in get_deal_finder().window_to_channel:
                mapped = f" → <b>{finder.window_to_channel[i]}</b> ✅"
            msg += f"<code>{i}</code> | {w['title']} ({w['source']}){mapped}\n"

        msg += "\n📋 <b>Comandi:</b>\n"
        msg += "• <code>/deals_map <indice> \"nome canale\"</code> - Mappa finestra a canale\n"
        msg += "• <code>/deals_unmap <indice></code> - Rimuovi mapping\n"
        msg += "• <code>/deals_scan</code> - Scansiona tutte le finestre mappate"

        await update.message.reply_html(msg)

    # ===== Aggregator Commands =====

    async def cmd_agg_add(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Add a source channel to the aggregator."""
        if not context.args:
            await update.message.reply_html(
                "➕ <b>Aggiungi canale sorgente</b>\n\n"
                "Uso: <code>/agg_add @canale_username</code>\n\n"
                "Esempio: <code>/agg_add @morethanhardware_offerte</code>\n\n"
                "Il bot deve essere admin nel canale sorgente per leggere i messaggi."
            )
            return

        channel = context.args[0]
        if not channel.startswith('@'):
            await update.message.reply_text("❌ Il canale deve iniziare con @ (es. @canale_offerte)")
            return

        # Initialize aggregator config if not exists
        if not hasattr(self, 'aggregator_enabled'):
            self.aggregator_enabled = False
            self.source_channels = []
            self.aggregator_channel = "@JarvisOfferteAggregator"  # Default

        if channel in self.source_channels:
            await update.message.reply_text(f"ℹ️ Il canale {channel} è già nella lista sorgenti.")
            return

        self.source_channels.append(channel)
        await update.message.reply_html(
            f"✅ <b>Canale aggiunto</b>\n\n"
            f"📥 Sorgente: <code>{channel}</code>\n\n"
            f"Totale canali sorgente: {len(self.source_channels)}"
        )

    async def cmd_agg_remove(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Remove a source channel from the aggregator."""
        if not context.args:
            await update.message.reply_html(
                "➖ <b>Rimuovi canale sorgente</b>\n\n"
                "Uso: <code>/agg_remove @canale_username</code>\n\n"
                "Esempio: <code>/agg_remove @canale_offerte</code>"
            )
            return

        channel = context.args[0]
        if channel in self.source_channels:
            self.source_channels.remove(channel)
            await update.message.reply_html(
                f"✅ <b>Canale rimosso</b>\n\n"
                f"📤 Rimosso: <code>{channel}</code>\n\n"
                f"Canali rimanenti: {len(self.source_channels)}"
            )
        else:
            await update.message.reply_text(f"ℹ️ Il canale {channel} non era nella lista.")

    async def cmd_agg_on(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Enable automatic aggregation."""
        if not self.source_channels:
            await update.message.reply_text(
                "❌ Nessun canale sorgente configurato.\n"
                "Aggiungi canali con <code>/agg_add @canale</code>."
            )
            return

        if not hasattr(self, 'aggregator_channel') or not self.aggregator_channel:
            await update.message.reply_text(
                "❌ Nessun canale aggregatore configurato.\n"
                "Imposta il canale aggregatore con /agg_config."
            )
            return

        self.aggregator_enabled = True
        await update.message.reply_html(
            f"✅ <b>Aggregazione ATTIVATA</b>\n\n"
            f"📥 Canali sorgente: {len(self.source_channels)}\n"
            f"📤 Canale aggregatore: <code>{self.aggregator_channel}</code>\n\n"
            f"Il bot controllerà i canali sorgente ogni 5 minuti e copierà "
            "le offerte tech Amazon (sconto >20%) nel canale aggregatore."
        )

    async def cmd_agg_off(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Disable automatic aggregation."""
        self.aggregator_enabled = False
        await update.message.reply_text("🛑 <b>Aggregazione DISATTIVATA</b>", parse_mode="HTML")

    async def cmd_agg_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show aggregator status."""
        status = "✅ ATTIVO" if getattr(self, 'aggregator_enabled', False) else "❌ DISATTIVO"

        channels_list = "\n".join([f"  • <code>{c}</code>" for c in self.source_channels]) if self.source_channels else "  (nessuno)"

        agg_channel = getattr(self, 'aggregator_channel', '@JarvisOfferteAggregator (default)')

        msg = (
            f"📊 <b>Stato Aggregatore</b>\n\n"
            f"Stato: {status}\n"
            f"📥 Canali sorgente ({len(self.source_channels)}):\n{self.source_channels or '  (nessuno)'}\n"
            f"📤 Canale aggregatore: <code>{getattr(self, 'aggregator_channel', '@JarvisOfferteAggregator')}</code>\n"
            f"⏱️ Intervallo controllo: 5 minuti\n"
            f"🎯 Filtro: Tech + Amazon + sconto >20%"
        )
        await update.message.reply_html(msg)

    async def cmd_agg_config(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Configure aggregator channel."""
        if not context.args:
            current = getattr(self, 'aggregator_channel', '@JarvisOfferteAggregator')
            await update.message.reply_html(
                f"⚙️ <b>Configurazione Aggregatore</b>\n\n"
                f"Canale aggregatore attuale: <code>{getattr(self, 'aggregator_channel', '@JarvisOfferteAggregator')}</code>\n\n"
                f"Uso: <code>/agg_config @nuovo_canale_aggregatore</code>\n\n"
                f"Il bot deve essere admin nel canale aggregatore per inviare messaggi."
            )
            return

        channel = context.args[0]
        if not channel.startswith('@'):
            await update.message.reply_text("❌ Il canale deve iniziare con @ (es. @mio_canale_offerte)")
            return

        self.aggregator_channel = channel
        await update.message.reply_html(
            f"✅ <b>Canale aggregatore aggiornato</b>\n\n"
            f"📤 Nuovo canale aggregatore: <code>{channel}</code>\n\n"
            f"Il bot deve essere admin in questo canale per inviare i messaggi."
        )

    # ===== Security Commands =====

    # ===== Aggregator Background Task =====

    async def _run_aggregator(self) -> int:
        """Run the aggregator: copy tech Amazon deals from source channels to aggregator channel."""
        if not getattr(self, 'aggregator_enabled', False) or not self.source_channels:
            return 0

        if not hasattr(self, 'aggregator_channel') or not self.aggregator_channel:
            logger.warning("Aggregator enabled but no aggregator channel configured")
            return 0

        sent_count = 0
        TECH_KEYWORDS = [
            "rtx", "gpu", "cpu", "ssd", "ram", "nvme", "laptop", "monitor",
            "iphone", "macbook", "ipad", "apple watch", "airpods",
            "ryzen", "intel core", "i3", "i5", "i7", "i9",
            "rtx 40", "rtx 30", "gtx", "radeon",
            "ssd", "nvme", "hdd", "motherboard", "scheda madre",
            "scheda video", "gpu", "processore", "cpu", "ram",
            "monitor", "tastiera", "mouse", "cuffie", "headset",
            "router", "nas", "server", "smart home", "alexa",
        ]

        for source in self.source_channels:
            try:
                # Get recent messages from source channel
                messages = await self.bot.get_chat_history(source, limit=20)

                for msg in messages:
                    # Check if message has text or caption
                    text = (msg.text or msg.caption or "").lower()
                    if not text:
                        continue

                    # Must have Amazon link
                    has_amazon = any(domain in text for domain in ["amazon.it", "amzn.to", "amazon.com", "amazon.de", "amazon.fr"])
                    if not has_amazon:
                        continue

                    # Must have tech keyword
                    has_tech = any(kw in text for kw in [
                        "rtx", "gpu", "cpu", "ssd", "ram", "nvme", "laptop", "monitor",
                        "iphone", "macbook", "ipad", "apple watch", "airpods",
                        "ryzen", "intel core", "i3", "i5", "i7", "i9",
                        "rtx 40", "rtx 30", "gtx", "radeon",
                        "ssd", "nvme", "hdd", "motherboard", "scheda madre",
                        "scheda video", "gpu", "processore", "cpu", "ram",
                        "monitor", "tastiera", "mouse", "cuffie", "headset",
                        "router", "nas", "server", "smart home", "alexa",
                    ])
                    if not any(kw in text for kw in [
                        "rtx", "gpu", "cpu", "ssd", "ram", "nvme", "laptop", "monitor",
                        "iphone", "macbook", "ipad", "apple watch", "airpods",
                        "ryzen", "intel core", "i3", "i5", "i7", "i9",
                        "rtx 40", "rtx 30", "gtx", "radeon",
                        "ssd", "nvme", "hdd", "motherboard", "scheda madre",
                        "scheda video", "gpu", "processore", "cpu", "ram",
                        "monitor", "tastiera", "mouse", "cuffie", "headset",
                        "router", "nas", "server", "smart home", "alexa",
                    ]):
                        continue

                    # Check for discount indicators
                    has_discount = any(kw in text for kw in ["sconto", "offerta", "%", "off", "scont", "promo", "ribass"])
                    if not any(kw in text for kw in ["sconto", "offerta", "%", "off", "scont", "promo", "ribass", "€", "$"]):
                        continue

                    # Check if already forwarded (track by message_id + source)
                    msg_key = f"{msg.chat.id}_{msg.message_id}"
                    if not hasattr(self, '_forwarded_messages'):
                        self._forwarded_messages = set()

                    if msg_key in self._forwarded_messages:
                        continue

                    # Forward to aggregator channel
                    try:
                        await self.bot.copy_message(
                            chat_id=self.aggregator_channel,
                            from_chat_id=msg.chat.id,
                            message_id=msg.message_id
                        )
                        # Track as forwarded
                        if not hasattr(self, '_forwarded_messages'):
                            self._forwarded_messages = set()
                        self._forwarded_messages.add(f"{msg.chat.id}_{msg.message_id}")
                        logger.info(f"Forwarded deal from {msg.chat.id} to aggregator")
                    except Exception as e:
                        logger.error(f"Failed to forward message: {e}")

            except Exception as e:
                logger.error(f"Error aggregating from {source}: {e}")

        return 0

    # ===== Security Commands =====

    async def cmd_security(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show latest security scan results (quick scan by default)."""
        # Get the Jarvis instance to access scan results
        if not hasattr(self, '_jarvis_instance') or self._jarvis_instance is None:
            await update.message.reply_text("❌ Jarvis non inizializzato.")
            return

        jarvis = self._jarvis_instance

        # Check if we have a stored scan result
        if hasattr(jarvis, '_last_quick_scan_result') and jarvis._last_quick_scan_result:
            result = jarvis._last_quick_scan_result
            scan_type = "Quick Scan"
        elif hasattr(jarvis, '_last_full_scan_result') and jarvis._last_full_scan_result:
            result = jarvis._last_full_scan_result
            scan_type = "Full Scan"
        else:
            await update.message.reply_text(
                "📭 Nessuna scansione disponibile. Usa /security_quick o /security_full per eseguire una scansione."
            )
            return

        msg = jarvis.security_scanner.format_for_telegram(result, max_findings=10)
        msg = f"🛡️ <b>{scan_type} Results</b>\n\n{msg}"
        await update.message.reply_html(msg)

    async def cmd_security_quick(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Run a quick security scan (processes + network) and show results."""
        if not hasattr(self, '_jarvis_instance') or self._jarvis_instance is None:
            await update.message.reply_text("❌ Jarvis non inizializzato.")
            return

        jarvis = self._jarvis_instance
        await update.message.reply_text("⚡ Esecuzione scansione rapida (processi + rete)...")

        result = await jarvis._run_security_scan(quick=True)
        jarvis._last_quick_scan_result = result

        msg = jarvis.security_scanner.format_for_telegram(result, max_findings=10)
        msg = f"⚡ <b>Quick Scan Results</b>\n\n{msg}"
        await update.message.reply_html(msg)

    async def cmd_security_full(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Run a full security scan and show results."""
        if not hasattr(self, '_jarvis_instance') or self._jarvis_instance is None:
            await update.message.reply_text("❌ Jarvis non inizializzato.")
            return

        jarvis = self._jarvis_instance
        await update.message.reply_text("🛡️ Esecuzione scansione completa (tutti i controlli)...\n⏱️ Può richiedere 30-60 secondi")

        result = await jarvis._run_security_scan(quick=False)
        jarvis._last_full_scan_result = result

        msg = jarvis.security_scanner.format_for_telegram(result, max_findings=10)
        msg = f"🛡️ <b>Full Scan Results</b>\n\n{msg}"
        await update.message.reply_html(msg)


    # ===== Remote Device Commands =====

    async def cmd_remote_device_list(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Lista dispositivi remoti connessi."""
        chat_id = update.message.chat_id
        if not hasattr(self, '_jarvis_instance') or self._jarvis_instance is None:
            await update.message.reply_text("❌ Jarvis non inizializzato.")
            return
        
        devices = self._jarvis_instance._device_registry.list_devices()
        if not devices:
            await update.message.reply_text("📭 Nessun dispositivo remoto connesso.")
            return
        
        msg = "📱 <b>Dispositivi remoti connessi:</b>\n\n"
        for d in devices:
            caps = ", ".join(d.get('capabilities', [])) or "nessuna"
            msg += (
                f"• <b>{d.get('name', 'Unknown')}</b>\n"
                f"  <code>{d['device_id']}</code>\n"
                f"  Capabilities: {caps}\n"
                f"  Last seen: {d.get('last_seen', 'N/A')}\n\n"
            )
        await update.message.reply_html(msg)

    async def cmd_remote_device_discover(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Scansiona per dispositivi remoti."""
        await update.message.reply_text("🔍 Scansione dispositivi remoti...")
        devices = self._jarvis_instance._device_registry.list_devices()
        if devices:
            msg = f"✅ Trovati {len(devices)} dispositivi:\n"
            for d in devices:
                msg += f"• {d.get('name', d['device_id'])} (<code>{d['device_id']}</code>)\n"
        else:
            msg = "📭 Nessun dispositivo trovato."
        await update.message.reply_text(msg)

    async def cmd_remote_shell(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Esegue comando shell su dispositivo remoto. Uso: /remote_shell device_id=ID command="cmd\""""
        chat_id = update.message.chat_id
        text = update.message.text
        if len(context.args) < 2:
            await update.message.reply_text(
                "❌ Uso: /remote_shell device_id=ID command=\"comando\"\n"
                "Es: /remote_shell device_id=abc123 command=\"ls -la\""
            )
            return

        # Parse arguments - use full text to handle quoted commands with spaces
        device_id = None
        command = None

        # Find device_id
        import re
        device_id_match = re.search(r'device_id=(\S+)', text)
        if device_id_match:
            device_id = device_id_match.group(1).strip('"\'')

        # Find command - everything after command= until end
        command_match = re.search(r'command=(.+)$', text)
        if command_match:
            command = command_match.group(1).strip('"\'')

        if not device_id or not command:
            await update.message.reply_text("❌ Specifica device_id e command")
            return

        await update.message.reply_text(f"⏳ Esecuzione su {device_id[:8]}...: <code>{command}</code>", parse_mode="HTML")

        try:
            from tools.registry import get_registry
            registry = get_registry()
            result = await registry.execute("remote_shell", {"device_id": device_id, "command": command}, timeout=30)
            
            # Parse result structure: {"success": True, "data": {"stdout": "...", "stderr": "...", "returncode": 0}}
            if isinstance(result, dict) and result.get("success") and "data" in result:
                data = result["data"]
                stdout = data.get("stdout", "").strip()
                stderr = data.get("stderr", "").strip()
                returncode = data.get("returncode", -1)
                
                if returncode == 0:
                    output = stdout if stdout else "(comando eseguito, nessun output)"
                else:
                    output = f"Exit code: {returncode}\n{stdout}\n{stderr}".strip()
            else:
                output = str(result)
            
            if len(output) > 3500:
                output = output[:3500] + "\n... (troncato)"
            await update.message.reply_text(f"✅ Risultato:\n<pre>{output}</pre>", parse_mode="HTML")
        except Exception as e:
            await update.message.reply_text(f"❌ Errore: {e}")




    async def cmd_remote_notify(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Invia notifica su dispositivo remoto. Uso: /remote_notify device_id=ID message=\"test\" title=\"Titolo\""""
        chat_id = update.message.chat_id
        args = context.args
        if len(args) < 2:
            await update.message.reply_text(
                "❌ Uso: /remote_notify device_id=ID message=\"testo\" [title=\"Titolo\"]"
            )
            return
        
        device_id = None
        message = None
        title = "Jarvis"
        for arg in args:
            if arg.startswith("device_id="):
                device_id = arg.split("=", 1)[1]
            elif arg.startswith("message="):
                message = arg.split("=", 1)[1]
            elif arg.startswith("title="):
                title = arg.split("=", 1)[1]
        
        if not device_id or not message:
            await update.message.reply_text("❌ Specifica device_id e message")
            return
        
        try:
            from tools.registry import get_registry
            registry = get_registry()
            result = await registry.execute("remote_notify", {"device_id": device_id, "message": message, "title": title}, timeout=10)
            await update.message.reply_text(f"✅ Notifica inviata: {result}")
        except Exception as e:
            await update.message.reply_text(f"❌ Errore: {e}")

    async def cmd_remote_sysinfo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Ottiene info sistema da dispositivo remoto. Uso: /remote_sysinfo device_id=ID"""
        chat_id = update.message.chat_id
        args = context.args
        if len(args) < 1:
            await update.message.reply_text("❌ Uso: /remote_sysinfo device_id=ID")
            return
        
        device_id = args[0].split("=", 1)[1] if "=" in args[0] else args[0]
        
        await update.message.reply_text(f"⏳ Recupero info sistema da {device_id[:8]}...")
        
        try:
            from tools.registry import get_registry
            registry = get_registry()
            result = await registry.execute("remote_system_info", {"device_id": device_id}, timeout=15)
            
            if isinstance(result, dict) and "error" in result:
                await update.message.reply_text(f"❌ Errore: {result['error']}")
                return
            
            import json
            msg = f"💻 <b>Info sistema {device_id[:8]}:</b>\n<pre>{json.dumps(result, indent=2, default=str)}</pre>"
            if len(msg) > 4000:
                msg = msg[:4000] + "\n... (troncato)"
            await update.message.reply_html(msg)
        except Exception as e:
            await update.message.reply_text(f"❌ Errore: {e}")

    async def cmd_remote_fs_read(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Legge file da dispositivo remoto. Uso: /remote_fs_read device_id=ID path=/path/file"""
        chat_id = update.message.chat_id
        args = context.args
        if len(args) < 2:
            await update.message.reply_text("❌ Uso: /remote_fs_read device_id=ID path=/path/file")
            return
        
        device_id = None
        path = None
        for arg in args:
            if arg.startswith("device_id="):
                device_id = arg.split("=", 1)[1]
            elif arg.startswith("path="):
                path = arg.split("=", 1)[1]
        
        if not device_id or not path:
            await update.message.reply_text("❌ Specifica device_id e path")
            return
        
        try:
            from tools.registry import get_registry
            registry = get_registry()
            result = await registry.execute("remote_read_file", {"device_id": device_id, "path": path}, timeout=15)
            
            if isinstance(result, dict) and "error" in result:
                await update.message.reply_text(f"❌ Errore: {result['error']}")
                return
            
            content = result.get("content", str(result))
            if len(content) > 3500:
                content = content[:3500] + "\n... (troncato)"
            await update.message.reply_text(f"📄 <b>File: {path}</b>\n<pre>{content}</pre>", parse_mode="HTML")
        except Exception as e:
            await update.message.reply_text(f"❌ Errore: {e}")

    async def cmd_remote_fs_write(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Scrive file su dispositivo remoto. Uso: /remote_fs_write device_id=ID path=/path/file content=\"testo\""""
        chat_id = update.message.chat_id
        text = update.message.text
        import re
        device_id_match = re.search(r'device_id=(\S+)', text)
        path_match = re.search(r'path=(\S+)', text)
        content_match = re.search(r'content=(.+)$', text)
        
        if not device_id_match or not path_match or not content_match:
            await update.message.reply_text("❌ Uso: /remote_fs_write device_id=ID path=/path/file content=\"testo\"")
            return
        
        device_id = device_id_match.group(1)
        path = path_match.group(1)
        content = content_match.group(1)
        
        try:
            from tools.registry import get_registry
            registry = get_registry()
            result = await registry.execute("remote_write_file", {"device_id": device_id, "path": path, "content": content}, timeout=15)
            await update.message.reply_text(f"✅ File scritto: {result}")
        except Exception as e:
            await update.message.reply_text(f"❌ Errore: {e}")

    async def cmd_remote_fs_list(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Elenca directory su dispositivo remoto. Uso: /remote_fs_list device_id=ID [path=/path]"""
        chat_id = update.message.chat_id
        args = context.args
        if len(args) < 1:
            await update.message.reply_text("❌ Uso: /remote_fs_list device_id=ID [path=/path]")
            return
        
        device_id = args[0].split("=", 1)[1] if "=" in args[0] else args[0]
        path = "~"
        if len(args) > 1 and "=" in args[1]:
            path = args[1].split("=", 1)[1]
        
        try:
            from tools.registry import get_registry
            registry = get_registry()
            result = await registry.execute("remote_list_dir", {"device_id": device_id, "path": path}, timeout=15)
            
            if isinstance(result, dict) and "error" in result:
                await update.message.reply_text(f"❌ Errore: {result['error']}")
                return
            
            entries = result.get("entries", result)
            if isinstance(entries, list):
                msg = f"📁 <b>Directory {path} su {device_id[:8]}:</b>\n"
                for e in entries[:50]:
                    t = "📁" if e.get("is_dir") else "📄"
                    msg += f"{t} {e.get('name', '?')} ({e.get('size', '?')} bytes)\n"
            else:
                msg = f"📁 <b>Directory {path}:</b>\n<pre>{str(entries)[:3500]}</pre>"
            await update.message.reply_html(msg)
        except Exception as e:
            await update.message.reply_text(f"❌ Errore: {e}")

    async def cmd_remote_screenshot(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Cattura screenshot da dispositivo remoto. Uso: /remote_screenshot device_id=ID"""
        chat_id = update.message.chat_id
        args = context.args
        if len(args) < 1:
            await update.message.reply_text("❌ Uso: /remote_screenshot device_id=ID")
            return
        
        device_id = args[0].split("=", 1)[1] if "=" in args[0] else args[0]
        
        try:
            from tools.registry import get_registry
            registry = get_registry()
            result = await registry.execute("remote_shell", {"device_id": device_id, "command": "screencapture -x /tmp/screenshot.png && base64 /tmp/screenshot.png"}, timeout=30)
            await update.message.reply_text(f"📸 Screenshot: {str(result)[:200]}...")
        except Exception as e:
            await update.message.reply_text(f"❌ Errore: {e}")

    async def cmd_remote_adb(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Esegue comando ADB su dispositivo remoto. Uso: /remote_adb device_id=ID [command=devices]"""
        chat_id = update.message.chat_id
        args = context.args
        if len(args) < 1:
            await update.message.reply_text("❌ Uso: /remote_adb device_id=ID [command=devices]")
            return
        
        device_id = args[0].split("=", 1)[1] if "=" in args[0] else args[0]
        command = "devices"
        if len(args) > 1 and "=" in args[1]:
            command = args[1].split("=", 1)[1]
        
        try:
            from tools.registry import get_registry
            registry = get_registry()
            result = await registry.execute("remote_adb", {"device_id": device_id, "command": command}, timeout=30)
            await update.message.reply_text(f"📱 ADB: <pre>{str(result)[:3500]}</pre>", parse_mode="HTML")
        except Exception as e:
            await update.message.reply_text(f"❌ Errore: {e}")

    async def cmd_remote_kdeconnect(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Esegue comando KDE Connect su dispositivo remoto. Uso: /remote_kdeconnect device_id=ID [command=--list-devices]"""
        chat_id = update.message.chat_id
        args = context.args
        if len(args) < 1:
            await update.message.reply_text("❌ Uso: /remote_kdeconnect device_id=ID [command=--list-devices]")
            return
        
        device_id = args[0].split("=", 1)[1] if "=" in args[0] else args[0]
        command = "--list-devices"
        if len(args) > 1 and "=" in args[1]:
            command = args[1].split("=", 1)[1]
        
        try:
            from tools.registry import get_registry
            registry = get_registry()
            result = await registry.execute("remote_kdeconnect", {"device_id": device_id, "command": command}, timeout=30)
            await update.message.reply_text(f"📱 KDE Connect: <pre>{str(result)[:3500]}</pre>", parse_mode="HTML")
        except Exception as e:
            await update.message.reply_text(f"❌ Errore: {e}")

    # ===== Message Handler (Q&A) =====

    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Handle free-text messages - supports both email Q&A and AI chat sessions."""
        chat_id = update.message.chat_id
        question = update.message.text
        logger.info(f"❓ Domanda utente (chat {chat_id}): {question}")

        # Show typing indicator
        await context.bot.send_chat_action(chat_id=chat_id, action="typing")

        # Check if user is in a chat session
        if chat_id in self._chat_sessions:
            # AI chat session with function calling
            await self._handle_chat_session(update, context, question)
            return

        # Fallback to email Q&A (legacy)
        if not self._last_email_context:
            await update.message.reply_text(
                "📭 Non ho ancora ricevuto email di collaborazione. "
                "Aspetta il prossimo controllo o invia /status.\n\n"
                "Oppure usa /chat per iniziare una chat AI con function calling!"
            )
            return

        if self.message_handler:
            try:
                answer = self.message_handler(question, self._last_email_context)
                await update.message.reply_text(answer)
            except Exception as e:
                logger.error(f"❌ Errore handler messaggio: {e}")
                await update.message.reply_text("❌ Errore nell'elaborazione. Riprova.")
        else:
            await update.message.reply_text(
                "🤖 Handler Q&A non configurato. Usa /latest per rivedere l'email."
            )

    async def _handle_chat_session(self, update: Update, context: ContextTypes.DEFAULT_TYPE, question: str) -> None:
        """Handle AI chat session with function calling (similar to HUD ChatDialog)."""
        chat_id = update.message.chat_id
        session = self._chat_sessions.get(chat_id, [])

        # Add user message to history
        session.append({"role": "user", "content": question})

        # Get tools for function calling
        from tools.registry import get_registry
        registry = get_registry()
        tools = registry.to_openai_format()

        # Use the same message handler logic as HUD/voice
        from main import Jarvis
        # We'll reuse the LLM directly
        from llm_local import LocalLLM
        from config import get_settings
        settings = get_settings()
        llm = LocalLLM()

        max_iterations = 3
        for _ in range(3):
            response = llm.chat(self._chat_sessions[chat_id], tools=tools)

            if not response.success:
                await update.message.reply_text(f"⚠️ {response.error or 'Errore sconosciuto'}")
                return

            if response.tool_calls:
                # Add assistant message with tool_calls
                assistant_msg = {"role": "assistant", "content": "", "tool_calls": []}
                for tc in response.tool_calls:
                    assistant_msg["tool_calls"].append({
                        "id": tc.get("id", f"call_{len(assistant_msg['tool_calls'])+1}"),
                        "type": "function",
                        "function": tc["function"]
                    })
                self._chat_sessions[chat_id].append(assistant_msg)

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

                    # Add tool result to messages
                    self._chat_sessions[chat_id].append({
                        "role": "tool",
                        "content": tool_result_str,
                        "name": tool_name,
                        "tool_call_id": tc.get("id", f"call_1")
                    })

                # Continue loop for LLM to generate final response
                continue
            else:
                # No tool calls, return final answer
                answer = response.answer if response.success else f"⚠️ {response.error or 'Errore sconosciuto'}"
                self._chat_sessions[chat_id].append({"role": "assistant", "content": answer})
                await update.message.reply_text(answer)
                return

        # Max iterations reached
        await update.message.reply_text("⚠️ Troppe iterazioni, riprova.")

    # ===== Public API =====

    async def send_email_alert(self, email: Dict[str, Any]) -> bool:
        """Send a collaboration email alert to the configured chat."""
        try:
            self.set_email_context(email)
            await self._send_email_to_chat(self.settings.telegram_chat_id, email)
            logger.success(f"📤 Inviato alert per: {email.get('subject', '')[:50]}")
            return True
        except TelegramError as e:
            logger.error(f"❌ Errore invio Telegram: {e}")
            return False

    async def _send_email_to_chat(self, chat_id: int, email: Dict[str, Any]) -> None:
        """Format and send email to a specific chat."""
        # Truncate long fields
        subject = email.get("subject", "Senza oggetto")[:100]
        sender = email.get("from", "Sconosciuto")
        snippet = email.get("snippet", "")[:300]
        body = email.get("body", "")[:1000]

        # Build message with HTML formatting
        message = (
            f"🚨 <b>NUOVA PROPOSTA COLLABORAZIONE</b>\n\n"
            f"📧 <b>Da:</b> {sender}\n"
            f"📝 <b>Oggetto:</b> {subject}\n\n"
            f"📄 <b>Anteprima:</b>\n{snippet}\n\n"
            f"<b>Corpo (primi 1000 char):</b>\n{body}\n\n"
            f"❓ <i>Fammi domande rispondendo a questo messaggio!</i>\n"
            f"<i>Es: \"Chi è il mittente?\", \"Qual è il budget?\", \"Riassumi\"</i>"
        )

        await self.bot.send_message(
            chat_id=chat_id,
            text=message,
            parse_mode="HTML",
            disable_web_page_preview=True
        )

    async def send_message(self, text: str, parse_mode: str = "HTML") -> bool:
        """Send a generic message to the configured chat."""
        try:
            await self.bot.send_message(
                chat_id=self.settings.telegram_chat_id,
                text=text,
                parse_mode=parse_mode
            )
            return True
        except TelegramError as e:
            logger.error(f"❌ Errore invio messaggio: {e}")
            return False


# Standalone test
async def main():
    """Test function."""
    bot = TelegramBot()
    await bot.initialize()
    await bot.send_message("🤖 Jarvis test - Bot connesso!")
    await bot.start_polling()

    # Keep running
    try:
        await asyncio.Event().wait()
    except KeyboardInterrupt:
        await bot.stop()


if __name__ == "__main__":
    asyncio.run(main())