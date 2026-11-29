import dataclasses
import time

import numpy as np
import pytest
from pyqtgraph.Qt import QtWidgets


def build_panel(controller, monkeypatch):  # used by the wavelet test
    holder = QtWidgets.QWidget()
    controller.setControlPanel(QtWidgets.QVBoxLayout(holder))
    monkeypatch.setattr(controller, "refresh", lambda: None)  # rendering is covered by the GUI test
    return holder


def wait_until(condition, timeout=20.0):
    """Process the Qt events until the condition is true (or the timeout expires)"""
    import time

    end = time.time() + timeout
    while not condition() and time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)
    return condition()


@pytest.fixture
def spectrogram(player, monkeypatch):
    """The spectrogram controller, displayed on a 10 s view: panel built, spectrogram extracted, refresh() counted"""
    from spiny.core.wav.visualisation import WavPlotWidget
    from spiny.plugins.spectrum import controller

    player.setWavData(np.sin(np.arange(16000 * 100) / 5).astype(np.float32))  # 100 s
    wav_plot = WavPlotWidget()
    wav_plot.setXRange(20, 30, padding=0)
    holder = QtWidgets.QWidget()  # keeps the panel alive
    controller.resetConfiguration()
    controller.setControlPanel(QtWidgets.QVBoxLayout(holder))
    controller.setWavPlot(wav_plot)
    refreshes = []
    monkeypatch.setattr(controller, "refresh", lambda: refreshes.append(True))  # rendering: see test_gui.py
    controller.extract()
    refreshes.clear()
    yield controller, refreshes, wav_plot
    controller.release()


def wait_for_analysis(controller):
    """Wait until the delay has elapsed and the background analysis is finished"""
    assert wait_until(lambda: not controller._analysis_timer.isActive() and not controller._running)


@pytest.mark.core
def test_only_the_visible_part_is_computed(spectrogram):
    controller, _, _ = spectrogram
    result = controller._extractor.spectrogram
    assert result.start_time == pytest.approx(20, abs=0.01) and result.codes.shape[0] == pytest.approx(5000, abs=2)
    assert result.covers(20, 30) and not result.covers(19, 30) and not result.covers(20, 31)


def test_panning_computes_the_new_part(spectrogram):
    controller, refreshes, wav_plot = spectrogram
    wav_plot.setXRange(50, 60, padding=0)
    wait_for_analysis(controller)
    assert len(refreshes) == 1 and controller._extractor.spectrogram.covers(50, 60)


def test_zooming_in_a_computed_part_computes_nothing(spectrogram):
    controller, refreshes, wav_plot = spectrogram
    wav_plot.setXRange(22, 25, padding=0)
    wait_for_analysis(controller)
    assert refreshes == []


def test_too_long_visible_part_shows_a_message_then_the_spectrogram(spectrogram):
    controller, refreshes, wav_plot = spectrogram
    wav_plot.setXRange(0, 100, padding=0)
    wait_for_analysis(controller)
    assert controller._extractor.spectrogram is None and refreshes == []
    assert "100.0 s" in controller.widget._message.text()

    wav_plot.setXRange(40, 70, padding=0)  # exactly the maximum
    wait_for_analysis(controller)
    assert controller.widget._message.text() == ""
    assert controller._extractor.spectrogram.covers(40, 70)


def test_max_duration_applies_to_the_visible_part(spectrogram):
    controller, _, _ = spectrogram
    controller.setMaxDuration(5)
    wait_for_analysis(controller)
    assert controller._extractor.spectrogram is None and "maximum of 5 s" in controller.widget._message.text()

    controller.setMaxDuration(10)
    wait_for_analysis(controller)
    assert controller._extractor.spectrogram.covers(20, 30)


def test_too_long_visible_part_at_selection_computes_nothing(spectrogram):
    controller, _, wav_plot = spectrogram
    wav_plot.setXRange(0, 100, padding=0)
    controller.extract()
    assert controller._extractor.spectrogram is None and controller.widget._message.text() != ""


