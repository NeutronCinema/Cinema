#!/usr/bin/env python3

################################################################################
##                                                                            ##
##  This file is part of Cinema (code.ihep.ac.cn/cinema-developers/cinema)    ##
##                                                                            ##
##  Copyright 2021-2026 Cinema developers                                     ##
##                                                                            ##
##  Licensed under the Apache License, Version 2.0 (the "License");           ##
##  you may not use this file except in compliance with the License.          ##
##  You may obtain a copy of the License at                                   ##
##                                                                            ##
##      http://www.apache.org/licenses/LICENSE-2.0                            ##
##                                                                            ##
##  Unless required by applicable law or agreed to in writing, software       ##
##  distributed under the License is distributed on an "AS IS" BASIS,         ##
##  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.  ##
##  See the License for the specific language governing permissions and       ##
##  limitations under the License.                                            ##
##                                                                            ##
################################################################################

__version__="2.1.0"

import os, sys
if os.getenv('CINEMAPATH') is None:
    os.environ["CINEMAPATH"] = cwdir = os.path.dirname(__file__)
    sys.path.append(os.getcwd())
    sys.path.append(os.path.dirname(__file__))
    # prepend, never clobber: a deployment-provided NCRYSTAL_DATA_PATH (e.g.
    # the job service's /data/materials for generated samples) must survive;
    # the bundled ncmat dir stays first so same-name resolution is unchanged
    _dp = os.getenv('NCRYSTAL_DATA_PATH')
    _defdir = os.path.join(cwdir, 'ncmat')
    os.environ["NCRYSTAL_DATA_PATH"] = _defdir if not _dp else _defdir + ':' + _dp

from importlib import import_module

__all__ = ["CinemaXY", "CinemaXYZ", "CinemaArray"]

# The array helpers transitively load the ctypes engine (.array ->
# .convertor -> .Interface dlopens libprompt_core.so at import time), so
# importing them eagerly here made EVERY Cinema.* import - Cinema.Service's
# engine-free client included - require a loadable .so on the machine.
# They resolve lazily now (PEP 562): `from Cinema import CinemaXY` still
# works exactly as before, but merely importing the package no longer
# touches the engine - submit-only machines (the [client] extra) work
# without a configured cinema build.
_LAZY = {"CinemaXY": ".array", "CinemaXYZ": ".array", "CinemaArray": ".array"}


def __getattr__(name):
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module, __name__), name)
    globals()[name] = value  # resolve once, bypass __getattr__ afterwards
    return value


def __dir__():
    return sorted(set(globals()) | set(_LAZY))
