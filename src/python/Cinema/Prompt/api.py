#!/usr/bin/env python3
"""The engine's public API: one import surface for code outside the engine.

The symbols a foreign consumer (cinema-service-web's ``_engine.py`` adapter)
needs used to live where their first consumer put them: the case-introspection
helpers inside the ``prompt`` CLI, the plottable-parameter table inside the
``ptplot`` CLI. An embedder reaching plain stdlib introspection through a CLI
module import inherits everything that module drags in - argparse setup, the
CinemaXY import, even a ``sys.exit`` on a missing optional dep. This module is
the inversion: the implementations live *here*, and the CLI modules become
consumers of it (``promptcli`` imports the three introspection functions,
``ptplotcli`` derives its ``AVAILABLE_PARTICLE_PARAMETERS`` from
:func:`particle_parameters`).

Domain logic stays at its domain home and is only re-exported, so the single
import address does not turn the API into a grab-bag: the NCrystal validators
stay in ``Cinema.Prompt.physics`` - which owns their public spelling,
``validate_nccfg_files``/``validate_nccfg_content`` (the deprecated
underscore spellings keep aliasing them there) - and the classes stay in
``gun``, ``analysis`` and the Prompt package.

The module body is stdlib-only on purpose - importing it must never drag
numpy/pyvista/libprompt_core in. The heavy names re-export lazily via
``__getattr__`` (the PEP 562 pattern ``Cinema/__init__`` uses), so a consumer
can import this module and read ``resolve_hint_kind`` without building a
world.

Contracts (enforced by ``src/pythontests/test_prompt_api.py`` - a signature,
return shape or table change that would break the web adapter fails there, in
engine CI, before any downstream version gate sees it):

* ``get_classes_from_filepath(path)`` - ``{name: class}`` of the classes a
  case script *defines* (names it merely imports are excluded). The module is
  executed, so script side effects run; ValueError when the spec cannot be
  built, FileNotFoundError for a path that does not exist (the CLI's -g flow
  has always surfaced it that way).
* ``analyze_class_constructor(cls)`` - ``{param: {default, required, type,
  annotation}}`` for one class's ``__init__`` (``self`` excluded). ``type``
  is the get_type_hints-resolved hint: a class *object* for class-hinted
  (section) parameters, ``typing.Any`` when unhinted; ``annotation`` is the
  raw spelling.
* ``resolve_hint_kind(hint, default)`` - the hint degraded to the plain
  builtin kind (``int/float/str/bool/list/dict``) a text form can coerce, or
  ``None`` when nothing applies (the caller keeps it a plain string).
* ``particle_parameters()`` - the curated plottable-parameter table as a
  tuple; every entry is a ``ParticleParameter`` member value (membership is
  contract-tested, so an enum rename breaks here rather than downstream).
* ``validate_nccfg_files(cfg)`` / ``validate_nccfg_content(cfg)`` - the
  NCrystal config pre-checks. Both fail open (no check) when the check cannot
  be decided; files raises ValueError on a referenced-but-missing data file,
  content on NCrystal rejecting the config.
"""

import inspect
import importlib
import importlib.util
import types
from typing import Any, get_type_hints, get_origin, get_args, Union

# get_origin markers of both union spellings: `typing.Union[...]` and PEP 604 `X | None`
_UNION_ORIGINS = {Union}
if hasattr(types, 'UnionType'):
    _UNION_ORIGINS.add(types.UnionType)


