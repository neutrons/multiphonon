import warnings

import histogram as H
import numpy as np


class DOSStitcherBase:
    def __call__(self, original_dos_hist, new_dos_hist, Emin, Emax):
        """Update the portion of DOS in between `Emin` and `Emax` with the new
        DOS curve. The stitching happens at the `Emax` point.

        Parameters
        ----------
        original_dos_hist:histogram
            original phonon density of states

        new_dos_hist:histogram
            new phonon density of states

        Emin:float
            minimum value for energy transfer axis

        Emax:float
            maximum value for energy transfer axis

        """
        # make sure E axis is compatible
        intersection_emin = max(original_dos_hist.E[0], new_dos_hist.E[0])
        intersection_emax = min(original_dos_hist.E[-1], new_dos_hist.E[-1])
        assert np.allclose(
            original_dos_hist[(intersection_emin, intersection_emax)].E,
            new_dos_hist[(intersection_emin, intersection_emax)].E,
        )
        # only if the spectrum is nontrivial beyond Emax, we need rescale
        assert original_dos_hist.E[-1] >= Emax
        dE = original_dos_hist.E[1] - original_dos_hist.E[0]
        if Emax + dE > original_dos_hist.E[-1]:
            rescale = False
        else:
            g_beyond_range = original_dos_hist[(Emax + dE, None)].I
            assert np.all(g_beyond_range >= 0)
            rescale = g_beyond_range.sum() > 0
        if rescale:
            scale_factor = self.match(original_dos_hist, new_dos_hist, Emin, Emax)
        else:
            scale_factor = 1.0
        # compute new DOS
        outdos = original_dos_hist.copy()
        # by updating only the front portion
        lowEportion = outdos[(Emin, Emax)]
        subset = new_dos_hist[(Emin, Emax)]
        lowEportion.I[:] = subset.I * scale_factor
        lowEportion.E2[:] = subset.E2 * (scale_factor * scale_factor)
        # now renormalize
        return normalize_dos(outdos)

    def match(self, original_dos_hist, new_dos_hist, Emin, Emax):
        # match the new and old DOS at stitching point `Emax` and compute
        # the scale factor to scale the new DOS
        raise NotImplementedError("match()")


def compute_scalefactor_using_area_criteria(original_dos_hist, new_dos_hist, Emin, Emax):
    """Update the lower E portion of the dos by keeping the area of the updated portion intact"""
    expected_sum = original_dos_hist[(Emin, Emax)].I.sum()
    sum_now = new_dos_hist[(Emin, Emax)].I.sum()
    return expected_sum / sum_now


def compute_scalefactor_using_continuous_criteria(original_dos_hist, new_dos_hist, Emin, Emax, Npoints=3):
    """Update the lower E portion of the dos by keeping the DOS value at maximum E the same as the original DOS
    the values are taken as averages of `Npoints` points with the middle point at Emax
    """
    dE = original_dos_hist.E[1] - original_dos_hist.E[0]
    hN = Npoints // 2
    bracket = Emax - dE * hN, Emax + dE * hN
    if bracket[1] > new_dos_hist.E[-1]:
        raise RuntimeError(
            "Stitching point %s too large and close to the max energy transfer for new DOS %s" % (Emax, new_dos_hist.E[-1])
        )
    expected = original_dos_hist[bracket].I.mean()
    now = new_dos_hist[bracket].I.mean()
    return expected / now


class DOSStitcher(DOSStitcherBase):
    def __init__(self, weights=None):
        self.weights = weights
        return

    def match(self, original_dos_hist, new_dos_hist, Emin, Emax):
        # if need rescale, calculate the factor using some strategies and take weighted average
        scale1 = compute_scalefactor_using_continuous_criteria(original_dos_hist, new_dos_hist, Emin, Emax, Npoints=3)
        scale2 = compute_scalefactor_using_area_criteria(original_dos_hist, new_dos_hist, Emin, Emax)
        if not np.isfinite(scale1):
            # this can happen if the original dos has value zero
            warnings.warn("fail to use the continuous criteria to determine the scale factor for combining DOSes")
            scale = scale2
        else:
            if abs(scale1 - scale2) / scale1 > 0.05:
                warnings.warn(
                    f"Scaling factor to combine DOSes calculated is not stable: {scale1} (using continuous criteria)"
                    f" vs {scale2} (using area criteria)\n"
                    f"You may want to consider adjusting the parameters such as the E range "
                    f"(Emin ={Emin} Emax={Emax}) (Emax more specifically)"
                )
            weights = self.weights
            if weights is None:
                weights = [1.0, 0.0]
            scale = np.dot([scale1, scale2], weights)
        assert np.isfinite(scale), "scale is a bad number: %s" % scale
        return scale


