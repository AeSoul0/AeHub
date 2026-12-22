"""
@file backend/app/api/home.py
@description Home devices from the Control Plane (F7, ADR-028).

GET  /api/home                        the devices (device file and Control
                                      Plane), what ÆHub last did with each,
                                      the broker settings and their problems.
PUT  /api/home/devices                the devices declared in the Control
                                      Plane (admin); audited first.
POST /api/home/devices/{id}/command   on / off / lock / unlock (admin).
POST /api/home/devices/{id}/state     ask the device its state (admin).
POST /api/home/broker/check           connect to the broker once (admin).

A command is the agent's own home tool, run through the Tool Gateway: the
same policy (a tool turned off in STRUMENTI stays off), schema, guardrails
and audit chain as a call from a run. Unlocking a door is HIGH: the page asks
the user to confirm, and the confirmation is recorded as the approval of
that exact call, decided by the user who clicked.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.guards import require_admin
from app.api.shapes import Shape
from app.core.messages import translate
from app.core.security import Principal, resolve_principal
from app.home import mqtt
from app.home.devices import (
    DEVICE_TYPES,
    FORMATS,
    MAX_DEVICES,
    Device,
    DeviceConfigError,
    device_file,
    file_devices,
    parse_state,
    state_request,
)
from app.home.store import activity, load_devices, record_command, record_reading, save_devices, stored_devices

router = APIRouter(prefix="/api/home", tags=["home"])
_ADMIN_ONLY = "Only an admin can control the home."

HOME_TOOLS = ("home_list_devices", "home_set_light", "home_lock", "home_unlock")
SESSION_ID = "control-plane"

# Action -> (device type, tool).
ACTIONS = {
    "on": ("light", "home_set_light"),
    "off": ("light", "home_set_light"),
    "lock": ("lock", "home_lock"),
    "unlock": ("lock", "home_unlock"),
}


class DeviceIn(BaseModel):
    id: str = Field(max_length=64)
    name: Optional[str] = Field(default=None, max_length=100)
    type: str = Field(max_length=16)
    topic: str = Field(max_length=256)
    format: str = Field(default="zigbee2mqtt", max_length=16)


class DevicesIn(BaseModel):
    devices: List[DeviceIn] = Field(max_length=MAX_DEVICES)


class Command(BaseModel):
    action: Literal["on", "off", "lock", "unlock"]
    brightness: Optional[int] = Field(default=None, ge=0, le=100)
    # Required for a HIGH action: the user confirmed it on screen.
    confirm: bool = False


DeviceState = Literal["on", "off", "locked", "unlocked"]


class DeviceCommand(Shape):
    """The last command ÆHub sent to a device."""

    state: DeviceState
    brightness: Optional[int] = None
    at: str
    # "control-plane" for a click on CASA, "agent" for a run.
    by: str


class DeviceReading(Shape):
    """What the device last said; state is None when it was unreadable."""

    state: Optional[DeviceState]
    brightness: Optional[int] = None
    at: str


class HomeDevice(Shape):
    id: str
    name: str
    type: Literal["light", "lock"]
    topic: str
    format: Literal["zigbee2mqtt", "tasmota"]
    source: Literal["file", "app"]
    command: Optional[DeviceCommand] = None
    reading: Optional[DeviceReading] = None


class Broker(Shape):
    """The MQTT broker; its password only as set or not."""

    url: str
    username: str
    password_set: bool
    error: Optional[str]


class HomeToolStatus(Shape):
    registered: bool
    disabled: bool


class HomeLimits(Shape):
    max_devices: int
    types: List[Literal["light", "lock"]]
    formats: List[Literal["zigbee2mqtt", "tasmota"]]


class HomeView(Shape):
    devices: List[HomeDevice]
    # Problems by origin: "file", "app" or "all".
    errors: Dict[str, str]
    file: Optional[str]
    broker: Broker
    tools: Dict[str, HomeToolStatus]
    desktop: bool
    limits: HomeLimits


class DeviceCommanded(Shape):
    device: HomeDevice
    # What the tool answered, as the tool gives it.
    output: Any
    audit_id: Optional[str]


class DeviceRead(Shape):
    device: HomeDevice


class BrokerCheck(Shape):
    ok: bool
    error: Optional[str]


def _device(device_id: str) -> Device:
    try:
        devices = load_devices()
    except DeviceConfigError as exc:
        raise HTTPException(status_code=409, detail=f"Home devices are off: {exc}") from exc

    device = devices.get(device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Unknown device.")
    return device


def _view() -> Dict[str, Any]:
    from app.core.runtime_config import config_value
    from app.core.security import disabled_tools
    from app.desktop.launch import desktop_mode
    from app.skills.registry import skill_registry

    devices: List[Dict[str, Any]] = []
    errors: Dict[str, str] = {}

    for source, load in (("file", file_devices), ("app", stored_devices)):
        try:
            loaded = load()
        except DeviceConfigError as exc:
            errors[source] = translate(str(exc))
            continue
        devices.extend({**device.to_dict(), **activity(device.id)} for device in loaded.values())

    try:
        load_devices()
    except DeviceConfigError as exc:
        errors.setdefault("all", translate(str(exc)))

    try:
        mqtt.broker()
        broker_error = None
    except mqtt.MqttNotConfigured as exc:
        broker_error = translate(str(exc))

    off = disabled_tools()

    return {
        "devices": sorted(devices, key=lambda d: (d["source"], d["id"])),
        "errors": errors,
        "file": device_file() or None,
        "broker": {
            "url": config_value("AEHUB_MQTT_URL", "") or "",
            "username": config_value("AEHUB_MQTT_USERNAME", "") or "",
            "password_set": bool(os.getenv("AEHUB_MQTT_PASSWORD")),
            "error": broker_error,
        },
        "tools": {
            name: {"registered": skill_registry.get_tool_metadata(name) is not None, "disabled": name in off}
            for name in HOME_TOOLS
        },
        "desktop": desktop_mode(),
        "limits": {"max_devices": MAX_DEVICES, "types": list(DEVICE_TYPES), "formats": list(FORMATS)},
    }


@router.get("", response_model=HomeView)
async def home_status(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    del principal
    return _view()


@router.put("/devices", response_model=HomeView)
async def update_devices(body: DevicesIn, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    from app.core.db import SessionLocal

    require_admin(principal, _ADMIN_ONLY)

    entries = [device.model_dump(exclude_none=True) for device in body.devices]

    try:
        with SessionLocal() as db:
            await asyncio.to_thread(save_devices, db, entries, principal.id, principal.workspace_id)
    except DeviceConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return _view()


@router.post("/devices/{device_id}/command", response_model=DeviceCommanded)
async def command(device_id: str, body: Command, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    from app.agent_engine.approval.manager import ApprovalManager
    from app.contracts.errors import ApprovalRequiredError
    from app.runtime.direct_tool import needs_approval, run_tool, tool_spec

    require_admin(principal, _ADMIN_ONLY)

    device = _device(device_id)
    device_type, tool_name = ACTIONS[body.action]

    if device.type != device_type:
        raise HTTPException(status_code=422, detail=f"'{body.action}' is not an action of a {device.type}.")

    arguments: Dict[str, Any] = {"device": device.id}
    if tool_name == "home_set_light":
        arguments["on"] = body.action == "on"
        if body.action == "on" and body.brightness is not None:
            arguments["brightness"] = body.brightness

    try:
        spec = tool_spec(tool_name)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=f"The home tools are not available: {exc}") from exc

    if needs_approval(spec) and not body.confirm:
        raise HTTPException(status_code=428, detail="This action needs your confirmation.")

    run_id = f"home-{uuid.uuid4().hex}"

    async def execute() -> Any:
        return await run_tool(
            principal, tool_name, arguments, session_id=SESSION_ID, run_id=run_id, call_id=f"call-{body.action}"
        )

    try:
        result = await execute()
    except ApprovalRequiredError as exc:
        if not exc.approval_id:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        # The policy asked for approval: the user's confirmation is it; with
        # no confirmation the request is closed at once, never left pending.
        decision = "ALLOW" if body.confirm else "DENY"
        await ApprovalManager.grant_approval(
            req_id=exc.approval_id, decision=decision, decided_by=principal.id, workspace_id=principal.workspace_id
        )

        if decision == "DENY":
            raise HTTPException(status_code=428, detail="This action needs your confirmation.") from exc

        result = await execute()

    if not result.success:
        error = result.error or "The command failed."
        if error.startswith("Unauthorized"):
            raise HTTPException(status_code=403, detail="The tool is off or not allowed: check STRUMENTI.")
        raise HTTPException(status_code=502, detail=error)

    state = {"on": "on", "off": "off", "lock": "locked", "unlock": "unlocked"}[body.action]
    record_command(device.id, state, arguments.get("brightness"), by="control-plane")

    return {"device": {**device.to_dict(), **activity(device.id)}, "output": result.output, "audit_id": result.audit_id}


@router.post("/devices/{device_id}/state", response_model=DeviceRead)
async def read_state(device_id: str, principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)

    device = _device(device_id)
    request = state_request(device)

    if request is None:
        raise HTTPException(
            status_code=422, detail="This device's topic has no known shape: its state cannot be asked."
        )

    try:
        answer = await asyncio.to_thread(mqtt.request_state, *request)
    except mqtt.MqttNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except mqtt.MqttError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if answer is None:
        raise HTTPException(status_code=504, detail="The device did not answer.")

    reading = parse_state(device, answer)
    record_reading(device.id, reading)

    return {"device": {**device.to_dict(), **activity(device.id)}}


@router.post("/broker/check", response_model=BrokerCheck)
async def check_broker(principal: Principal = Depends(resolve_principal)) -> Dict[str, Any]:
    require_admin(principal, _ADMIN_ONLY)

    try:
        await asyncio.to_thread(mqtt.check_broker)
    except (mqtt.MqttNotConfigured, mqtt.MqttError) as exc:
        return {"ok": False, "error": translate(str(exc))}

    return {"ok": True, "error": None}
