#!/usr/bin/env python3
"""ParticleTap vs KillerMCPL bitwise parity (engine side, no Kafka needed).

Wire format v1 (docs/plans/kafka-particle-stream.md): a tapped record and the
same particle written by KillerMCPL into a f32 .mcpl file must be bit-identical
- both sides run the same double arithmetic and the same float32 truncation,
so equality is exact, not approximate.

The simulation runs in a subprocess (same pattern as test_mcpl_units.py):
KillerMCPL only closes its file when destroyed at interpreter exit, and the
tap hands its records out through an .npz before the process ends. The test
process only reads the finished artifacts.
"""
import glob
import math
import subprocess
import sys
import textwrap

import numpy as np
import pytest

from Cinema.Prompt.mcpl import PTMCPL

# Mirror of the C++ TapRecord (PTParticleTap.hh) - itemsize doubles as the
# Python-side guard of the frozen 56-byte wire format v1.
TAP_DTYPE = np.dtype([
    ('ekin', '<f4'),
    ('polarisation', '<f4', (3,)),
    ('position', '<f4', (3,)),
    ('direction', '<f4', (3,)),
    ('time', '<f4'),
    ('weight', '<f4'),
    ('pdgcode', '<i4'),
    ('userflags', '<u4'),
])
assert TAP_DTYPE.itemsize == 56

NUM_PARTICLES = 10000

# mode 'drain': no callback, test drains the buffered records afterwards.
# mode 'callback': a ctypes callback collects every emitted batch.
_SIM_SCRIPT = textwrap.dedent('''
    import ctypes
    import sys

    import numpy as np

    from Cinema.Interface import (importFunc, type_voidp, type_cstr, type_uint,
                                  type_int, type_bool)
    from Cinema.Prompt import Prompt
    from Cinema.Prompt.geo import Volume
    from Cinema.Prompt.solid import Box
    from Cinema.Prompt.scorer import MCPLOutHelper

    outdir, mode, batch, suffix = (sys.argv[1], sys.argv[2], int(sys.argv[3]),
                                   sys.argv[4])
    NUM = {num}
    GUN_CFG = ("gun=MaxwellianGun;src_w=2;src_h=2;src_z=-100;slit_w=2;"
               "slit_h=2;slit_z=1e99;temperature=293;")

    TAP_DTYPE = np.dtype([
        ('ekin', '<f4'),
        ('polarisation', '<f4', (3,)),
        ('position', '<f4', (3,)),
        ('direction', '<f4', (3,)),
        ('time', '<f4'),
        ('weight', '<f4'),
        ('pdgcode', '<i4'),
        ('userflags', '<u4'),
    ])

    TapCallback = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint64,
                                   ctypes.c_void_p)
    tap_new = importFunc('pt_ParticleTap_new', type_voidp,
                         [type_cstr, type_uint, type_int, type_bool, type_uint])
    tap_set_cb = importFunc('pt_ParticleTap_setCallback', None,
                            [type_voidp, TapCallback, type_voidp])
    tap_drain = importFunc('pt_ParticleTap_drain', ctypes.c_uint64,
                           [type_voidp, ctypes.c_void_p, ctypes.c_uint64])
    tap_flush = importFunc('pt_ParticleTap_flush', None, [type_voidp])
    tap_count = importFunc('pt_ParticleTap_count', ctypes.c_uint64,
                           [type_voidp])

    batches = []
    cb = None
    if mode == 'callback':
        def _on_batch(records, count, _user):
            # copy immediately: the buffer is reused by the next batch
            data = ctypes.string_at(records, int(count) * TAP_DTYPE.itemsize)
            batches.append(np.frombuffer(data, dtype=TAP_DTYPE).copy())
        cb = TapCallback(_on_batch)

    class TapHandle:
        """Minimal Python handle for Volume.addScorer(pyscorer, cobj)."""
        def __init__(self, name, cobj):
            self.name = name
            self.cobj = cobj

    mcpl_name = outdir + '/parity' + suffix

    class MySim(Prompt):
        def makeWorld(self):
            world = Volume('world', Box(50, 50, 200))
            det = Volume('detector', Box(10, 10, 1))
            mcpl_out = MCPLOutHelper(mcpl_name, 2112, 100, kill=False,
                                     compress=False)
            mcpl_out.make(det)
            cobj = tap_new(('parity_tap' + suffix).encode(), 2112, 100, False,
                           batch)
            if mode == 'callback':
                tap_set_cb(cobj, cb, None)
            det.addScorer(TapHandle('parity_tap' + suffix, cobj), cobj)
            world.placeChild('detectorPhy', det, scorerGroup=100)
            self.setWorld(world)
            MySim.cobj = cobj

    sim = MySim(seed=4096)
    sim.makeWorld()
    sim.simulate(GUN_CFG, NUM)

    cobj = MySim.cobj
    n_total = int(tap_count(cobj))
    assert n_total > 0, 'no particle reached the detector'
    if mode == 'callback':
        tap_flush(cobj)
        records = (np.concatenate(batches) if batches
                   else np.empty(0, TAP_DTYPE))
        np.savez(outdir + '/tap_out.npz', records=records, n_total=n_total,
                 n_batches=len(batches))
    else:
        buf = np.empty(n_total, dtype=TAP_DTYPE)
        got = int(tap_drain(cobj, buf.ctypes.data, n_total))
        assert got == n_total, 'drain returned fewer records than counted'
        # a full drain leaves nothing behind
        left = int(tap_drain(cobj, buf.ctypes.data, n_total))
        assert left == 0, 'records left after a full drain'
        np.savez(outdir + '/tap_out.npz', records=buf, n_total=n_total,
                 n_batches=0)
    # no sim.clear() and no explicit delete: KillerMCPL only closes its file
    # at destruction - normal interpreter exit does that for both scorers
''').format(num=NUM_PARTICLES)


