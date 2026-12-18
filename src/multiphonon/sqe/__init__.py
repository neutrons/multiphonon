#!/usr/bin/env python
#
# Jiao Lin


import importlib.machinery
import importlib.util

import histogram as H
import numpy as np


def load_source(modname, filename):
    loader = importlib.machinery.SourceFileLoader(modname, filename)
    spec = importlib.util.spec_from_file_location(modname, filename, loader=loader)
    module = importlib.util.module_from_spec(spec)
    # The module is always executed and not cached in sys.modules.
    # Uncomment the following line to cache the module.
    # sys.modules[module.__name__] = module
    loader.exec_module(module)
    return module


def _conv_unit_label(un):
    """Helper function for plotting"""
    unstr = str(un)
    conv = {"1e+10*m**-1": r"$\AA ^{-1}$", "1.60218e-22*m**2*kg*s**-2": "meV"}
    try:
        out = conv[unstr]
    except KeyError:
        out = unstr
    return out


def plot(iqe, ax=None, colorbar=True):
    """Plot I(Q,E) histogram

    Parameters
    ----------
    iqe: histogram
        input IQE
    optional arguments:
        ax = axes handle to plot to
        colorbar = Bool True to add a colorbar

    """
    Q = iqe.Q
    try:
        E = iqe.energy
    except:
        E = iqe.E
        pass
    Qg, Eg = np.mgrid[Q[0] : Q[-1] + 1e-5 : Q[1] - Q[0], E[0] : E[-1] + 1e-5 : E[1] - E[0]]
    import numpy.ma as ma

    Zm = ma.array(iqe.I, mask=np.isnan(iqe.I))
    if ax is None:
        from matplotlib import pyplot as plt

        f, ax = plt.subplots()
    imh = ax.pcolormesh(Qg, Eg, Zm, shading="auto")
    imh.set_clim(0, np.nanmax(iqe.I))
    ax.set_xlim(np.min(Q), np.max(Q))
    axlabels = {idx: f"{iqe.axes()[idx].name()}({_conv_unit_label(iqe.axes()[idx].unit())})" for idx in range(2)}
    ax.set_xlabel(axlabels[0])
    ax.set_ylabel(axlabels[1])
    ax.set_xlim(np.min(Q), np.max(Q))
    ax.set_ylim(np.min(E), np.max(E))
    if colorbar:
        f = ax.get_figure()
        f.colorbar(imh, ax=ax)
    return imh


def interp(iqehist, newE):
    """Compute a new IQE histogram from the given IQE using the new energy array by interpolation

    Parameters
    ----------
    iqehist: histogram
        input IQE

    newE:numpy array of floats
        new energy centers in meV

    """
    from scipy import interpolate

    mask = iqehist.I != iqehist.I

    # find energy boundaries of dynamic range for each Q
    def get_boundary_indexes(a):
        nz = np.nonzero(a)[0]
        if nz.size:
            return nz[0], nz[-1]
        else:
            return 0, 0

    boundary_indexes = [get_boundary_indexes(row) for row in np.logical_not(mask)]
    try:
        E = iqehist.energy
    except:
        E = iqehist.E
    Eranges = [(E[ind1], E[ind2]) for ind1, ind2 in boundary_indexes]
    #
    iqehist.I[mask] = 0
    iqehist.E2[mask] = 0
    Q = iqehist.Q
    f = interpolate.RectBivariateSpline(E, Q, iqehist.I.T, kx=1, ky=1)
    E2f = interpolate.RectBivariateSpline(E, Q, iqehist.E2.T, kx=1, ky=1)
    dE = E[1] - E[0]
    Emin = E[0] // dE * dE
    Emax = E[-1] // dE * dE
    # Enew = np.arange(Emin, Emax+dE/2, dE)
    newS = f(newE, Q).T
    newS_E2 = E2f(newE, Q).T
    # create new histogram
    Eaxis = H.axis("E", newE, unit="meV")
    Qaxis = H.axis("Q", Q, unit="1./angstrom")
    newHist = H.histogram("IQE", [Qaxis, Eaxis], data=newS, errors=newS_E2)
    #
    for Erange, q in zip(Eranges, Q):
        Emin, Emax = Erange
        if Emin > newE[0]:
            Emin = min(Emin, newE[-1])
            newHist[q, (None, Emin)].I[:] = np.nan
            newHist[q, (None, Emin)].E2[:] = np.nan
        if Emax < newE[-1]:
            Emax = max(Emax, newE[0])
            newHist[q, (Emax, None)].I[:] = np.nan
            newHist[q, (Emax, None)].E2[:] = np.nan
        continue
    return newHist


def dynamical_range_mask(sqe, Ei):
    """Calculate a mask of dynamical range being measured
    at the given incident energy.
    0 means within dynamical range

    Parameters
    ----------
    sqe: histogram
        S(Q,E)

    Ei:float
        incident energy

    """
    Q = sqe.Q
    E = sqe.E
    Ef = Ei - E
    from ..units.neutron import SE2K, e2k

    ki = e2k(Ei)
    import numpy as np

    with np.errstate(invalid="ignore"):  # e_bound > Ei gives Ef < 0 -> nan (sqrt of a neg #)
        kf = Ef**0.5 * SE2K

    kf = np.tile(kf, Q.size)
    kf.shape = Q.size, -1
    Q2d = np.repeat(Q, E.size)
    Q2d.shape = Q.size, -1
    mask = np.zeros(sqe.I.shape, dtype="bool")
    mask = (ki + kf > Q2d) * (ki + Q2d > kf) * (kf + Q2d > ki)
    return np.logical_not(mask)
