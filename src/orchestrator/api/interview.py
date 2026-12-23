"""The interviewer: its conversations, starting its plan as a task or a mission, and saving temporary workflows."""

from __future__ import annotations

from aiohttp import web

from orchestrator import interview_workflows
from orchestrator.builder_assistant import AssistantError
from orchestrator.missions import PlanProblems
from orchestrator.tasks import Conflict as TaskConflict
from orchestrator.workflow_defs import Conflict as WorkflowConflict
from orchestrator.profiles import Conflict as ProfileConflict
from orchestrator.workflows.graph import GraphError, parse_graph, validate_graph
from orchestrator.workflows.task_plan import known_profiles, submission, validate_plan


async def _body(request):
    try:
        body = await request.json()
    except ValueError:
        raise ValueError("Expected a JSON body") from None
    if not isinstance(body, dict):
        raise ValueError("Expected a JSON object")
    return body


def _conversation(change):
    """A handler for one conversation action. ``mission_id`` selects a mission's Change plan chat."""
    async def handler(request):
        service = request.app["orch"].interviews
        try:
            body = await _body(request) if request.can_read_body else {}
            mission_id = request.query.get("mission_id") or None
            result = await change(service, request.match_info["workspace_id"], mission_id, body)
            return web.json_response(result, status=202 if result["status"] == "running" and request.method == "POST" else 200)
        except TaskConflict as exc:
            return web.json_response({"error": str(exc)}, status=409)
        except LookupError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except AssistantError as exc:
            return web.json_response({"error": str(exc)}, status=502)
    return handler


async def start_item(request):
    """Start one item of a plan as a task. The plan is validated again; the browser copy is not trusted."""
    orch = request.app["orch"]
    try:
        body = await _body(request)
        plan, problems = await validate_plan(orch, body.get("plan"))
        if problems or plan is None:
            return web.json_response({"error": "The plan has problems; ask the interviewer to fix them",
                                      "problems": problems}, status=400)
        items = {item["id"]: item for item in plan["items"]}
        item = items.get(body.get("item_id"))
        if item is None:
            raise LookupError("The plan has no such item")
        if item["kind"] == "human":
            raise ValueError("This step is yours to do; there is nothing to start")
        if item["depends_on"]:
            waits = ", ".join(items[dep]["title"] or dep for dep in item["depends_on"])
            raise TaskConflict(f"Waits for {waits}. Start it after that is done.")
        prompt, kind, settings = submission(plan, item)
        task = await orch.tasks.submit(request.match_info["workspace_id"], prompt, kind, settings,
                                       idempotency_key=body.get("idempotency_key"))
        await interview_workflows.record(orch, plan, item, task)
        await orch.interviews.mark_started(request.match_info["workspace_id"], body.get("plan"), item["id"], task["task_id"])
        return web.json_response({"task_id": task["task_id"]}, status=202)
    except TaskConflict as exc:
        return web.json_response({"error": str(exc)}, status=409)
    except LookupError as exc:
        return web.json_response({"error": str(exc)}, status=404)
    except (ValueError, TypeError, RuntimeError) as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def save_workflow(request):
    """Promote a task's temporary workflow (and its new profiles) to saved ones."""
    orch = request.app["orch"]
    try:
        body = await _body(request)
        task = await orch.store.task(request.match_info["task_id"])
        if not task:
            raise LookupError("Task not found")
        graph = task["settings"].get("graph")
        if not isinstance(graph, dict):
            raise ValueError("This task does not run a temporary workflow")
        name = body.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("A workflow name is required")
        definition = {**graph, "name": name.strip()}
        if isinstance(body.get("description"), str) and body["description"].strip():
            definition["description"] = body["description"].strip()
        temp_profiles = task["settings"].get("temp_profiles") or []
        # Check everything before any profile is created.
        graph_def, errors = parse_graph(definition)
        if graph_def is not None and not errors:
            errors = validate_graph(graph_def, known_profiles(orch, temp_profiles), orch.workflow_defs.reserved)
        if errors:
            raise GraphError(errors)
        if await orch.store.one("SELECT 1 FROM workflow_defs WHERE name=? AND deleted_at IS NULL", (graph_def.name,)):
            raise WorkflowConflict("A workflow with this name already exists")
        created = []
        for profile in temp_profiles:
            if profile["name"] not in orch.roles:
                await orch.profiles.create(profile)
                created.append(profile["name"])
        saved = await orch.workflow_defs.create(definition)
        return web.json_response({"workflow": saved["name"], "profiles": created}, status=201)
    except GraphError as exc:
        return web.json_response({"error": "The workflow has problems", "problems": exc.errors}, status=400)
    except (WorkflowConflict, ProfileConflict) as exc:
        return web.json_response({"error": str(exc)}, status=409)
    except LookupError as exc:
        return web.json_response({"error": str(exc)}, status=404)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


