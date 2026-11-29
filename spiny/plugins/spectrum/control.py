"""Controller of the spectrogram plugin: its control panel and the analysis in the background"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from pyqtgraph.Qt import QtCore, QtWidgets

from spiny.core import player
from spiny.core.visible_part import VisiblePartController
from spiny.gui.helpers.widgets import LabelledSlider

from .extractor import (
    DB_FLOOR,
    DEFAULT_DB_RANGE,
    WINDOW_SHAPES,
    SpectrogramSettings,
    SpectrogramSlice,
    SpectrumExtractor,
    compute_spectrogram,
)

if TYPE_CHECKING:
    from .visualisation import SpectrogramPlotWidget


class SpectrumController(VisiblePartController):
    """Controller of a spectrogram plugin: only the visible part of the signal is analysed, live

    - The display settings (frequency range, maximum level, dynamic range) are applied instantly.
    - A change of the visible range or of an analysis setting (window, window length, time step) starts a new analysis
      in the background (see VisiblePartController), which only computes the frames it does not have yet.

    Parameters
    ----------
    extractor : SpectrumExtractor
        The spectrogram extractor
    widget : SpectrogramPlotWidget
        The widget rendering the spectrogram
    name : str, optional
        The name of the plugin. (default: "Spectrogram")
    """

    _extractor: SpectrumExtractor

    def __init__(self, extractor: SpectrumExtractor, widget: SpectrogramPlotWidget, name: str = "Spectrogram") -> None:
        super().__init__(name, extractor, widget, overlays="all")

    def resetConfiguration(self) -> None:
        """Go back to the default analysis and display range"""
        super().resetConfiguration()
        self._widget.frequency_range = (0.0, self._extractor.settings.max_frequency)
        self._widget.db_range = DEFAULT_DB_RANGE

    def _onEqualizerChanged(self) -> None:
        """Draw the spectrogram again: the equalizer changes its levels (see SpectrogramPlotWidget.refresh)"""
        if self._active:
            self.refresh()

    def _previousResult(self, settings: SpectrogramSettings) -> SpectrogramSlice | None:
        """Give the current spectrogram if it has the same settings: its frames are not computed again

        Parameters
        ----------
        settings : SpectrogramSettings
            The settings of the next analysis

        Returns
        -------
        SpectrogramSlice or None
            The spectrogram to reuse
        """
        return self._extractor.spectrogram if settings == self._extractor.settings else None

    def _compute(
        self, settings: SpectrogramSettings, start_time: float, end_time: float, previous: SpectrogramSlice | None
    ) -> SpectrogramSlice:
        """Compute the spectrogram of a part of the loaded signal (in the background thread)

        Parameters
        ----------
        settings : SpectrogramSettings
            The analysis settings
        start_time : float
            The start of the part, in seconds
        end_time : float
            The end of the part, in seconds
        previous : SpectrogramSlice or None
            The spectrogram whose frames are reused

        Returns
        -------
        SpectrogramSlice
            The spectrogram
        """
        return compute_spectrogram(player.signal[:, 0], player.sampling_rate, settings, start_time, end_time, previous)

    def setControlPanel(self, panel: QtWidgets.QLayout) -> None:
        """Add the spectrogram panel: display settings (instant) and analysis settings (in the background)

        The sliders start from the current settings, so they are kept when the panel is rebuilt.

        Parameters
        ----------
        panel : QtWidgets.QLayout
            The layout receiving the panel
        """
        settings = self._extractor.settings
        frequency_range = self._widget.frequency_range
        min_db, max_db = self._widget.db_range
        nyquist = player.sampling_rate // 2

        # Display: instant
        # NOTE: the ranges keep 100 Hz between the bounds, so that pushing one bound never leaves its range
        self._min_frequency = LabelledSlider(0, nyquist - 100, int(frequency_range[0]), lambda v: f"{v} Hz", step=50)
        self._max_frequency = LabelledSlider(100, nyquist, int(frequency_range[1]), lambda v: f"{v} Hz", step=50)
        self._max_level = LabelledSlider(-40, 0, int(max_db), lambda v: f"{v} dB")
        self._dynamic_range = LabelledSlider(10, int(-DB_FLOOR), int(max_db - min_db), lambda v: f"{v} dB")
        self._min_frequency.valueChanged.connect(self._onMinFrequencyChanged)
        self._max_frequency.valueChanged.connect(self._onMaxFrequencyChanged)
        self._max_level.valueChanged.connect(self._applyDisplay)
        self._dynamic_range.valueChanged.connect(self._applyDisplay)

        display_layout = QtWidgets.QFormLayout()
        display_layout.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapAllRows)  # wider sliders
        display_layout.addRow("Min frequency", self._min_frequency)
        display_layout.addRow("Max level", self._max_level)
        display_layout.addRow("Dynamic range", self._dynamic_range)
        display_box = QtWidgets.QGroupBox("Display")
        display_box.setLayout(display_layout)

        # Analysis: in the background, after a short delay
        self._frequency_step = LabelledSlider(1, 200, int(settings.frequency_step), lambda v: f"{v} Hz")
        self._window = QtWidgets.QComboBox()
        self._window.addItems(list(WINDOW_SHAPES))
        self._window.setCurrentText(settings.window)
        self._window_length = LabelledSlider(2, 100, int(settings.framelength), _describeWindowLength)
        self._time_step = LabelledSlider(1, 20, int(settings.frameshift), lambda v: f"{v} ms")
        self._frequency_step.valueChanged.connect(self._scheduleAnalysis)
        self._window.currentTextChanged.connect(self._scheduleAnalysis)
        self._window_length.valueChanged.connect(self._scheduleAnalysis)
        self._time_step.valueChanged.connect(self._scheduleAnalysis)

        analysis_layout = QtWidgets.QFormLayout()
        analysis_layout.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapAllRows)  # wider sliders
        analysis_layout.addRow("Window length", self._window_length)
        analysis_layout.addRow("Maximum frequency", self._max_frequency)
        analysis_layout.addRow("Time step", self._time_step)
        analysis_layout.addRow("Frequency step", self._frequency_step)
        analysis_layout.addRow("Window shape", self._window)
        analysis_box = QtWidgets.QGroupBox("Analysis")
        analysis_box.setLayout(analysis_layout)

        self._status = QtWidgets.QLabel("")
        self._status.setWordWrap(True)

        self._panel = QtWidgets.QGroupBox(self.name)
        layout = QtWidgets.QVBoxLayout(self._panel)
        layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        layout.addWidget(display_box)
        layout.addWidget(analysis_box)
        layout.addWidget(self._status)
        panel.addWidget(self._panel)

    def _panelSettings(self) -> SpectrogramSettings:
        """Read the analysis settings from the panel (the current ones if the panel does not exist)

        Returns
        -------
        SpectrogramSettings
            The settings
        """
        if not self._panelIsAlive():
            return self._extractor.settings
        return dataclasses.replace(
            self._extractor.settings,
            framelength=self._window_length.value(),
            max_frequency=self._max_frequency.value(),
            frameshift=self._time_step.value(),
            frequency_step=self._frequency_step.value(),
            window=self._window.currentText(),
        )

    def _onMinFrequencyChanged(self, value: int) -> None:
        """Keep the frequency range non-empty (by pushing the max frequency up), then apply it

        Parameters
        ----------
        value : int
            The new min frequency, in Hz
        """
        if value >= self._max_frequency.value():
            self._max_frequency.setValue(value + 50)  # applies the display through _onMaxFrequencyChanged
        else:
            self._applyDisplay()

    def _onMaxFrequencyChanged(self, value: int) -> None:
        """Keep the frequency range non-empty (by pushing the min frequency down), then apply it

        Parameters
        ----------
        value : int
            The new max frequency, in Hz
        """
        if value <= self._min_frequency.value():
            self._min_frequency.setValue(value - 50)  # applies the display through _onMinFrequencyChanged
        else:
            self._applyDisplay()

    def _applyDisplay(self) -> None:
        """Apply the display settings; a new maximum frequency also starts a new analysis"""
        max_frequency = self._max_frequency.value()
        max_level = self._max_level.value()
        db_range = (max(max_level - self._dynamic_range.value(), DB_FLOOR), max_level)
        self._widget.setDisplayRange((self._min_frequency.value(), max_frequency), db_range)
        if max_frequency != self._extractor.settings.max_frequency:
            self._scheduleAnalysis()


def _describeWindowLength(milliseconds: int) -> str:
    """Describe a window length, with the kind of spectrogram it gives

    Parameters
    ----------
    milliseconds : int
        The window length

    Returns
    -------
    str
        The text of the slider label
    """
    if milliseconds <= 10:
        return f"{milliseconds} ms (wideband)"
    if milliseconds >= 20:
        return f"{milliseconds} ms (narrowband)"
    return f"{milliseconds} ms"
