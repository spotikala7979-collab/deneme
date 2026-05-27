from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import aiohttp
import websockets

from .config import Settings, settings
from .database import AlertDatabase
from .symbols import fetch_usdt_perpetual_symbols
from .time_utils import floor_minute_ms, iso, next_session_start, now_tz, session_start, to_ms

logger = logging.getLogger(__name__)


@dataclass
class SymbolState:
    symbol: str
    base_volume: float = 0.0
    quote_volume: float = 0.0
    price: float | None = None
    vwap: float | None = None
    above_since: datetime | None = None
    alert_active: bool = False
    last_alert_id: int | None = None
    last_alert_at: datetime | None = None
    last_update: datetime | None = None
    last_closed_kline_open_ms: int | None = None
    current_kline_open_ms: int | None = None
    current_base_volume: float = 0.0
    current_quote_volume: float = 0.0
    error: str | None = None

    def committed_vwap(self) -> float | None:
        if self.base_volume <= 0:
            return None
        return self.quote_volume / self.base_volume

    def live_vwap(self) -> float | None:
        base = self.base_volume + max(self.current_base_volume, 0.0)
        quote = self.quote_volume + max(self.current_quote_volume, 0.0)
        if base <= 0:
            return None
        return quote / base

    def diff_pct(self) -> float | None:
        if self.price is None or self.vwap is None or self.vwap <= 0:
            return None
        return ((self.price - self.vwap) / self.vwap) * 100.0

    def above_seconds(self, ref: datetime) -> int:
        if self.above_since is None:
            return 0
        return max(0, int((ref - self.above_since).total_seconds()))