def _mission_errors(handler):
    async def wrapped(request):
        try:
            return await handler(request)
        except PlanProblems as exc:
            return web.json_response({"error": str(exc), "problems": exc.problems}, status=400)
        except TaskConflict as exc:
            return web.json_response({"error": str(exc)}, status=409)
        except LookupError as exc:
            return web.json_response({"error": str(exc)}, status=404)
        except (ValueError, TypeError, RuntimeError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
    return wrapped


@_mission_errors
async def create_mission(request):
    """Start a plan with several items as a mission. The plan is validated again here."""
    body = await _body(request)
    mission = await request.app["orch"].missions.create(request.match_info["workspace_id"], body.get("plan"),
                                                        body.get("idempotency_key"), body.get("interview"))
    await request.app["orch"].interviews.mark_started(request.match_info["workspace_id"], body.get("plan"),
                                                      mission_id=mission["mission_id"])
    return web.json_response(mission, status=201)


@_mission_errors
async def list_missions(request):
    """Unfinished missions across all workspaces, for the overview."""
    return web.json_response(await request.app["orch"].missions.list_active())


@_mission_errors
async def get_mission(request):
    return web.json_response(await request.app["orch"].missions.get(request.match_info["mission_id"]))


@_mission_errors
async def start_mission_item(request):
    orch = request.app["orch"]
    task = await orch.missions.start(request.match_info["mission_id"], request.match_info["item_id"])
    return web.json_response({"task_id": task["task_id"],
                              "mission": await orch.missions.get(request.match_info["mission_id"])}, status=202)


@_mission_errors
async def complete_mission_item(request):
    return web.json_response(await request.app["orch"].missions.mark_done(request.match_info["mission_id"],
                                                                          request.match_info["item_id"]))


@_mission_errors
async def list_repository_missions(request):
    return web.json_response(await request.app["orch"].missions.for_repository(request.match_info["repository_id"]))


@_mission_errors
async def mission_item_candidates(request):
    """Tasks that could take over a mission step, split-off tasks of that step first."""
    return web.json_response(await request.app["orch"].missions.candidates(request.match_info["mission_id"],
                                                                           request.match_info["item_id"]))


@_mission_errors
async def replace_mission_item(request):
    """Link another task to a mission step ({"task_id": id}) or start the step over ({"task_id": null})."""
    body = await _body(request)
    if "task_id" not in body:
        raise ValueError("task_id is required: a task id, or null to start over")
    return web.json_response(await request.app["orch"].missions.replace(request.match_info["mission_id"],
                                                                        request.match_info["item_id"], body["task_id"]))


@_mission_errors
async def replan_mission(request):
    """Apply a revised plan from the interviewer ({"plan": ..., "interview": [messages]}); finished steps keep their results."""
    body = await _body(request)
    return web.json_response(await request.app["orch"].missions.replan(request.match_info["mission_id"], body.get("plan"),
                                                                       body.get("interview")))


async def list_interview_workflows(request):
    return web.json_response(await interview_workflows.list_all(request.app["orch"]))


async def vote_interview_workflow(request):
    """Mark an interviewer-built workflow good or bad: {"vote": "good" | "bad" | null, "note": "..."}."""
    try:
        body = await _body(request)
        if "vote" not in body:
            raise ValueError("vote is required: good, bad or null")
        return web.json_response(await interview_workflows.vote(
            request.app["orch"], request.match_info["name"], body["vote"], body.get("note", "")))
    except LookupError as exc:
        return web.json_response({"error": str(exc)}, status=404)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


def register(app):
    base = "/api/workspaces/{workspace_id}/interview"
    app.router.add_get(base, _conversation(lambda chat, workspace, mission, _: chat.get(workspace, mission)))
    app.router.add_delete(base, _conversation(lambda chat, workspace, mission, _: chat.reset(workspace, mission)))
    app.router.add_post(base + "/messages", _conversation(lambda chat, workspace, mission, body: chat.send(workspace, mission, body)))
    app.router.add_post(base + "/retry", _conversation(lambda chat, workspace, mission, _: chat.retry(workspace, mission)))
    app.router.add_post(base + "/stop", _conversation(lambda chat, workspace, mission, _: chat.stop_turn(workspace, mission)))
    app.router.add_post(base + "/import", _conversation(lambda chat, workspace, mission, body: chat.adopt(workspace, mission, body)))
    app.router.add_post("/api/workspaces/{workspace_id}/task-plan/start", start_item)
    app.router.add_post("/api/tasks/{task_id}/save-workflow", save_workflow)
    app.router.add_post("/api/workspaces/{workspace_id}/missions", create_mission)
    app.router.add_get("/api/missions", list_missions)
    app.router.add_get("/api/missions/{mission_id}", get_mission)
    app.router.add_post("/api/missions/{mission_id}/plan", replan_mission)
    app.router.add_post("/api/missions/{mission_id}/items/{item_id}/start", start_mission_item)
    app.router.add_post("/api/missions/{mission_id}/items/{item_id}/done", complete_mission_item)
    app.router.add_get("/api/missions/{mission_id}/items/{item_id}/candidates", mission_item_candidates)
    app.router.add_post("/api/missions/{mission_id}/items/{item_id}/replace", replace_mission_item)
    app.router.add_get("/api/repositories/{repository_id}/missions", list_repository_missions)
    app.router.add_get("/api/interview-workflows", list_interview_workflows)
    app.router.add_post("/api/interview-workflows/{name}/vote", vote_interview_workflow)
