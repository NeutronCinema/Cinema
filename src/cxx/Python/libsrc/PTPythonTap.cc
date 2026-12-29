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

#include "PTParticleTap.hh"
#include <cstdint>

// extern "C" bridge for ParticleTap. The declarations live here on purpose:
// this file is the single new touchpoint the Python side (and the
// cinema-kafka-stream repo) needs, so no existing header is modified.
// Bind with the usual importFunc pattern, e.g. in tests:
//   importFunc('pt_ParticleTap_new', type_voidp,
//              [type_cstr, type_uint, type_int, type_bool, type_uint])

#ifdef __cplusplus
extern "C" {
#endif

void* pt_ParticleTap_new(const char* name, unsigned pdg, int groupid, bool kill, unsigned batchSize)
{
  return static_cast<void *>(new Prompt::ParticleTap(name, pdg, groupid, kill, batchSize));
}

void pt_ParticleTap_setCallback(void* tap, Prompt::TapCallback cb, void* user)
{
  static_cast<Prompt::ParticleTap *>(tap)->setCallback(cb, user);
}

uint64_t pt_ParticleTap_drain(void* tap, Prompt::TapRecord* buf, uint64_t max)
{
  return static_cast<Prompt::ParticleTap *>(tap)->drain(buf, max);
}

void pt_ParticleTap_flush(void* tap)
{
  static_cast<Prompt::ParticleTap *>(tap)->flush();
}

uint64_t pt_ParticleTap_count(void* tap)
{
  return static_cast<Prompt::ParticleTap *>(tap)->count();
}

void pt_ParticleTap_delete(void* tap)
{
  delete static_cast<Prompt::ParticleTap *>(tap);
}

#ifdef __cplusplus
}
#endif
