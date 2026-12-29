# Prompt 粒子流 Kafka 化（绕过 MCPL 文件）— 实施计划

## Context

把 prompt 引擎的粒子输出从"写 MCPL 文件→分析程序读文件"改为**内存态直接上 Kafka 流**：在粒子进出探测器、还没写文件之前装一个**分路器（tap）**，粒子态批量送 Kafka；分析程序从流里取粒子——给它一个"长得和 mcpl 文件一样"的对象，现有 `MCPL_Analyzer_1D/2D` 一行不改直接用；另外提供 `KafkaGun` 从流里取粒子注入引擎（把一个仿真的输出当下一个仿真的输入）。双向接口都齐。

用户指令：引擎仓**从 dev 开分支**做分路器；Kafka 适配层全部放新仓 `external/cinema-kafka-stream`（已建好，main，origin 已连）；测试**参考 `external/kafka-python-demo`**（confluent-kafka 正式写法 + 真实测试集群）。全程**改动只放暂存区，用户明说才 commit/push**。

## 术语表（大白话）

- **tap（分路器）**：在水管上开旁路阀——粒子还没写成 mcpl 文件之前，把它的数据**复制一份**引出来送 Kafka。原流程照常走，不受影响。注意不叫"多路器/multiplexer"——那是"多合一"；而"一份流同时喂多个分析程序"这种扇出是 Kafka 消费组机制免费提供的，不需要组件自己去做。
- **接口伪装（同形对象）**：做一个和 mcpl 文件"长得一模一样"的对象——提供同样的 `.particle_blocks` 逐块读粒子接口。Python 只认接口不认出身，现有分析程序拿到它就直接当文件用，一行不改。
- **EOS**（End Of Stream）：流结束标记。消费者看到它就知道"这个 run 的粒子发完了"，可以收工出结果。
- **at-least-once（至少一次）**：消息偶尔可能重复，但绝不丢。重复能用序号检测出来、对直方图分析影响可量化；丢粒子才是不可接受的。
- **背压**：下游（Kafka）一时消化不了时，上游排队等一等，而不是丢数据或崩掉。
- **幂等生产者**：Kafka 客户端配置——网络抖动重试时不会产生重复消息、不会乱序。
- **ctypes / extern "C" 桥**：Python 调 C++ 的标准粘合层，引擎里已有成熟用法（`importFunc`），照抄。
- **topic / 分区**：Kafka 里的"频道"。同一个 key（run_id+rank）的消息固定进同一分区，保证这个 rank 发出的粒子批顺序不乱。

## 已核实事实（探索结论，file:line 已验）