def test_display_settings_are_applied_without_analysis(spectrogram, monkeypatch):
    controller, refreshes, _ = spectrogram
    widget = controller.widget
    analyses = []
    monkeypatch.setattr(controller, "_scheduleAnalysis", lambda *args: analyses.append(True))

    controller._max_level.setValue(-10)
    controller._dynamic_range.setValue(30)
    controller._min_frequency.setValue(500)

    assert widget.db_range == (-40, -10) and widget.frequency_range == (500, 5000)
    assert widget._plotItem.getViewBox().viewRange()[1] == pytest.approx([500, 5000])
    assert analyses == [] and refreshes == []

    controller._min_frequency.setValue(5000)  # crossing the other bound pushes it
    assert widget.frequency_range == (5000, 5050)


def test_analysis_settings_update_the_spectrogram_in_the_background(spectrogram):
    controller, refreshes, _ = spectrogram
    controller._window_length.setValue(10)
    controller._window_length.setValue(12)  # a second change before the delay: a single analysis
    assert controller._analysis_timer.interval() == controller.ANALYSIS_DELAY_MS  # not the value of the slider
    wait_for_analysis(controller)
    assert len(refreshes) == 1
    assert controller._extractor.settings.framelength == 12


def test_outdated_analyses_are_dropped(spectrogram):
    controller, refreshes, _ = spectrogram
    controller._time_step.setValue(10)
    controller._analysis_timer.timeout.emit()  # start now, without waiting for the delay
    controller.release()  # e.g. another plugin is selected while the analysis is running
    assert wait_until(lambda: not controller._running)
    assert refreshes == [] and controller._extractor.spectrogram is None


def test_spectrum_of_silence_is_the_lowest_level(player):
    from spiny.plugins.spectrum.extractor import SpectrumExtractor

    player.setWavData(np.zeros(16000, dtype=np.float32))
    codes = SpectrumExtractor().extract().codes
    assert codes.dtype == np.uint8 and (codes == 0).all()


@pytest.mark.core
def test_full_scale_sine_is_at_0_db_whatever_the_analysed_part(player):
    from spiny.plugins.spectrum.extractor import SpectrumExtractor

    # The reference is the peak of the whole signal: analysing the quiet part alone does not raise its level
    signal = 0.5 * np.sin(2 * np.pi * 1000 * np.arange(32000) / 16000).astype(np.float32)
    signal[:16000] *= 0.01
    player.setWavData(signal)
    codes = SpectrumExtractor().extract(1.2, 1.8).codes
    assert codes.max() == 255
    quiet = SpectrumExtractor().extract(0.2, 0.8).codes
    assert quiet.max() == pytest.approx(128, abs=1)  # 40 dB lower: (80 - 40) / 80 × 255


@pytest.mark.parametrize(
    "settings, error",
    [
        ({"window": "nope"}, "supported shapes"),
        ({"framelength": 0.01}, "shorter than one sample"),
        ({"max_frequency": 0}, "positive"),
    ],
)
def test_spectrum_rejects_invalid_settings(player, settings, error):
    from spiny.plugins.spectrum.extractor import SpectrogramSettings, SpectrumExtractor

    with pytest.raises(ValueError, match=error):
        SpectrumExtractor(SpectrogramSettings(**settings)).extract()


def test_praat_spectrum_of_silence(player):
    pytest.importorskip("parselmouth")
    from spiny.plugins.spectrum_praat.extractor import SpectrumPraatExtractor

    player.setWavData(np.zeros(16000, dtype=np.float32))
    spectrum = SpectrumPraatExtractor().extract()
    assert spectrum.dtype == np.uint8 and spectrum.shape[0] > 0


def test_praat_spectrum_chunks_match_the_full_analysis(player):
    """Chunking does not change the spectrogram (apart from the frame grid, shifted by < half a step)"""
    parselmouth = pytest.importorskip("parselmouth")
    from spiny.plugins.spectrum_praat.extractor import SpectrumPraatExtractor

    chunked = SpectrumPraatExtractor(chunk_duration=0.5).extract().astype(int)
    full = SpectrumPraatExtractor(chunk_duration=1000).extract().astype(int)
    reference = parselmouth.Sound(player.signal[:, 0].astype(float), player.sampling_rate).to_spectrogram()
    assert full.shape == (reference.values.shape[1], reference.values.shape[0])
    assert abs(chunked.shape[0] - full.shape[0]) <= 8  # at most one frame per chunk boundary
    n = min(chunked.shape[0], full.shape[0])
    assert np.median(np.abs(chunked[:n] - full[:n])) <= 4


