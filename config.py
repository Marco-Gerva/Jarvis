# Jarvis Configuration Loader
# Uses pydantic-settings for type-safe env loading

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Google Gmail API — DISABILITATO (non si usa Google Cloud per ora)
    # gmail_credentials_path: Path = Field(default=Path("./credentials.json"))
    # gmail_token_path: Path = Field(default=Path("./token.json"))
    # gmail_scopes: str = "https://www.googleapis.com/auth/gmail.readonly"

    # Telegram Bot
    telegram_bot_token: str
    telegram_chat_id: int

    # Polling
    poll_interval_seconds: int = 300
    max_emails_per_poll: int = 20

    # Ollama Local LLM
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:3b"

    # freellmapi OpenAI-compatible gateway
    freellm_api_base_url: str = "http://localhost:3001/v1"
    freellm_api_key: str = "freellmapi-c4710980255f2a36d905b281951d70ae5bd20a95c423fcb5"
    freellm_model: str = "auto"

    # Logging
    log_level: str = "INFO"
    log_file: Path = Path("./jarvis.log")

    # Home Assistant
    ha_url: str = ""
    ha_token: str = ""
    ha_ws_url: str = ""
    ha_enabled: bool = False

    # ElevenLabs TTS
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    elevenlabs_model_id: str = "eleven_flash_v2"

    # Honcho Memory Infrastructure
    honcho_base_url: str = "http://localhost:8000"
    honcho_workspace_id: str = "jarvis"
    honcho_api_key: str = ""


# Singleton instance
settings = Settings()


def get_settings() -> Settings:
    """Get the global settings instance."""
    return settings
