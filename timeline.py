# -*- coding: utf-8 -*-
"""Таймлайн с двумя маркерами для выбора фрагмента ролика.

Виджет не хранит значения фрагмента: он показывает диапазон и сообщает
о перемещении маркеров через callback. Источник истины — поля ввода на
вкладке «Формат», поэтому разбор и проверка времени остаются в одном месте.

Шкала работает в целых секундах: на длинном ролике один пиксель всё равно
закрывает несколько секунд, а точные значения удобнее вводить в полях или
подгонять стрелками.
"""

from __future__ import annotations

import logging
import tkinter as tk
from typing import Callable

LOGGER = logging.getLogger("media_downloader.timeline")

PAD = 12
HANDLE_RADIUS = 7
TRACK_WIDTH = 6
MIN_GAP = 1.0
DEFAULT_HEIGHT = 34

_DEFAULT_COLORS = {
    "surface": "#1b2028",
    "track": "#283140",
    "border": "#2c3441",
    "accent": "#4d8dff",
    "text": "#e7ebf0",
    "muted": "#98a3b3",
    "on_accent": "#101318",
}


def clamp(value: float, low: float, high: float) -> float:
    """Ограничивает значение отрезком."""
    return max(low, min(high, value))


def value_at_x(x: float, width: int, duration: float, pad: int = PAD) -> float:
    """Время под курсором для дорожки шириной ``width``."""
    if duration <= 0:
        return 0.0
    usable = max(1, width - 2 * pad)
    return clamp((x - pad) / usable, 0.0, 1.0) * duration


def x_at_value(value: float, width: int, duration: float, pad: int = PAD) -> float:
    """Координата на дорожке для момента времени."""
    usable = max(1, width - 2 * pad)
    ratio = 0.0 if duration <= 0 else clamp(value / duration, 0.0, 1.0)
    return pad + ratio * usable


def clamp_range(
    start: float, end: float | None, duration: float, min_gap: float = MIN_GAP
) -> tuple[float, float]:
    """Приводит начало и конец к допустимым границам ролика.

    ``end=None`` означает «до конца». Маркеры не могут сойтись ближе
    ``min_gap`` секунд, иначе фрагмент получится пустым.
    """
    duration = max(0.0, float(duration or 0.0))
    if duration <= 0:
        return 0.0, 0.0
    start = clamp(float(start or 0.0), 0.0, max(0.0, duration - min_gap))
    stop = duration if end is None else clamp(float(end), start + min_gap, duration)
    return start, stop


def format_span(seconds: float) -> str:
    """Короткая подпись длительности для шкалы: ``10 с``, ``1:23``, ``1:02:03``."""
    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    if minutes:
        return f"{minutes}:{secs:02d}"
    return f"{secs} с"


