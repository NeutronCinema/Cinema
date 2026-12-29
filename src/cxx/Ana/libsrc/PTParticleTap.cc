////////////////////////////////////////////////////////////////////////////////
//                                                                            //
//  This file is part of Cinema (code.ihep.ac.cn/cinema-developers/cinema)    //
//                                                                            //
//  Copyright 2021-2026 Cinema developers                                     //
//                                                                            //
//  Licensed under the Apache License, Version 2.0 (the "License");           //
//  You may not use this file except in compliance with the License.          //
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
#include "PTUnitSystem.hh"
#include <algorithm>

// Boundary factors eV/mm/s -> MeV/cm/ms, quotients of the Unit:: ladder.
// The static_asserts pin them bit-identically to the literals the mcpl writer
// used (1e-6 / 0.1 / 1e3), so tap records and .mcpl entries agree bitwise.
namespace {
  constexpr double kMM2CM  = Prompt::Unit::mm / Prompt::Unit::cm;
  constexpr double kEV2MEV = Prompt::Unit::eV / Prompt::Unit::MeV;
  constexpr double kS2MS   = Prompt::Unit::s  / Prompt::Unit::ms;
  static_assert(kMM2CM == 0.1,  "mm->cm factor must stay bit-identical to the mcpl writer");
  static_assert(kEV2MEV == 1e-6, "eV->MeV factor must stay bit-identical to the mcpl writer");
  static_assert(kS2MS == 1e3,   "s->ms factor must stay bit-identical to the mcpl writer");
}

Prompt::ParticleTap::ParticleTap(const std::string &name, unsigned int pdg, int groupid, bool kill, unsigned batchSize)
:Scorer1D("ParticleTap_"+name, Scorer::ScorerType::ENTRY,
          std::make_unique<Hist1D>("ParticleTap_"+name, -2.5, 100.5, 103, true), pdg=pdg, groupid=groupid),
m_callback(nullptr),
m_cbUser(nullptr),
m_batchSize(batchSize ? batchSize : 4096),
m_count(0),
m_kill(kill)
{
}

Prompt::ParticleTap::~ParticleTap()
{
  // best effort: push what is left so a forgotten flush() does not lose records
  try { flush(); } catch(...) {}
}

void Prompt::ParticleTap::score(Prompt::Particle &particle)
{
  if(!rightScorer(particle))
    return;

  // same field arithmetic as MCPLBinaryWrite::write(Particle&, int):
  // identical double intermediates, then the same f32 truncation the mcpl
  // library applies when writing a doubleprec=false file
  TapRecord rec;
  const int scatNum = m_scatterCounter==nullptr ? -3 : m_scatterCounter->getScatNumber();

  rec.pdgcode = particle.getPDG();

  // position in centimeters:
  const Vector &pos = particle.getPosition();
  rec.position[0] = static_cast<float>(pos.x()*kMM2CM);
  rec.position[1] = static_cast<float>(pos.y()*kMM2CM);
  rec.position[2] = static_cast<float>(pos.z()*kMM2CM);

  // kinetic energy in MeV:
  rec.ekin = static_cast<float>(particle.getEKin()*kEV2MEV);

  const Vector &dir = particle.getDirection();
  rec.direction[0] = static_cast<float>(dir.x());
  rec.direction[1] = static_cast<float>(dir.y());
  rec.direction[2] = static_cast<float>(dir.z());

  // time in milliseconds:
  rec.time = static_cast<float>(particle.getTime()*kS2MS);

  // weight in unspecified units:
  rec.weight = static_cast<float>(particle.getWeight());

  rec.userflags = static_cast<uint32_t>(particle.getEventID());

  // polarisation overloaded as: survival probability / scatter count / energy loss (MeV)
  rec.polarisation[0] = static_cast<float>(particle.getSurviveP());
  rec.polarisation[1] = static_cast<float>(scatNum);
  rec.polarisation[2] = static_cast<float>((particle.getEKin0()-particle.getEKin())*kEV2MEV);

  {
    std::lock_guard<std::mutex> lock(m_mutex);
    m_batch.push_back(rec);
    ++m_count;
  }

  emitIfFull();

  m_hist->fill(m_scatterNumberRequired);
  if(m_kill)
    particle.kill(Particle::KillType::SCORE);
}

void Prompt::ParticleTap::setCallback(TapCallback cb, void *user)
{
  std::lock_guard<std::mutex> lock(m_mutex);
  m_callback = cb;
  m_cbUser = user;
}

uint64_t Prompt::ParticleTap::drain(TapRecord *buf, uint64_t max)
{
  std::lock_guard<std::mutex> lock(m_mutex);
  const uint64_t n = std::min<uint64_t>(max, static_cast<uint64_t>(m_batch.size()));
  std::copy(m_batch.begin(), m_batch.begin()+static_cast<long>(n), buf);
  m_batch.erase(m_batch.begin(), m_batch.begin()+static_cast<long>(n));
  return n;
}

void Prompt::ParticleTap::flush()
{
  if(m_callback==nullptr)
    return;
  std::vector<TapRecord> out;
  {
    std::lock_guard<std::mutex> lock(m_mutex);
    if(m_batch.empty())
      return;
    out.swap(m_batch);
  }
  // outside the mutex: the callback re-enters Python (GIL) and must be free
  // to call drain/setCallback without deadlocking against us
  m_callback(out.data(), static_cast<uint64_t>(out.size()), m_cbUser);
}

void Prompt::ParticleTap::emitIfFull()
{
  if(m_callback==nullptr)
    return;
  std::vector<TapRecord> out;
  {
    std::lock_guard<std::mutex> lock(m_mutex);
    if(m_batch.size() < m_batchSize)
      return;
    out.swap(m_batch);
  }
  m_callback(out.data(), static_cast<uint64_t>(out.size()), m_cbUser);
}

uint64_t Prompt::ParticleTap::count() const
{
  std::lock_guard<std::mutex> lock(m_mutex);
  return m_count;
}
