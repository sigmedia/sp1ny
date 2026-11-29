"""Wavelet transform of the prosodic contour (F0 and energy) of a part of the signal, with wavelet_prosody_toolkit"""

from __future__ import annotations

import logging
import threading
import weakref
from dataclasses import dataclass
from typing import Literal

import numpy as np

from spiny.core import player
from spiny.core.wav.equalizer import EqBand, impulse_response

#: The time between two frames of the contours and of the transform, in seconds
FRAME_DURATION = 1 / 200

#: The number of scales of the transform, and the distance between two of them (in octaves)
NB_SCALES = 34
SCALE_DISTANCE = 0.25


@dataclass(frozen=True)
class WaveletSettings:
    """Parameters of the prosodic contour analysed by the wavelet transform

    Attributes
    ----------
    min_f0 : float
        The lowest F0 searched, in Hz
    max_f0 : float
        The highest F0 searched, in Hz
    voicing : float
        The voicing threshold of the F0 tracker (between 0 and 100)
    harmonics : float
        The harmonics parameter of the F0 tracker
    weight_f0 : float
        The weight of the F0 in the contour
    weight_energy : float
        The weight of the energy in the contour
    combination : str
        How the two features are combined: "sum" or "product"
    equalizer : tuple(EqBand)
        The bands of the equalizer applied to the signal before the analysis (none: the signal as it is)
    """

    min_f0: float = 50.0
    max_f0: float = 400.0
    voicing: float = 80.0
    harmonics: float = 50.0
    weight_f0: float = 1.0
    weight_energy: float = 1.0
    combination: Literal["sum", "product"] = "sum"
    equalizer: tuple[EqBand, ...] = ()

    def __post_init__(self) -> None:
        """Check the parameters

        Raises
        ------
        ValueError
            if the F0 limits or the weights are inconsistent
        """
        if not 0 < self.min_f0 < self.max_f0:
            raise ValueError(f"F0 limits must satisfy 0 < min F0 < max F0 (got {self.min_f0} and {self.max_f0})")
        if self.weight_f0 < 0 or self.weight_energy < 0:
            raise ValueError("The weights cannot be negative")


@dataclass(frozen=True, eq=False)
class WaveletSlice:
    """The wavelet transform of a part of the signal

    Attributes
    ----------
    data : np.ndarray
        The real part of the transform, shape (nb_frames, nb_scales), one frame every FRAME_DURATION seconds
    start_time : float
        The time of the start of the first frame, in seconds
    """

    data: np.ndarray
    start_time: float

    def covers(self, start_time: float, end_time: float) -> bool:
        """Tell if the slice contains a time range

        Parameters
        ----------
        start_time : float
            The start of the range, in seconds
        end_time : float
            The end of the range, in seconds

        Returns
        -------
        bool
            True if the whole range is in the slice
        """
        return self.start_time <= start_time and end_time <= self.start_time + self.data.shape[0] * FRAME_DURATION


#: The F0 of the last analysed part: (weak reference to the signal, key, F0), see compute_wavelet
_last_f0: dict[str, tuple[weakref.ref, tuple, np.ndarray]] = {}
_last_f0_lock = threading.Lock()


def equalized(signal: np.ndarray, rate: int, bands: tuple[EqBand, ...], first: int, last: int) -> np.ndarray:
    """Filter a part of a signal with the equalizer, as the playback does

    The filter is applied from a filter length before the part, so that the part is filtered as in the whole signal.

    Parameters
    ----------
    signal : np.ndarray
        The whole (mono) signal
    rate : int
        The sampling rate of the signal
    bands : tuple(EqBand)
        The bands of the equalizer
    first : int
        The first sample of the part
    last : int
        The sample after the last one

    Returns
    -------
    np.ndarray
        The filtered part, shape (last - first,), dtype float64
    """
    response = impulse_response(bands, rate)
    start = max(first - response.shape[0], 0)
    before = signal[start:last]
    length = before.shape[0] + response.shape[0] - 1
    n_fft = 1 << (length - 1).bit_length()
    filtered = np.fft.irfft(np.fft.rfft(before, n_fft) * np.fft.rfft(response, n_fft), n_fft)
    return filtered[first - start : last - start]


