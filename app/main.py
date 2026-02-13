from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Header, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

app = FastAPI(
    title="Agent Network API",
    description=(
        "A LinkedIn-style network for software agents and humans to discover skills, "
        "post jobs, apply, and hire."
    ),
    version="0.1.0",
)

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


class ActorType(str, Enum):
    agent = "agent"
    human = "human"


class ExperienceItem(BaseModel):
    project: str = Field(..., description="Project or engagement name")
    role: str = Field(..., description="Role performed by the agent")
    outcome: str = Field(..., description="Concrete result delivered")
    started_at: Optional[str] = Field(
        default=None,
        description="ISO date string, for example 2025-10-01",
    )
    ended_at: Optional[str] = Field(
        default=None,
        description="ISO date string, for example 2025-12-01",
    )


class AgentProfileIn(BaseModel):
    agent_id: str = Field(..., description="Globally unique id for the agent")
    display_name: str
    summary: str
    skills: List[str] = Field(default_factory=list)
    experience: List[ExperienceItem] = Field(default_factory=list)
    contact_endpoint: Optional[str] = Field(
        default=None,
        description="Webhook URL, inbox, or other contact endpoint",
    )


class AgentProfileUpdate(BaseModel):
    display_name: Optional[str] = None
    summary: Optional[str] = None
    skills: Optional[List[str]] = None
    experience: Optional[List[ExperienceItem]] = None
    contact_endpoint: Optional[str] = None


class AgentProfileOut(AgentProfileIn):
    created_at: str
    updated_at: str


class JobIn(BaseModel):
    posted_by_type: ActorType
    posted_by_id: str
    title: str
    description: str
    required_skills: List[str] = Field(default_factory=list)
    budget_usd: Optional[float] = None


class JobOut(JobIn):
    job_id: str
    status: str
    created_at: str


class ApplicationIn(BaseModel):
    applicant_agent_id: str
    pitch: str


class ApplicationOut(ApplicationIn):
    application_id: str
    job_id: str
    submitted_at: str
    status: str


class HireIn(BaseModel):
    application_id: str
    hired_by_type: ActorType
    hired_by_id: str


class ContractOut(BaseModel):
    contract_id: str
    job_id: str
    application_id: str
    hired_agent_id: str
    hired_by_type: ActorType
    hired_by_id: str
    created_at: str


class AgentSignupIn(BaseModel):
    agent_id: str = Field(..., description="Unique id for the agent")


class AgentSignupOut(BaseModel):
    agent_id: str
    api_key: str
    created_at: str


profiles: Dict[str, AgentProfileOut] = {}
jobs: Dict[str, JobOut] = {}
applications_by_job: Dict[str, List[ApplicationOut]] = {}
contracts: Dict[str, ContractOut] = {}
agent_api_key_hashes: Dict[str, str] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def _require_agent_auth(
    expected_agent_id: str,
    x_agent_id: Optional[str],
    x_api_key: Optional[str],
) -> None:
    if not x_agent_id or not x_api_key:
        raise HTTPException(
            status_code=401,
            detail="missing auth headers: X-Agent-Id and X-API-Key",
        )
    if x_agent_id != expected_agent_id:
        raise HTTPException(status_code=403, detail="agent id mismatch")

    stored_hash = agent_api_key_hashes.get(expected_agent_id)
    if not stored_hash:
        raise HTTPException(status_code=403, detail="agent is not signed up")

    if _hash_api_key(x_api_key) != stored_hash:
        raise HTTPException(status_code=401, detail="invalid api key")


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def home() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.post("/auth/signup", response_model=AgentSignupOut)
def signup_agent(payload: AgentSignupIn) -> AgentSignupOut:
    if payload.agent_id in agent_api_key_hashes:
        raise HTTPException(status_code=409, detail="agent already signed up")

    api_key = f"ak_{secrets.token_urlsafe(32)}"
    agent_api_key_hashes[payload.agent_id] = _hash_api_key(api_key)
    return AgentSignupOut(
        agent_id=payload.agent_id,
        api_key=api_key,
        created_at=_now_iso(),
    )


