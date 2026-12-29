# 单位单一出处（Python 侧）— 实施计划

分支：`kafka-particle-tap`（作为 Kafka 粒子流计划的第 0 步先行）。
关联文档：`docs/plans/kafka-particle-stream.md`。

## Context

仓库单位换算散落多处、出过真实事故（`convertor.py` 2026-10-10 eV/meV 写反）。用户拍板（2026-12-25）：Kafka 粒子流之前，先把 Python 侧单位管理收敛成单一出处。

**完整图景（探索核实，file:line 已验）——四处散落**：

| # | 位置 | 内容 | 用户 |
|---|---|---|---|
| 1 | `src/python/Cinema/Interface/units.py`（43 行） | **已有常数模块**：长度 Å 基（`aa=1, mm=1e7*aa, cm, m, barn, fm, au`）、能量 eV 基（`eV, MeV, meV`）、时间 s 基（`s, ps, fs, THz`）+ 物理常数 | PiXiu/Tak/Experiment/Interface 共 8 文件；**已有测试** `test_units.py`、`test_units_constants.py` |
| 2 | `src/python/Cinema/convertor.py:52-57` | 私有能量常数 6 个（`_eV2MeV=1e-6` 等）；事故案底在注释 | 自身 15 个公共函数 |
| 3 | `src/python/Cinema/analysis.py:107-206` | `TimeUnit/EnergyUnit/LengthUnit` 枚举各带 `conversion_factor` 字典（内部存储制 = ms/MeV/cm，恰与 MCPL 制一致） | 分析端 |
| 4 | C++ `PTUnitSystem.hh` + gun SOA 注释 | 引擎制 eV/mm/s（`Unit::eV=1/mm=1/s=1` 声明，约 8 处在用）；`PTMCPLBinaryWrite.cc:96-125` 未引用它（裸 ×0.1/×1e-6/×1e-3） | 引擎 |

**附带发现（只记录不改）**：C++↔Python 物理常数微差——`planck` C++ 4.135667662e-15（CODATA 2014）vs Python 4.13566769692386e-15（CODATA 2018）。改动会破坏位级一致，列为后续独立决策。

三套单位本身：引擎内部 eV/mm/s；MCPL 边界 MeV/cm/ms（`mcpl.h:37-54`）；Kafka 流上已冻结为 MCPL 制（见 kafka 计划的格式 v1 节）。

## 设计：扩展现有 Interface/units.py（不新建第五处）

原方案"新建 `Cinema/units.py`"作废——探索发现 `Interface/units.py` 已是半个出处且有现成测试，新建会变成第五处散落。

### 1. `src/python/Cinema/Interface/units.py`（编辑：补梯表 + 加类）

- 模块 docstring 升级为**权威声明**：引擎内部制 = eV/mm/s（对齐 C++ `PTUnitSystem.hh`）；MCPL 边界 = MeV/cm/ms（对齐 `mcpl.h`）；本模块 = Python 侧唯一单位出处；本模块自身基数 eV/Å/s（历史声子侧兼容，不影响因子值）。
- 补齐梯表缺口：能量 `keV, GeV`；时间 `ms, us, ns`；长度 `um, nm`。

#### UnitSystem 类设计