- **分路点**：`Prompt::KillerMCPL::score(Particle&)`（`src/cxx/Ana/libsrc/PTKillerMCPL.cc:36`），ENTRY 型打分器，字段序列化在 `MCPLBinaryWrite::write`（`src/cxx/MCPL/libsrc/PTMCPLBinaryWrite.cc:89-130`）。
- **打分器基类**（`src/cxx/Ana/libinc/PTScorer.hh:31-65`）：纯虚 `score/save_mcpl/getHist`；`Scorer1D` 已实现后两者，`KillerMCPL` 只覆写 `score`——分路器照抄这个结构。
- **构建零改动**：`src/cxx/CMakeLists.txt:41,49` 对 `Ana/libsrc/*.cc`、`Python/libsrc/*.cc` 是 `file(GLOB)`——纯新增 .cc/.hh 自动收（坑：GLOB 不会自动感知新文件，新增后要 touch CMakeLists 或清 build 才会重新收集）。
- **Python↔C++ 桥**：`importFunc`（`src/python/Cinema/Interface/__init__.py:84`）一行绑一个 `pt_*` 符号；工厂先例 `pt_KillerMCPL_new`（`PTPythonScorer.cc:141`）。extern "C" 函数可以在新 .cc 里自带声明定义，**不碰任何现有头文件**。
- **Python 打分器封装模式**：`MCPLOutHelper.make(vol)`（`src/python/Cinema/Prompt/scorer.py:816-859`）→ `_pt_X_new(...)` → `vol.addScorer(self, cobj)`；MPI rank 探测 `_pro{rank}` 后缀（scorer.py:818-834）。
- **分析端要喂什么**：`MCPL_Analyzer_1D/2D` 只做 `for pb in MCPLFile(f).particle_blocks:`（analysis.py:867 等），块属性消费清单：`ekin,x,y,z,ux,uy,uz,polx,poly,polz,pdgcode,weight,userflags,time,position,direction,polarisation`（numpy 列）+ `len(pb)`；**没有 `nparticles`**。`Prompt/mcpl.py` 的 `PTParticleBlock` 另提供 `survival_probability` 等糖属性（surviveP.py 在用）。文件级 `nparticles` 有脚本在用（scripts/pr_gun.py:99）。
- **粒子注入缝**：`PythonGun.generate()` → `self.sample(n)` 填 `pdata`（每粒子 9 个 double 连排的批量数组：ekin、w、t、pos×3、dir×3，`gun.py:35-41`）→ `_pt_PythonGun_pushToStackMany`（gun.py:135）；`Prompt.simulate` 循环 `gun.generate(); simOneEvent()`（promptCore.py:277-279）。**覆写 `sample()` 即成 KafkaGun**。
- **没有现成的 run/job 编号**（全仓 grep 无）——发送端自己生成 run_id（uuid）。
- **demo 约定**（`external/kafka-python-demo`）：confluent-kafka≥2.6；集群 `10.1.238.20:9092,9093,9094`（PLAINTEXT、自动建 topic、3 分区、Web UI :8080，**本机已验可达**）；幂等生产者（enable.idempotence+acks=all+lz4+linger.ms=10）、队列满时 poll 等待重试、投递回调计数、flush(15) 验投递、手动提交 offset、坏消息记日志后跳过、Ctrl+C 优雅退出、`--max-messages` 处理 N 条自动退出（自动化测试用）；config.py 默认值+`KAFKA_BOOTSTRAP_SERVERS` 环境变量覆盖；Codec 编解码器抽象（json/protobuf 双实现）。
- **单位**：三套并存、Python 侧四处散落（Interface/units.py 常数、convertor.py 私有常数、analysis.py 枚举字典、gun 注释；convertor 还出过 eV/meV 写反事故）——现状与收敛方案独立成篇：`docs/plans/units-single-source.md`（即下面第 0 步，做法是扩展 Interface/units.py 而非新建）。
- **环境**：pixi default = Python 3.12，已有 mcpl 2.2.8 / numpy 2.5.4 / pytest；**缺 confluent-kafka**（要装）。

## 粒子流格式 v1（已冻结，2026-12-25 用户拍板）

**背景：仓库现存三套单位** —— 引擎内部 eV/mm/s（`PTMCPLBinaryWrite.cc:96-115` 出口 ×1e-6/×0.1/×1e3）、MCPL 文件 MeV/cm/ms（`mcpl.h:37-54`）、Python 注入数组 eV/mm/s。**流上统一用 MCPL 单位制**；`KafkaGun` 是唯一要做逆转换的地方（MeV→eV、cm→mm、ms→s）。

**决策**：①字段顺序与语义**照抄 mcpl_particle_t**（含 Cinema 对 polarisation 三元的挪用，语义写进格式文档）；②存储精度 **float32，与现有 .mcpl 文件实际存的一样**（`KillerMCPL` 建 writer 时 `doubleprec=false`，文件本来就是 f32）——因此每条记录 **56 字节**（12 个 float32 + 2 个 int32；初稿误写 52，static_assert 编译期已抓），不是 96；分路器出的记录 vs mcpl 文件里的记录可以**逐位精确相等**（验收极强）。

```c
struct TapRecord {            // #pragma pack(push,1)，小端，56 B
    float ekin;               // MeV
    float polarisation[3];    // [0]存活概率 surviveP；[1]散射次数(-3=没挂散射计数器)；[2]能量损失 (E0-E) MeV
    float position[3];        // cm，世界系全局坐标
    float direction[3];       // 单位矢量，世界系
    float time;               // ms，t=0 = 该初级粒子产生的时刻
    float weight;             // 统计权重
    int32_t pdgcode;          // 2112=中子
    uint32_t userflags;       // 事件号 eventID，每个 rank 从 0 起；全局唯一粒子标识 = (run_id, rank, eventID)
};
// static_assert(sizeof(TapRecord) == 56)
```

