"""Controller of the wavelet plugin and its control panel"""

from __future__ import annotations

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from spiny.annotations import get_controller as get_annotation_controller
from spiny.core import player
from spiny.core.visible_part import VisiblePartController
from spiny.gui.helpers.widgets import LabelledSlider

from .extractor import WaveletExtractor, WaveletSettings, WaveletSlice, compute_wavelet
from .visualisation import WaveletPlotWidget


class WaveletController(VisiblePartController):
    """Controller of the "Wavelet" plugin: only the visible part of the signal is analysed, as its panel changes

    See VisiblePartController: a change of the panel or of the view starts a new analysis in the background. The
    margin around the view is small, as the analysis of the contour takes about 0.1 s per second of signal.

    Parameters
    ----------
    extractor : WaveletExtractor
        The extractor computing the transform
    widget : WaveletPlotWidget
        The widget rendering the transform
    """

    _extractor: WaveletExtractor

    MARGIN_FRACTION = 0.1
    MAX_MARGIN = 5.0

    def __init__(self, extractor: WaveletExtractor, widget: WaveletPlotWidget) -> None:
        super().__init__("Wavelet", extractor, widget)
        get_annotation_controller().list_registered_modules.add(self._onTiersChanged)

    def _compute(
        self, settings: WaveletSettings, start_time: float, end_time: float, previous: WaveletSlice | None
    ) -> WaveletSlice:
        """Compute the transform of a part of the loaded signal (in the background thread)

        Parameters
        ----------
        settings : WaveletSettings
            The parameters of the contour
        start_time : float
            The start of the part, in seconds
        end_time : float
            The end of the part, in seconds
        previous : WaveletSlice or None
            Unused: the contour is normalized over the part, nothing can be reused

        Returns
        -------
        WaveletSlice
            The transform
        """
        return compute_wavelet(player.signal[:, 0], player.sampling_rate, settings, start_time, end_time)

    def _panelSettings(self) -> WaveletSettings:
        """Read the parameters in the panel (the current ones if the panel does not exist)

        Returns
        -------
        WaveletSettings
            The parameters

        Raises
        ------
        ValueError
            if a value is missing or inconsistent
        """
        return self._readSettings() if self._panelIsAlive() else self._extractor.settings

    def _readSettings(self) -> WaveletSettings:
        """Read the parameters in the panel

        Returns
        -------
        WaveletSettings
            The parameters

        Raises
        ------
        ValueError
            if a value is missing or inconsistent
        """

        def number(field: QtWidgets.QLineEdit, name: str) -> float:
            try:
                return float(field.text())
            except ValueError:
                raise ValueError(f'{name} must be a number (got "{field.text()}")') from None

        return WaveletSettings(
            min_f0=number(self._min_f0, "min F0"),
            max_f0=number(self._max_f0, "max F0"),
            voicing=float(self._voicing.value()),
            harmonics=self._extractor.settings.harmonics,  # NOTE: not in the panel
            weight_f0=number(self._weight_f0, "F0 weight"),
            weight_energy=number(self._weight_energy, "Energy weight"),
            combination="product" if self._product.isChecked() else "sum",
        )

    def setControlPanel(self, panel: QtWidgets.QLayout) -> None:
        """Add the control panel of the plugin

        Parameters
        ----------
        panel : QtWidgets.QLayout
            The layout receiving the panel
        """
        settings = self._extractor.settings
        box_layout = QtWidgets.QVBoxLayout()
        box_layout.setContentsMargins(0, 0, 0, 0)
        box_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        box_layout.addWidget(self._createF0Box(settings))
        box_layout.addWidget(self._createWeightBox(settings))
        box_layout.addWidget(self._createCombinationBox(settings))
        box_layout.addWidget(self._createDurationBox())
        box_layout.addWidget(self._createTierBox())
        self._status = QtWidgets.QLabel("")
        self._status.setWordWrap(True)
        box_layout.addWidget(self._status)

        configuration_widget = QtWidgets.QWidget()
        configuration_widget.setLayout(box_layout)
        scroll = QtWidgets.QScrollArea()
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        scroll.setWidget(configuration_widget)

        main_layout = QtWidgets.QVBoxLayout()
        main_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        main_layout.addWidget(scroll)
        self._panel = QtWidgets.QGroupBox("Wavelet configuration")
        self._panel.setLayout(main_layout)
        panel.addWidget(self._panel)
        self._fillTierLists()

    def _createF0Box(self, settings: WaveletSettings) -> QtWidgets.QGroupBox:
        """Create the controls of the F0 range and of the voicing threshold

        Parameters
        ----------
        settings : WaveletSettings
            The current parameters

        Returns
        -------
        QtWidgets.QGroupBox
            The group of controls
        """

        def field(value: float, placeholder: str) -> QtWidgets.QLineEdit:
            line_edit = QtWidgets.QLineEdit(str(value))
            line_edit.setValidator(QtGui.QDoubleValidator(1.0, 2000.0, 1, line_edit))
            line_edit.setPlaceholderText(placeholder)
            return line_edit

        self._min_f0 = field(settings.min_f0, "min F0 (Hz)")
        self._max_f0 = field(settings.max_f0, "max F0 (Hz)")
        self._voicing = LabelledSlider(0, 100, int(settings.voicing))
        # NOTE: a field is applied when its edition ends, not at each key: each change starts an analysis
        for line_edit in (self._min_f0, self._max_f0):
            line_edit.editingFinished.connect(self._scheduleAnalysis)
        self._voicing.valueChanged.connect(self._scheduleAnalysis)

        layout = QtWidgets.QFormLayout()
        layout.addRow("Min F0 (Hz)", self._min_f0)
        layout.addRow("Max F0 (Hz)", self._max_f0)
        layout.addRow("Voicing", self._voicing)
        group_box = QtWidgets.QGroupBox("F0")
        group_box.setLayout(layout)
        group_box.setToolTip("The F0 range of the speaker, and the voicing threshold of the F0 tracker")
        return group_box

    def _createWeightBox(self, settings: WaveletSettings) -> QtWidgets.QGroupBox:
        """Create the controls of the weight of each feature in the contour

        Parameters
        ----------
        settings : WaveletSettings
            The current parameters

        Returns
        -------
        QtWidgets.QGroupBox
            The group of controls
        """

        def field(value: float) -> QtWidgets.QLineEdit:
            line_edit = QtWidgets.QLineEdit(str(value))
            line_edit.setValidator(QtGui.QDoubleValidator(0.0, 10.0, 2, line_edit))
            return line_edit

        self._weight_f0 = field(settings.weight_f0)
        self._weight_energy = field(settings.weight_energy)
        for line_edit in (self._weight_f0, self._weight_energy):
            line_edit.editingFinished.connect(self._scheduleAnalysis)
        duration = QtWidgets.QLineEdit("0.0")
        duration.setEnabled(False)
        duration.setToolTip("The duration signal is not implemented yet")

        layout = QtWidgets.QGridLayout()
        for column, (name, widget) in enumerate(
            (("F0", self._weight_f0), ("Energy", self._weight_energy), ("Duration", duration))
        ):
            layout.addWidget(QtWidgets.QLabel(name), 0, column)
            layout.addWidget(widget, 1, column)
        group_box = QtWidgets.QGroupBox("Feature Weights for CWT")
        group_box.setLayout(layout)
        return group_box

    def _createCombinationBox(self, settings: WaveletSettings) -> QtWidgets.QGroupBox:
        """Create the choice of the combination of the features

        Parameters
        ----------
        settings : WaveletSettings
            The current parameters

        Returns
        -------
        QtWidgets.QGroupBox
            The group of controls
        """
        group_box = QtWidgets.QGroupBox("Feature Combination Method")
        total = QtWidgets.QRadioButton("sum")
        self._product = QtWidgets.QRadioButton("product")
        self._product.toggled.connect(self._scheduleAnalysis)
        total.setChecked(settings.combination == "sum")
        self._product.setChecked(settings.combination == "product")

        # NOTE: parented to the group box, otherwise the button group is garbage collected
        buttons = QtWidgets.QButtonGroup(group_box)
        layout = QtWidgets.QHBoxLayout()
        for button in (total, self._product):
            buttons.addButton(button)
            layout.addWidget(button)
        group_box.setLayout(layout)
        return group_box

    def _createDurationBox(self) -> QtWidgets.QGroupBox:
        """Create the (disabled) controls of the duration signal, which is not implemented yet

        Returns
        -------
        QtWidgets.QGroupBox
            The group of controls
        """
        self._duration_tiers = QtWidgets.QListWidget()
        self._duration_tiers.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        delta = QtWidgets.QCheckBox("Use delta-duration")
        delta.setToolTip(
            "Point-wise difference of the durations signal, empirically found to improve boundary detection in some"
            " cases"
        )
        rate = QtWidgets.QCheckBox("Estimate speech rate from signal")
        bump = QtWidgets.QCheckBox("Emphasize differences")
        bump.setToolTip("duration signal with valleys relative to adjacent unit duration differences")

        layout = QtWidgets.QVBoxLayout()
        for widget in (self._duration_tiers, delta, rate, bump):
            layout.addWidget(widget)
        group_box = QtWidgets.QGroupBox("Tier(s) for Duration Signal")
        group_box.setLayout(layout)
        group_box.setToolTip("The duration signal is not implemented yet")
        group_box.setEnabled(False)
        return group_box

    def _createTierBox(self) -> QtWidgets.QGroupBox:
        """Create the choice of the tier of the prosody annotation

        Returns
        -------
        QtWidgets.QGroupBox
            The group of controls
        """
        self._prosody_tier = QtWidgets.QComboBox()
        layout = QtWidgets.QVBoxLayout()
        layout.addWidget(self._prosody_tier)
        group_box = QtWidgets.QGroupBox("Tier for Prosody Annotation")
        group_box.setLayout(layout)
        return group_box

    def _fillTierLists(self) -> None:
        """List the annotation tiers in the panel"""
        tiers = list(get_annotation_controller().model.annotations)
        for widget in (self._prosody_tier, self._duration_tiers):
            widget.clear()
            widget.addItems(tiers)

    def _onTiersChanged(self) -> None:
        """Follow the annotation tiers, while the panel exists"""
        if self._panelIsAlive():
            self._fillTierLists()