```python
# —— 梯表：每维一张 名字→到模块基数(eV/Å/s)因子 的表，因子值直接引用模块常数 ——
_ENERGY_UNITS = {'eV': eV, 'meV': meV, 'keV': keV, 'MeV': MeV, 'GeV': GeV}
_LENGTH_UNITS = {'aa': aa, 'um': um, 'mm': mm, 'cm': cm, 'm': m}
_TIME_UNITS   = {'s': s, 'ms': ms, 'us': us, 'ns': ns, 'ps': ps, 'fs': fs}
_DIM_TABLES   = {'energy': _ENERGY_UNITS, 'length': _LENGTH_UNITS, 'time': _TIME_UNITS}


class UnitSystem:
    """具名单位制：energy/length/time 三维各持一个单位名。不可变。

    持单位名而非因子：构造期即查梯表校验，拼错立刻 ValueError，
    杜绝"单位写反/写错静默通过"（convertor 曾有未知单位静默当 eV 的案底）。
    """
    __slots__ = ('_units',)

    def __init__(self, energy: str, length: str, time: str):
        units = {'energy': energy, 'length': length, 'time': time}
        for dim, name in units.items():
            if name not in _DIM_TABLES[dim]:
                raise ValueError(f"unknown {dim} unit {name!r}, "
                                 f"choose from {sorted(_DIM_TABLES[dim])}")
        object.__setattr__(self, '_units', units)

    def __setattr__(self, *_):        # 冻结：单例不允许运行期被改
        raise AttributeError('UnitSystem is immutable')

    def __repr__(self):
        u = self._units
        return (f"UnitSystem(energy={u['energy']!r}, "
                f"length={u['length']!r}, time={u['time']!r})")

    @property
    def energy(self) -> str: return self._units['energy']
    @property
    def length(self) -> str: return self._units['length']
    @property
    def time(self) -> str:   return self._units['time']

    def unit(self, dimension: str) -> str:
        """该维的单位名（dimension: 'energy'|'length'|'time'）。"""
        return self._units[dimension]

    def factor(self, dimension: str) -> float:
        """本制该维单位 → 模块基数（eV/Å/s）的因子。"""
        return _DIM_TABLES[dimension][self._units[dimension]]

    def convert(self, value, dst: 'UnitSystem', dimension: str):
        """把本制下的 value 换算到 dst 制（标量/numpy 数组通吃）。

        读法：MCPL_UNITS.convert(x, ENGINE_UNITS, 'energy') = x 的 ekin 以 MeV 计，换成 eV。
        接收者即源单位制，方向一目了然；无状态纯计算。
        实现 = value * (self.factor(d) / dst.factor(d))——先算因子商再乘一次：
        同一对 (src, dst, dimension) 的因子是确定的单个 double，不随调用漂移。
        """
        return value * (self.factor(dimension) / dst.factor(dimension))
```

**设计要点**：
- **持单位名而非因子**——可读（`MCPL_UNITS.energy == 'MeV'` 一眼看懂）、构造期校验、写错名字当场炸。
- **单基数换算**（eV/Å/s，沿用模块现状）——现有常数与 8 个消费文件零改动；跨制因子 = 两因子之商。
- **convert 做成实例方法**（`src.convert(value, dst, dimension)`）——接收者即"源单位制"，调用方向一目了然；因子商先算后乘，同一对制的因子是单个确定 double；无状态，numpy 数组广播通吃。
- **严格校验**——未知单位名 `ValueError`，不做大小写折叠、不做静默 fallback（案底见 convertor 2026-10-10 注释）。
- **不可变 + `__slots__`**——单例全大写且带 `_UNITS` 后缀（`ENGINE_UNITS`/`MCPL_UNITS`），名字自带单位制信息，防运行期篡改后全局失准。
- **不做**：量纲算术重载（`UnitSystem` 不参与 `*` 运算）、质量/温度维（将来要加 = 梯表加键，向后兼容）。

#### 单例与 Kafka 边界层

```python
ENGINE_UNITS = UnitSystem(energy='eV', length='mm', time='s')        # 引擎内部制，对齐 C++ PTUnitSystem.hh
MCPL_UNITS   = UnitSystem(energy='MeV', length='cm', time='ms')      # MCPL/Kafka 流制，对齐 mcpl.h

# Kafka 边界因子（值由 convert 方法算出，不是字面量）：
MCPL_TO_ENGINE_FACTORS = {
    'ekin':     MCPL_UNITS.convert(1.0, ENGINE_UNITS, 'energy'),    # = 1e6  MeV→eV
    'time':     MCPL_UNITS.convert(1.0, ENGINE_UNITS, 'time'),      # = 1e-3  ms→s（×1e-3：毫秒换秒是除）
    'position': MCPL_UNITS.convert(1.0, ENGINE_UNITS, 'length'),    # = 1e1  cm→mm
}
ENGINE_TO_MCPL_FACTORS = {
    'ekin':     ENGINE_UNITS.convert(1.0, MCPL_UNITS, 'energy'),    # = 1e-6
    'time':     ENGINE_UNITS.convert(1.0, MCPL_UNITS, 'time'),      # = 1e3   s→ms
    'position': ENGINE_UNITS.convert(1.0, MCPL_UNITS, 'length'),    # = 1e-1
}

# gun.pdata 9 字段的单位标注（文档性常量；None = 无量纲）：
GUN_PDATA_UNITS = ('eV', None, 's', 'mm', 'mm', 'mm', None, None, None)
#                    ekin   w    t   pos×3            dir×3
```

