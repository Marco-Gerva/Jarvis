"""
Deal Finder - Tech Amazon Deals from Telegram Channels
Monitors specific offer channels via Screen Reader OCR
Filters for tech products on Amazon only

File: deal_finder.py
Module: deal_finder
Called by: telegram_bot.py (via function calling), main.py (via Jarvis init)
Purpose: Monitor specific Telegram offer channels for tech deals on Amazon
Data: Reads from screen_reader OCR, writes deal alerts, tracks seen deals
User instruction: "fai l'opzione a con un filtro tech e con sito solo amazon e faglieli selezionare dai canali morethanhardware - offerte pc, hardware&offerte by saddytech, morethangadgets - offerte tech, hardware&offerte usato, offertedale - bombe e errori di prezzo, bombe&offerte ed ERRORI DI PREZZO ❌"
"""

import re
import json
import time
import logging
import asyncio
from typing import List, Dict, Optional, Set, Any
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
#from screen_reader import TelegramScreenReader, find_telegram_windows, read_telegram_screen

logger = logging.getLogger(__name__)


# Target channels to monitor
TARGET_CHANNELS = [
    "morethanhardware - offerte pc",
    "hardware&offerte by saddytech",
    "morethangadgets - offerte tech",
    "hardware&offerte usato",
    "offertedale - bombe e errori di prezzo",
    "bombe&offerte",
    "ERRORI DI PREZZO ❌"
]

# Tech keywords for filtering
TECH_KEYWORDS = [
    # Hardware
    "cpu", "processore", "gpu", "scheda video", "rtx", "gtx", "radeon",
    "motherboard", "scheda madre", "ram", "memoria", "ssd", "nvme", "hdd",
    "case", "alimentatore", "psu", "cooler", "dissipatore", "ventola",
    "monitor", "schermo", "tastiera", "mouse", "cuffie", "headset",
    "webcam", "microfono", "streaming", "capture",

    # Dispositivi
    "laptop", "notebook", "portatile", "desktop", "pc", "workstation",
    "macbook", "mac", "iphone", "ipad", "apple watch", "airpods",
    "smartphone", "telefono", "android", "samsung", "xiaomi", "pixel",
    "tablet", "kindle", "ereader",

    # Componenti
    "ryzen", "intel core", "i3", "i5", "i7", "i9", "threadripper",
    "epyc", "xeon", "rtx 40", "rtx 30", "rtx 20", "gtx 16",
    "rx 7000", "rx 6000", "rx 5000",
    "ddr4", "ddr5", "pcie 4.0", "pcie 5.0",

    # Periferiche
    "router", "mesh", "wifi 6", "wifi 7", "nas", "server",
    "stampante", "scanner", "hard disk", "penna usb", "chiavetta",

    # Gaming
    "console", "ps5", "ps4", "xbox", "switch", "steam deck",
    "controller", "joystick", "volante", "simracing",

    # Audio
    "speaker", "cassa", "soundbar", "subwoofer", "dac", "amp",

    # Smart home
    "smart home", "alexa", "google home", "homekit", "matter",
    "zigbee", "z-wave", "thread",
]

# Amazon URL patterns
AMAZON_PATTERNS = [
    r'https?://(?:www\.)?amazon\.(?:it|com|de|fr|es|co\.uk)/[^\s]+',
    r'amzn\.to/[^\s]+',
    r'amzn\.eu/[^\s]+',
]

# Price patterns (Italian format)
PRICE_PATTERNS = [
    r'(\d{1,3}(?:\.\d{3})*(?:,\d{2})?)\s*€',  # 1.299,99 €
    r'€\s*(\d{1,3}(?:\.\d{3})*(?:,\d{2})?)',  # € 1.299,99
    r'(\d{1,3}(?:,\d{3})*(?:\.\d{2})?)\s*\$',  # $1,299.99
]


@dataclass
class Deal:
    """Represents a deal found in a channel"""
    product: str
    original_price: Optional[float]
    discounted_price: Optional[float]
    discount_pct: Optional[int]
    url: str
    channel: str
    timestamp: float
    raw_text: str

    def to_dict(self) -> Dict:
        return asdict(self)

    @property
    def is_good_deal(self) -> bool:
        """Check if deal meets minimum criteria"""
        return (
            self.discount_pct is not None and
            self.discount_pct >= 20 and
            self.discounted_price is not None and
            self.discounted_price <= 2000  # Max price filter
        )