class VwapTracker:
    def __init__(self, db: AlertDatabase, cfg: Settings = settings) -> None:
        self.db = db
        self.settings = cfg
        self.states: dict[str, SymbolState] = {}
        self.symbols: list[str] = []
        self.session_start = session_start(now_tz(cfg.tz), cfg.tz, cfg.reset_hour, cfg.reset_minute)
        self.started_at: datetime | None = None
        self.last_symbol_refresh: datetime | None = None
        self.last_bootstrap_finished: datetime | None = None
        self.last_message_at: datetime | None = None
        self.running = False
        self.ws_tasks: list[asyncio.Task[Any]] = []
        self.reset_task: asyncio.Task[Any] | None = None
        self.symbol_refresh_task: asyncio.Task[Any] | None = None
        self.lock = asyncio.Lock()
        self.ws_connected_count = 0
        self.ws_error_count = 0
        self.bootstrap_errors: list[str] = []

    async def start(self) -> None:
        if self.running:
            return
        self.running = True
        self.started_at = now_tz(self.settings.tz)
        await self.refresh_symbols_and_bootstrap(initial=True)
        self.reset_task = asyncio.create_task(self._reset_loop(), name="vwap-reset-loop")
        self.symbol_refresh_task = asyncio.create_task(self._symbol_refresh_loop(), name="symbol-refresh-loop")
        self._start_websockets()

    async def stop(self) -> None:
        self.running = False
        tasks = list(self.ws_tasks)
        if self.reset_task:
            tasks.append(self.reset_task)
        if self.symbol_refresh_task:
            tasks.append(self.symbol_refresh_task)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.ws_tasks.clear()

    async def refresh_symbols_and_bootstrap(self, *, initial: bool = False) -> None:
        symbols = await fetch_usdt_perpetual_symbols(self.settings)
        async with self.lock:
            added = [s for s in symbols if s not in self.states]
            removed = [s for s in self.states if s not in symbols]
            for s in added:
                self.states[s] = SymbolState(symbol=s)
            for s in removed:
                self.states.pop(s, None)
            self.symbols = symbols
            self.last_symbol_refresh = now_tz(self.settings.tz)

        if initial or added:
            await self.bootstrap_symbols(symbols if initial else added)

    async def bootstrap_symbols(self, symbols: list[str]) -> None:
        """Initialize VWAP with closed 1m candles from session start to last closed minute."""
        if not symbols:
            return
        start_ms = to_ms(self.session_start)
        end_ms = floor_minute_ms(now_tz(self.settings.tz)) - 1
        if end_ms <= start_ms:
            self.last_bootstrap_finished = now_tz(self.settings.tz)
            return

        timeout = aiohttp.ClientTimeout(total=45)
        sem = asyncio.Semaphore(self.settings.bootstrap_concurrency)
        self.bootstrap_errors.clear()

        async with aiohttp.ClientSession(timeout=timeout) as session:
            async def one(symbol: str) -> None:
                await self._bootstrap_one(session, sem, symbol, start_ms, end_ms)

            await asyncio.gather(*(one(s) for s in symbols))

        self.last_bootstrap_finished = now_tz(self.settings.tz)

    async def _bootstrap_one(
        self,
        session: aiohttp.ClientSession,
        sem: asyncio.Semaphore,
        symbol: str,
        start_ms: int,
        end_ms: int,
    ) -> None:
        url = f"{self.settings.rest_base.rstrip('/')}/fapi/v1/klines"
        params = {
            "symbol": symbol,
            "interval": self.settings.kline_interval,
            "startTime": start_ms,
            "endTime": end_ms,
            "limit": 1500,
        }
        for attempt in range(4):
            try:
                async with sem:
                    async with session.get(url, params=params) as resp:
                        if resp.status in {418, 429}:
                            await asyncio.sleep(2 + attempt * 3)
                            continue
                        resp.raise_for_status()
                        rows = await resp.json()
                base = 0.0
                quote = 0.0
                last_open_ms = None
                for row in rows:
                    # Binance kline format: [openTime, open, high, low, close, volume, closeTime, quoteAssetVolume, ...]
                    try:
                        open_ms = int(row[0])
                        close_ms = int(row[6])
                        if open_ms < start_ms or close_ms > end_ms:
                            continue
                        volume = float(row[5])
                        quote_volume = float(row[7])
                    except (TypeError, ValueError, IndexError):
                        continue
                    if volume > 0 and quote_volume > 0:
                        base += volume
                        quote += quote_volume
                        last_open_ms = open_ms

                async with self.lock:
                    st = self.states.get(symbol)
                    if st is not None:
                        st.base_volume = base
                        st.quote_volume = quote
                        st.vwap = st.committed_vwap()
                        st.last_closed_kline_open_ms = last_open_ms
                        st.error = None
                return
            except Exception as exc:  # noqa: BLE001 - log and retry network/API issues
                if attempt == 3:
                    msg = f"{symbol}: bootstrap failed: {exc}"
                    logger.warning(msg)
                    self.bootstrap_errors.append(msg)
                    async with self.lock:
                        st = self.states.get(symbol)
                        if st is not None:
                            st.error = str(exc)
                await asyncio.sleep(1 + attempt * 2)

    def _start_websockets(self) -> None:
        for task in self.ws_tasks:
            task.cancel()
        self.ws_tasks.clear()
        chunks = [self.symbols[i : i + self.settings.stream_chunk_size] for i in range(0, len(self.symbols), self.settings.stream_chunk_size)]
        for index, chunk in enumerate(chunks, start=1):
            streams = [f"{s.lower()}@kline_{self.settings.kline_interval}" for s in chunk]
            self.ws_tasks.append(asyncio.create_task(self._run_ws_chunk(index, streams), name=f"ws-chunk-{index}"))

    async def _run_ws_chunk(self, index: int, streams: list[str]) -> None:
        if not streams:
            return
        url = self.settings.ws_base + "/".join(streams)
        while self.running:
            try:
                logger.info("Connecting websocket chunk %s with %s streams", index, len(streams))
                async with websockets.connect(
                    url,
                    ping_interval=120,
                    ping_timeout=30,
                    close_timeout=10,
                    max_queue=4096,
                ) as ws:
                    self.ws_connected_count += 1
                    async for raw in ws:
                        if not self.running:
                            break
                        try:
                            payload = json.loads(raw)
                            data = payload.get("data", payload)
                            if data.get("e") == "kline":
                                await self._handle_kline(data)
                        except Exception as exc:  # noqa: BLE001
                            logger.debug("Bad websocket message on chunk %s: %s", index, exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.ws_error_count += 1
                logger.warning("Websocket chunk %s disconnected: %s", index, exc)
                await asyncio.sleep(5)

    async def _handle_kline(self, data: dict[str, Any]) -> None:
        k = data.get("k", {})
        symbol = str(k.get("s") or data.get("s") or "").upper()
        if not symbol:
            return

        try:
            price = float(k.get("c"))
            open_ms = int(k.get("t"))
            current_base = float(k.get("v", 0.0))
            current_quote = float(k.get("q", 0.0))
            is_closed = bool(k.get("x"))
        except (TypeError, ValueError):
            return

        now = now_tz(self.settings.tz)
        current_session_start = session_start(now, self.settings.tz, self.settings.reset_hour, self.settings.reset_minute)

        async with self.lock:
            if current_session_start != self.session_start:
                self._reset_all_locked(current_session_start)

            st = self.states.get(symbol)
            if st is None:
                return

            # Ignore candles that belong to the previous custom VWAP session.
            if open_ms < to_ms(self.session_start):
                return

            st.price = price
            st.current_kline_open_ms = open_ms
            st.current_base_volume = current_base
            st.current_quote_volume = current_quote
            st.vwap = st.live_vwap()
            st.last_update = now
            st.error = None
            self.last_message_at = now

            if is_closed and st.last_closed_kline_open_ms != open_ms:
                st.base_volume += max(current_base, 0.0)
                st.quote_volume += max(current_quote, 0.0)
                st.last_closed_kline_open_ms = open_ms
                st.current_base_volume = 0.0
                st.current_quote_volume = 0.0
                st.vwap = st.committed_vwap()

            await self._evaluate_alert_locked(st, now)

    async def _evaluate_alert_locked(self, st: SymbolState, now: datetime) -> None:
        if st.price is None or st.vwap is None or st.vwap <= 0:
            return

        is_above = st.price > st.vwap if self.settings.price_above_strict else st.price >= st.vwap
        if is_above:
            if st.above_since is None:
                st.above_since = now
                st.alert_active = False
            elapsed = st.above_seconds(now)
            if elapsed >= self.settings.alert_after_seconds and not st.alert_active:
                diff = st.diff_pct() or 0.0
                alert_id = self.db.insert_alert(
                    symbol=st.symbol,
                    price=float(st.price),
                    vwap=float(st.vwap),
                    diff_pct=float(diff),
                    alerted_at=iso(now) or "",
                    above_since=iso(st.above_since),
                    session_start=iso(self.session_start) or "",
                )
                st.last_alert_id = alert_id
                st.last_alert_at = now
                st.alert_active = True
        else:
            st.above_since = None
            st.alert_active = False

    async def _reset_loop(self) -> None:
        while self.running:
            now = now_tz(self.settings.tz)
            next_reset = next_session_start(now, self.settings.tz, self.settings.reset_hour, self.settings.reset_minute)
            sleep_for = max(1, int((next_reset - now).total_seconds()))
            await asyncio.sleep(min(sleep_for, 60))
            new_session = session_start(now_tz(self.settings.tz), self.settings.tz, self.settings.reset_hour, self.settings.reset_minute)
            async with self.lock:
                if new_session != self.session_start:
                    self._reset_all_locked(new_session)

    async def _symbol_refresh_loop(self) -> None:
        while self.running:
            await asyncio.sleep(60 * 60)
            try:
                old = set(self.symbols)
                await self.refresh_symbols_and_bootstrap(initial=False)
                if set(self.symbols) != old:
                    self._start_websockets()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Symbol refresh failed: %s", exc)

    def _reset_all_locked(self, new_session: datetime) -> None:
        logger.info("VWAP session reset: %s", new_session)
        self.session_start = new_session
        for st in self.states.values():
            st.base_volume = 0.0
            st.quote_volume = 0.0
            st.vwap = None
            st.above_since = None
            st.alert_active = False
            st.current_base_volume = 0.0
            st.current_quote_volume = 0.0
            st.current_kline_open_ms = None
            st.last_closed_kline_open_ms = None
            st.error = None

    async def snapshot(self) -> dict[str, Any]:
        now = now_tz(self.settings.tz)
        async with self.lock:
            states = list(self.states.values())
            active = []
            above_count = 0
            with_price = 0
            for st in states:
                if st.price is not None:
                    with_price += 1
                diff = st.diff_pct()
                is_above = bool(st.price is not None and st.vwap is not None and st.price > st.vwap)
                if is_above:
                    above_count += 1
                    active.append(
                        {
                            "symbol": st.symbol,
                            "price": st.price,
                            "vwap": st.vwap,
                            "diff_pct": diff,
                            "above_seconds": st.above_seconds(now),
                            "above_since": iso(st.above_since),
                            "alert_active": st.alert_active,
                            "last_update": iso(st.last_update),
                        }
                    )

            active.sort(key=lambda x: (x["above_seconds"], x.get("diff_pct") or 0), reverse=True)
            top_diff = sorted(active, key=lambda x: x.get("diff_pct") or -999, reverse=True)[:50]
            recent_alerts = self.db.latest_alerts(100)
            return {
                "app_name": self.settings.app_name,
                "running": self.running,
                "timezone": self.settings.timezone_name,
                "reset_time": f"{self.settings.reset_hour:02d}:{self.settings.reset_minute:02d}",
                "alert_after_minutes": self.settings.alert_after_minutes,
                "session_start": iso(self.session_start),
                "next_reset": iso(next_session_start(now, self.settings.tz, self.settings.reset_hour, self.settings.reset_minute)),
                "now": iso(now),
                "started_at": iso(self.started_at),
                "last_message_at": iso(self.last_message_at),
                "last_symbol_refresh": iso(self.last_symbol_refresh),
                "last_bootstrap_finished": iso(self.last_bootstrap_finished),
                "symbol_count": len(self.symbols),
                "symbols_with_price": with_price,
                "above_count": above_count,
                "active_above": active[:250],
                "top_diff": top_diff,
                "recent_alerts": recent_alerts,
                "alert_count": self.db.count_alerts(),
                "ws_task_count": len(self.ws_tasks),
                "ws_connected_count": self.ws_connected_count,
                "ws_error_count": self.ws_error_count,
                "bootstrap_errors": self.bootstrap_errors[-20:],
                "exclude_symbols": sorted(self.settings.exclude_set),
            }
