"""Wavelet transform of a prosodic contour (F0 and energy), with wavelet_prosody_toolkit"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

import numpy as np

from spiny.core import player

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
    """

    min_f0: float = 50.0
    max_f0: float = 400.0
    voicing: float = 80.0
    harmonics: float = 50.0
    weight_f0: float = 1.0
    weight_energy: float = 1.0
    combination: Literal["sum", "product"] = "sum"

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


class WaveletExtractor:
    """Continuous wavelet transform of a prosodic contour of the signal loaded in the player

    The contour combines the F0 and the energy of the signal (see `WaveletSettings`), it is detrended and normalized,
    then analysed by a Mexican hat wavelet.

    Attributes
    ----------
    settings : WaveletSettings
        The parameters of the contour
    wavelet : np.ndarray
        The real part of the transform, shape (nb_frames, NB_SCALES), one frame every FRAME_DURATION seconds
    """

    def __init__(self) -> None:
        self._logger = logging.getLogger(self.__class__.__name__)
        self.settings = WaveletSettings()
        self.wavelet = np.zeros((10, NB_SCALES))

    def resetParameters(self) -> None:
        """Go back to the default parameters"""
        self.settings = WaveletSettings()

    def release(self) -> None:
        """Free the transform (it is computed again when the plugin is selected again)"""
        self.wavelet = np.zeros((10, NB_SCALES))

    def extract(self) -> np.ndarray:
        """Compute the transform of the contour of the loaded signal

        Returns
        -------
        np.ndarray
            The transform, see the `wavelet` attribute
        """
        # NOTE: imported on first use only, the toolkit is optional (see the package of the plugin)
        from wavelet_prosody_toolkit.prosody_tools import (
            cwt_utils,
            energy_processing,
            f0_processing,
            misc,
            smooth_and_interp,
        )

        settings = self.settings
        signal, rate = player.signal[:, 0], player.sampling_rate
        energy = energy_processing.extract_energy(signal, rate, 200, 5000, "rms")
        energy = smooth_and_interp.peak_smooth(energy, 30, 3)

        raw_pitch = f0_processing.extract_f0(
            signal, rate, settings.min_f0, settings.max_f0, settings.harmonics, settings.voicing, "inst_freq"
        )
        try:
            pitch = f0_processing.process(raw_pitch)
        except Exception as ex:  # NOTE: the toolkit fails on a contour without voiced frame
            self._logger.warning("F0 post-processing failed (%s), using the raw F0", ex)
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
        self.wavelet = np.real(cwt).T
        return self.wavelet
