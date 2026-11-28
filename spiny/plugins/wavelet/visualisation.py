"""Plot of the wavelet plugin"""

from __future__ import annotations

from pyqtgraph.Qt import QtGui, QtWidgets

from spiny.core import player
from spiny.gui.widgets import DataWidget

from .extractor import FRAME_DURATION, NB_SCALES, SCALE_DISTANCE, WaveletExtractor

#: The height of the y axis: the scales are spread over 1000 units per octave, as they always have been displayed
Y_TOP = NB_SCALES * SCALE_DISTANCE * 1000


class WaveletPlotWidget(DataWidget):
    """Plot of the wavelet transform of a part of the signal (seconds × scale)

    Parameters
    ----------
    wavelet_extractor : WaveletExtractor
        The extractor computing the transform
    parent : QtWidgets.QWidget, optional
        The parent widget. (default: None)
    """

    def __init__(self, wavelet_extractor: WaveletExtractor, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._wavelet_extractor = wavelet_extractor

    def refresh(self) -> None:
        """Render the transform of the extractor, at its place on the time axis (the levels are estimated from it)"""
        wavelet = self._wavelet_extractor.wavelet
        # NOTE: the transform only covers a part of the signal, the view must still be able to reach all of it
        self._plotItem.setLimits(xMin=0, xMax=player.duration, yMin=0, yMax=Y_TOP, minYRange=0, maxYRange=Y_TOP)
        if wavelet is None:
            self.clearImageData()
            return
        transform = QtGui.QTransform.fromTranslate(wavelet.start_time, 0)
        transform.scale(FRAME_DURATION, Y_TOP / max(wavelet.data.shape[1], 1))  # applied before the translation
        self.setImageData(wavelet.data, transform=transform)
        self._plotItem.setYRange(0, Y_TOP, padding=0)
