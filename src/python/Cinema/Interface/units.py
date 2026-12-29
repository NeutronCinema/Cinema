"""Cinema Python 侧唯一单位出处（single source of units）。

三个并存的单位制（换算只允许走文末 UnitSystem，不要在别处新写字面量）：
- 引擎内部制  eV / mm / s   —— 对齐 C++ PTUnitSystem.hh（Unit::eV=1, mm=1, s=1）
- MCPL 边界制  MeV / cm / ms —— 对齐 mcpl.h（.mcpl 文件与 Kafka 粒子流的线上制）
- 本模块基数  eV / Å / s    —— 历史声子侧约定；只影响常数书写，不影响因子数值

新增单位：补进上方梯表 + 文末 _DIM_TABLES，两处都要。
"""
import numpy as np

aa = 1.
mm = 1.e7*aa
cm = 1.e8*aa
m = 1.e10*aa
um = 1.e4*aa
nm = 1.e1*aa
barn = 1e-24*cm**2
fm = 1.e-13*cm
au = 0.529177249*aa

K = 1.
eV = 1.
MeV = 1e6*eV
meV = 1e-3*eV
keV = 1e3*eV
GeV = 1e9*eV

s = 1.
ms = 1e-3*s
us = 1e-6*s
ns = 1e-9*s
ps = s*1e-12
fs = s*1e-15
THz=1e12/s

c = 299792458*m/s
umass = 931.494095*MeV/c**2
kb = 8.6173324e-5*eV/K

planck = 4.13566769692386e-15  #(source: NIST/CODATA 2018) [eV*s]
hbar = planck*0.5/np.pi  #[eV*s]6.582119569509068e-16
radpsec2eV = hbar
eV2radpsec = 1./radpsec2eV
radpsec2meV = radpsec2eV*1e3
radpfs2meV = radpsec2meV*1e15

deg2rad = np.pi/180.
eV2kk = 1/2.072124652399821e-3
dalton2kg =  1.660539040e-27  # amu to kg (source: NIST/CODATA 2018)
dalton2eVc2 =  931494095.17  # amu to eV/c^2 (source: NIST/CODATA 2018)
avogadro = 6.022140857e23  # mol^-1 (source: NIST/CODATA 2018)
boltzmann = 8.6173303e-5   # eV/K
neutron_mass = 1.674927471e-24  #gram
neutron_mass_evc2 = 1.0454075098625835e-28  #eV/(Aa/s)^2
neutron_atomic_mass = 1.00866491588  #atomic unit
atomic_mass = neutron_mass_evc2/neutron_atomic_mass
ekin2v = np.sqrt(2.0/neutron_mass_evc2)  #multiply with sqrt(ekin) to get velocity in Aa/s

# -----------------------------------------------------------------------------
# UnitSystem: 具名单位制（单位制之间的换算只允许走这里）
# -----------------------------------------------------------------------------

# 梯表：每维一张 名字→到模块基数（eV/Å/s）因子 的表，因子值直接引用模块常数
_ENERGY_UNITS = {'eV': eV, 'meV': meV, 'keV': keV, 'MeV': MeV, 'GeV': GeV}
_LENGTH_UNITS = {'aa': aa, 'nm': nm, 'um': um, 'mm': mm, 'cm': cm, 'm': m}
_TIME_UNITS = {'s': s, 'ms': ms, 'us': us, 'ns': ns, 'ps': ps, 'fs': fs}
_DIM_TABLES = {'energy': _ENERGY_UNITS, 'length': _LENGTH_UNITS, 'time': _TIME_UNITS}


