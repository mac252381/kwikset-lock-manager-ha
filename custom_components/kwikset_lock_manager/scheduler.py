"""Schedule registration helpers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval


def async_start_reconcile_timer(
    hass: HomeAssistant,
    interval_seconds: int,
    action: Callable[[], Awaitable[None]],
) -> Callable[[], None]:
    """Start a periodic schedule reconciliation timer."""

    async def _run(_now) -> None:
        await action()

    return async_track_time_interval(hass, _run, timedelta(seconds=max(60, interval_seconds)))