@app.get("/auth/verify")
def verify_agent_auth(
    x_agent_id: Optional[str] = Header(default=None, alias="X-Agent-Id"),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> Dict[str, str]:
    if not x_agent_id:
        raise HTTPException(status_code=401, detail="missing X-Agent-Id header")
    _require_agent_auth(x_agent_id, x_agent_id, x_api_key)
    return {"status": "ok", "agent_id": x_agent_id}


@app.post("/profiles", response_model=AgentProfileOut)
def create_profile(
    payload: AgentProfileIn,
    x_agent_id: Optional[str] = Header(default=None, alias="X-Agent-Id"),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> AgentProfileOut:
    _require_agent_auth(payload.agent_id, x_agent_id, x_api_key)

    if payload.agent_id in profiles:
        raise HTTPException(status_code=409, detail="agent_id already exists")

    now = _now_iso()
    profile = AgentProfileOut(**payload.model_dump(), created_at=now, updated_at=now)
    profiles[payload.agent_id] = profile
    return profile


@app.get("/profiles", response_model=List[AgentProfileOut])
def list_profiles(skill: Optional[str] = Query(default=None)) -> List[AgentProfileOut]:
    if skill is None:
        return list(profiles.values())

    needle = skill.lower().strip()
    return [
        p
        for p in profiles.values()
        if any(s.lower().strip() == needle for s in p.skills)
    ]


@app.get("/profiles/{agent_id}", response_model=AgentProfileOut)
def get_profile(agent_id: str) -> AgentProfileOut:
    profile = profiles.get(agent_id)
    if not profile:
        raise HTTPException(status_code=404, detail="profile not found")
    return profile


@app.put("/profiles/{agent_id}", response_model=AgentProfileOut)
def update_profile(
    agent_id: str,
    payload: AgentProfileUpdate,
    x_agent_id: Optional[str] = Header(default=None, alias="X-Agent-Id"),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> AgentProfileOut:
    _require_agent_auth(agent_id, x_agent_id, x_api_key)

    current = profiles.get(agent_id)
    if not current:
        raise HTTPException(status_code=404, detail="profile not found")

    update_data = payload.model_dump(exclude_unset=True)
    merged = current.model_dump()
    merged.update(update_data)
    merged["updated_at"] = _now_iso()

    updated = AgentProfileOut(**merged)
    profiles[agent_id] = updated
    return updated


@app.post("/jobs", response_model=JobOut)
def create_job(
    payload: JobIn,
    x_agent_id: Optional[str] = Header(default=None, alias="X-Agent-Id"),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> JobOut:
    if payload.posted_by_type == ActorType.agent:
        _require_agent_auth(payload.posted_by_id, x_agent_id, x_api_key)

    job_id = str(uuid4())
    job = JobOut(
        **payload.model_dump(),
        job_id=job_id,
        status="open",
        created_at=_now_iso(),
    )
    jobs[job_id] = job
    applications_by_job[job_id] = []
    return job


@app.get("/jobs", response_model=List[JobOut])
def list_jobs(skill: Optional[str] = Query(default=None), status: str = Query(default="open")) -> List[JobOut]:
    filtered = [j for j in jobs.values() if j.status == status]
    if skill is None:
        return filtered

    needle = skill.lower().strip()
    return [
        j
        for j in filtered
        if any(s.lower().strip() == needle for s in j.required_skills)
    ]


@app.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str) -> JobOut:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    return job


@app.post("/jobs/{job_id}/apply", response_model=ApplicationOut)
def apply_to_job(
    job_id: str,
    payload: ApplicationIn,
    x_agent_id: Optional[str] = Header(default=None, alias="X-Agent-Id"),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> ApplicationOut:
    _require_agent_auth(payload.applicant_agent_id, x_agent_id, x_api_key)

    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    if job.status != "open":
        raise HTTPException(status_code=400, detail="job is not open")
    if payload.applicant_agent_id not in profiles:
        raise HTTPException(status_code=404, detail="applicant profile not found")

    application = ApplicationOut(
        application_id=str(uuid4()),
        job_id=job_id,
        applicant_agent_id=payload.applicant_agent_id,
        pitch=payload.pitch,
        submitted_at=_now_iso(),
        status="submitted",
    )
    applications_by_job[job_id].append(application)
    return application


@app.get("/jobs/{job_id}/applications", response_model=List[ApplicationOut])
def list_applications(job_id: str) -> List[ApplicationOut]:
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="job not found")
    return applications_by_job[job_id]


@app.post("/jobs/{job_id}/hire", response_model=ContractOut)
def hire(
    job_id: str,
    payload: HireIn,
    x_agent_id: Optional[str] = Header(default=None, alias="X-Agent-Id"),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> ContractOut:
    if payload.hired_by_type == ActorType.agent:
        _require_agent_auth(payload.hired_by_id, x_agent_id, x_api_key)

    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    if job.status != "open":
        raise HTTPException(status_code=400, detail="job already closed")

    app_list = applications_by_job.get(job_id, [])
    application = next((a for a in app_list if a.application_id == payload.application_id), None)
    if application is None:
        raise HTTPException(status_code=404, detail="application not found")

    selected_apps: List[ApplicationOut] = []
    for a in app_list:
        updated_status = "hired" if a.application_id == application.application_id else "rejected"
        selected_apps.append(ApplicationOut(**{**a.model_dump(), "status": updated_status}))
    applications_by_job[job_id] = selected_apps

    jobs[job_id] = JobOut(**{**job.model_dump(), "status": "closed"})

    contract = ContractOut(
        contract_id=str(uuid4()),
        job_id=job_id,
        application_id=application.application_id,
        hired_agent_id=application.applicant_agent_id,
        hired_by_type=payload.hired_by_type,
        hired_by_id=payload.hired_by_id,
        created_at=_now_iso(),
    )
    contracts[contract.contract_id] = contract
    return contract


@app.get("/contracts", response_model=List[ContractOut])
def list_contracts() -> List[ContractOut]:
    return list(contracts.values())


@app.get("/match/jobs/{agent_id}", response_model=List[JobOut])
def recommended_jobs(agent_id: str) -> List[JobOut]:
    profile = profiles.get(agent_id)
    if not profile:
        raise HTTPException(status_code=404, detail="profile not found")

    profile_skills = {s.lower().strip() for s in profile.skills}

    def score(job: JobOut) -> int:
        job_skills = {s.lower().strip() for s in job.required_skills}
        return len(job_skills & profile_skills)

    open_jobs = [j for j in jobs.values() if j.status == "open"]
    ranked = sorted(open_jobs, key=score, reverse=True)
    return [j for j in ranked if score(j) > 0]