class UnitSystem:
    """具名单位制：energy/length/time 三维各持一个单位名。不可变。

    用法：``MCPL_UNITS.convert(x, ENGINE_UNITS, 'energy')`` —— x 以 MCPL 制计，换到 ENGINE 制。
    """

    __slots__ = ('_units',)

    def __init__(self, energy: str, length: str, time: str):
        units = {'energy': energy, 'length': length, 'time': time}
        for dim, name in units.items():
            if name not in _DIM_TABLES[dim]:
                raise ValueError(f"unknown {dim} unit {name!r}, "
                                 f"choose from {sorted(_DIM_TABLES[dim])}")
        object.__setattr__(self, '_units', units)

    def __setattr__(self, *_):
        raise AttributeError('UnitSystem is immutable')

    def __repr__(self):
        return (f"UnitSystem(energy={self.energy!r}, "
                f"length={self.length!r}, time={self.time!r})")

    @property
    def energy(self) -> str:
        return self._units['energy']

    @property
    def length(self) -> str:
        return self._units['length']

    @property
    def time(self) -> str:
        return self._units['time']

    def unit(self, dimension: str) -> str:
        if dimension not in _DIM_TABLES:
            raise ValueError(f"unknown dimension {dimension!r}, "
                             f"choose from {sorted(_DIM_TABLES)}")
        return self._units[dimension]

    def factor(self, dimension: str) -> float:
        """本制该维单位 → 模块基数（eV/Å/s）的因子。"""
        return _DIM_TABLES[dimension][self.unit(dimension)]

    def convert(self, value, dst: 'UnitSystem', dimension: str):
        """把本制下的 value 换算到 dst 制（标量/numpy 数组通吃）。

        读法：MCPL_UNITS.convert(x, ENGINE_UNITS, 'energy') = x 的 ekin 以 MeV 计，换成 eV。
        接收者即源单位制，方向一目了然；无状态纯计算。
        实现 = value * (self.factor(d) / dst.factor(d))——先算因子商再乘一次：
        同一对 (src, dst, dimension) 的因子是确定的单个 double，不随调用漂移。
        """
        return value * (self.factor(dimension) / dst.factor(dimension))


# 具名单例：名字带 _UNITS 后缀，一眼看出是单位制
ENGINE_UNITS = UnitSystem('eV', 'mm', 's')   # 引擎内部制（对齐 C++ PTUnitSystem.hh）
MCPL_UNITS = UnitSystem('MeV', 'cm', 'ms')   # MCPL / Kafka 粒子流制（对齐 mcpl.h）

# Kafka 边界因子（值由 convert 方法算出，不是字面量）：
# MCPL 制字段值 × MCPL_TO_ENGINE_FACTORS 即得 ENGINE 制，反方向同理。
MCPL_TO_ENGINE_FACTORS = {
    'ekin':     MCPL_UNITS.convert(1.0, ENGINE_UNITS, 'energy'),    # = 1e6   MeV→eV
    'time':     MCPL_UNITS.convert(1.0, ENGINE_UNITS, 'time'),      # = 1e-3  ms→s
    'position': MCPL_UNITS.convert(1.0, ENGINE_UNITS, 'length'),    # = 1e1   cm→mm
}
ENGINE_TO_MCPL_FACTORS = {
    'ekin':     ENGINE_UNITS.convert(1.0, MCPL_UNITS, 'energy'),    # = 1e-6  eV→MeV
    'time':     ENGINE_UNITS.convert(1.0, MCPL_UNITS, 'time'),      # = 1e3   s→ms
    'position': ENGINE_UNITS.convert(1.0, MCPL_UNITS, 'length'),    # = 1e-1  mm→cm
}

# 常用跨单位因子：字面量定义（使用处零除法；除法仅出现在测试里做一致性校验）。
# 与梯表的一致性（如 eV_per_MeV == eV/MeV）由 test_units.py 逐条断言——
# 十的幂的商与字面量位级相同，断言用 == 精确比较。
eV_per_MeV = 1e-6   # == eV/MeV
MeV_per_eV = 1e6    # == MeV/eV
eV_per_keV = 1e-3   # == eV/keV
keV_per_eV = 1e3    # == keV/eV
eV_per_meV = 1e3    # == eV/meV
meV_per_eV = 1e-3   # == meV/eV

# PythonGun pdata 9 列（ekin, w, t, pos[3], dir[3]）各列单位；None = 无量纲
GUN_PDATA_UNITS = ('eV', None, 's', 'mm', 'mm', 'mm', None, None, None)
