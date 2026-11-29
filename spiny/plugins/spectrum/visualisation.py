"""Plot of the spectrogram plugin"""

from __future__ import annotations

import numpy as np
from pyqtgraph.Qt import QtGui, QtWidgets

from spiny.core import player
from spiny.core.wav.equalizer import frequency_response
from spiny.gui.widgets import DataWidget

from .extractor import DB_FLOOR, DEFAULT_DB_RANGE, SpectrumExtractor, db_to_code


class SpectrogramPlotWidget(DataWidget):
    """Plot of the spectrogram computed by a SpectrumExtractor (seconds × Hz)

    The display range (frequencies and levels) is applied instantly, without a new analysis: the
    spectrogram stores every level down to DB_FLOOR and every frequency up to its maximum frequency.
    A message can be shown over the plot, e.g. to explain why there is no spectrogram.

    Parameters
    ----------
    spectrum_extractor : SpectrumExtractor
        The extractor providing the spectrogram
    parent : QtWidgets.QWidget, optional
        The parent widget. (default: None)

    Attributes
    ----------
    frequency_range : tuple(float, float)
        The displayed frequency range, in Hz
    db_range : tuple(float, float)
        The displayed level range, in dB (see DB_FLOOR)
    """

    def __init__(self, spectrum_extractor: SpectrumExtractor, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._spectrum_extractor = spectrum_extractor
        self.frequency_range = (0.0, spectrum_extractor.settings.max_frequency)
        self.db_range = DEFAULT_DB_RANGE

    def refresh(self) -> None:
        """Render the current spectrogram of the extractor (if any) with the current display range

        When the equalizer is shown on the visualisation, its gain is added to the level of each frequency bin: the
        same as analysing the filtered signal, as the filter is smooth compared with the bandwidth of the window, and
        dragging a band needs no new analysis. The cells at the floor stay there (their level is not known).
        """
        spectrogram = self._spectrum_extractor.spectrogram
        # The spectrogram may only cover a part of the signal, the view must still be able to reach all of it
        self._plotItem.setLimits(xMin=0, xMax=player.duration)
        if spectrogram is None:
            self.clearImageData()
        else:
            transform = QtGui.QTransform.fromTranslate(spectrogram.start_time, 0)
            bin_height = spectrogram.top_frequency / spectrogram.codes.shape[1]
            transform.scale(spectrogram.frame_duration, bin_height)  # applied before the translation
            codes = spectrogram.codes
            bands = player.equalizer.visualisationBands()
            if bands:
                centres = (np.arange(codes.shape[1]) + 0.5) * bin_height
                gain_db = 20.0 * np.log10(np.abs(frequency_response(list(bands), player.sampling_rate, centres)))
                offsets = np.rint(gain_db * 255.0 / -DB_FLOOR).astype(np.int16)
                codes = np.where(codes > 0, np.clip(codes + offsets, 0, 255), 0).astype(np.uint8)
            self.setImageData(codes, (db_to_code(self.db_range[0]), db_to_code(self.db_range[1])), transform)
        self.setDisplayRange(self.frequency_range, self.db_range)

    def setDisplayRange(self, frequency_range: tuple[float, float], db_range: tuple[float, float]) -> None:
        """Show the given frequency range and map the given level range on the colormap

        Parameters
        ----------
        frequency_range : tuple(float, float)
            The (min, max) frequencies to show, in Hz (clipped to the frequencies of the spectrogram)
        db_range : tuple(float, float)
            The (min, max) levels mapped to the ends of the colormap, in dB (see DB_FLOOR)
        """
        self.frequency_range = frequency_range
        self.db_range = db_range
        spectrogram = self._spectrum_extractor.spectrogram
        top = frequency_range[1] if spectrogram is None else min(frequency_range[1], spectrogram.top_frequency)
        self.setYView(min(frequency_range[0], top), top)
        self.setLevels((db_to_code(db_range[0]), db_to_code(db_range[1])))