class DealParser:
    """Parse deal information from channel messages"""

    def __init__(self):
        self.amazon_url_re = re.compile('|'.join(AMAZON_PATTERNS))
        self.price_re = re.compile('|'.join(PRICE_PATTERNS))
        self.discount_re = re.compile(r'[-–]\s*(\d{1,3})\s*%')
        self.percent_off_re = re.compile(r'(\d{1,3})\s*%\s*(?:off|sconto|sconto)')

    def extract_amazon_urls(self, text: str) -> List[str]:
        """Extract Amazon URLs from text"""
        urls = self.amazon_url_re.findall(text)
        # Clean up URLs
        cleaned = []
        for url in urls:
            url = url.rstrip('.,;)')
            if url not in cleaned:
                cleaned.append(url)
        return cleaned

    def extract_prices(self, text: str) -> List[float]:
        """Extract prices from text"""
        prices = []
        for match in self.price_re.finditer(text):
            price_str = match.group(1).replace('.', '').replace(',', '.')
            try:
                prices.append(float(price_str))
            except ValueError:
                pass
        return prices

    def extract_discount_pct(self, text: str) -> Optional[int]:
        """Extract discount percentage"""
        # Try various discount patterns
        for match in self.discount_re.finditer(text):
            try:
                return int(match.group(1))
            except ValueError:
                pass

        for match in self.percent_off_re.finditer(text.lower()):
            try:
                return int(match.group(1))
            except ValueError:
                pass

        # Try to calculate from prices
        prices = self.extract_prices(text)
        if len(prices) >= 2:
            original = max(prices)
            discounted = min(prices)
            if original > discounted > 0:
                pct = int(((original - discounted) / original) * 100)
                if 5 <= pct <= 90:  # Sanity check
                    return pct
        return None

    def is_tech_product(self, text: str) -> bool:
        """Check if text mentions tech products"""
        text_lower = text.lower()
        return any(keyword in text_lower for keyword in TECH_KEYWORDS)

    def is_amazon_deal(self, text: str) -> bool:
        """Check if text contains Amazon links"""
        return bool(self.amazon_url_re.search(text))

    def parse_message(self, text: str, channel: str) -> Optional[Deal]:
        """Parse a message and extract deal info"""
        # Must be tech related
        if not self.is_tech_product(text):
            return None

        # Must have Amazon link
        urls = self.extract_amazon_urls(text)
        if not urls:
            return None

        # Extract prices and discount
        discount_pct = self.extract_discount_pct(text)
        prices = self.extract_prices(text)

        original_price = max(prices) if prices else None
        discounted_price = min(prices) if prices else None

        # Calculate discount if not found
        if discount_pct is None and original_price and discounted_price:
            if original_price > discounted_price > 0:
                discount_pct = int(((original_price - discounted_price) / original_price) * 100)

        # Product name extraction (first meaningful line)
        lines = [l.strip() for l in text.split('\n') if l.strip()]
        product_name = ""
        for line in lines:
            if len(line) > 10 and not line.startswith(('http', '@', '#', '€', '$')):
                product_name = line[:100]
                break

        if not product_name and urls:
            product_name = "Amazon Deal"

        return Deal(
            product=product_name,
            original_price=original_price,
            discounted_price=discounted_price,
            discount_pct=discount_pct,
            url=urls[0] if urls else "",
            channel="",
            timestamp=time.time(),
            raw_text=text[:500]
        )


