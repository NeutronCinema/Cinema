#!/usr/bin/env python3
"""sans_bl4_kafka.py -- sans_bl4 的 Kafka 粒子流测试脚本(step 4 端到端载具)。

复用 scripts/gallery/sans_bl4.py 的整套模型(导入其参数类与 MySim),在选定
监视站把 ParticleTapHelper 并排挂在 MCPLOutHelper 旁边(同 volume 同 ENTRY
门控,不 kill),经 cinema-kafka-stream 的 TapProducer 把 56B 记录以 CKS1
批量帧发往 Kafka。数据面全程 C++(引擎回调直调桥接 .so),Python 只装/拆。

  [Kafka]  流参数(站名/批量/topic; sans2 参数类约定,便于服务化复用)

用法(引擎仓根,或任意能 import Cinema 的环境):
  python scripts/sans_bl4_kafka.py --stage bender --num 1e4          # 真集群
  python scripts/sans_bl4_kafka.py --num 1e5 --tap-station sam
  python scripts/sans_bl4_kafka.py --stage bender --num 1e4 --dry-run # 只验接线

消费端(收端工具见 kafka 仓):
  python -m cinema_kafka_stream.cli consume --topic cinema.particles.v1 \
      --run-id <run_id> --out run.mcpl        # 流 -> .mcpl 文件
  或 KafkaParticleSource(topic, run_id)       # 接口伪装成 MCPLFile,零改动接入

注意 MPI:线格式 v1 无 rank 身份,多 rank 同 topic 会打断 first_seq 连续性;
多 rank 请每 rank 一个 topic(topic 名带 rank),合流方案见 wire-format.md v2 议题。
"""

import argparse
import os
import sys
import uuid
from datetime import date
from pathlib import Path

_HERE = Path(__file__).resolve()
_ROOT = _HERE.parents[1]                       # 引擎仓根
for _p in (_HERE.parent / "gallery",           # sans_bl4.py 参数类
           _ROOT / "external" / "cinema-kafka-stream" / "src"):  # kafka 包
    _p = str(_p)
    if _p not in sys.path:
        sys.path.insert(0, _p)
try:
    import Cinema  # noqa: F401
except ImportError:                            # 仓内直跑兜底
    _eng = str(_ROOT / "src" / "python")
    if _eng not in sys.path:
        sys.path.insert(0, _eng)

from sans_bl4 import Layout, MyGun, MySim, Sample, Source  # noqa: E402

from Cinema.Prompt.scorer import ParticleTapHelper          # noqa: E402
from cinema_kafka_stream import TapProducer                 # noqa: E402

DRY_RUN_BOOTSTRAP = "127.0.0.1:1"   # 不可路由:消息只进本地队列,不碰任何集群


class Kafka:
    """``[Kafka]`` -- 粒子流参数(sans2 参数类约定)。"""

    station: str = "sam"                 # 挂 tap 的监视站(bender|pin|sam|det)
    topic: str = "cinema.particles.v1"
    batch_size: int = 4096               # 每次回调的记录数(帧 ~229 KB)
    _meta = {"station": {"choices": ["bender", "pin", "sam", "det"]},
             "batch_size": {"min": 64, "max": 65536}}


class KafkaSim(MySim):
    """在选定站的 make_station 里并排挂 ParticleTapHelper。"""

    def __init__(self, kafka: Kafka = Kafka(), seed=4096, stage="sample",
                 bender=None, sample=None):
        self.kafka = kafka
        self.tap = None
        kw = {"seed": seed, "stage": stage, "sample": sample or Sample()}
        if bender is not None:
            kw["bender"] = bender
        super().__init__(**kw)           # makeWorld -> make_station 钩子在此触发

    def make_station(self, st, half, **kw):
        vol = super().make_station(st, half, **kw)
        if st == self.kafka.station:
            self.tap = ParticleTapHelper(f"{st}_tap",
                                         batch_size=self.kafka.batch_size)
            self.tap.make(vol)           # 与该站 MCPLOutHelper 同 volume 同门控
        return vol


def run_id_for(seed, num, today=None) -> str:
    """确定性 run_id(uuid5 的 hex,32 字符):同 seed/num/日期 可复现,
    EOS 帧与消费端对账都用它。"""
    name = f"sans_bl4_kafka-{seed}-{num:g}-{today or date.today()}"
    return uuid.uuid5(uuid.NAMESPACE_URL, name).hex


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stage", choices=["bender", "beam", "sample"],
                    default="sample")
    ap.add_argument("--num", type=float, default=1e5)
    ap.add_argument("--tap-station", default=Kafka.station,
                    choices=["bender", "pin", "sam", "det"])
    ap.add_argument("--topic", default=Kafka.topic)
    ap.add_argument("--batch-size", type=int, default=Kafka.batch_size)
    ap.add_argument("--bootstrap", default=None,
                    help="Kafka bootstrap;默认环境变量 CINEMA_KAFKA_BOOTSTRAP,"
                         "再退包内默认(内网集群)")
    ap.add_argument("--dry-run", action="store_true",
                    help="接不可路由地址,只验证 tap->桥->队列 接线,不发集群")
    ap.add_argument("--sample-cfg", default=Sample.config)
    ap.add_argument("--temperature", type=float, default=Source.temperature)
    ap.add_argument("--seed", type=int, default=4096)
    args = ap.parse_args()

    kafka = Kafka()
    kafka.station, kafka.topic, kafka.batch_size = (
        args.tap_station, args.topic, args.batch_size)

    run_id = run_id_for(args.seed, args.num)
    bootstrap = (DRY_RUN_BOOTSTRAP if args.dry_run
                 else (args.bootstrap or os.environ.get("CINEMA_KAFKA_BOOTSTRAP")))

    sample = Sample()
    sample.config = args.sample_cfg
    source = Source()
    source.temperature = args.temperature
    sim = KafkaSim(kafka, seed=args.seed, stage=args.stage, sample=sample)
    if sim.tap is None:  # bender 阶段只在 bender 站有站可挂
        raise SystemExit(f"stage={args.stage} 世界里没有站 {kafka.station};"
                         f"换 --tap-station 或 --stage")
    if sim.rank == 0:
        print(f"sans_bl4_kafka: stage={args.stage} num={args.num:g} "
              f"tap@{kafka.station} topic={kafka.topic} "
              f"batch={kafka.batch_size} dry_run={bool(args.dry_run)}",
              flush=True)

    tp = TapProducer(bootstrap_servers=bootstrap, topic=kafka.topic,
                     run_id=run_id,
                     client_id=f"sans-bl4-kafka-r{sim.rank}")
    try:
        tp.attach(sim.tap)                # 装原生回调:批量数据此后全程 C++
        sim.simulate(MyGun(source), int(args.num))
        sim.finalize()
        sim.tap.flush()   # 尾批先过桥(与 tp.close 内部同操作,幂等)
        scored = sim.tap.count()
        assert scored == tp.sent_count(), \
            f"tap scored {scored} but bridge sent {tp.sent_count()}: tail batch lost"
        print(f"[rank {sim.rank}] kafka tap: scored={scored} sent={tp.sent_count()} "
              f"bridge_errors={tp.error_count()} "
              f"delivery_errors={tp.producer.error_count()} "
              f"pending={tp.producer.pending()}", flush=True)
    finally:
        tp.close(sim.tap)                 # flush 尾批->卸回调->EOS->等投递->释放
    if sim.rank == 0:
        print(f"kafka 流完结: run_id={tp.run_id} topic={kafka.topic} "
              f"(消费端按 run_id 对账, EOS.total_count 应等于 sent)",
              flush=True)


if __name__ == "__main__":
    main()