**批消息** = 头（魔数 `CKS1` + 版本 + 消息类型 数据/结束 + run_id 16B + rank + tap 编号 + 批序号 seq + 本批条数）+ 条数×56 B 记录；发送端 lz4 压缩。格式只加字段不改字段（版本位区分）。体量：1e7 粒子 ≈ 0.56 GB/次（压缩前）。

**单一事实来源**：新仓 `records.py`（ctypes Structure + numpy dtype）是记录布局的唯一权威；引擎侧 `TapRecord` 与它逐字节对齐，一致性测试互验；**单位**的 Python 唯一出处是第 0 步的 `Cinema/units.py`（`ENGINE_UNITS`/`MCPL_UNITS` 两个单例），records.py/KafkaGun 引用它。

## 总体架构

```
引擎进程（分支 kafka-particle-tap）          新仓 cinema-kafka-stream（main）
┌────────────────────────────────┐          ┌─────────────────────────────┐
│ KillerMCPL.score(Particle&)    │          │ TapProducer（发送端）        │
│  ↑ 同层新增                     │ ctypes   │  回调→组批→produce           │
│ ParticleTap(Scorer1D) ──────────│──────────→│  (幂等/lz4/排队缓冲/EOS/flush)│
│  56B(f32) 记录攒批，满批回调     │ 回调     │                             │
│  pt_ParticleTap_* extern"C"    │          │ Kafka 10.1.238.20:9092-9094 │
└────────────────────────────────┘          │  topic: cinema.particles.v1 │
        串联仿真输入 ↑                      │                             │
┌────────────────────────────────┐          │ KafkaParticleSource（消费端） │
│ KafkaGun(PythonGun) ←──────────│──────────│  伪装 MCPLFile(.particle_   │
│  覆写 sample() 填 9d 批量数组    │ blocks) │  blocks)；KafkaGun 取流注入  │
└────────────────────────────────┘          │  CLI: consume→写回 .mcpl     │
        现有分析程序零改动 ← 给它一个"长得像 mcpl 文件"的对象，直接吃流
```

## 仓库 A：引擎仓（分支 `kafka-particle-tap`，已从 dev 建好）

**纯新增 6 个文件 + 两处同值常数收敛**（GLOB 自动收，见坑；收敛 = 字面量换成命名常数，数值不变位级等价）：

1. `src/cxx/Ana/libinc/PTParticleTap.hh` + `src/cxx/Ana/libsrc/PTParticleTap.cc`
   - `class ParticleTap : public Scorer1D`，构造对齐 KillerMCPL（ENTRY 型、同名 Hist1D、pdg/groupid/kill），只覆写 `score()` + 析构。
   - 记录结构 `TapRecord`：**格式 v1 见上节**（56 B packed f32，`static_assert(sizeof==56)`）；`score()` 里做与 `PTMCPLBinaryWrite.cc:96-125` 完全一致的单位换算与字段填充（f32 截断与 mcpl 文件路径天然一致），换算因子引用 `PTUnitSystem.hh` 的 `Unit::` 常数；顺手把 writer 里 ×0.1/×1e-6/×1e3 三处字面量收敛为同值常数（初稿把 time 记成 ×1e-3，实为 s→ms 的 ×1e3）。
   - 批缓冲（`std::vector<TapRecord>`，互斥锁保护）：攒满一批或显式冲刷时，若装了回调就调用，否则留着等取。
2. `src/cxx/Python/libsrc/PTPythonTap.cc`——extern "C" 桥（声明直接写在新 .cc 里）：
   - `pt_ParticleTap_new(name, pdg, groupid, kill) -> void*`
   - `pt_ParticleTap_setCallback(tap, cb(记录指针, 条数, user), user, batch_size)`（cb 是 C 函数指针，Python 用 CFUNCTYPE 接）
   - `pt_ParticleTap_drain(tap, buf, max) -> u64`（不装回调的模式/测试用：把攒的记录拷走）
   - `pt_ParticleTap_flush(tap)`（跑完强制冲残批）、`pt_ParticleTap_count(tap) -> u64`、`pt_ParticleTap_delete(tap)`
