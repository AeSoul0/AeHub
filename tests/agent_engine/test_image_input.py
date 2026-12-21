"""
@file tests/agent_engine/test_image_input.py
@description Whether a model reads images (roadmap point 4b): only from the
adapter or the provider, named instead of sent to a model that cannot read
it, and the route the Nucleo asks before sending.
"""

from __future__ import annotations

import base64
import json
from io import BytesIO

import pytest
from fastapi import FastAPI, UploadFile
from fastapi.testclient import TestClient
from pydantic_ai.messages import BinaryContent

from app.agent_engine import catalog
from app.agent_engine.adapters.pydantic_ai_adapter import IMAGE_NOT_READ, PydanticAIAdapter
from app.agent_engine.image_input import model_reads_images
from app.agent_engine.model_input import build_input
from app.agents.command.attachments import read_attachments
from app.api import command_route
from app.core.security import Principal, resolve_principal
from app.domain.models.identity import RoleEnum

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRroAAAAASUVORK5CYII=")
OWNER = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-1")

OPENROUTER = {
    "data": [
        {
            "id": "vendor/sees",
            "supported_parameters": ["tools"],
            "architecture": {"input_modalities": ["text", "image"]},
        },
        {"id": "vendor/text-only", "supported_parameters": ["tools"], "architecture": {"input_modalities": ["text"]}},
        {"id": "vendor/silent", "supported_parameters": ["tools"]},
    ]
}
MISTRAL = {
    "data": [
        {"id": "pixtral-large", "capabilities": {"completion_chat": True, "function_calling": True, "vision": True}},
        {"id": "codestral", "capabilities": {"completion_chat": True, "function_calling": True, "vision": False}},
        {"id": "ministral", "capabilities": {"completion_chat": True, "function_calling": True}},
    ]
}


@pytest.fixture(autouse=True)
def fresh_catalog(monkeypatch):
    catalog.clear_cache()
    asked: list[str] = []

    def answer(url, key, headers=None):
        asked.append(url)
        if url == catalog.OPENROUTER_MODELS_URL:
            return OPENROUTER
        if url == catalog.MISTRAL_MODELS_URL:
            return MISTRAL
        raise catalog.CatalogUnavailable("not in this test")

    monkeypatch.setattr(catalog, "_get", answer)
    monkeypatch.setenv("MISTRAL_API_KEY", "mistral-test-only")
    yield asked
    catalog.clear_cache()


# WHO SAYS WHETHER A MODEL READS IMAGES


def test_the_adapters_answer_for_their_own_programs():
    assert model_reads_images("claude_code", "sonnet") is True
    assert model_reads_images("vibe", "default") is False
    assert model_reads_images("gemini_plan", "default") is False


def test_the_provider_list_says_it_where_it_does(fresh_catalog):
    assert model_reads_images("openrouter", "vendor/sees", ask=True) is True
    assert model_reads_images("openrouter", "vendor/text-only", ask=True) is False
    # Said by nobody: unknown, never guessed.
    assert model_reads_images("openrouter", "vendor/silent", ask=True) is None
    assert model_reads_images("openrouter", "vendor/not-listed", ask=True) is None
    assert model_reads_images("mistral", "pixtral-large", ask=True) is True
    assert model_reads_images("mistral", "codestral", ask=True) is False
    assert model_reads_images("mistral", "ministral", ask=True) is None


def test_every_other_provider_is_unknown_and_never_asked(fresh_catalog):
    for provider, model in [("openai", "gpt-5.5"), ("groq", "llama-3.3-70b"), ("local", "qwen3"), ("google", "gemini")]:
        assert model_reads_images(provider, model, ask=True) is None
    assert fresh_catalog == []


def test_a_model_turn_reads_only_the_cache(fresh_catalog):
    # Nothing cached: unknown, and no request made for it.
    assert model_reads_images("openrouter", "vendor/text-only") is None
    assert fresh_catalog == []
    catalog.provider_models("openrouter")
    assert model_reads_images("openrouter", "vendor/text-only") is False
    assert len(fresh_catalog) == 1


def test_an_unreachable_list_is_unknown(monkeypatch):
    def down(url, key, headers=None):
        raise catalog.CatalogUnavailable("offline")

    monkeypatch.setattr(catalog, "_get", down)
    assert model_reads_images("openrouter", "vendor/sees", ask=True) is None


def test_the_role_editor_gets_images_from_the_list():
    models = {entry["id"]: entry for entry in catalog.provider_models("openrouter")}
    assert models["vendor/sees"]["images"] is True
    assert models["vendor/silent"]["images"] is None
    assert {entry["images"] for entry in catalog.provider_models("vibe")} == {False}


# AN IMAGE FOR A MODEL THAT CANNOT READ IT


async def test_an_image_is_named_instead_of_sent_to_a_model_that_cannot_read_it():
    attachments = await read_attachments([UploadFile(BytesIO(PNG), filename="picture.png")])
    model_input = build_input({"task": {"description": "What is in it?", "attachments": attachments}})

    sent = PydanticAIAdapter.to_messages("System", model_input)
    assert isinstance(sent[0].parts[1].content[1], BinaryContent)

    named = PydanticAIAdapter.to_messages("System", model_input, images=False)
    part = named[0].parts[1].content
    assert isinstance(part, str)
    assert "picture.png" in part and IMAGE_NOT_READ in part
    assert not any(
        isinstance(piece, BinaryContent)
        for message in named
        for p in message.parts
        for piece in (p.content if isinstance(p.content, list) else [p.content])
    )


# THE ROUTE THE NUCLEO ASKS BEFORE SENDING


def _client(monkeypatch, roles: dict) -> TestClient:
    monkeypatch.setenv("AEHUB_MODEL_ROLES", json.dumps(roles))
    monkeypatch.delenv("AEHUB_FORCE_ROLE", raising=False)
    app = FastAPI()
    app.include_router(command_route.router)
    app.dependency_overrides[resolve_principal] = lambda: OWNER
    return TestClient(app)


ROLES = {
    "triage": ["vibe:default", "openrouter:vendor/sees"],
    "architect": ["openrouter:vendor/sees"],
    "research": ["openai:gpt-5.5"],
    "fast_worker": ["openrouter:vendor/text-only"],
    "critic": ["mistral:codestral"],
}


def test_the_route_names_the_role_the_model_and_whether_it_reads_images(monkeypatch):
    client = _client(monkeypatch, ROLES)

    short = client.post("/api/orchestrator/route", json={"text": "what is this?"}).json()
    assert short == {"role": "triage", "model": "vibe:default", "images": False}

    chosen = client.post("/api/orchestrator/route", json={"text": "what is this?", "role": "architect"}).json()
    assert chosen == {"role": "architect", "model": "openrouter:vendor/sees", "images": True}

    unknown = client.post("/api/orchestrator/route", json={"text": "hi", "role": "research"}).json()
    assert unknown["images"] is None


def test_the_route_refuses_an_unknown_role_and_a_broken_configuration(monkeypatch):
    client = _client(monkeypatch, ROLES)
    assert client.post("/api/orchestrator/route", json={"text": "hi", "role": "pirate"}).status_code == 422

    broken = _client(monkeypatch, {"triage": ["nobody:model"]})
    assert broken.post("/api/orchestrator/route", json={"text": "hi"}).status_code == 409
