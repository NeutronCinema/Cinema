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

#include "mcpl.h"
#include <stdio.h>
#include <stdlib.h>
#include <memory.h>
#include "PTMCPLBinaryWrite.hh"
#include "PTUnitSystem.hh"

// eV/mm/s -> MeV/cm/ms boundary factors, quotients of the Unit:: ladder
// (single source, PTUnitSystem.hh). Bit-identical to the literals they
// replaced - pinned by the static_asserts below and mirrored in
// PTParticleTap.cc, so .mcpl entries and tap records agree bitwise.
namespace {
  constexpr double kMM2CM  = Prompt::Unit::mm / Prompt::Unit::cm;
  constexpr double kEV2MEV = Prompt::Unit::eV / Prompt::Unit::MeV;
  constexpr double kS2MS   = Prompt::Unit::s  / Prompt::Unit::ms;
  static_assert(kMM2CM == 0.1,   "mm->cm factor must stay bit-identical");
  static_assert(kEV2MEV == 1e-6, "eV->MeV factor must stay bit-identical");
  static_assert(kS2MS == 1e3,    "s->ms factor must stay bit-identical");
}


Prompt::MCPLBinaryWrite::MCPLBinaryWrite(const std::string &fn, bool enable_double,  bool enable_extra3double, bool enable_extraUnsigned, bool compress)
:MCPLBinary(fn), m_fileCreated(true), m_headerClosed(false), m_compress(compress) 
{ 
   m_using_double = enable_double;
   m_with_extra3double = enable_extra3double;
   m_with_extraUserUnsigned = enable_extraUnsigned; 
   m_file = mcpl_create_outfile(fn.c_str());
}

void Prompt::MCPLBinaryWrite::init()
{
  m_fileCreated = false;
  mcpl_hdr_set_srcname(m_file,"Prompt");
  if(m_using_double) mcpl_enable_doubleprec(m_file);
  if(m_with_extra3double)   mcpl_enable_polarisation(m_file);  // double[3]
  if(m_with_extraUserUnsigned)  mcpl_enable_userflags(m_file);    // uint32_t

  mcpl_hdr_set_srcname(m_file, ("Prompt " + PTVersion).c_str());  //set data source name
  m_particleInFile = mcpl_get_empty_particle(m_file);
}

Prompt::MCPLBinaryWrite::~MCPLBinaryWrite()
{
    if(!m_fileCreated)
    {
      if(m_compress)
        mcpl_closeandgzip_outfile(m_file);
      else
        mcpl_close_outfile(m_file);
    }
}

void Prompt::MCPLBinaryWrite::addHeaderComment(const std::string &comment)
{
  if(m_fileCreated) init();
  if(m_headerClosed)
      PROMPT_THROW(LogicError, "addHeaderComment can not operate on a file when the file header is closed ");

  mcpl_hdr_add_comment(m_file, comment.c_str());
}

void Prompt::MCPLBinaryWrite::write(const PromptRecord &p)
{
  if(m_fileCreated) init();
  m_headerClosed=true;

  //size 12 double, a 32-bit int and a 32-bit unsigned
  // 8*12+4*2=104
  memcpy ( m_particleInFile, &(p.mcplParticle), sizeof(*m_particleInFile));
  mcpl_add_particle(m_file, m_particleInFile);
}

void Prompt::MCPLBinaryWrite::write(const mcpl_particle_t &p)
{
  if(m_fileCreated) init();
  m_headerClosed=true;
  
  memcpy (m_particleInFile, &p, sizeof(mcpl_particle_t));
  mcpl_add_particle(m_file, m_particleInFile);
}

void Prompt::MCPLBinaryWrite::write(const Particle &p, int scatterNumber)
{
  if(m_fileCreated) init();

  m_headerClosed=true;
  m_particleInFile->pdgcode = p.getPDG();

  //position in centimeters:
  const Vector &pos = p.getPosition();
  m_particleInFile->position[0] = pos.x()*kMM2CM;
  m_particleInFile->position[1] = pos.y()*kMM2CM;
  m_particleInFile->position[2] = pos.z()*kMM2CM;

  //kinetic energy in MeV:
  m_particleInFile->ekin = p.getEKin()*kEV2MEV;

  const Vector &dir = p.getDirection();

  m_particleInFile->direction[0] = dir.x();
  m_particleInFile->direction[1] = dir.y();
  m_particleInFile->direction[2] = dir.z();

  //time in milliseconds:
  m_particleInFile->time = p.getTime()*kS2MS;

  //weight in unspecified units:
  m_particleInFile->weight = p.getWeight();

  if(m_with_extraUserUnsigned) {
    m_particleInFile->userflags = p.getEventID();
  }

  if(m_with_extra3double) {
    // use polarisation to store scatter number info
    m_particleInFile->polarisation[0] = p.getSurviveP();
    m_particleInFile->polarisation[1] = static_cast<double>(scatterNumber);
    m_particleInFile->polarisation[2] = (p.getEKin0()-p.getEKin())*kEV2MEV; // energy loss in MeV
  }


  mcpl_add_particle(m_file, m_particleInFile);
}

void Prompt::MCPLBinaryWrite::write(const Particle &p)
{
  if(m_fileCreated) init();

  m_headerClosed=true;
  m_particleInFile->pdgcode = p.getPDG();

  //position in centimeters:
  const Vector &pos = p.getPosition();
  m_particleInFile->position[0] = pos.x()*kMM2CM;
  m_particleInFile->position[1] = pos.y()*kMM2CM;
  m_particleInFile->position[2] = pos.z()*kMM2CM;

  //kinetic energy in MeV:
  m_particleInFile->ekin = p.getEKin()*kEV2MEV;

  const Vector &dir = p.getDirection();

  m_particleInFile->direction[0] = dir.x();
  m_particleInFile->direction[1] = dir.y();
  m_particleInFile->direction[2] = dir.z();

  //time in milliseconds:
  m_particleInFile->time = p.getTime()*kS2MS;

  //weight in unspecified units:
  m_particleInFile->weight = p.getWeight();

  if(m_with_extraUserUnsigned) {
    m_particleInFile->userflags = p.getEventID();
  }

  mcpl_add_particle(m_file, m_particleInFile);
}