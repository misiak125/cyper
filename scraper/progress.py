import asyncio
import contextlib
import shutil
import sys
from datetime import datetime, timedelta

from tqdm import tqdm
from tqdm.contrib.logging import logging_redirect_tqdm


BAR_FORMAT = (
    "{desc}: {percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt} "
    "[{elapsed} < {remaining}, koniec ok. {finish}]"
)


def _format_finish(remaining_s: float | None) -> str:
    """zamienia pozostałe sekundy na godzinę zakończenia (z dniem, jeśli to nie dziś)"""
    if remaining_s is None:
        return "--:--"
    now = datetime.now()
    finish = now + timedelta(seconds=remaining_s)
    if finish.date() == now.date():
        return finish.strftime("%H:%M")
    return finish.strftime("%d.%m %H:%M")


class _ProgressBar(tqdm):
    """tqdm z dodatkowym polem {finish} - estymowaną godziną zakończenia pracy"""

    @property
    def format_dict(self):
        d = super().format_dict
        n, total, elapsed = d["n"], d["total"], d["elapsed"]

        # średnie tempo od startu - stabilniejsze niż chwilowe przy wielu sklepach naraz
        rate = n / elapsed if n and elapsed else None
        remaining_s = (total - n) / rate if rate and total else None

        d["finish"] = _format_finish(remaining_s)

        # szerokość z terminala; gdy ten zgłasza 0 kolumn, używamy wartości zapasowej
        d["ncols"] = shutil.get_terminal_size((100, 24)).columns
        return d


class ScrapeProgress:
    """
    pasek postępu przypięty do dołu terminala;
    logi wypisywane w trakcie pracy pojawiają się nad nim
    """

    def __init__(self, total: int, desc: str = "Postęp", refresh_interval: float = 1.0):
        self.total = total
        self.desc = desc
        self.refresh_interval = refresh_interval
        self.bar = None
        self._refresh_task = None
        self._stack = contextlib.ExitStack()

    async def __aenter__(self):
        self.bar = self._stack.enter_context(_ProgressBar(
            total=self.total,
            desc=self.desc,
            bar_format=BAR_FORMAT,
            file=sys.stdout,
            smoothing=0,
            leave=True,
        ))
        # logi przechodzą przez tqdm.write, więc nie rozrywają paska
        self._stack.enter_context(logging_redirect_tqdm(tqdm_class=_ProgressBar))
        self._refresh_task = asyncio.create_task(self._refresh_loop())
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self._refresh_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._refresh_task
        self.bar.refresh()
        self._stack.close()
        return False

    async def _refresh_loop(self):
        """odświeża pasek co sekundę, żeby czas i estymacja zmieniały się także między zadaniami"""
        while True:
            await asyncio.sleep(self.refresh_interval)
            self.bar.refresh()

    def advance(self, n: int = 1):
        """oznacza n kolejnych par (sklep, produkt) jako przetworzone"""
        self.bar.update(n)

    def skip(self, n: int):
        """usuwa z puli n zadań, które nie zostaną wykonane (np. sklep został porzucony)"""
        if n <= 0:
            return
        self.bar.total = max(self.bar.n, self.bar.total - n)
        self.bar.refresh()
