"""Project-neutral, authenticated composition of existing sandbox tools.

The caller's planner chooses a goal and a DAG. This executor never evaluates
code, treats output text as instructions, invents permissions or calls a hidden
tool. Every action uses the already-authorized module and its existing quota.
The journal records metadata, not the goal, arguments, page or file content.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import json
import re
import time

from public_runtime import PRINCIPAL
from tenant_policy import TenantContext, _resource

TOOLS = frozenset({"mission_capabilities", "mission_run", "mission_status"})
MAX_STEPS = 12
MAX_BYTES = 40000
MAX_SECONDS = 90  # admission deadline; an in-flight module may finish later
MAX_ACCOUNT_RUNS = 128
MAX_TOTAL_RUNS = 2048
RETENTION_SECONDS = 7 * 86400
STEP_ID = re.compile(r"[a-z][a-z0-9_-]{0,31}\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
RESOURCE_FIELDS = frozenset({"session_id", "revision", "job_id", "workflow_id"})
STATES = frozenset({"planned", "queued", "paused", "completed", "failed", "cancelled",
                    "expired", "blocked", "complete", "running", "errored", "terminated",
                    "waiting", "waitingForPause", "unknown", "pending", "paused"})
SCHEMA = """CREATE TABLE IF NOT EXISTS sandbox_missions (
    owner_id TEXT NOT NULL REFERENCES accounts(account_id),
    mission_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('running','completed','partial','failed','uncertain')),
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    journal TEXT NOT NULL CHECK(length(journal)<=16384),
    PRIMARY KEY(owner_id,mission_id)
)"""
SELECT = "SELECT mission_id,fingerprint,status,created_at,updated_at,journal FROM sandbox_missions"


@dataclass(frozen=True)
class Spec:
    fields: dict
    outputs: dict
    required: tuple
    group: str
    mode: str


FILE_META = {"revision": "uuid", "sha256": "digest", "size": "int", "text": "bool"}
FILE_REQUIRED = ("revision", "sha256", "size", "text")
SESSION = {"session_id": "uuid", "closed": "bool", "same_url": "bool"}
JOB_META = {"job_id": "uuid", "status": "state", "completed_steps": "int", "total_steps": "int"}


def spec(fields, outputs, required, group, mode="read"):
    return Spec(fields, outputs, tuple(required), group, mode)


# These are capability contracts, never a list of authorized project names.
# No arbitrary function names, shell, credentials, payment, admin or provider URL.
BROWSER = {
    "browser_session_create": spec({"url": str}, SESSION, ("session_id",), "browser", "action"),
    "browser_session_status": spec({"session_id": str}, SESSION, ("session_id",), "browser"),
    "browser_navigate": spec({"session_id": str, "url": str}, SESSION, ("session_id",), "browser", "action"),
    "browser_snapshot": spec({"session_id": str}, {"session_id": "uuid", "text_characters": "int"}, ("session_id","text_characters"), "browser"),
    "browser_form_controls": spec({"session_id": str}, {"session_id": "uuid", "controls_count": "int"}, ("controls_count",), "browser"),
    "browser_scroll": spec({"session_id": str, "direction": str, "pixels": int}, SESSION, ("session_id",), "browser", "action"),
    "browser_session_close": spec({"session_id": str}, {"session_id":"uuid", "closed":"bool","ownership_cleanup_pending":"bool"}, ("session_id","closed","ownership_cleanup_pending"), "browser", "action"),
}
WORKSPACE = {
    "file_list": spec({}, {"files_count":"int"}, ("files_count",), "workspace"),
    "file_info": spec({"path":str}, FILE_META, FILE_REQUIRED, "workspace"),
    "file_read": spec({"path":str,"offset":int}, {**FILE_META,"text_characters":"int"}, FILE_REQUIRED+("text_characters",), "workspace"),
    "file_search": spec({"query":str}, {"matches_count":"int","truncated":"bool"}, ("matches_count","truncated"), "workspace"),
    "file_create": spec({"path":str,"text":str}, FILE_META, FILE_REQUIRED, "workspace", "action"),
    "file_write": spec({"path":str,"revision":str,"text":str}, FILE_META, FILE_REQUIRED, "workspace", "action"),
    "file_copy": spec({"path":str,"revision":str,"destination":str}, FILE_META, FILE_REQUIRED, "workspace", "action"),
    "file_move": spec({"path":str,"revision":str,"destination":str}, FILE_META, FILE_REQUIRED, "workspace", "action"),
}
ARTIFACTS = {
    "document_create": spec({"path":str,"title":str,"paragraphs":list}, FILE_META, FILE_REQUIRED, "artifacts", "action"),
    "spreadsheet_create": spec({"path":str,"title":str,"headers":list,"rows":list}, FILE_META, FILE_REQUIRED, "artifacts", "action"),
    "presentation_create": spec({"path":str,"title":str,"slides":list}, FILE_META, FILE_REQUIRED, "artifacts", "action"),
    "pdf_create": spec({"path":str,"title":str,"paragraphs":list}, FILE_META, FILE_REQUIRED, "artifacts", "action"),
}
JOBS = {
    "agent_plan": spec({"files":list,"request_id":str}, JOB_META, ("job_id","status"), "jobs", "action"),
    "agent_resume": spec({"job_id":str}, JOB_META, ("job_id","status"), "jobs", "action"),
    "agent_pause": spec({"job_id":str}, JOB_META, ("job_id","status"), "jobs", "action"),
    "agent_cancel": spec({"job_id":str}, JOB_META, ("job_id","status"), "jobs", "action"),
    "agent_progress": spec({"job_id":str}, JOB_META, ("job_id","status"), "jobs"),
    "agent_checkpoint": spec({"job_id":str}, JOB_META, ("job_id","status"), "jobs"),
    "artifact_export": spec({"job_id":str,"path":str}, FILE_META, FILE_REQUIRED, "jobs", "action"),
}
CLOUD = {
    "cloud_ai_probe": spec({}, {"passed":"bool"}, ("passed",), "cloud", "action"),
    "cloud_browser_probe": spec({}, {"passed":"bool","png_bytes":"int"}, ("passed","png_bytes"), "cloud", "action"),
    "cloud_workflow_start": spec({}, {"accepted":"bool","workflow_id":"uuid"}, ("accepted","workflow_id"), "cloud", "action"),
    "cloud_workflow_status": spec({"workflow_id":str}, {"workflow_id":"uuid","status":"state"}, ("workflow_id","status"), "cloud"),
}


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _bounded(value, depth=0):
    if depth > 8:
        raise ValueError("Plan nesting limit.")
    if isinstance(value, dict):
        if len(value) > 64 or any(type(k) is not str or len(k)>80 for k in value):
            raise ValueError("Invalid plan object.")
        for v in value.values():
            _bounded(v, depth+1)
    elif isinstance(value, list):
        if len(value) > 128:
            raise ValueError("Plan collection limit.")
        for v in value:
            _bounded(v, depth+1)
    elif type(value) not in (str, int, float, bool, type(None)):
        raise ValueError("Invalid plan value.")


def _valid(value, kind):
    if kind == "uuid":
        try:
            _resource(value)
            return True
        except ValueError:
            return False
    if kind == "digest":
        return type(value) is str and bool(DIGEST.fullmatch(value))
    if kind == "int":
        return type(value) is int and 0 <= value <= 2**53-1
    if kind == "bool":
        return type(value) is bool
    if kind == "state":
        return type(value) is str and value in STATES
    return False


def _reference(value):
    if type(value) is dict:
        if set(value) != {"$ref", "field"} or type(value["$ref"]) is not str or type(value["field"]) is not str:
            raise ValueError("Invalid step reference.")
        return value["$ref"], value["field"]
    return None


class MissionEngine:
    """Request-scoped runner; no server-side LLM, arbitrary shell or background replay."""

    def __init__(self, runtime, *, workspace=None, jobs=None, artifacts=None, cloud=None):
        self.ledger = runtime.gate.ledger
        self.modules = {"browser": runtime}
        self.specs = dict(BROWSER)
        for group, module, definitions in (("workspace",workspace,WORKSPACE),
                                            ("jobs",jobs,JOBS),("artifacts",artifacts,ARTIFACTS),
                                            ("cloud",cloud,CLOUD)):
            if module is not None:
                if group != "cloud" and module.ledger is not self.ledger:
                    raise ValueError("Mission modules must use the same ledger.")
                self.modules[group] = module
                self.specs.update(definitions)
        with self.ledger._transaction() as db:
            db.execute(SCHEMA)

    def capabilities(self):
        if not isinstance(PRINCIPAL.get(), TenantContext):
            return {"error":"Authentication required."}
        return {
            "project_scope":"any_authorized_goal",
            "planner":"caller",
            "execution":"bounded_explicit_steps",
            "max_steps":MAX_STEPS,
            "admission_seconds":MAX_SECONDS,
            "tools":[{"name":name,"group":s.group,"mode":s.mode,
                      "arguments":{k:v.__name__ for k,v in s.fields.items()},
                      "evidence":s.outputs}
                     for name,s in sorted(self.specs.items())],
            "note":"No project-name allowlist. Existing grants, ownership, quotas and sandbox restrictions apply. Use direct read tools for content; mission evidence contains metadata only.",
        }

    def _validate(self, goal, steps):
        if type(goal) is not str or not 3<=len(goal.strip())<=4000 or len(goal)>4000:
            raise ValueError("Invalid mission goal.")
        if type(steps) is not list or not 1<=len(steps)<=MAX_STEPS:
            raise ValueError("Invalid step count.")
        _bounded(steps)
        encoded=_json({"goal":goal,"steps":steps}).encode()
        if len(encoded)>MAX_BYTES:
            raise ValueError("Plan too large.")
        earlier={}
        for step in steps:
            if type(step) is not dict or set(step)!={"id","tool","arguments","depends_on","expect"}:
                raise ValueError("Invalid step fields.")
            sid,name=step["id"],step["tool"]
            if type(sid) is not str or not STEP_ID.fullmatch(sid) or sid in earlier or type(name) is not str or name not in self.specs:
                raise ValueError("Invalid or unavailable step.")
            op=self.specs[name]
            deps,args,expect=step["depends_on"],step["arguments"],step["expect"]
            if type(deps) is not list or any(type(d) is not str or d not in earlier for d in deps) or len(set(deps))!=len(deps):
                raise ValueError("Dependencies must be unique earlier steps.")
            if type(args) is not dict or set(args)!=set(op.fields) or type(expect) is not dict or not set(expect)<=set(op.outputs):
                raise ValueError("Invalid tool argument or evidence fields.")
            for k,v in args.items():
                ref=_reference(v) if type(v) is dict else None
                if ref:
                    source,field=ref
                    if k not in RESOURCE_FIELDS or field!=k or source not in deps or earlier[source].outputs.get(field)!="uuid":
                        raise ValueError("Reference must be a declared dependency's matching resource ID.")
                elif type(v) is not op.fields[k]:
                    raise ValueError("Invalid argument type.")
            for k,v in expect.items():
                ref=_reference(v)
                if ref:
                    source,field=ref
                    if source not in deps or field!=k or earlier[source].outputs.get(field)!=op.outputs[k] or op.outputs[k] not in ("uuid","digest","int","bool","state"):
                        raise ValueError("Invalid evidence reference.")
                elif not _valid(v,op.outputs[k]):
                    raise ValueError("Invalid evidence value.")
            earlier[sid]=op
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _record(row):
        return {"mission_id":row[0],"status":row[2],"created_at":row[3],"updated_at":row[4],
                "steps":json.loads(row[5]),"verification":"declared_step_evidence_only"}

    def _row(self,db,owner,rid):
        return db.execute(SELECT+" WHERE owner_id=? AND mission_id=?",(owner,rid)).fetchone()

    def _admit(self,owner,rid,digest,steps):
        now=int(time.time())
        with self.ledger._transaction() as db:
            # Idempotency retained for seven days after terminal completion.
            # Never prune an in-flight or ambiguous journal automatically.
            db.execute("DELETE FROM sandbox_missions WHERE status IN ('completed','partial','failed') AND updated_at<?",(now-RETENTION_SECONDS,))
            row=self._row(db,owner,rid)
            if row:
                if row[1]!=digest:
                    raise ValueError("Mission ID already used.")
                return {**self._record(row),"replayed":True}
            if (db.execute("SELECT count(*) FROM sandbox_missions WHERE owner_id=?",(owner,)).fetchone()[0]>=MAX_ACCOUNT_RUNS or
                db.execute("SELECT count(*) FROM sandbox_missions").fetchone()[0]>=MAX_TOTAL_RUNS):
                raise ValueError("Mission journal capacity reached.")
            self.ledger._ensure_account(db,owner)
            db.execute("""INSERT INTO sandbox_missions(owner_id,mission_id,fingerprint,status,created_at,updated_at,journal)
                          VALUES(?,?,?,'running',?,?,?)""",(owner,rid,digest,now,now,_json(steps)))
            return None

    def _save(self,owner,rid,status,journal):
        with self.ledger._transaction() as db:
            result=db.execute("UPDATE sandbox_missions SET status=?,updated_at=?,journal=? WHERE owner_id=? AND mission_id=? AND status='running'",
                              (status,int(time.time()),_json(journal),owner,rid))
            if result.rowcount!=1:
                raise RuntimeError("Mission journal changed.")
            return self._record(self._row(db,owner,rid))

    async def status(self,rid):
        ctx=PRINCIPAL.get()
        if not isinstance(ctx,TenantContext):
            return {"error":"Authentication required."}
        try:
            rid=_resource(rid)
            def read():
                with self.ledger._transaction() as db:
                    row=self._row(db,ctx.account,rid)
                    if not row:
                        return {"error":"Mission unavailable."}
                    record=self._record(row)
                    if row[2]=="running" and time.time()-row[4]>300:
                        record["recovery"]="interrupted_or_in_flight; inspect actual state; do not replay"
                    return record
            return await asyncio.to_thread(read)
        except Exception:
            return {"error":"Mission unavailable."}

    @staticmethod
    def _resolve(values,results):
        out={}
        for k,v in values.items():
            ref=_reference(v) if type(v) is dict else None
            if ref:
                if ref[1] not in results.get(ref[0],{}):
                    raise ValueError("Referenced evidence unavailable.")
                out[k]=results[ref[0]][ref[1]]
            else:
                out[k]=v
        return out

    @staticmethod
    def _evidence(name,op,args,result):
        if not isinstance(result,dict) or "error" in result or result.get("blocked") or result.get("ok") is False or result.get("passed") is False or result.get("accepted") is False:
            raise ValueError("Tool did not succeed.")
        view=dict(result)
        if name in ("browser_session_create","browser_navigate"):
            view["same_url"]=type(view.get("url")) is str and view["url"]==args["url"]
        if name in ("browser_snapshot","file_read") and type(view.get("text")) is str:
            view["text_characters"]=len(view["text"])
            if name=="file_read":
                # file_read returns the content in the field file_info uses
                # as a type marker. Never persist the content in the journal.
                view["text"]=True
        for field,key in (("controls","controls_count"),("files","files_count"),("matches","matches_count")):
            if type(view.get(field)) is list:
                view[key]=len(view[field])
        meta={k:view[k] for k,kind in op.outputs.items() if k in view and _valid(view[k],kind)}
        if not set(op.required)<=set(meta):
            raise ValueError("Missing result evidence.")
        if name=="browser_session_close" and (meta.get("closed") is not True or meta.get("ownership_cleanup_pending") is not False):
            raise ValueError("Cleanup unverified.")
        if name in ("browser_session_status","browser_navigate","browser_scroll") and meta.get("closed") is True:
            raise ValueError("Browser closed.")
        if name in ("cloud_ai_probe","cloud_browser_probe") and meta.get("passed") is not True:
            raise ValueError("Provider not verified.")
        if name=="cloud_workflow_start" and meta.get("accepted") is not True:
            raise ValueError("Workflow not accepted.")
        if name=="agent_resume" and meta.get("status") not in ("queued","completed"):
            raise ValueError("Job not resumed.")
        if name=="agent_pause" and meta.get("status")!="paused":
            raise ValueError("Job not paused.")
        if name=="agent_cancel" and meta.get("status")!="cancelled":
            raise ValueError("Job not cancelled.")
        return meta

    async def run(self,goal,request_id,steps):
        ctx=PRINCIPAL.get()
        if not isinstance(ctx,TenantContext):
            return {"error":"Authentication required."}
        try:
            rid=_resource(request_id)
            fingerprint=self._validate(goal,steps)
        except (ValueError,TypeError,OverflowError,RecursionError,UnicodeError):
            return {"error":"Invalid mission plan. Check tool capabilities, dependencies, types and evidence."}
        journal=[{"id":s["id"],"tool":s["tool"],"status":"pending"} for s in steps]
        try:
            old=await asyncio.to_thread(self._admit,ctx.account,rid,fingerprint,journal)
        except Exception:
            return {"error":"Mission admission rejected or storage unavailable."}
        if old is not None:
            return old
        deadline=time.monotonic()+MAX_SECONDS
        done={}
        evidence={}
        try:
            for i,step in enumerate(steps):
                row=journal[i]
                sid,name=step["id"],step["tool"]
                op=self.specs[name]
                if time.monotonic()>=deadline:
                    row.update(status="blocked",reason="admission_deadline")
                elif any(done.get(d)!="passed" for d in step["depends_on"]):
                    row.update(status="blocked",reason="dependency_not_passed")
                else:
                    try:
                        args=self._resolve(step["arguments"],evidence)
                        expect=self._resolve(step["expect"],evidence)
                    except ValueError:
                        row.update(status="blocked",reason="reference_unavailable")
                    else:
                        # Commit intent before dispatch. A lost response is never
                        # automatically replayed, even for an admin account.
                        row["status"]="in_flight"
                        await asyncio.to_thread(self._save,ctx.account,rid,"running",journal)
                        module=self.modules[op.group]
                        try:
                            if op.group in ("browser","cloud"):
                                result=await module.invoke(name,args)
                            else:
                                result=await asyncio.to_thread(module.invoke,name,args)
                        except Exception:
                            row.update(status="uncertain",reason="dispatch_interrupted_no_retry")
                            return await asyncio.to_thread(self._save,ctx.account,rid,"uncertain",journal)
                        try:
                            meta=self._evidence(name,op,args,result)
                        except ValueError:
                            row.update(status="failed",reason="tool_result_not_verified")
                        else:
                            row["evidence"]=meta
                            if any(k not in meta or type(meta[k]) is not type(v) or meta[k]!=v for k,v in expect.items()):
                                row.update(status="failed",reason="postcondition_mismatch")
                            else:
                                row.update(status="passed",checks=len(expect))
                                evidence[sid]=meta
                done[sid]=row["status"]
                await asyncio.to_thread(self._save,ctx.account,rid,"running",journal)
            passed=sum(r["status"]=="passed" for r in journal)
            state="completed" if passed==len(journal) else "partial" if passed else "failed"
            return await asyncio.to_thread(self._save,ctx.account,rid,state,journal)
        except Exception:
            # The durable record may contain an in-flight action. Never start
            # another step or claim a rollback when storage has failed.
            return {"mission_id":rid,"status":"uncertain","reason":"journal_unavailable_no_retry"}