class DealFinder:
    """Main deal finder - monitors channels via screen reader"""

    def __init__(self, min_discount_pct: int = 20, max_price: float = 2000,
                 auto_send_threshold: int = 50, enabled_categories: Optional[List[str]] = None,
                 telegram_bot: Optional[Any] = None):
        self.parser = DealParser()
        # self.reader = TelegramScreenReader()  # OCR screen reader not available
        self.min_discount_pct = min_discount_pct
        self.max_price = max_price
        self.auto_send_threshold = auto_send_threshold  # Auto-send deals above this %
        self.enabled_categories = enabled_categories or []  # Empty = all tech categories
        self.seen_deals: Set[str] = set()  # Track seen deals by URL
        self.channel_cache: Dict[str, int] = {}  # channel name -> window index
        self.window_to_channel: Dict[int, str] = {}  # window index -> channel name (manual mapping)
        self.auto_send_enabled = True
        self.last_scan_time = 0
        self.scan_interval = 300  # 5 minutes default
        self.telegram_bot = telegram_bot  # Reference to TelegramBot for auto-send
        self.auto_sent_deals: Set[str] = set()  # Track auto-sent deals

        # Config file for persistent window->channel mapping
        self.config_file = Path("/Users/Marco/jarvis/deal_finder_config.json")
        self._load_window_mapping()

    def _load_window_mapping(self):
        """Load window->channel mapping from config file"""
        if self.config_file.exists():
            try:
                import json
                with open(self.config_file) as f:
                    data = json.load(f)
                    # Convert string keys back to int for window indices
                    self.window_to_channel = {int(k): v for k, v in data.get("window_to_channel", {}).items()}
                    logger.info(f"Loaded window mapping: {self.window_to_channel}")
            except Exception as e:
                logger.warning(f"Failed to load window mapping: {e}")

    def _save_window_mapping(self):
        """Save window->channel mapping to config file"""
        try:
            import json
            data = {
                "window_to_channel": {str(k): v for k, v in self.window_to_channel.items()}
            }
            with open(self.config_file, 'w') as f:
                json.dump(data, f, indent=2)
            logger.info(f"Saved window mapping: {self.window_to_channel}")
        except Exception as e:
            logger.error(f"Failed to save window mapping: {e}")

    def set_window_channel(self, window_index: int, channel_name: str):
        """Manually map a window index to a channel name"""
        self.window_to_channel[window_index] = channel_name
        self._save_window_mapping()
        logger.info(f"Mapped window {window_index} -> {channel_name}")

    def remove_window_channel(self, window_index: int):
        """Remove window->channel mapping"""
        if window_index in self.window_to_channel:
            del self.window_to_channel[window_index]
            self._save_window_mapping()
            logger.info(f"Removed mapping for window {window_index}")

    def find_target_windows(self) -> Dict[str, int]:
        """Map target channels to window indices.
        Uses manual mapping first, then falls back to title matching."""
        windows = find_telegram_windows()
        mapping = {}

        # First, use manual mapping (window_to_channel)
        for window_idx, channel_name in self.window_to_channel.items():
            if window_idx < len(windows):
                self.channel_cache[channel_name] = window_idx
                logger.info(f"Mapped channel '{channel_name}' to window {window_idx} (manual)")

        # Fallback: try to match by title for any remaining targets
        for i, w in enumerate(windows):
            title_lower = w['title'].lower()
            for target in TARGET_CHANNELS:
                if target.lower() in title_lower and target not in self.channel_cache:
                    self.channel_cache[target] = i
                    logger.info(f"Found target channel: {target} -> window {i} (auto)")

        return self.channel_cache

    def scan_channels(self) -> List[Deal]:
        """Scan all target channels for deals"""
        deals = []

        if not self.channel_cache:
            self.find_target_windows()

        if not self.channel_cache:
            logger.warning("No target channels found on screen")
            return deals

        for channel_name, window_idx in self.channel_cache.items():
            try:
                result = read_telegram_screen(window_idx)
                text = result.get('text', '')

                if not text or len(text) < 50:
                    continue

                # Parse for deals
                deal = self.parser.parse_message(text, channel_name)

                if deal:
                    deal.channel = channel_name

                    # Validate deal
                    if self._is_valid_deal(deal):
                        # Create unique key for deduplication
                        deal_key = f"{deal.url}_{deal.channel}"
                        if deal_key not in self.seen_deals:
                            self.seen_deals.add(deal_key)
                            deals.append(deal)
                            logger.info(f"New deal found: {deal.product} - {deal.discount_pct}% - {deal.url}")

            except Exception as e:
                logger.error(f"Error scanning {channel_name}: {e}")

        return deals

    def scan_all_windows(self) -> List[Deal]:
        """Scan ALL open Telegram windows for deals (not just mapped ones)"""
        deals = []
        windows = find_telegram_windows()

        for i, window in enumerate(windows):
            try:
                result = read_telegram_screen(i)
                text = result.get('text', '')

                if not text or len(text) < 50:
                    continue

                # Try to determine channel name from window title or use index
                channel_name = f"Window {i}"
                if i in self.window_to_channel:
                    channel_name = self.window_to_channel[i]
                elif 'title' in window:
                    # Try to extract channel name from title
                    title = window.get('title', '')
                    if 'Telegram' in title and ':' in title:
                        channel_name = title.split(':')[-1].strip()

                # Parse for deals
                deal = self.parser.parse_message(text, channel_name)

                if deal:
                    deal.channel = channel_name

                    if self._is_valid_deal(deal):
                        deal_key = f"{deal.url}_{deal.channel}"
                        if deal_key not in self.seen_deals:
                            self.seen_deals.add(deal_key)
                            deals.append(deal)
                            logger.info(f"New deal found: {deal.product} - {deal.discount_pct}% - {deal.url}")

            except Exception as e:
                logger.error(f"Error scanning window {i}: {e}")

        return deals

    def _is_valid_deal(self, deal: Deal) -> bool:
        """Validate deal meets criteria"""
        if not deal.discount_pct or deal.discount_pct < 15:
            return False
        if deal.discounted_price and deal.discounted_price > 2000:
            return False
        if not deal.url or 'amazon' not in deal.url.lower():
            return False
        return True

    def format_deal_alert(self, deal: Deal) -> str:
        """Format deal for Telegram alert"""
        return (
            f"🔥 <b>OFFERTA TECH AMAZON!</b>\n\n"
            f"📦 <b>{deal.product}</b>\n"
            f"💰 {deal.original_price:.2f}€ → <b>{deal.discounted_price:.2f}€</b> "
            f"({deal.discount_pct}% OFF)\n"
            f"🔗 <a href=\"{deal.url}\">Vedi su Amazon</a>\n"
            f"📢 Canale: {deal.channel}\n"
            f"⏰ {datetime.fromtimestamp(deal.timestamp).strftime('%H:%M:%S')}"
        )

    async def auto_send_best_deals(self) -> int:
        """Auto-send deals above threshold to Telegram"""
        if not self.auto_send_enabled or not self.telegram_bot:
            return 0

        deals = self.scan_channels()
        sent_count = 0

        for deal in deals:
            if (deal.discount_pct and deal.discount_pct >= self.auto_send_threshold and
                deal.url and deal.url not in self.auto_sent_deals):

                # Format and send
                alert = self.format_deal_alert(deal)
                try:
                    await self.telegram_bot.send_message(
                        chat_id=self.telegram_bot.settings.telegram_chat_id,
                        text=alert,
                        parse_mode="HTML",
                        disable_web_page_preview=True
                    )
                    self.auto_sent_deals.add(deal.url)
                    sent_count += 1
                    logger.info(f"Auto-sent deal: {deal.product} ({deal.discount_pct}%)")
                    # Small delay between messages
                    await asyncio.sleep(0.5)
                except Exception as e:
                    logger.error(f"Failed to auto-send deal: {e}")

        return sent_count

    def set_telegram_bot(self, bot):
        """Set the Telegram bot reference for auto-send"""
        self.telegram_bot = bot