@pytest.fixture
def wavelet(player, monkeypatch):
    """The wavelet controller on a view of 2 s of the example, its panel built and refresh() counted"""
    pytest.importorskip("wavelet_prosody_toolkit.prosody_tools")
    from spiny.core.wav.visualisation import WavPlotWidget
    from spiny.plugins.wavelet import controller

    wav_plot = WavPlotWidget()
    wav_plot.setXRange(0.5, 2.5, padding=0)
    controller.resetConfiguration()
    panel = build_panel(controller, monkeypatch)
    controller.setWavPlot(wav_plot)
    controller.extract()
    yield controller, panel, wav_plot
    controller.release()


def test_wavelet_panel_can_be_built_twice(wavelet, no_dialogs, monkeypatch):
    controller, _, _ = wavelet
    second = build_panel(controller, monkeypatch)  # noqa: F841 (used to raise "QListWidget is not callable")
    controller._min_f0.setText("500")
    controller._max_f0.setText("100")
    controller._requestAnalysis()
    assert "F0 limits" in controller._status.text() and not no_dialogs  # in the panel, not in a dialog


def test_wavelet_panel_values_are_used_by_the_analysis(wavelet):
    from spiny.plugins.wavelet import WaveletSettings

    controller, _, _ = wavelet
    controller._min_f0.setText("80")
    controller._weight_energy.setText("0.5")
    controller._product.setChecked(True)
    controller.extract()
    assert controller._extractor.settings == WaveletSettings(min_f0=80, weight_energy=0.5, combination="product")
    wavelet_slice = controller._extractor.wavelet
    assert wavelet_slice.covers(0.5, 2.5) and np.isfinite(wavelet_slice.data).all()


def test_wavelet_follows_the_panel_and_the_view_without_a_button(wavelet):
    controller, panel, wav_plot = wavelet
    assert not [button for button in panel.findChildren(QtWidgets.QPushButton) if button.text() == "Extract"]
    controller._min_f0.setText("90")
    controller._min_f0.editingFinished.emit()
    wait_for_analysis(controller)
    assert controller._extractor.settings.min_f0 == 90

    first = controller._extractor.wavelet.start_time
    wav_plot.setXRange(1.5, 3.0, padding=0)  # only the visible part (and a margin) is analysed
    wait_for_analysis(controller)
    assert controller._extractor.wavelet.covers(1.5, 3.0) and controller._extractor.wavelet.start_time > first


def test_raw_data_dimension_is_validated(qapp, tmp_path):
    from spiny.raw_data.extractor import RawDataExtractor

    np.arange(10, dtype=np.float32).tofile(tmp_path / "c.bin")
    extractor = RawDataExtractor()
    for dimension in (0, 3):
        extractor.loadCoefficientFile(str(tmp_path / "c.bin"), dimension, 5)
        with pytest.raises(ValueError):
            extractor.extract()
    extractor.loadCoefficientFile(str(tmp_path / "c.bin"), -5, 5)
    data = extractor.extract()
    assert data.shape == (2, 5) and isinstance(data.base, np.memmap) and data[1, 0] == 5
    extractor.loadCoefficientFile(str(tmp_path / "c.bin"), 2, 5)
    assert extractor.extract()[:, 1].tolist() == [5, 6, 7, 8, 9]
    (tmp_path / "empty.bin").write_bytes(b"")
    extractor.loadCoefficientFile(str(tmp_path / "empty.bin"), -5, 5)
    assert extractor.extract().shape == (0, 5)


def test_duplicate_plugin_names_are_rejected(qapp):
    from spiny.core import DataController, plugin_entry_dict, register_plugin

    name = "dummy-test-plugin"
    try:
        register_plugin(DataController(name, None, None))
        with pytest.raises(ValueError):
            register_plugin(DataController(name, None, None))
    finally:
        plugin_entry_dict.pop(name, None)  # do not leak the dummy plugin into the other tests