def _run_tap_sim(tmp_path, mode, batch, suffix):
    proc = subprocess.run(
        [sys.executable, '-c', _SIM_SCRIPT, str(tmp_path), mode, str(batch),
         suffix],
        capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, \
        f'stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}'
    return np.load(str(tmp_path / 'tap_out.npz'))


def _find_mcpl(tmp_path, prefix):
    """MCPLOutHelper appends a _pro{rank} suffix when mpi4py is importable
    (which it is in the pixi env even without mpiexec), so locate the file
    instead of guessing the exact name."""
    matches = sorted(glob.glob(str(tmp_path / (prefix + '*.mcpl'))))
    assert len(matches) == 1, f'expected exactly one mcpl output: {matches}'
    return matches[0]


def _read_mcpl(path):
    """Concatenate all particle blocks into column arrays (float64 values
    that are exactly float32-representable - mcpl read them back from f32)."""
    out = {}
    with PTMCPL(path) as f:
        for pb in f.particle_blocks:
            cols = {
                'ekin': pb.ekin,
                'position': np.column_stack([pb.x, pb.y, pb.z]),
                'direction': np.column_stack([pb.ux, pb.uy, pb.uz]),
                'time': pb.time,
                'weight': pb.weight,
                'pdgcode': pb.pdgcode,
                'userflags': pb.userflags,
                # the reader hides the raw polarisation array behind the
                # semantic extra-double fields the writer overloads it with
                'polarisation': np.column_stack([pb.survival_probability,
                                                 pb.scattering_number,
                                                 pb.differential_energy]),
            }
            for key, arr in cols.items():
                out.setdefault(key, []).append(arr)
    return {k: np.concatenate(v) for k, v in out.items()}


def _assert_bitwise_equal(tap, mcpl):
    np.testing.assert_array_equal(tap['ekin'], mcpl['ekin'].astype(np.float32))
    np.testing.assert_array_equal(tap['time'], mcpl['time'].astype(np.float32))
    np.testing.assert_array_equal(tap['weight'],
                                  mcpl['weight'].astype(np.float32))
    np.testing.assert_array_equal(tap['position'],
                                  mcpl['position'].astype(np.float32))
    np.testing.assert_array_equal(tap['direction'],
                                  mcpl['direction'].astype(np.float32))
    # polarisation overload: survival probability / scatter count / energy loss
    np.testing.assert_array_equal(tap['polarisation'],
                                  mcpl['polarisation'].astype(np.float32))
    np.testing.assert_array_equal(tap['pdgcode'], mcpl['pdgcode'])
    np.testing.assert_array_equal(tap['userflags'], mcpl['userflags'])


@pytest.mark.slow  # subprocess interpreter start + 1e4-particle simulation
def test_particle_tap_drain_matches_mcpl_bitwise(tmp_path):
    out = _run_tap_sim(tmp_path, mode='drain', batch=4096, suffix='')
    records, n_total = out['records'], int(out['n_total'])
    assert len(records) == n_total, 'drain lost records'
    assert records.dtype.itemsize == 56

    mcpl = _read_mcpl(_find_mcpl(tmp_path, 'parity'))
    assert len(mcpl['ekin']) == n_total, 'tap and mcpl scored different counts'
    _assert_bitwise_equal(records, mcpl)


@pytest.mark.slow  # subprocess interpreter start + 1e4-particle simulation
def test_particle_tap_callback_batches(tmp_path):
    batch = 1000
    out = _run_tap_sim(tmp_path, mode='callback', batch=batch, suffix='_cb')
    records, n_total = out['records'], int(out['n_total'])
    n_batches = int(out['n_batches'])
    assert len(records) == n_total, 'callback lost records'
    assert n_batches == math.ceil(n_total / batch), \
        'batch count must be ceil(N / batch_size) after flush'

    mcpl = _read_mcpl(_find_mcpl(tmp_path, 'parity_cb'))
    assert len(mcpl['ekin']) == n_total
    _assert_bitwise_equal(records, mcpl)