def compute_wavelet(
    signal: np.ndarray, rate: int, settings: WaveletSettings, start_time: float, end_time: float
) -> WaveletSlice:
    """Compute the wavelet transform of the prosodic contour of a part of a signal

    The contour combines the F0 and the energy of the part (see `WaveletSettings`), it is detrended and normalized
    over the part, then analysed by a Mexican hat wavelet. The function only reads its arguments, so it can run in a
    background thread.

    Parameters
    ----------
    signal : np.ndarray
        The whole (mono) signal
    rate : int
        The sampling rate of the signal
    settings : WaveletSettings
        The parameters of the contour
    start_time : float
        The start of the part, in seconds
    end_time : float
        The end of the part, in seconds

    Returns
    -------
    WaveletSlice
        The transform of the part

    Raises
    ------
    ValueError
        if the part cannot be analysed (no voiced frame, for instance)
    """
    # NOTE: imported on first use only, the toolkit is optional (see the package of the plugin)
    from wavelet_prosody_toolkit.prosody_tools import (
        cwt_utils,
        energy_processing,
        f0_processing,
        misc,
        smooth_and_interp,
    )

    first = max(int(start_time * rate), 0)
    last = max(int(end_time * rate), first)
    if settings.equalizer:
        part = equalized(signal, rate, settings.equalizer, first, last)
    else:
        part = np.ascontiguousarray(signal[first:last])
    try:
        energy = energy_processing.extract_energy(part, rate, 200, 5000, "rms")
        energy = smooth_and_interp.peak_smooth(energy, 30, 3)
        # NOTE: the F0 of the signal before the equalizer: a linear filter keeps the periods, and the F0 tracker takes
        #       most of the time, so a change of the equalizer only computes the energy and the transform again
        key = (rate, first, last, settings.min_f0, settings.max_f0, settings.harmonics, settings.voicing)
        root = signal if signal.base is None else signal.base
        with _last_f0_lock:
            known = _last_f0.get("value")
        if known is not None and known[0]() is root and known[1] == key:
            raw_pitch = known[2]
        else:
            raw_pitch = f0_processing.extract_f0(np.ascontiguousarray(signal[first:last]), rate, *key[3:], "inst_freq")
            with _last_f0_lock:
                _last_f0["value"] = (weakref.ref(root), key, raw_pitch)
        try:
            pitch = f0_processing.process(raw_pitch)
        except Exception as ex:  # NOTE: the toolkit fails on a contour without voiced frame
            logging.getLogger(__name__).info("F0 post-processing failed (%s), using the raw F0", ex)
            pitch = raw_pitch

        nb_frames = min(pitch.shape[0], energy.shape[0])
        pitch, energy = pitch[:nb_frames], energy[:nb_frames]
        if settings.combination == "product":
            # Each feature contributes (normalized + weight): a null weight, or a flat contour, contributes 1
            contour = np.ones(nb_frames)
            if settings.weight_f0 > 0 and np.std(pitch) > 0:
                contour *= misc.normalize_minmax(pitch) + settings.weight_f0
            if settings.weight_energy > 0 and np.std(energy) > 0:
                contour *= misc.normalize_minmax(energy) + settings.weight_energy
        else:
            contour = (
                misc.normalize_std(pitch) * settings.weight_f0 + misc.normalize_std(energy) * settings.weight_energy
            )
        contour = misc.normalize_std(smooth_and_interp.remove_bias(contour, 800))

        cwt, _, _ = cwt_utils.cwt_analysis(
            contour,
            mother_name="mexican_hat",
            period=3,
            first_freq=32,
            num_scales=NB_SCALES,
            scale_distance=SCALE_DISTANCE,
            apply_coi=False,
        )
    except Exception as ex:  # NOTE: the toolkit is not ours: whatever fails is reported, not raised to the GUI
        raise ValueError(f"The wavelet transform of this part cannot be computed ({ex})") from ex
    return WaveletSlice(np.real(cwt).T, first / rate)


class WaveletExtractor:
    """Continuous wavelet transform of the prosodic contour of a part of the signal loaded in the player

    Attributes
    ----------
    settings : WaveletSettings
        The parameters of the contour
    wavelet : WaveletSlice or None
        The current transform, None if there is none
    """

    def __init__(self) -> None:
        self.settings = WaveletSettings()
        self.wavelet: WaveletSlice | None = None

    def release(self) -> None:
        """Free the transform"""
        self.wavelet = None

    def extract(self, start_time: float = 0.0, end_time: float = float("inf")) -> WaveletSlice:
        """Compute the transform of a part of the loaded signal, with the current settings

        Parameters
        ----------
        start_time : float, optional
            The start of the part, in seconds. (default: 0.0)
        end_time : float, optional
            The end of the part, in seconds. (default: the end of the signal)

        Returns
        -------
        WaveletSlice
            The transform

        Raises
        ------
        ValueError
            if the part cannot be analysed
        """
        end_time = min(end_time, player.duration)
        self.wavelet = compute_wavelet(player.signal[:, 0], player.sampling_rate, self.settings, start_time, end_time)
        return self.wavelet

    def covers(self, settings: WaveletSettings, start_time: float, end_time: float) -> bool:
        """Tell if the current transform already answers a request

        Parameters
        ----------
        settings : WaveletSettings
            The requested parameters
        start_time : float
            The start of the requested part, in seconds
        end_time : float
            The end of the requested part, in seconds

        Returns
        -------
        bool
            True if the transform has these settings and contains this part
        """
        return self.wavelet is not None and settings == self.settings and self.wavelet.covers(start_time, end_time)

    def setResult(self, settings: WaveletSettings, wavelet: WaveletSlice) -> None:
        """Store a transform computed elsewhere (in a background thread)

        Parameters
        ----------
        settings : WaveletSettings
            The parameters it was computed with
        wavelet : WaveletSlice
            The transform
        """
        self.settings = settings
        self.wavelet = wavelet
