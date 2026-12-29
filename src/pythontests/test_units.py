"""Regression test for the Cinema.Interface.units constants.

2026-10-10: `fs` was defined as s*1e15 (30 orders of magnitude off); the
time-unit ladder must express durations in seconds, matching ps.
"""
import numpy as np
import pytest

from Cinema.Interface import units as u


def test_time_unit_ladder():
    assert u.s == pytest.approx(1.0)
    assert u.ps == pytest.approx(1e-12)
    assert u.fs == pytest.approx(1e-15)  # regression: was 1e15
    assert u.THz == pytest.approx(1e12)


def test_energy_unit_ladder():
    assert u.MeV == pytest.approx(1e6)
    assert u.meV == pytest.approx(1e-3)


def test_rad_per_fs_conversion():
    # 1 rad/fs = 1e15 rad/s, independent of the `fs` duration constant
    assert u.radpfs2meV == pytest.approx(u.radpsec2meV * 1e15)


# ---------------------------------------------------------------------------
# UnitSystem (single source for named unit systems), 2026-12-25
# ---------------------------------------------------------------------------

def test_ladder_gaps():
    # gaps frozen in docs/plans/units-single-source.md: keV/GeV, ms/us/ns, um
    assert u.keV == pytest.approx(1e3)
    assert u.GeV == pytest.approx(1e9)
    assert u.ms == pytest.approx(1e-3)
    assert u.us == pytest.approx(1e-6)
    assert u.ns == pytest.approx(1e-9)
    assert u.um == pytest.approx(1e-6 * u.m)  # module length base is aa
    assert u.nm == pytest.approx(1e-9 * u.m)
    assert 'nm' in u._LENGTH_UNITS


def test_singletons():
    assert (u.ENGINE_UNITS.energy, u.ENGINE_UNITS.length, u.ENGINE_UNITS.time) == ('eV', 'mm', 's')
    assert (u.MCPL_UNITS.energy, u.MCPL_UNITS.length, u.MCPL_UNITS.time) == ('MeV', 'cm', 'ms')


def test_unitsystem_validation():
    with pytest.raises(ValueError):
        u.UnitSystem('XeV', 'mm', 's')
    with pytest.raises(ValueError):
        u.UnitSystem('eV', 'mm', 'sec')
    with pytest.raises(ValueError):
        u.ENGINE_UNITS.unit('mass')  # only energy/length/time dimensions


def test_unitsystem_immutable():
    with pytest.raises(AttributeError):
        u.ENGINE_UNITS.energy = 'keV'
    with pytest.raises(AttributeError):
        u.MCPL_UNITS.length = 'mm'


def test_factor_against_module_base():
    # module base is eV/aa/s; factors must quote the module constants
    assert u.MCPL_UNITS.factor('energy') == u.MeV
    assert u.MCPL_UNITS.factor('length') == u.cm
    assert u.MCPL_UNITS.factor('time') == u.ms
    assert u.ENGINE_UNITS.factor('energy') == u.eV
    assert u.ENGINE_UNITS.factor('length') == u.mm
    assert u.ENGINE_UNITS.factor('time') == u.s


def test_convert_scalar_and_array():
    scalar = u.MCPL_UNITS.convert(2.5, u.ENGINE_UNITS, 'energy')  # 2.5 MeV -> eV
    arr = u.MCPL_UNITS.convert(np.array([1.0, 2.5, -3.0]), u.ENGINE_UNITS, 'energy')
    assert scalar == pytest.approx(2.5e6)
    assert arr.shape == (3,)
    assert arr[1] == pytest.approx(scalar)


def test_convert_directions():
    # ms->s divides, s->ms multiplies: the two directions must invert exactly
    assert u.MCPL_UNITS.convert(1.0, u.ENGINE_UNITS, 'time') == pytest.approx(1e-3)
    assert u.ENGINE_UNITS.convert(1.0, u.MCPL_UNITS, 'time') == pytest.approx(1e3)
    assert u.MCPL_UNITS.convert(1.0, u.ENGINE_UNITS, 'length') == pytest.approx(1e1)
    assert u.MCPL_UNITS.convert(1.0, u.ENGINE_UNITS, 'energy') == pytest.approx(1e6)


def test_convert_roundtrip_approx():
    # powers of ten do not guarantee bit-exact round trips for arbitrary
    # doubles — approx only (bit-identity is promised for the constants)
    for dim, val in [('energy', 3.7), ('length', 0.42), ('time', 1.23)]:
        there = u.ENGINE_UNITS.convert(val, u.MCPL_UNITS, dim)
        back = u.MCPL_UNITS.convert(there, u.ENGINE_UNITS, dim)
        assert back == pytest.approx(val)


def test_boundary_factor_dicts():
    # exact: the quotients involved are exact powers of ten in double
    assert u.MCPL_TO_ENGINE_FACTORS == {'ekin': 1e6, 'time': 1e-3, 'position': 1e1}
    assert u.ENGINE_TO_MCPL_FACTORS == {'ekin': 1e-6, 'time': 1e3, 'position': 1e-1}
    dim_of = {'ekin': 'energy', 'time': 'time', 'position': 'length'}
    for d, dim in dim_of.items():
        assert u.MCPL_TO_ENGINE_FACTORS[d] == u.MCPL_UNITS.convert(1.0, u.ENGINE_UNITS, dim)
        assert u.ENGINE_TO_MCPL_FACTORS[d] == u.ENGINE_UNITS.convert(1.0, u.MCPL_UNITS, dim)


def test_gun_pdata_units():
    # gun pdata layout: ekin, w, t, pos[3], dir[3] (see Prompt/gun.py)
    assert u.GUN_PDATA_UNITS == ('eV', None, 's', 'mm', 'mm', 'mm',
                                 None, None, None)
    # every non-None entry must be a name the ladder knows
    dim_of = ('energy', None, 'time', 'length', 'length', 'length',
              None, None, None)
    for dim, name in zip(dim_of, u.GUN_PDATA_UNITS):
        assert dim is None or name in u._DIM_TABLES[dim]


def test_named_factors_match_ladder():
    # the literal cross-unit factors must equal the ladder quotients exactly
    # (powers of ten divide exactly in double rounding)
    assert u.eV_per_MeV == u.eV / u.MeV
    assert u.MeV_per_eV == u.MeV / u.eV
    assert u.eV_per_keV == u.eV / u.keV
    assert u.keV_per_eV == u.keV / u.eV
    assert u.eV_per_meV == u.eV / u.meV
    assert u.meV_per_eV == u.meV / u.eV


def test_convertor_interop():
    from Cinema import convertor
    # public API cross-check, exact equality on both sides
    assert convertor.MeV2eV(2.5) == u.MCPL_UNITS.convert(2.5, u.ENGINE_UNITS, 'energy')
    assert convertor.eV2MeV(2.5) == u.ENGINE_UNITS.convert(2.5, u.MCPL_UNITS, 'energy')
    # converged private factors must be bit-identical to the old literals
    assert convertor._eV2MeV == 1e-6
    assert convertor._MeV2eV == 1e6
    assert convertor._eV2keV == 1e-3
    assert convertor._keV2eV == 1e3
    assert convertor._eV2meV == 1e3
    assert convertor._meV2eV == 1e-3