- 现有名字与数值**一个不动**（8 个消费文件零影响）。

### 2. `src/python/Cinema/convertor.py`（编辑：常数收敛）

- 6 个私有常数（`_eV2MeV` 等）改为纯别名引用 units 里的具名因子常数（`eV_per_MeV` 等，字面量定义，convertor 零除法——除法只留在测试里做一致性校验：字面量 == 梯表商，十的幂位级成立）；事故注释保留并补一句"因子现出自 Interface.units"。
- 公共 API（`__all__` 15 名）签名行为零变化——`array.py:10` 的星号导入、`analysis.py:8` 的 9 名、scripts 里大量 `wl2ekin` 等全部不动。

### 3. 测试（扩展 `src/pythontests/test_units.py`，照现有风格：裸函数 + `pytest.approx`）

- 新增断言：梯表完备（keV/GeV/ms/µs/ns/µm/nm）；`ENGINE_UNITS`/`MCPL_UNITS` 单例三维正确；`convert` 方法标量/数组一致；往返用 `pytest.approx`（10 的幂因子对任意 double **不保证位级往返**——位级等价只承诺常数收敛本身，不承诺换算往返）；边界 dict 与 `convert` 互验；与 `convertor` 函数互验（`convertor.MeV2eV(2.5) == MCPL_UNITS.convert(2.5, ENGINE_UNITS, 'energy')`，精确相等）。
- 既有 `test_units.py`/`test_units_constants.py`/`test_convertor_analytic.py` 原样全绿 = 位级等价的证明。
- 纯 Python 测试，无需引擎 `.so`；`pixi run test`（`pytest src/pythontests -q --forked`）天然可跑。

### 4. 范围外（明确不做，防蔓延）

- `analysis.py` 三个枚举字典改为引用单例——后续专项。
- scorer 轴单位标注（WlSpectrumHelper 默认 0.1-10 疑似 Å、TOF `max=40e-3` 疑似 s、DirectSqw eV 等散在 docstring，探索时确认 scorer.py 内无换算发生）——后续专项。
- C++ 侧：`PTMCPLBinaryWrite` 三处字面量收敛 + tap 引用 `Unit::` 常数——**随 Kafka 计划的 tap 步骤一起做**（同一次重编译），本计划不动 C++。
- C++↔Python 物理常数对齐（planck 等）——独立决策。

## 文件清单

| 文件 | 动作 |
|---|---|
| `src/python/Cinema/Interface/units.py` | 编辑（docstring、补梯表、UnitSystem+单例、边界 dict） |
| `src/python/Cinema/convertor.py` | 编辑（6 个私有常数改引用，~6 行） |
| `src/pythontests/test_units.py` | 扩展（新增断言组） |

## 验证

1. `pixi run test` 全绿，既有测试无一变化（纯 Python 改动不需重建 `.so`）。
2. REPL 冒烟：`from Cinema.Interface import units as u; units.MCPL_TO_ENGINE_FACTORS` = `{'ekin': 1e6, 'time': 1e-3, 'position': 1e1}`（MeV→eV、ms→s、cm→mm；初稿曾把 time 写成 1e3——已修正，测试按真实值断言）。
3. Kafka 新仓 `records.py`/`KafkaGun` 引用此出处、零自带常数。
4. 全部改动 `git add` 入暂存，**不 commit**，等用户指令。