_deal_finder: Optional[DealFinder] = None


def get_deal_finder() -> DealFinder:
    global _deal_finder
    if _deal_finder is None:
        _deal_finder = DealFinder()
    return _deal_finder


def scan_deals_now() -> List[Dict]:
    """Scan for deals now - returns list of deal dicts"""
    finder = get_deal_finder()
    deals = finder.scan_channels()
    return [deal.to_dict() for deal in deals]


def get_deal_alerts() -> List[str]:
    """Get formatted alerts for new deals"""
    finder = get_deal_finder()
    deals = finder.scan_channels()
    return [finder.format_deal_alert(deal) for deal in deals]


# Auto-register tools
def register_deal_finder_tools():
    from tools.registry import get_registry, tool

    @tool(
        name="scan_tech_deals",
        description="Scan configured Telegram channels for tech Amazon deals",
        parameters={"type": "object", "properties": {}, "required": []}
    )
    def scan_tech_deals_tool() -> List[Dict]:
        return scan_deals_now()

    @tool(
        name="get_deal_alerts",
        description="Get formatted deal alerts for Telegram",
        parameters={"type": "object", "properties": {}, "required": []}
    )
    def get_deal_alerts_tool() -> List[str]:
        return get_deal_alerts()


def register_deal_tools_init():
    register_deal_finder_tools()