def load_module_from_file(file_path: str):
    spec = importlib.util.spec_from_file_location("module.name", file_path)
    if spec is None or spec.loader is None:
        raise ValueError(f"Cannot import file: {file_path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def get_classes_from_module(module):
    return {
        name: obj for name, obj in inspect.getmembers(module, inspect.isclass)
        if obj.__module__ == module.__name__
    }


def get_classes_from_filepath(pyScriptPath: str):
    """Get classes defined in a `.py` file located at path

    Parameters
    ----------
    pyScriptPath : str
        Simulation definition Python script.

    Only classes the module *defines* come back (``__module__`` equals the
    module's own name), not the ones it merely imports; executing the module
    means the script's side effects run. Raises ValueError when the spec
    cannot be built, FileNotFoundError when the path does not exist.
    """
    module = load_module_from_file(pyScriptPath)
    if module is None:
        raise ValueError(f"Cannot load file: {pyScriptPath}")

    classes = get_classes_from_module(module)
    return classes


def analyze_class_constructor(cls):
    """Map a class's ``__init__`` onto the shared parameter table.

    Returns ``{param_name: info}`` (``self`` excluded) where each info is::

        {'default': ...,     # the declared default, or the empty sentinel
         'required': bool,   # True when there is no default
         'type': ...,        # get_type_hints-resolved hint - a class object
                             # for class-hinted (section) parameters,
                             # typing.Any when unhinted
         'annotation': ...}  # the raw annotation spelling

    ``type`` being the resolved class object (not a string) is what lets a
    consumer tell a scalar parameter from a parameter-class section without
    string matching.
    """
    sig = inspect.signature(cls.__init__)
    type_hints = get_type_hints(cls.__init__)

    params_info = {}

    for param_name, param in sig.parameters.items():
        if param_name == 'self':
            continue

        param_info = {
            'default': param.default,
            'required': param.default is inspect.Parameter.empty,
            'type': type_hints.get(param_name, Any),
            'annotation': param.annotation
        }

        params_info[param_name] = param_info

    return params_info


def resolve_hint_kind(hint, default=inspect.Parameter.empty):
    """Degrade a constructor type hint to the plain builtin kind the CLI parses

    `Optional[X]` drops its NoneType member and degrades to `X`, list/dict
    generics (e.g. `List[float]`) degrade to `list`/`dict`, and an `Any` or
    missing hint borrows the kind of the default value. Returns None when no
    builtin kind applies (the option then stays a plain string, coerced later
    by `str_or_float`).
    """
    if hint is Any or hint is inspect.Parameter.empty:
        if default is not inspect.Parameter.empty and \
                type(default) in (list, dict, int, float, str, bool):
            return type(default)
        return None
    if get_origin(hint) in _UNION_ORIGINS:
        members = [a for a in get_args(hint) if a is not type(None)]
        if len(members) != 1:
            return None
        hint = members[0]
    origin = get_origin(hint)
    if origin in (list, dict):
        return origin
    return hint if hint in (list, dict, int, float, str, bool) else None


# the plottable-parameter surface, curated: a histogram makes sense for the
# scalar particle parameters, so the polarisation components, the
# position/direction/polarisation vectors, weight and the event id
# (``userflags``) are deliberately absent. New ParticleParameter members do
# not appear here on their own - add them deliberately. Kept in presentation
# order (ptplot's --para listing, the web form's ordering).
_PARTICLE_PARAMETERS = (
    'time', 'ekin', 'x', 'y', 'z', 'ux', 'uy', 'uz',
    'momentum_transfer_q', 'energy_transfer_omega', 'scattering_angle',
    'wavelength', 'velocity',
)


def particle_parameters():
    """The plottable particle parameters, in presentation order.

    A curated subset of the ``Cinema.analysis.ParticleParameter`` enum;
    every entry is one of its member values (contract-tested, so an enum
    rename or removal breaks here in engine CI rather than downstream).
    A tuple, so nobody reorders it under everyone else.
    """
    return _PARTICLE_PARAMETERS


# re-exports: the classes a consumer instantiates or introspects, and the
# physics validators under their public spelling. All resolved on first
# attribute access, so importing this module stays light (see the module
# docstring); the resolved value is cached in globals(), bypassing
# __getattr__ afterwards.
_LAZY_EXPORTS = {
    'Prompt': ('Cinema.Prompt', 'Prompt'),
    'Gun': ('Cinema.Prompt.gun', 'Gun'),
    'ParticleParameter': ('Cinema.analysis', 'ParticleParameter'),
    'MCPL_Analyzer_1D': ('Cinema.analysis', 'MCPL_Analyzer_1D'),
    'MCPL_Analyzer_2D': ('Cinema.analysis', 'MCPL_Analyzer_2D'),
    'validate_nccfg_files': ('Cinema.Prompt.physics', 'validate_nccfg_files'),
    'validate_nccfg_content': ('Cinema.Prompt.physics', 'validate_nccfg_content'),
}


def __getattr__(name):
    entry = _LAZY_EXPORTS.get(name)
    if entry is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(entry[0]), entry[1])
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(_LAZY_EXPORTS))


__all__ = [
    # implemented here (stdlib-only)
    'analyze_class_constructor', 'get_classes_from_filepath',
    'resolve_hint_kind', 'particle_parameters',
    # re-exported lazily (see _LAZY_EXPORTS)
    'Prompt', 'Gun', 'ParticleParameter',
    'MCPL_Analyzer_1D', 'MCPL_Analyzer_2D',
    'validate_nccfg_files', 'validate_nccfg_content',
]
