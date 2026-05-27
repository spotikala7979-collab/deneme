from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "Railway VWAP Futures Bot")
    timezone_name: str = os.getenv("TIMEZONE", "Europe/Istanbul")
    reset_hour: int = int(os.getenv("VWAP_RESET_HOUR", "3"))
    reset_minute: int = int(os.getenv("VWAP_RESET_MINUTE", "0"))
    alert_after_minutes: int = int(os.getenv("ALERT_AFTER_MINUTES", "60"))
    rest_base: str = os.getenv("BINANCE_REST_BASE", "https://fapi.binance.com")
    ws_base: str = os.getenv("BINANCE_WS_BASE", "wss://fstream.binance.com/market/stream?streams=")
    kline_interval: str = os.getenv("KLINE_INTERVAL", "1m")
    stream_chunk_size: int = int(os.getenv("STREAM_CHUNK_SIZE", "180"))
    bootstrap_concurrency: int = int(os.getenv("BOOTSTRAP_CONCURRENCY", "8"))
    db_path: str = os.getenv("DB_PATH", os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "data") + "/alerts.sqlite3")
    panel_user: str = os.getenv("PANEL_USER", "admin")
    panel_password: str = os.getenv("PANEL_PASSWORD", "")
    include_symbols: str = os.getenv("INCLUDE_SYMBOLS", "").strip()
    exclude_symbols: str = os.getenv("EXCLUDE_SYMBOLS", "BTCUSDT").strip()
    price_above_strict: bool = os.getenv("PRICE_ABOVE_STRICT", "true").lower() in {"1", "true", "yes", "on"}

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone_name)

    @property
    def alert_after_seconds(self) -> int:
        return self.alert_after_minutes * 60

    @property
    def include_set(self) -> set[str]:
        if not self.include_symbols:
            return set()
        return {x.strip().upper() for x in self.include_symbols.split(",") if x.strip()}

    @property
    def exclude_set(self) -> set[str]:
        if not self.exclude_symbols:
            return set()
        return {x.strip().upper() for x in self.exclude_symbols.split(",") if x.strip()}


settings = Settings()