4. `src/python/Cinema/units.py` + `src/pythontests/test_units.py`——第 0 步的 Python 单位类与因子表锁死测试（`convertor.py` 常数收敛引用它）。
3. `src/pythontests/test_particle_tap.py`——ctypes 级引擎自测（不依赖 Kafka）：小球仪器 1e4 粒子，分路器与 KillerMCPL 并挂同一 volume，取出的记录 vs `.mcpl` 文件**逐位精确相等**（两侧同为 f32）；回调模式的批次数 = ceil(N/批大小)；`pixi run test` 可独立验收分支。

**流程细节**：
- 暂存区里原 cuda 计划文档已 `git stash push --staged` 存起（stash@{0}），回 cuda 工作时 pop。
- 新增 .cc 后 `touch src/cxx/CMakeLists.txt`（触发重新收集）再 `pixi run build`。
- 完成后 `git add` 全部新文件停在暂存区（**不 commit**）；dev 的 .gitignore 追加 `external/cinema-kafka-stream/`（防误纳嵌套仓，与现有未提交改动一起放暂存）。

## 仓库 B：新仓 cinema-kafka-stream（main 分支）

```
├── README.md                  # 重写：架构图、集群信息、用法、消息格式与粒子格式（套 demo README 风格）
├── pyproject.toml             # deps: confluent-kafka>=2.6,<3 + numpy；pip install -e .
├── .env.example
├── cinema_kafka/
│   ├── __init__.py  __main__.py   # CLI（照 demo argparse 骨架）
│   ├── config.py              # 照抄 demo：默认 10.1.238.20 三地址 + KAFKA_BOOTSTRAP_SERVERS 覆盖
│   │                          #  + 发送端配置（幂等/lz4/攒批）+ 消费端配置（手动提交）
│   ├── records.py             # 【格式权威】TapRecord ctypes Structure(56B f32) + numpy dtype
│   │                          #  + 单位/坐标系/挪用字段语义注释
│   ├── codec.py               # 编解码器抽象（照 demo）：
│   │                          #  BinaryBatchCodec: 头(CKS1+版本+类型+run_id+rank+tap号+seq+条数)+N×56B
│   │                          #  JsonBatchCodec: 调试用（小批量联调，字段语义同上，人类可读）
│   ├── tap.py                 # ParticleTapHelper：importFunc 绑 pt_ParticleTap_*，make(vol)，
│   │                          #  回调安装(CFUNCTYPE→string_at 拷贝→发送)，run_id/rank 生成
│   ├── producer.py            # TapProducer：demo 全套（投递计数/排队缓冲/flush(15)/EOS 尾包）；
│   │                          #  key=f"{run_id}/{rank:03d}" 保证同 rank 消息进同分区、有序
│   ├── source.py              # KafkaParticleSource：.particle_blocks 逐块 yield
│   │                          #  （numpy 列属性全清单+PTParticleBlock 糖属性+__len__+nparticles）；
│   │                          #  批序号间隙/重复检测报告；EOS 终止；consume 可写回 .mcpl
│   └── gun.py                 # KafkaGun(PythonGun)：覆写 sample() 从流取粒子填批量数组（MeV→eV 等逆转换）
├── tests/                     # 三层（见下）
└── examples/
    ├── sphere_tap_stream.py   # 端到端出流（sphere 仪器+分路器→集群）
    ├── analyze_from_stream.py # MCPL_Analyzer_1D 直接吃流出直方图
    └── kafka_gun_chain.py     # 串联：流→KafkaGun→再输运
```

**可靠性语义**：at-least-once（按批，可能偶重复绝不丢）；EOS 尾包带总统计；消费端按 (run_id,rank,tap号) 检批序号间隙，重复/丢失可量化——直方图分析天然不怕少量重复；Kafka 消息默认保留 7 天 = 免费回放（比 mcpl 文件还方便：分析程序可以反复重读同一条流）。

## 测试策略（参考 kafka-python-demo）

