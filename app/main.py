import asyncio
import json
import os
import time
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.llm import LLMConfigError, OpenAICompatibleJudge
from app.models import JudgeResult, SearchRequest, SearchResponse, SearchResult
from app.scraper import (
    LoginRequiredError,
    RiskControlError,
    StateFileError,
    TaskCancelledError,
    search_goofish,
)


app = FastAPI(title="Xianyu LLM Filter")
app.mount("/static", StaticFiles(directory="static"), name="static")

jobs: dict[str, dict[str, Any]] = {}
JOBS_DIR = os.path.join("state", "jobs")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse("static/index.html")


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/state")
async def state_status() -> dict[str, object]:
    exists = os.path.exists(settings.state_file)
    return {
        "exists": exists,
        "path": settings.state_file,
        "size": os.path.getsize(settings.state_file) if exists else 0,
    }


@app.post("/api/state")
async def save_state(payload: dict[str, str]) -> dict[str, object]:
    raw_content = payload.get("content", "")
    if not raw_content.strip():
        raise HTTPException(status_code=400, detail="登录态 JSON 不能为空。")

    try:
        parsed = json.loads(raw_content)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"登录态 JSON 格式错误: {exc}") from exc

    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="登录态 JSON 顶层必须是对象。")
    if not any(key in parsed for key in ("cookies", "storage", "origins", "headers", "env")):
        raise HTTPException(
            status_code=400,
            detail="登录态 JSON 缺少 cookies/storage/origins/headers/env 等可识别字段。",
        )

    directory = os.path.dirname(settings.state_file)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(settings.state_file, "w", encoding="utf-8") as file:
        json.dump(parsed, file, ensure_ascii=False, indent=2)

    return {
        "exists": True,
        "path": settings.state_file,
        "size": os.path.getsize(settings.state_file),
    }


@app.delete("/api/state")
async def delete_state() -> dict[str, object]:
    if os.path.exists(settings.state_file):
        os.remove(settings.state_file)
    return {"exists": False, "path": settings.state_file, "size": 0}


@app.post("/api/search/jobs")
async def create_search_job(request: SearchRequest) -> dict[str, str]:
    job_id = uuid.uuid4().hex
    jobs[job_id] = {
        "id": job_id,
        "created_at": int(time.time()),
        "keyword": request.keyword,
        "requirement": request.requirement,
        "status": "queued",
        "cancel_requested": False,
        "progress": {
            "stage": "queued",
            "message": "任务已创建，等待开始。",
            "page": 0,
            "current_item": 0,
            "total_items": 0,
            "title": "",
        },
        "result": None,
        "partial": _empty_response(request).model_dump(),
        "error": "",
    }
    asyncio.create_task(_run_search_job(job_id, request))
    return {"job_id": job_id}


@app.get("/api/search/jobs")
async def list_search_jobs() -> dict[str, list[dict[str, Any]]]:
    known: dict[str, dict[str, Any]] = {}
    for job_id, job in jobs.items():
        known[job_id] = _job_summary(job)

    if os.path.isdir(JOBS_DIR):
        for filename in os.listdir(JOBS_DIR):
            if not filename.endswith(".json"):
                continue
            try:
                saved = _load_job(filename.removesuffix(".json"))
                known[saved["id"]] = _job_summary(saved)
            except (OSError, json.JSONDecodeError, KeyError):
                continue

    return {
        "jobs": sorted(
            known.values(),
            key=lambda item: int(item.get("created_at", 0)),
            reverse=True,
        )
    }


@app.get("/api/search/jobs/{job_id}")
async def get_search_job(job_id: str) -> dict[str, Any]:
    job = jobs.get(job_id)
    if not job:
        try:
            job = _load_job(job_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="任务不存在。") from exc
    return job


@app.post("/api/search/jobs/{job_id}/cancel")
async def cancel_search_job(job_id: str) -> dict[str, Any]:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在或已结束。")
    if job.get("status") in {"done", "error", "cancelled"}:
        return job
    job["cancel_requested"] = True
    job["status"] = "cancelled"
    job["progress"].update({"stage": "cancelled", "message": "正在停止任务。"})
    _save_job(job)
    return job


@app.post("/api/search", response_model=SearchResponse)
async def search(request: SearchRequest) -> SearchResponse:
    try:
        return await _execute_search(request, lambda _: None, should_stop=lambda: False)
    except TaskCancelledError as exc:
        raise HTTPException(status_code=499, detail=str(exc)) from exc
    except (StateFileError, LoginRequiredError, RiskControlError, LLMConfigError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"搜索失败: {exc}") from exc