def normalize_dos(dos_hist):
    """Parameters
    ----------
    dos_hist:histogram
        phonon density of states

    """
    dE = dos_hist.E[1] - dos_hist.E[0]
    norm = dos_hist.I.sum() * dE
    dos_hist.I /= norm
    dos_hist.E2 /= norm * norm
    return dos_hist


def resample_dos_to_grid(E_previous, g_previous, sigma_previous, Eplus, dE):
    """Re-sample an initial DOS (at a coarser grid) onto the current Ei's energy grid.

    Gets called from multiphonon/backward/sqe2dos.py (otherwise the convergence check fails since the grids differ). Note that each Ei still needs a bin centered at 0.

    Variables:
        E_previous, g_previous, sigma_previous : the energy, DOS (and its error bars) from the previous (coarser) Ei
        E_new, g_new, sigma_new                : the energy, DOS (and its error bars) on the fine grid
        Eplus, dE                              : the current Ei's bin centers (>= 0) and bin width
    """
    # Add extra points to Eplus (since the previous energy grid goes higher than the current one)
    E_top = E_previous[-1]
    E_new = np.concatenate(
        (Eplus, np.arange(Eplus[-1] + dE, E_top + dE, dE))
    )  # may extend up to one dE past E_top; those points are zeroed below

    # Get variance from sigma
    var_previous = np.nan_to_num(sigma_previous**2)

    # Setting up things to linearly interpolate by hand
    idx = np.clip(
        np.searchsorted(E_previous, E_new), 1, len(E_previous) - 1
    )  # keep track of where things will be inserted when E_previous is interpolated
    t = (E_new - E_previous[idx - 1]) / (E_previous[idx] - E_previous[idx - 1])  # 0 at the left neighbour, 1 at the right
    above_Etop = E_new > E_previous[-1]
    # Get the previous (coarse) DOS on the new grid
    g_new = t * g_previous[idx] + (1 - t) * g_previous[idx - 1]
    g_new[above_Etop] = 0
    # Get the errors on the new grid too
    var_new = (1 - t) ** 2 * var_previous[idx - 1] + t**2 * var_previous[idx]
    sigma_new = np.sqrt(var_new)
    sigma_new[above_Etop] = 0

    # Renormalize to unit area
    norm = np.sum(g_new) * dE
    g_new /= norm
    sigma_new /= norm

    return E_new, g_new, sigma_new


def resample_dos_hist(initdos, sqe):
    """Histogram wrapper: get the DOS histogram `initdos` onto the grid of `sqe`.

    This is what sqe2dos.py calls. It takes E, I and E2 out of the histogram,
    calls resample_dos_to_grid, and builds a new DOS histogram.
    """
    # Ei grid: get the non-negative bin centers
    Efull = sqe.E
    dE = sqe.E[1] - sqe.E[0]
    Eplus = Efull[Efull > -dE / 2]  # boolean mask
    Eplus[0] = 0  # rounding cleanup: exactly zero at Eplus[0]

    # Adapting the previous DOS (and its error bars) to the Ei grid
    E_new, g_new, sigma_new = resample_dos_to_grid(initdos.E, initdos.I, np.sqrt(initdos.E2), Eplus, dE)

    # check that the new grid starts with this Ei grid
    assert np.allclose(E_new[: Eplus.size], Eplus), "re-sampled DOS grid does not start with Eplus"

    # Make the DOS histogram, as in guess_init_dos (errors= takes the errors squared)
    Eaxis = H.axis("E", E_new, "meV")
    return H.histogram("DOS", [Eaxis], data=g_new, errors=sigma_new**2)