1. **离线单测**（不需要 Kafka 集群也不需要引擎，CI 可跑）：编解码 round-trip、批头解析、序号/EOS/坏消息、**records.py 的 numpy dtype 与 ctypes Structure 逐字节一致**、假数据块喂 `MCPL_Analyzer_1D/2D` 出直方图。
2. **引擎集成**（要 Cinema，没装就跳过）：分路器 vs KillerMCPL 并挂逐位相等（两侧同 f32，见格式节）。
3. **集群冒烟**（10.1.238.20 连不上就跳过）：demo 式自动化——发 N 批 → 消费端 `--max-messages N` 退出校验等量等值；`consume --out x.mcpl` 写回文件后与直写 mcpl 的分析结果比对（同一批粒子应为精确相等）。

CLI（照 demo 参数风格）：`python -m cinema_kafka produce-demo / consume / consume --out f.mcpl`，通用 `--bootstrap/--codec/--topic/--log-level`，consume 带 `--group/--from-beginning/--max-messages`。

## 分期与验收

**第一步（本轮只做这个，做完停下等指令）**

1. 引擎仓：`git stash push --staged`（暂存 cuda 计划文档）→ `git checkout -b kafka-particle-tap dev`。✅ 已完成
2. 把本计划写成 `docs/plans/kafka-particle-stream.md`（docs 在 .gitignore，用 `git add -f` 入暂存）。✅ 已完成（2026-12-25 更新：冻结粒子格式 v1；全文改大白话+术语表）
3. 停在暂存区，**不 commit 不 push**，等用户明确指令再进入下面的分期实施。

0. **Python 单位类（单一出处，用户拍板 2026-12-25）**：方案独立成篇 `docs/plans/units-single-source.md`——**扩展现有 `Cinema/Interface/units.py`**（补梯表 + `UnitSystem` 类 + `ENGINE_UNITS`/`MCPL_UNITS` 两个具名单例）+ convertor.py 同值收敛 + `test_units.py` 锁死；C++ writer 字面量收敛随 tap 步骤同次重编译；Kafka 新仓引用它、零自带常数。**先于一切 Kafka 代码完成。**
1. **引擎分支 + C++ 分路器**：`pixi run build`（touch CMakeLists 后）+ `pixi run test` 全绿（含新 test_particle_tap.py）。
2. **新仓骨架 + 离线层**：records/codec/config + 离线单测绿。
3. **tap.py + producer.py**：引擎集成测试——sphere 1e4 粒子回调模式出流（先落内存假发送端，再真集群）。
4. **集群端到端**：examples/sphere_tap_stream.py → 集群 → analyze_from_stream.py 直方图 == 直接 .mcpl 分析直方图（逐 bin 相等）；consume --out 回写 mcpl 逐字段一致。
5. **KafkaGun 串联**：examples/kafka_gun_chain.py 跑通 流→gun→再输运；流提前结束（EOS）而粒子数没凑够时明确报错。
6. **收尾**：README/pyproject/env 安装说明（`pixi run pip install -e external/cinema-kafka-stream`）；两仓改动全部 `git add` 停暂存区，等用户指令提交。

## 风险与对策

1. **回调在输运线程内重入 Python**（ctypes 回调要抢 GIL）：回调只做内存拷贝+非阻塞投递+poll(0)，禁止 flush；批 1e4 时回调开销 <0.1%。
2. **GLOB 不重收集**：新增 .cc 后必须 touch CMakeLists 或清 build，否则链接缺符号（症状：importFunc 报 AttributeError）。
3. **排队缓冲死锁**：Kafka 慢时队列满 → 按等待-重试处理（demo 同款）；绝不在分路器锁内自旋死等。
4. **大 run 体量**（1e7×56B≈0.56GB/次，压缩前）：lz4 + 批消息 + 保留期天然够；发送端 linger.ms=10 攒批。
5. **单位/语义错配**：格式 v1 已冻结（见专节），records.py 单一事实来源 + 逐位一致性测试兜死；KafkaGun 是唯一逆转换点。
6. **两仓版本漂移**：分路器桥符号是新仓硬依赖；新仓 README 记"需引擎 kafka-particle-tap 分支及以上"。