def test_reusing_a_previous_part_gives_the_same_frames(player, monkeypatch):
    from spiny.plugins.spectrum import extractor

    signal = np.sin(np.arange(16000 * 20) ** 1.2 / 500).astype(np.float32)
    settings = extractor.SpectrogramSettings()
    expected = extractor.compute_spectrogram(signal, 16000, settings, 5.0, 12.0)
    previous = extractor.compute_spectrogram(signal, 16000, settings, 7.0, 10.0)

    computed = []
    prepare = extractor._prepare_analysis

    def counting_analysis(*args):
        analysis = prepare(*args)
        block = analysis.compute_block
        return dataclasses.replace(
            analysis, compute_block=lambda first, last: computed.append(last - first) or block(first, last)
        )

    monkeypatch.setattr(extractor, "_prepare_analysis", counting_analysis)
    result = extractor.compute_spectrogram(signal, 16000, settings, 5.0, 12.0, previous)
    assert result.start_time == expected.start_time
    assert np.array_equal(result.codes, expected.codes)
    assert sum(computed) == expected.codes.shape[0] - previous.codes.shape[0]

    # Nothing in common, and nothing to compute at all
    far = extractor.compute_spectrogram(signal, 16000, settings, 15.0, 18.0)
    assert np.array_equal(extractor.compute_spectrogram(signal, 16000, settings, 5.0, 12.0, far).codes, expected.codes)
    computed.clear()
    same = extractor.compute_spectrogram(signal, 16000, settings, 5.0, 12.0, expected)
    assert np.array_equal(same.codes, expected.codes) and not computed


def test_moving_all_the_time_does_not_delay_the_analysis(spectrogram):
    controller, _, _ = spectrogram
    controller._scheduleAnalysis()
    time.sleep(0.015)
    remaining = controller._analysis_timer.remainingTime()
    controller._scheduleAnalysis()  # a new mouse event during a drag
    assert controller._analysis_timer.remainingTime() <= remaining


def test_small_pans_are_covered_by_the_margin(spectrogram):
    controller, refreshes, wav_plot = spectrogram
    wav_plot.setXRange(40, 50, padding=0)
    wait_for_analysis(controller)
    result = controller._extractor.spectrogram
    assert result.covers(35, 55)
    refreshes.clear()
    wav_plot.setXRange(41, 51, padding=0)
    wait_for_analysis(controller)
    assert not refreshes and controller._extractor.spectrogram is result


ANALYSIS_CONFIGURATIONS = [
    {},
    {"framelength": 30.0, "frameshift": 5.0, "frequency_step": 10.0},
    {"framelength": 5.0, "frameshift": 1.0, "max_frequency": 8000.0},
    {"framelength": 10.0, "frameshift": 3.3, "max_frequency": 3000.0, "frequency_step": 50.0},
    *({"window": shape, "framelength": 12.0} for shape in ("hanning", "hamming", "bartlett", "welch", "square")),
]


@pytest.mark.core
@pytest.mark.parametrize("configuration", ANALYSIS_CONFIGURATIONS)
@pytest.mark.parametrize("rate", [16000, 44100])
def test_spectrogram_replicates_praat(player, configuration, rate):
    parselmouth = pytest.importorskip("parselmouth")
    from spiny.plugins.spectrum.extractor import SpectrogramSettings, compute_spectrogram

    if rate == 16000:
        signal = player.signal[:, 0]
    else:
        signal = np.random.default_rng(0).normal(0, 0.1, rate * 2).astype(np.float32)
    values = {**dataclasses.asdict(SpectrogramSettings()), **configuration}
    slice_ = compute_spectrogram(signal, rate, SpectrogramSettings(**values))

    reference = parselmouth.Sound(signal.astype(np.float64), rate).to_spectrogram(
        window_length=values["framelength"] / 1000,
        maximum_frequency=values["max_frequency"],
        time_step=values["frameshift"] / 1000,
        frequency_step=values["frequency_step"],
        window_shape=getattr(parselmouth.SpectralAnalysisWindowShape, values["window"].upper()),
    )
    power = reference.values.T
    decibels = 10 * np.log10(np.maximum(power, 1e-30) / power.max())
    expected = np.rint((np.clip(decibels, -80, 0) + 80) * 255 / 80)
    assert slice_.codes.shape == power.shape
    differences = np.abs(slice_.codes.astype(int) - expected)
    if rate == 16000:
        assert differences.max() <= 1
    else:
        # NOTE: when a frame falls exactly between two samples, the last bits of the time decide which one comes first
        assert (differences <= 1).mean() > 0.97
    assert slice_.start_time == pytest.approx(reference.x1 - reference.dx / 2)
    assert slice_.frame_duration == pytest.approx(reference.dx)


