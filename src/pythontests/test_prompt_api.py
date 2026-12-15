"""Golden contract tests for Cinema.Prompt.api - the engine surface the
cinema-service-web adapter builds against.

The service's ``_engine.py`` wraps exactly these symbols; a signature, a
return shape, or the parameter table changing here without a test noticing is
how a "minor" engine release silently breaks the web console. Each test pins
one contract axis from the api module docstring, plus the two compatibility
promises the formalization made: the demoted names stay importable from their
old CLI homes, and physics's deprecated underscore spellings keep aliasing
the public functions.
"""

import sys
import textwrap
from inspect import Parameter
from typing import Any, Dict, List, Optional, Union

import pytest

from Cinema.Prompt import api

_EMPTY = Parameter.empty  # resolve_hint_kind's "no default" sentinel


# -- case introspection --------------------------------------------------------


def test_classes_from_filepath_contract(tmp_path):
    script = tmp_path / "case_min.py"
    script.write_text(textwrap.dedent("""
        from os import environ  # imported, not defined - must not come back

        class Base:
            pass

        class Impl(Base):
            pass
    """))
    classes = api.get_classes_from_filepath(str(script))
    assert set(classes) == {"Base", "Impl"}
    assert classes["Impl"].__bases__ == (classes["Base"],)

    # a missing file surfaces as FileNotFoundError (exec_module), an
    # unloadable spec as ValueError - the -g flow's long-standing behaviour
    with pytest.raises((ValueError, OSError)):
        api.get_classes_from_filepath(str(tmp_path / "nonexistent.py"))


class _Section:
    """A case-defined parameter class (the section convention's shape)."""
    z_mm: float = 18200.0


class _Sim:
    def __init__(self, n: int, name: str = "sans", cfg: _Section = None,
                 misc=None):
        pass


def test_analyze_class_constructor_contract():
    params = api.analyze_class_constructor(_Sim)
    assert set(params) == {"n", "name", "cfg", "misc"}

    assert params["n"]["required"] is True
    assert params["n"]["type"] is int

    assert params["name"]["required"] is False
    assert params["name"]["default"] == "sans"
    assert params["name"]["type"] is str

    # a class-hinted parameter arrives as the class OBJECT - what lets a
    # consumer tell a section from a scalar without string matching
    assert params["cfg"]["type"] is _Section

    # unhinted arrives as typing.Any, not as None
    assert params["misc"]["type"] is Any
    assert params["misc"]["required"] is False


def test_resolve_hint_kind_contract():
    K = api.resolve_hint_kind
    # exact builtins pass through
    assert K(int) is int
    assert K(str) is str
    # Optionals drop their NoneType member; unions of >1 member have no kind
    assert K(Optional[float]) is float
    assert K(Union[int, str]) is None
    if sys.version_info >= (3, 10):  # the PEP 604 spelling
        assert K(float | None) is float
    # generics degrade to their container
    assert K(List[float]) is list
    assert K(Dict[str, float]) is dict
    # Any / a missing hint borrows the default's kind, else None
    assert K(Any, 3) is int
    assert K(Any, "x") is str
    assert K(Any, _EMPTY) is None
    assert K(_EMPTY, _EMPTY) is None
    # anything else (a case-defined class among them) has no builtin kind
    assert K(_Section) is None


# -- the plottable-parameter table ---------------------------------------------


def test_particle_parameters_contract():
    from Cinema.analysis import ParticleParameter

    params = api.particle_parameters()
    assert isinstance(params, tuple)
    assert len(params) == len(set(params))
    # every entry names a real ParticleParameter member - an enum rename or
    # removal must break HERE, in engine CI, not in the web adapter
    allowed = {m.value for m in ParticleParameter}
    assert set(params) <= allowed
    # the curated surface itself is pinned: the scalar parameters only, in
    # presentation order (ptplot's --para listing, the web form's ordering)
    assert params == (
        'time', 'ekin', 'x', 'y', 'z', 'ux', 'uy', 'uz',
        'momentum_transfer_q', 'energy_transfer_omega', 'scattering_angle',
        'wavelength', 'velocity',
    )


# -- the NCrystal validators (owned by physics, re-exported here) ---------------


def test_validate_nccfg_files_contract():
    files = api.validate_nccfg_files
    # non-strings and non-ncmat strings are not this check's business
    assert files(None) is None
    assert files("idealElaScat;dense=1") is None
    # the typo class the check exists for: a referenced-but-missing data file
    with pytest.raises(ValueError, match="could not be found"):
        files("nosuchfile.ncmat;cuboid=1*1*1")


def test_validate_nccfg_content_contract():
    from Cinema.Prompt import physics

    content = api.validate_nccfg_content
    assert content is physics.validate_nccfg_content  # re-export identity
    # non-strings fail open
    assert content(None) is None
    if physics._getNcrystalCApi() is None:
        pytest.skip("NCrystal C api unavailable in this env - fails open")
    with pytest.raises(ValueError, match="NCrystal rejected"):
        content("this is not a ncrystal cfg")


def test_deprecated_underscore_aliases():
    from Cinema.Prompt import physics

    assert physics._validateNccfgFiles is physics.validate_nccfg_files
    assert physics._validateNccfgContent is physics.validate_nccfg_content


# -- lazy re-exports and the old-home compatibility promises --------------------


def test_lazy_reexports_identity():
    from Cinema.Prompt import Prompt
    from Cinema.Prompt.gun import Gun
    from Cinema.analysis import MCPL_Analyzer_1D, MCPL_Analyzer_2D, ParticleParameter
    from Cinema.Prompt import physics

    assert api.Prompt is Prompt
    assert api.Gun is Gun
    assert api.ParticleParameter is ParticleParameter
    assert api.MCPL_Analyzer_1D is MCPL_Analyzer_1D
    assert api.MCPL_Analyzer_2D is MCPL_Analyzer_2D
    assert api.validate_nccfg_files is physics.validate_nccfg_files
    # the whole documented surface is visible to dir()
    for name in api.__all__:
        assert name in dir(api)


def test_cli_homes_keep_importable():
    # the inversion demoted the CLIs to api consumers without breaking their
    # namespace: the old imports keep working, and are the api objects
    from Cinema.Prompt.cli.promptcli import (analyze_class_constructor,
                                             get_classes_from_filepath,
                                             resolve_hint_kind)

    assert analyze_class_constructor is api.analyze_class_constructor
    assert get_classes_from_filepath is api.get_classes_from_filepath
    assert resolve_hint_kind is api.resolve_hint_kind

    from Cinema.Prompt.cli import ptplotcli

    assert ptplotcli.AVAILABLE_PARTICLE_PARAMETERS == api.particle_parameters()
