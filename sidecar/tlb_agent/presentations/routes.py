from fastapi import APIRouter, Depends, HTTPException
import asyncio
import base64
import io
import zipfile
from pydantic import Field

from tlb_agent.voice.routes import require_token
from tlb_agent.voice.models import VoiceError
from tlb_agent.voice.results import ResultReference
from .schema import StrictModel
from .service import get_presentations

router = APIRouter(prefix="/voice/presentations", dependencies=[Depends(require_token)])


class InstanceRequest(StrictModel):
    lease_id: str = Field(pattern=r"^[a-f0-9]{64}$")


class ReportRequest(InstanceRequest):
    message: dict


class OpenRequest(ResultReference):
    display_request_id: str = Field(default="", max_length=160)


@router.post("/lease")
async def lease(request: OpenRequest):
    try:
        return get_presentations().open(request.result_id, request.revision, request.display_request_id)
    except (ValueError, OSError) as error:
        raise HTTPException(409, detail={"message": str(error)[:300]}) from error


@router.post("/poll")
async def poll(request: InstanceRequest):
    try:
        value = get_presentations().instance(request.lease_id)
        commands, value["commands"] = value["commands"], []
        return {"commands": commands}
    except (ValueError, OSError) as error:
        raise HTTPException(409, detail={"message": str(error)[:300]}) from error


@router.post("/report")
async def report(request: ReportRequest):
    try:
        return get_presentations().report(request.lease_id, request.message)
    except VoiceError as error:
        raise HTTPException(error.status, detail={"message": error.message}) from error
    except (ValueError, OSError) as error:
        raise HTTPException(409, detail={"message": str(error)[:300]}) from error


@router.post("/close")
async def close(request: InstanceRequest):
    return get_presentations().close(request.lease_id)


@router.post("/export")
async def export(request: ResultReference):
    from tlb_agent.voice.results import ResultStore
    service = get_presentations()
    result = ResultStore(service.data_root).read(request.result_id, request.revision)
    if result["kind"] != "presentation" or result["status"] != "saved":
        raise HTTPException(409, detail={"message": "展示包不可用"})
    package = service.store.package(result["payload"]["package_id"])
    def archive():
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as file:
            for path in package.rglob("*"):
                if path.is_file():
                    file.write(path, str(path.relative_to(package)))
            if result.get("renderer"):
                import json
                file.writestr("scene.json", json.dumps(result["payload"]["scene"], ensure_ascii=False))
            file.writestr("README.txt", "Trilobite presentation package. Includes the immutable source, dependencies, runtime and manifest.\n"
                          "The entry uses a Presentation host MessageChannel; it is not a standalone website.\n")
        if output.tell() > 40 * 1024 * 1024:
            raise ValueError("export package size limit")
        return base64.b64encode(output.getvalue()).decode()
    return {"bytes_base64": await asyncio.to_thread(archive)}