@pytest.mark.parametrize("reassigned", [False, True])
def test_visible_part_is_the_same_as_in_the_whole_analysis(player, reassigned):
    from spiny.plugins.spectrum.extractor import SpectrogramSettings, compute_spectrogram

    # NOTE: reassigned, a frame also gets energy from the frames around it, which may belong to another block
    signal, rate = player.signal[:, 0], player.sampling_rate
    settings = SpectrogramSettings(reassigned=reassigned)
    whole = compute_spectrogram(signal, rate, settings)
    part = compute_spectrogram(signal, rate, settings, 1.0, 2.0)
    first = round((part.start_time - whole.start_time) / part.frame_duration)
    assert np.array_equal(part.codes, whole.codes[first : first + part.codes.shape[0]])

    # With the frames of a part given, the same frames come out
    wider = compute_spectrogram(signal, rate, settings, 0.5, 2.5, part)
    first = round((wider.start_time - whole.start_time) / wider.frame_duration)
    assert np.array_equal(wider.codes, whole.codes[first : first + wider.codes.shape[0]])


def test_a_signal_shorter_than_the_window_is_refused(player):
    from spiny.plugins.spectrum.extractor import SpectrogramSettings, compute_spectrogram

    with pytest.raises(ValueError, match="shorter"):
        compute_spectrogram(np.zeros(10, dtype=np.float32), 16000, SpectrogramSettings())


def test_defaults_and_panel_are_those_of_praat(spectrogram):
    from spiny.plugins.spectrum.extractor import SpectrogramSettings

    controller, _, _ = spectrogram
    assert controller._panelSettings() == SpectrogramSettings(
        framelength=5, max_frequency=5000, frameshift=2, frequency_step=20, window="gaussian"
    )
    assert controller._dynamic_range.value() == 70 and controller._max_level.value() == 0


@pytest.mark.parametrize(
    "control, value, field, expected",
    [
        ("_window_length", 12, "framelength", 12),
        ("_max_frequency", 4000, "max_frequency", 4000),
        ("_time_step", 7, "frameshift", 7),
        ("_frequency_step", 50, "frequency_step", 50),
    ],
)
def test_every_parameter_has_a_control_which_starts_the_analysis(spectrogram, control, value, field, expected):
    controller, refreshes, _ = spectrogram
    refreshes.clear()
    getattr(controller, control).setValue(value)
    wait_for_analysis(controller)
    assert getattr(controller._extractor.settings, field) == expected and refreshes


def test_window_shape_has_a_control(spectrogram):
    from spiny.plugins.spectrum.extractor import WINDOW_SHAPES

    controller, refreshes, _ = spectrogram
    assert [controller._window.itemText(i) for i in range(controller._window.count())] == list(WINDOW_SHAPES)
    refreshes.clear()
    controller._window.setCurrentText("hanning")
    wait_for_analysis(controller)
    assert controller._extractor.settings.window == "hanning" and refreshes


def energy(codes):
    """The power of the cells of a spectrogram, relative to its maximum"""
    return 10 ** ((codes.astype(float) * 80 / 255 - 80) / 10)


def in_two_cells(profile):
    """The share of a profile in its two neighbouring cells which have the most (a point is shared between them)"""
    return (profile[:-1] + profile[1:]).max() / profile.sum()


