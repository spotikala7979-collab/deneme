from __future__ import annotations

import aiohttp

from .config import Settings


async def fetch_usdt_perpetual_symbols(settings: Settings) -> list[str]:
    """Fetch active Binance USDⓈ-M Futures USDT perpetual symbols."""
    url = f"{settings.rest_base.rstrip('/')}/fapi/v1/exchangeInfo"
    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url) as resp:
            resp.raise_for_status()
            payload = await resp.json()

    include = settings.include_set
    exclude = settings.exclude_set
    symbols: list[str] = []
    for item in payload.get("symbols", []):
        symbol = item.get("symbol", "").upper()
        if not symbol:
            continue
        if include and symbol not in include:
            continue
        if symbol in exclude:
            continue
        if item.get("status") != "TRADING":
            continue
        if item.get("contractType") != "PERPETUAL":
            continue
        if item.get("quoteAsset") != "USDT":
            continue
        symbols.append(symbol)

    return sorted(set(symbols))