class RangeSlider(tk.Frame):
    """Шкала с маркерами начала и конца фрагмента."""

    def __init__(
        self,
        master,
        *,
        colors: dict | None = None,
        on_change: Callable[[float, float], None] | None = None,
        height: int = DEFAULT_HEIGHT,
        **kwargs,
    ):
        palette = dict(_DEFAULT_COLORS)
        palette.update(colors or {})
        super().__init__(master, bg=palette["surface"], **kwargs)
        self._colors = palette
        self._on_change = on_change
        self._duration = 0.0
        self._start = 0.0
        self._end = 0.0
        self._enabled = False
        self._active = "start"
        self._dragging = False
        self.canvas = tk.Canvas(
            self,
            height=height,
            bg=palette["surface"],
            highlightthickness=0,
            bd=0,
            takefocus=1,
        )
        self.canvas.pack(fill="x", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<Button-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Motion>", self._on_hover)
        self.canvas.bind("<Leave>", lambda _e: self.canvas.configure(cursor="arrow"))
        self.canvas.bind("<Left>", lambda e: self._nudge(-self._step(e)))
        self.canvas.bind("<Right>", lambda e: self._nudge(self._step(e)))
        self.canvas.bind("<Home>", lambda _e: self._jump(0.0))
        self.canvas.bind("<End>", lambda _e: self._jump(self._duration))
        self.canvas.bind("<Prior>", lambda _e: self._nudge(-60.0))
        self.canvas.bind("<Next>", lambda _e: self._nudge(60.0))
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self._redraw()

    # ---------- состояние ----------

    def set_duration(self, seconds: float) -> None:
        """Задаёт длительность ролика; 0 выключает шкалу."""
        self._duration = max(0.0, float(seconds or 0.0))
        if self._usable():
            self._start, self._end = clamp_range(self._start, self._end, self._duration)
        else:
            self._start, self._end = 0.0, self._duration
        self._redraw()

    def set_enabled(self, value: bool) -> None:
        self._enabled = bool(value)
        if not self._enabled:
            self._dragging = False
        self._redraw()

    def set_range(self, start: float, end: float | None = None) -> None:
        """Показывает диапазон; ``end=None`` — до конца ролика."""
        self._start, self._end = clamp_range(start, end, self._duration)
        self._redraw()

    def get_range(self) -> tuple[float, float]:
        return self._start, self._end

    def can_select(self) -> bool:
        """Можно ли сейчас двигать маркеры."""
        return self._usable()

    def focus_canvas(self) -> None:
        self.canvas.focus_set()

    # ---------- события ----------

    def _usable(self) -> bool:
        return self._enabled and self._duration > 2 * MIN_GAP

    def _track_width(self) -> int:
        return max(int(self.canvas.winfo_width()), 1)

    def _hit_handle(self, x: float) -> str:
        width = self._track_width()
        x_start = x_at_value(self._start, width, self._duration)
        x_end = x_at_value(self._end, width, self._duration)
        return "start" if abs(x - x_start) <= abs(x - x_end) else "end"

    def _on_press(self, event) -> None:
        if not self._usable():
            return
        self.canvas.focus_set()
        self._active = self._hit_handle(event.x)
        self._dragging = True
        self._move_to(event.x)

    def _on_drag(self, event) -> None:
        if not self._dragging:
            return
        self._move_to(event.x)

    def _on_release(self, _event) -> None:
        self._dragging = False

    def _on_hover(self, event) -> None:
        if not self._usable() or self._dragging:
            return
        width = self._track_width()
        near_start = abs(event.x - x_at_value(self._start, width, self._duration))
        near_end = abs(event.x - x_at_value(self._end, width, self._duration))
        near = min(near_start, near_end) <= HANDLE_RADIUS + 4
        self.canvas.configure(cursor="hand2" if near else "arrow")

    def _on_wheel(self, event) -> str:
        if not self._usable():
            return "break"
        step = 10.0 if (event.state & 0x0001) else 1.0
        self._nudge(step if event.delta > 0 else -step)
        return "break"

    @staticmethod
    def _step(event) -> float:
        return 10.0 if (event.state & 0x0001) else 1.0

    def _nudge(self, step: float) -> None:
        if not self._usable():
            return
        value = self._start if self._active == "start" else self._end
        self._set_active(value + step)

    def _jump(self, value: float) -> None:
        if not self._usable():
            return
        self._set_active(value)

    def _move_to(self, x: float) -> None:
        value = value_at_x(x, self._track_width(), self._duration)
        self._set_active(value)

    def _set_active(self, value: float) -> None:
        value = round(float(value))
        if self._active == "start":
            self._start = clamp(value, 0.0, max(0.0, self._end - MIN_GAP))
        else:
            self._end = clamp(value, min(self._duration, self._start + MIN_GAP), self._duration)
        self._redraw()
        self._notify()

    def _notify(self) -> None:
        if self._on_change is None:
            return
        try:
            self._on_change(self._start, self._end)
        except Exception:
            LOGGER.exception("Timeline change handler failed")

    # ---------- отрисовка ----------

    def _redraw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 1)
        height = max(canvas.winfo_height(), 1)
        y = height // 2
        if not self._usable():
            canvas.create_line(
                PAD, y, max(PAD + 1, width - PAD), y,
                width=TRACK_WIDTH, fill=self._colors["border"], capstyle=tk.ROUND,
            )
            return
        x_start = x_at_value(self._start, width, self._duration)
        x_end = x_at_value(self._end, width, self._duration)
        canvas.create_line(
            PAD, y, width - PAD, y,
            width=TRACK_WIDTH, fill=self._colors["track"], capstyle=tk.ROUND,
        )
        canvas.create_line(
            x_start, y, x_end, y,
            width=TRACK_WIDTH, fill=self._colors["accent"], capstyle=tk.ROUND,
        )
        if x_end - x_start >= 46:
            canvas.create_text(
                (x_start + x_end) / 2, y,
                text=format_span(self._end - self._start),
                fill=self._colors["on_accent"], font=("Segoe UI", 8),
            )
        for name, x in (("start", x_start), ("end", x_end)):
            active = name == self._active
            radius = HANDLE_RADIUS + (1 if active else 0)
            canvas.create_oval(
                x - radius, y - radius, x + radius, y + radius,
                fill=self._colors["accent"],
                outline=self._colors["text"] if active else self._colors["surface"],
                width=2 if active else 1,
            )