@pytest.mark.core
@pytest.mark.parametrize("rate", [16000, 44100])  # NOTE: the analysed signal is decimated at 44.1 kHz
@pytest.mark.parametrize("reassigned", [False, True])
def test_reassignment_moves_the_energy_to_the_time_and_frequency_of_the_signal(reassigned, rate):
    from spiny.plugins.spectrum.extractor import SpectrogramSettings, compute_spectrogram

    sine = (0.5 * np.sin(2 * np.pi * 1240 * np.arange(rate) / rate)).astype(np.float32)
    spectrogram = compute_spectrogram(sine, rate, SpectrogramSettings(framelength=20, reassigned=reassigned))
    per_bin = energy(spectrogram.codes).sum(axis=0)
    bin_width = spectrogram.top_frequency / spectrogram.codes.shape[1]
    assert per_bin.argmax() == int(1240 // bin_width)
    assert in_two_cells(per_bin) > 0.99 if reassigned else in_two_cells(per_bin) < 0.6

    impulse = np.zeros(rate, dtype=np.float32)
    impulse[round(0.5003 * rate)] = 1.0
    spectrogram = compute_spectrogram(impulse, rate, SpectrogramSettings(reassigned=reassigned))
    per_frame = energy(spectrogram.codes).sum(axis=1)
    assert spectrogram.start_time + per_frame.argmax() * spectrogram.frame_duration == pytest.approx(0.5, abs=1e-9)
    if reassigned:  # NOTE: the usual spectrogram of an impulse fits in two frames too, with a 5 ms window
        assert in_two_cells(per_frame) > 0.99


def test_reassigned_plugin_keeps_its_analysis_through_the_panel_and_the_reset(player):
    from spiny.core import plugin_entry_dict
    from spiny.plugins.spectrum_reassigned import controller

    assert plugin_entry_dict["Reassigned spectrogram"] is controller
    holder = QtWidgets.QWidget()  # noqa: F841 (keeps the panel alive)
    controller.setControlPanel(QtWidgets.QVBoxLayout(holder))
    controller._window_length.setValue(12)
    assert controller._panelSettings().reassigned and controller._panelSettings().framelength == 12
    controller.resetConfiguration()
    assert controller._extractor.settings.reassigned and controller._extractor.settings.framelength == 5


def test_cheaper_reference_of_the_reassigned_spectrogram_only_analyses_a_part(monkeypatch):
    import spiny.plugins.spectrum.extractor as extractor
    from spiny.plugins.spectrum.extractor import SpectrogramSettings, compute_spectrogram

    # A quiet sine, with a burst 40 dB louder in its second block (frames 128 to 255: 0.26 s to 0.51 s)
    rate, nb_frames = 16000, 4 * extractor.BLOCK_SIZE
    signal = 0.01 * np.sin(2 * np.pi * 1000 * np.arange(nb_frames * 32 + 400) / rate)
    signal[5000:7000] *= 100
    signal = signal.astype(np.float32)
    settings = SpectrogramSettings(reassigned=True)
    monkeypatch.setattr(extractor, "_maxima", {})

    def quiet_maximum(mode):
        monkeypatch.setitem(extractor.SPECTROGRAM, "reassigned_reference", mode)
        return int(compute_spectrogram(signal, rate, settings, 0.7, 0.9).codes.max())

    assert quiet_maximum("exact") == pytest.approx(128, abs=3)  # 40 dB below the burst
    monkeypatch.setattr(extractor, "MAX_REFERENCE_BLOCKS", 2)  # one block in 2 or 3, from the first: not the burst
    assert quiet_maximum("cheaper") == 255
    monkeypatch.setattr(extractor, "MAX_REFERENCE_BLOCKS", 100)
    monkeypatch.setattr(extractor, "_maxima", {})
    assert quiet_maximum("cheaper") == quiet_maximum("exact")  # every block: the same reference


@pytest.mark.parametrize(
    "hidden, message",
    [
        ("wavelet_prosody_toolkit", "wavelet_prosody_toolkit is not installed"),
        ("wavelet_prosody_toolkit.prosody_tools", "without its prosody_tools subpackage"),
    ],
)
def test_wavelet_plugin_explains_a_missing_toolkit(hidden, message):
    import subprocess
    import sys

    # NOTE: in another process, where the toolkit (or its prosody_tools) cannot be found
    code = (
        "import importlib.util as util; find = util.find_spec; "
        f"util.find_spec = lambda name, *args: None if name == {hidden!r} else find(name, *args); "
        "import spiny.plugins.wavelet"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode != 0 and "ModuleNotFoundError" in result.stderr and message in result.stderr


def level_per_bin(codes):
    """The mean level of each frequency bin of a spectrogram, in dB"""
    return 10 * np.log10(energy(codes).mean(axis=0))


@pytest.fixture
def equalizer(player):
    """The equalizer of the player, shown on the visualisation; restored afterwards"""
    bands = list(player.equalizer.bands)
    player.equalizer.setOnVisualisation(True)
    yield player.equalizer
    player.equalizer.setOnVisualisation(False)
    player.equalizer.setEnabled(True)
    player.equalizer.setBands(bands)


@pytest.mark.parametrize("reassigned", [False, True])
def test_equalizer_on_the_spectrogram_is_the_spectrogram_of_the_filtered_signal(
    player, equalizer, reassigned, monkeypatch
):
    import spiny.plugins.spectrum.extractor as spectrum_extractor
    from spiny.core.wav.equalizer import EqBand, impulse_response
    from spiny.plugins.spectrum.extractor import SpectrogramSettings, SpectrumExtractor, compute_spectrogram
    from spiny.plugins.spectrum.visualisation import SpectrogramPlotWidget

    rate, bands = player.sampling_rate, [EqBand("peak", 1000.0, 12.0, 1.0), EqBand("high_shelf", 3000.0, -9.0)]
    noise = (0.1 * np.random.default_rng(0).standard_normal(4 * rate)).astype(np.float32)
    filtered = np.convolve(noise, impulse_response(bands, rate))[: noise.shape[0]].astype(np.float32)
    settings = SpectrogramSettings(reassigned=reassigned)

    # The filtered signal is analysed with the reference of the signal itself, as the equalizer does not change it
    monkeypatch.setattr(spectrum_extractor, "_maxima", {})
    player.setWavData(noise)
    extractor = SpectrumExtractor(settings)
    extractor.extract(1, 3)
    key, (_, maximum) = next((k, v) for k, v in spectrum_maxima().items() if k[1] == settings)
    spectrum_maxima()[key] = (lambda: filtered, maximum)
    truth = compute_spectrogram(filtered, rate, settings, 1, 3)

    widget = SpectrogramPlotWidget(extractor)
    equalizer.setBands(bands)
    widget.refresh()  # NOTE: the analysis is the same: only the drawn levels change
    difference = np.abs(level_per_bin(widget._data) - level_per_bin(truth.codes))
    assert np.median(difference) < 0.3 and difference.max() < 1.5
    equalizer.setOnVisualisation(False)
    widget.refresh()
    assert widget._data is extractor.spectrogram.codes


def spectrum_maxima():
    import spiny.plugins.spectrum.extractor as extractor

    return extractor._maxima


def test_equalizer_on_a_part_of_the_signal_for_the_wavelet():
    from spiny.core.wav.equalizer import EqBand, impulse_response
    from spiny.plugins.wavelet.extractor import equalized

    signal = np.random.default_rng(1).standard_normal(48000)
    bands = (EqBand("peak", 1000.0, 9.0, 2.0),)
    whole = np.convolve(signal, impulse_response(bands, 16000))[: signal.shape[0]]
    for first, last in ((0, 3000), (20000, 30000)):  # NOTE: the filter starts before the part, when it can
        assert np.allclose(equalized(signal, 16000, bands, first, last), whole[first:last], atol=1e-9)


def test_equalizer_is_followed_live_and_only_when_asked(spectrogram, equalizer, monkeypatch):
    from spiny.core.wav.equalizer import EqBand

    controller, refreshes, _ = spectrogram
    analyses = []
    compute = controller._compute
    monkeypatch.setattr(controller, "_compute", lambda *args: analyses.append(args) or compute(*args))
    equalizer.setBands([EqBand("peak", 1000.0, 6.0)])
    assert refreshes and not analyses  # the spectrogram is drawn again, not analysed again
    assert not hasattr(controller._extractor.settings, "equalizer")

    equalizer.setOnVisualisation(False)
    refreshes.clear()
    equalizer.setBands([EqBand("peak", 2000.0, -6.0)])
    assert refreshes  # NOTE: drawn again too, with nothing to change


def test_a_change_of_the_equalizer_reuses_the_f0_of_the_wavelet(player, monkeypatch):
    pytest.importorskip("wavelet_prosody_toolkit.prosody_tools")
    from wavelet_prosody_toolkit.prosody_tools import f0_processing

    from spiny.core.wav.equalizer import EqBand
    from spiny.plugins.wavelet.extractor import WaveletSettings, compute_wavelet

    calls = []
    extract_f0 = f0_processing.extract_f0
    monkeypatch.setattr(f0_processing, "extract_f0", lambda *args: calls.append(args) or extract_f0(*args))
    signal, rate = player.signal[:, 0], player.sampling_rate
    plain = compute_wavelet(signal, rate, WaveletSettings(), 0.5, 2.5)
    equalized = compute_wavelet(signal, rate, WaveletSettings(equalizer=(EqBand("peak", 1000.0, 12.0),)), 0.5, 2.5)
    assert len(calls) == 1  # the F0 does not depend on the equalizer: only the energy and the transform change
    assert not np.allclose(plain.data, equalized.data)
    compute_wavelet(signal, rate, WaveletSettings(min_f0=80), 0.5, 2.5)
    assert len(calls) == 2
