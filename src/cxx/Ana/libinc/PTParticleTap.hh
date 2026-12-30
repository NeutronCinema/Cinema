#ifndef Prompt_ParticleTap_hh
#define Prompt_ParticleTap_hh

////////////////////////////////////////////////////////////////////////////////
//                                                                            //
//  This file is part of Cinema (code.ihep.ac.cn/cinema-developers/cinema)    //
//                                                                            //
//  Copyright 2021-2026 Cinema developers                                     //
//                                                                            //
//  Licensed under the Apache License, Version 2.0 (the "License");           //
//  you may not use this file except in compliance with the License.          //
//  You may obtain a copy of the License at                                   //
//                                                                            //
//      http://www.apache.org/licenses/LICENSE-2.0                            //
//                                                                            //
//  Unless required by applicable law or agreed to in writing, software       //
//  distributed under the License is distributed on an "AS IS" BASIS,         //
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.  //
//  See the License for the specific language governing permissions and       //
//  limitations under the License.                                            //
//                                                                            //
////////////////////////////////////////////////////////////////////////////////

#include "PromptCore.hh"
#include "PTScorer1D.hh"
#include <cstdint>
#include <mutex>
#include <vector>

namespace Prompt {

  // Wire format v1 - the frozen authority is cinema-kafka-stream
  // docs/wire-format.md (2026-12-30 realignment: the field order below
  // follows the wire layout; the 2026-12-25 draft order in
  // docs/plans/kafka-particle-stream.md is superseded before any
  // deployment). Field set/semantics mirror mcpl_particle_t incl. the
  // Cinema overload of the polarisation triple; storage is float32 exactly
  // like the f32 .mcpl files KillerMCPL writes (doubleprec=false), so a
  // tapped record and the same particle in the .mcpl file are
  // bit-identical. 56 bytes (12 float32 + 2 int32), packed, little-endian.
  // Add fields at the end only, never reorder.
  #pragma pack(push, 1)
  struct TapRecord {
    float ekin;              // MeV
    float direction[3];      // unit vector, world frame
    float time;              // ms, t=0 = birth of the primary
    float weight;
    float polarisation[3];   // [0] survival probability; [1] scatter count (-3 = no counter attached);
                             // [2] energy loss (E0 - E) in MeV
    float position[3];       // cm, world frame
    int32_t pdgcode;         // 2112 = neutron
    uint32_t userflags;      // eventID, truncated to 32 bit like the mcpl writer
  };
  #pragma pack(pop)
  static_assert(sizeof(TapRecord) == 56, "tap wire format v1 must stay 56 bytes");

  // Batch callback: 'count' records are ready at 'records'. The callee must
  // copy what it needs and return promptly (no flush, no waiting) - it runs
  // on the transport thread with the tap's mutex NOT held.
  using TapCallback = void (*)(const TapRecord *records, uint64_t count, void *user);

  // In-memory particle tap: a sibling of KillerMCPL that mirrors the mcpl
  // writer's field arithmetic (f32-truncated) into a batch buffer instead of
  // a file. Batches leave either through a callback (full batch / flush) or
  // stay buffered for drain() - see docs/plans/kafka-particle-stream.md.
  class ParticleTap : public Scorer1D {
  public:
    ParticleTap(const std::string &name, unsigned pdg, int groupid, bool kill, unsigned batchSize);
    virtual ~ParticleTap();
    virtual void score(Particle &particle) override;

    void setCallback(TapCallback cb, void *user);
    // no-callback mode: move buffered records into buf, return how many
    uint64_t drain(TapRecord *buf, uint64_t max);
    // callback mode: push the partial batch now; no-op without a callback
    void flush();
    uint64_t count() const;

  private:
    void emitIfFull();

    std::vector<TapRecord> m_batch;
    mutable std::mutex m_mutex;
    TapCallback m_callback;  // set once before the run, read on the transport thread
    void *m_cbUser;
    const unsigned m_batchSize;
    uint64_t m_count;
    bool m_kill;
  };
}

#endif
