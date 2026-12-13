"""Goal-only owner runner with a fake model, no provider inference or network."""
import asyncio
import json
from types import SimpleNamespace as NS

import server


def action(name, **kwargs):
    return NS(id="call-"+name,function=NS(name=name,arguments=json.dumps(kwargs)))


def message(*calls, text=None):
    return NS(choices=[NS(message=NS(content=text,tool_calls=list(calls)))])


def install(monkeypatch, responses):
    monkeypatch.setenv("NANOU_LLM_API_KEY","synthetic-model-key")
    calls=[]
    class Model:
        def __init__(self,**kwargs):
            self.chat=NS(completions=self)
            self.closed=False
        async def create(self,**kwargs):
            calls.append(kwargs)
            return responses.pop(0)
        async def close(self):
            self.closed=True
    model=Model()
    monkeypatch.setattr(server,"AsyncOpenAI",lambda **kwargs:model)
    observed=[]
    async def execute(session_id,name,args):
        observed.append((session_id,name,args))
        return {"results":[{"title":"Synthetic source","url":"https://example.org/"}],"result_count":1}
    monkeypatch.setattr(server,"_execute_agent_tool",execute)
    return model,observed,calls


def test_goal_only_research_without_start_url(monkeypatch):
    model,observed,_=install(monkeypatch,[
        message(action("search",query="New arbitrary project")),
        message(action("finish_task",outcome="completed",answer="Observed source.",evidence_steps=[1])),
    ])
    result=asyncio.run(server._run_autonomous("Research any authorized project",None,None,2))
    assert result["status"]=="completed"
    assert result["verification"]=="model_claim_with_tool_references"
    assert result["evidence_steps"]==[1]
    assert result["session_id"] is None
    assert observed[0][0] is None and observed[0][1]=="search"
    assert model.closed


def test_actual_action_budget_not_model_rounds(monkeypatch):
    model,observed,_=install(monkeypatch,[
        message(action("search",query="a"),action("fetch",url="https://example.org/")),
    ])
    result=asyncio.run(server._run_autonomous("Multiple actions",None,None,1))
    assert result["status"]=="interrupted"
    assert result["reason"]=="step_budget"
    assert not observed and model.closed


def test_final_text_or_unobserved_evidence_not_completed(monkeypatch):
    for response in [
        message(text="I finished everything"),
        message(action("finish_task",outcome="completed",answer="All done",evidence_steps=[99])),
    ]:
        model,observed,_=install(monkeypatch,[response])
        result=asyncio.run(server._run_autonomous("Finish an arbitrary task",None,None,2))
        assert result["status"]=="interrupted" and not observed and model.closed


def test_consequential_block_stops_independent_model_actions(monkeypatch):
    model,_,_=install(monkeypatch,[message(action("click",target="Confirm payment"),action("search",query="later"))])
    seen=[]
    async def denied(*args):
        seen.append(args)
        return {"blocked":True,"reason":"Human action"}
    monkeypatch.setattr(server,"_execute_agent_tool",denied)
    result=asyncio.run(server._run_autonomous("Check a task boundary",None,None,3))
    assert result["status"]=="interrupted" and result["reason"]=="needs_human"
    assert len(seen)==1 and result["trace"][0]["ok"] is False and model.closed


def test_model_client_closed_on_cancellation(monkeypatch):
    model,_,_=install(monkeypatch,[])
    async def cancelled(**kwargs):
        raise asyncio.CancelledError()
    model.create=cancelled
    try:
        asyncio.run(server._run_autonomous("Cancel this request",None,None,2))
    except asyncio.CancelledError:
        pass
    else:
        raise AssertionError("Cancellation must propagate")
    assert model.closed


