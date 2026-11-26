"""Plot of the wavelet plugin"""

from __future__ import annotations

from pyqtgraph.Qt import QtWidgets

from spiny.gui.widgets import DataWidget

from .extractor import FRAME_DURATION, NB_SCALES, SCALE_DISTANCE, WaveletExtractor


class WaveletPlotWidget(DataWidget):
    """Plot of the wavelet transform (seconds × scale)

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
        """Render the transform of the extractor (the display levels are estimated from the data)"""
        # NOTE: the scales are spread over 1000 units per octave, as they always have been displayed
        self.setMatrix(self._wavelet_extractor.wavelet, FRAME_DURATION, (0, NB_SCALES * SCALE_DISTANCE * 1000))