async def _run_search_job(job_id: str, request: SearchRequest) -> None:
    async def update(progress: dict[str, Any]) -> None:
        job = jobs[job_id]
        if job.get("cancel_requested"):
            raise TaskCancelledError("任务已停止。")
        job["status"] = "running"
        job["progress"].update(progress)

    try:
        jobs[job_id]["status"] = "running"

        async def partial(response: SearchResponse) -> None:
            jobs[job_id]["partial"] = response.model_dump()

        response = await _execute_search(
            request,
            update,
            partial,
            should_stop=lambda: bool(jobs[job_id].get("cancel_requested")),
        )
        if jobs[job_id].get("cancel_requested"):
            raise TaskCancelledError("任务已停止。")
        jobs[job_id]["status"] = "done"
        jobs[job_id]["result"] = response.model_dump()
        jobs[job_id]["progress"].update(
            {
                "stage": "done",
                "message": "分析完成。",
                "current_item": response.analyzed_count,
                "total_items": response.analyzed_count,
                "title": "",
            }
        )
        _save_job(jobs[job_id])
    except TaskCancelledError as exc:
        jobs[job_id]["status"] = "cancelled"
        jobs[job_id]["error"] = str(exc)
        jobs[job_id]["progress"].update({"stage": "cancelled", "message": str(exc)})
        _save_job(jobs[job_id])
    except (StateFileError, LoginRequiredError, RiskControlError, LLMConfigError) as exc:
        jobs[job_id]["status"] = "error"
        jobs[job_id]["error"] = str(exc)
        jobs[job_id]["progress"].update({"stage": "error", "message": str(exc)})
        _save_job(jobs[job_id])
    except Exception as exc:
        jobs[job_id]["status"] = "error"
        jobs[job_id]["error"] = f"任务失败: {exc}"
        jobs[job_id]["progress"].update({"stage": "error", "message": f"任务失败: {exc}"})
        _save_job(jobs[job_id])


async def _execute_search(
    request: SearchRequest,
    progress: Any,
    partial: Any | None = None,
    should_stop: Any | None = None,
    judge_client: Any | None = None,
    search_func: Any | None = None,
) -> SearchResponse:
    candidates: list[SearchResult] = []
    results: list[SearchResult] = []
    warnings: list[str] = []

    async def publish_partial() -> None:
        if not partial:
            return
        await _maybe_await(
            partial(
                _build_response(
                    request=request,
                    candidates=candidates,
                    results=results,
                    warnings=warnings,
                )
            )
        )

    async def analyze_item(item: Any, index: int, total_items: int) -> None:
        if should_stop and should_stop():
            raise TaskCancelledError("任务已停止。")
        await _maybe_await(
            progress(
                {
                    "stage": "judge",
                    "message": f"正在用模型分析第 {index}/{total_items} 个商品。",
                    "current_item": index,
                    "total_items": total_items,
                    "title": item.title,
                }
            )
        )
        try:
            judge = await judge_client.judge(item, request.requirement)
        except Exception as exc:
            judge = JudgeResult(error=f"模型分析失败: {exc}")

        candidate = SearchResult(item=item, judge=judge)
        if judge.is_match and not judge.error:
            results.append(candidate)
            results.sort(key=lambda result: result.judge.confidence, reverse=True)
        else:
            candidates.append(candidate)
            candidates.sort(key=lambda result: result.judge.confidence, reverse=True)
        await publish_partial()
        if should_stop and should_stop():
            raise TaskCancelledError("任务已停止。")

    await _maybe_await(
        progress(
            {
                "stage": "search",
                "message": "正在打开闲鱼并读取搜索结果。",
                "page": 1,
                "current_item": 0,
                "total_items": 0,
                "title": "",
            }
        )
    )
    judge_client = judge_client or OpenAICompatibleJudge()
    search_func = search_func or search_goofish
    items, warnings = await search_func(
        request.keyword,
        max_pages=request.max_pages,
        max_items=request.max_items,
        progress=progress,
        on_item=analyze_item,
        should_stop=should_stop,
    )
    if len(candidates) + len(results) < len(items):
        analyzed_urls = {
            result.item.url
            for result in [*candidates, *results]
        }
        for index, item in enumerate(items, start=1):
            if item.url not in analyzed_urls:
                await analyze_item(item, index, len(items))
                analyzed_urls.add(item.url)

    final_response = _build_response(
        request=request,
        candidates=candidates,
        results=results,
        warnings=warnings,
    )
    await publish_partial()
    return final_response


def _empty_response(request: SearchRequest) -> SearchResponse:
    return SearchResponse(
        keyword=request.keyword,
        requirement=request.requirement,
        candidate_count=0,
        analyzed_count=0,
        matched_count=0,
        results=[],
        candidates=[],
        warnings=[],
    )


def _build_response(
    *,
    request: SearchRequest,
    candidates: list[SearchResult],
    results: list[SearchResult],
    warnings: list[str],
) -> SearchResponse:
    return SearchResponse(
        keyword=request.keyword,
        requirement=request.requirement,
        candidate_count=len(candidates),
        analyzed_count=len(candidates) + len(results),
        matched_count=len(results),
        results=results,
        candidates=candidates,
        warnings=warnings,
    )


async def _maybe_await(value: Any) -> None:
    if asyncio.iscoroutine(value):
        await value


def _save_job(job: dict[str, Any]) -> None:
    os.makedirs(JOBS_DIR, exist_ok=True)
    path = os.path.join(JOBS_DIR, f"{job['id']}.json")
    with open(path, "w", encoding="utf-8") as file:
        json.dump(job, file, ensure_ascii=False, indent=2)


def _load_job(job_id: str) -> dict[str, Any]:
    path = os.path.join(JOBS_DIR, f"{job_id}.json")
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def _job_summary(job: dict[str, Any]) -> dict[str, Any]:
    result = job.get("result") or job.get("partial") or {}
    return {
        "id": job["id"],
        "created_at": job.get("created_at", 0),
        "keyword": job.get("keyword", ""),
        "requirement": job.get("requirement", ""),
        "status": job.get("status", ""),
        "matched_count": result.get("matched_count", 0),
        "candidate_count": result.get("candidate_count", 0),
        "analyzed_count": result.get("analyzed_count", 0),
        "error": job.get("error", ""),
    }