def test_batch_fetch_requires_actual_complete_page_results(monkeypatch):
    for pages,success,expected in [
        ([{"url":"https://example.org/","title":"Example","content":"Synthetic","links":[]}],1,"completed"),
        ([{}],1,"interrupted"),
        ([{"url":"https://example.org/","title":"Example"}],1,"interrupted"),
        ([{"url":"https://example.org/","error":"unavailable"}],0,"interrupted"),
        ([{"url":"https://example.org/","error":""}],1,"interrupted"),
    ]:
        model,_,_=install(monkeypatch,[
            message(action("fetch_many",urls=["https://example.org/"])),
            message(action("finish_task",outcome="completed",answer="Observed batch.",evidence_steps=[1])),
        ])
        async def execute(*args):
            return {"requested_count":1,"success_count":success,"pages":pages}
        monkeypatch.setattr(server,"_execute_agent_tool",execute)
        result=asyncio.run(server._run_autonomous("Research any project",None,None,2))
        assert result["status"]==expected
        assert model.closed


def test_first_navigation_creates_session_only_when_needed(monkeypatch):
    model,observed,_=install(monkeypatch,[
        message(action("navigate",url="https://example.org/")),
        message(action("snapshot")),
        message(action("finish_task",outcome="completed",answer="Inspected.",evidence_steps=[1,2])),
    ])
    created=[]
    async def create(url):
        created.append(url)
        return NS(session_id="synthetic-session")
    async def status(sid):
        assert sid=="synthetic-session"
        return {"session_id":sid,"url":"https://example.org/","title":"Example"}
    monkeypatch.setattr(server,"pool",NS(create=create,status=status))
    result=asyncio.run(server._run_autonomous("Navigate from an arbitrary goal",None,None,2))
    assert result["status"]=="completed"
    assert result["session_id"]=="synthetic-session"
    assert created==["https://example.org/"]
    assert observed[0][0]=="synthetic-session"
    assert model.closed


def test_search_evidence_rejects_empty_malformed_and_mismatched_results(monkeypatch):
    for observation in [
        {"results": [], "result_count": 0},
        {"results": [{}], "result_count": 1},
        {"results": [{"title":"Example","url":"https://example.org/"}], "result_count": 2},
        {"results": [{"title":"Example","url":"https://example.org/"}], "result_count": True},
        {"results": [{"title":"Example","url":"https://example.org/"}], "result_count": 1, "error": ""},
    ]:
        model,_,_=install(monkeypatch,[
            message(action("search",query="Example")),
            message(action("finish_task",outcome="completed",answer="Found source.",evidence_steps=[1])),
        ])
        async def execute(*args):
            return observation
        monkeypatch.setattr(server,"_execute_agent_tool",execute)
        result=asyncio.run(server._run_autonomous("Research a source",None,None,2))
        assert result["status"]=="interrupted"
        assert result["reason"]=="invalid_completion_evidence"
        assert not result["trace"][0]["ok"]
        assert model.closed


def test_fetch_evidence_requires_page_extraction_contract(monkeypatch):
    for observation,expected in [
        ({"url":"https://example.org/","title":"Example","content":"Visible text","links":[]},"completed"),
        ({"url":"https://example.org/","title":"Example"},"interrupted"),
        ({"url":"https://example.org/","title":"Example","content":"","links":[]},"interrupted"),
        ({"url":"https://example.org/","title":"Example","content":"","links":[{"text":"Link","url":"https://example.org/a"}]},"completed"),
    ]:
        model,_,_=install(monkeypatch,[
            message(action("fetch",url="https://example.org/")),
            message(action("finish_task",outcome="completed",answer="Read source.",evidence_steps=[1])),
        ])
        async def execute(*args):
            return observation
        monkeypatch.setattr(server,"_execute_agent_tool",execute)
        result=asyncio.run(server._run_autonomous("Read a public source",None,None,2))
        assert result["status"]==expected
        assert model.closed


def test_batch_fetch_evidence_matches_requested_url_count():
    page={"url":"https://example.org/","title":"Example","content":"Synthetic","links":[]}
    assert not server._agent_observation_ok(
        "fetch_many", {"urls":["https://example.org/","https://example.net/"]},
        {"requested_count":1,"success_count":1,"pages":[page]},
    )
    assert server._agent_observation_ok(
        "fetch_many", {"urls":["https://example.org/"]},
        {"requested_count":1,"success_count":1,"pages":[page]},
    )
