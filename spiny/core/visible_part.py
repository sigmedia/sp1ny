"""Plugins analysing only the visible part of the signal, live: in the background, as the view and the panel change"""

from __future__ import annotations

import dataclasses
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets, isQObjectAlive

from .plugin_management import DEFAULT_MAX_DURATION, DataController
from .wav import player


class _AnalysisSignals(QtCore.QObject):
    """Carries the end of a background analysis to the GUI thread

    A signal emitted from a worker thread is delivered (queued) in the thread of the receiver, so the
    result is always handled by the GUI thread.
    """

    finished = QtCore.Signal(object)


class VisiblePartController(DataController):
    """Controller of a plugin which analyses only the visible part of the signal (and a margin), live

    - A change of the visible range or of the panel starts a new analysis in a background thread, after a short delay:
      the current result stays visible until the new one is ready, and an analysis asked for in the meantime waits for
      it (only the latest is kept), so the view keeps being updated during a drag. Nothing is computed if the current
      result covers the view and half of its margin.
    - When the visible range is longer than `max_duration` (set by the general group of the data tab, see
      `setMaxDuration`), nothing is computed: the result is freed and a message is shown instead, until the user zooms
      in.
    - When the equalizer is shown on the visualisation (see Equalizer.visualisationBands), its bands are part of the
      settings which have an `equalizer` field: a change of the equalizer starts a new analysis. A plugin which shows
      the equalizer otherwise (the spectrograms change their levels) overrides `_onEqualizerChanged`.

    A subclass gives the settings of its panel (`_panelSettings`), the analysis of a part of the signal (`_compute`) and
    builds its panel, where `_status` is a label showing the progress and the errors. Its extractor has `settings`,
    `covers(settings, start_time, end_time)`, `setResult(settings, result)` and `extract(start_time, end_time)`.

    Parameters
    ----------
    name : str
        The name of the plugin
    extractor : Any
        The extractor, see above
    widget : spiny.gui.widgets.DataWidget
        The widget rendering the result
    overlays : collection(str) or "all", optional
        The overlays which can be drawn on the result. (default: none)

    Attributes
    ----------
    max_duration : int
        The longest visible range which is analysed, in seconds
    """

    #: Delay between a change of the view or of a setting and the analysis: gathers one burst of mouse events
    ANALYSIS_DELAY_MS = 30

    #: The part analysed on each side of the view, as a fraction of its width and in seconds at most
    MARGIN_FRACTION = 0.5
    MAX_MARGIN = 30.0

    def __init__(self, name: str, extractor: Any, widget: Any, overlays: Any = ()) -> None:
        super().__init__(name, extractor, widget, overlays=overlays)
        self._default_settings = extractor.settings
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._signals = _AnalysisSignals()
        self._signals.finished.connect(self._onAnalysisFinished)

        # NOTE: not restarted by a change: during a drag, the view must keep being updated
        self._analysis_timer = QtCore.QTimer()
        self._analysis_timer.setSingleShot(True)
        self._analysis_timer.setInterval(self.ANALYSIS_DELAY_MS)
        self._analysis_timer.timeout.connect(self._requestAnalysis)

        self.max_duration = DEFAULT_MAX_DURATION
        self._active = False  # True while the plugin is displayed
        self._wav_plot = None
        self._generation = 0  # incremented by every new analysis: only the latest one is shown
        self._running = False
        self._pending: tuple[Any, float, float] | None = None  # requested during another analysis
        self._panel: QtWidgets.QWidget | None = None
        self._status: QtWidgets.QLabel | None = None
        player.equalizer.listeners.append(self._onEqualizerChanged)

    def _panelSettings(self) -> Any:
        """Read the settings of the analysis in the panel (the current ones if the panel does not exist)

        Returns
        -------
        Any
            The settings

        Raises
        ------
        ValueError
            if a value of the panel is not valid
        """
        return self._extractor.settings

    def _analysisSettings(self) -> Any:
        """Give the settings of the next analysis: those of the panel, with the equalizer if it is shown

        Returns
        -------
        Any
            The settings

        Raises
        ------
        ValueError
            if a value of the panel is not valid
        """
        settings = self._panelSettings()
        if not hasattr(settings, "equalizer"):
            return settings
        return dataclasses.replace(settings, equalizer=player.equalizer.visualisationBands())

    def _onEqualizerChanged(self) -> None:
        """Follow a change of the equalizer: a new analysis, if it is shown on the visualisation"""
        self._scheduleAnalysis()

    def _previousResult(self, settings: Any) -> Any:
        """Give the current result if the next analysis can reuse it (in the GUI thread)

        Parameters
        ----------
        settings : Any
            The settings of the next analysis

        Returns
        -------
        Any
            The result to reuse, None if there is none
        """
        return None

    def _compute(self, settings: Any, start_time: float, end_time: float, previous: Any) -> Any:
        """Analyse a part of the loaded signal (in the background thread: it must only read its arguments)

        Parameters
        ----------
        settings : Any
            The settings of the analysis
        start_time : float
            The start of the part, in seconds
        end_time : float
            The end of the part, in seconds
        previous : Any
            The result to reuse, see `_previousResult`

        Returns
        -------
        Any
            The result, given to the extractor with `setResult`

        Raises
        ------
        ValueError
            if the part cannot be analysed: the message is shown in the panel
        """
        raise NotImplementedError

    def resetConfiguration(self) -> None:
        """Go back to the default settings"""
        self._cancelAnalyses()
        self._extractor.settings = self._default_settings

    def setWavPlot(self, wav_plot: pg.PlotWidget) -> None:
        """Define the waveform plot: it gives the time axis, so its visible range is the one to analyse

        Parameters
        ----------
        wav_plot : pg.PlotWidget
            The waveform plot
        """
        if wav_plot is not self._wav_plot:  # this method is called every time the plugin is selected
            wav_plot.getViewBox().sigXRangeChanged.connect(self._scheduleAnalysis)
        super().setWavPlot(wav_plot)

    def extract(self) -> None:
        """Show the result for the visible range now (blocking), with the settings of the panel

        Used when the plugin is selected or a new signal is loaded. A problem is shown over the plot and in the panel.
        """
        self._active = True
        self._cancelAnalyses()
        start_time, end_time = self._visibleRange()
        if end_time - start_time > self.max_duration:
            self._hideResult(end_time - start_time)
        else:
            self._widget.setMessage("")
            try:
                self._extractor.settings = self._analysisSettings()
                self._extractor.extract(start_time, end_time)
            except ValueError as ex:
                super().release()  # NOTE: nothing to show
                self._widget.setMessage(str(ex))
                self._setStatus(str(ex))
                return
        self.refresh()

    def release(self) -> None:
        """Free the result and drop the background analyses (the plugin is not displayed anymore)"""
        self._active = False
        self._analysis_timer.stop()
        self._cancelAnalyses()
        super().release()

    def setMaxDuration(self, duration: int) -> None:
        """Change the longest visible range which is analysed

        Parameters
        ----------
        duration : int
            The new maximum, in seconds
        """
        self.max_duration = duration
        super().setMaxDuration(duration)
        self._scheduleAnalysis()

    def _visibleRange(self) -> tuple[float, float]:
        """Return the part of the signal which is visible

        Returns
        -------
        tuple(float, float)
            The (start, end) times, in seconds
        """
        (start_time, end_time), _ = self._wav_plot.getViewBox().viewRange()
        return max(start_time, 0.0), min(end_time, player.duration)

    def _cancelAnalyses(self) -> None:
        """Make the analysis in progress outdated and forget the one waiting"""
        self._generation += 1
        self._pending = None

    def _hideResult(self, visible_duration: float) -> None:
        """Free the result and explain why it is not shown

        Parameters
        ----------
        visible_duration : float
            The duration of the visible range, in seconds
        """
        super().release()
        self._widget.setMessage(
            f"The visible part lasts {visible_duration:.1f} s, more than the maximum of {self.max_duration} s.\n"
            "Zoom in to see it, or raise the maximum in the general group above."
        )

    def _scheduleAnalysis(self, *args: Any) -> None:
        """Start the delay before the next analysis, if it is not running already

        Parameters
        ----------
        args : list
            The arguments of the signal triggering the update (unused)
        """
        if self._active and not self._analysis_timer.isActive():
            self._analysis_timer.start()

    def _requestAnalysis(self) -> None:
        """Bring the result up to date with the visible range and the panel, in the background

        If an analysis is already running, the request waits for it to finish (only the latest request is kept).
        """
        start_time, end_time = self._visibleRange()
        if end_time - start_time > self.max_duration:
            self._cancelAnalyses()
            self._hideResult(end_time - start_time)
            return

        self._widget.setMessage("")
        try:
            settings = self._analysisSettings()
        except ValueError as ex:
            self._setStatus(str(ex))
            return
        margin = min((end_time - start_time) * self.MARGIN_FRACTION, self.MAX_MARGIN)
        # NOTE: half of the margin is enough to wait for: the rest is seen while the next analysis is running
        needed = max(start_time - margin / 2, 0.0), min(end_time + margin / 2, player.duration)
        if self._extractor.covers(settings, *needed) and not self._running:
            self._setStatus("")
            return  # nothing would change
        self._pending = (settings, max(start_time - margin, 0.0), min(end_time + margin, player.duration))
        if not self._running:
            self._startAnalysis()

    def _startAnalysis(self) -> None:
        """Start the pending analysis in the background thread"""
        if self._pending is None:
            return
        settings, start_time, end_time = self._pending
        self._pending = None
        self._generation += 1
        generation = self._generation
        self._running = True
        self._setStatus("Updating…")
        future = self._executor.submit(self._compute, settings, start_time, end_time, self._previousResult(settings))
        future.add_done_callback(lambda done: self._signals.finished.emit((generation, settings, done)))

    def _onAnalysisFinished(self, result: tuple[int, Any, Future]) -> None:
        """Show the result of a background analysis, unless it is outdated (runs in the GUI thread)

        Parameters
        ----------
        result : tuple(int, Any, Future)
            The generation of the analysis, its settings and its future
        """
        generation, settings, future = result
        self._running = False
        self._setStatus("")
        if generation == self._generation:
            try:
                self._extractor.setResult(settings, future.result())
                self.refresh()
            except ValueError as ex:
                self._setStatus(str(ex))
        if self._pending is not None:
            self._startAnalysis()

    def _setStatus(self, text: str) -> None:
        """Show the progress or a problem of the analysis in the panel (if it exists)

        Parameters
        ----------
        text : str
            The text, empty to clear it
        """
        if self._panelIsAlive() and self._status is not None:
            self._status.setText(text)

    def _panelIsAlive(self) -> bool:
        """Tell if the panel exists: it is destroyed when another plugin is selected

        Returns
        -------
        bool
            True if the panel widgets can be used
        """
        return self._panel is not None and isQObjectAlive(self._panel)
