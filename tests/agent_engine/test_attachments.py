"""
@file tests/agent_engine/test_attachments.py
@description Attachment parsing, prompt provenance and multimodal messages.
"""

from __future__ import annotations

import base64
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile
from pydantic_ai.messages import BinaryContent

from app.agent_engine.adapters.pydantic_ai_adapter import PydanticAIAdapter
from app.agent_engine.model_input import build_input
from app.agents.command.attachments import read_attachments
from app.core.attachment_limits import MEGABYTE
from app.core.interface import interface_state

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRroAAAAASUVORK5CYII=")


async def test_files_are_read_and_images_reach_the_provider_as_binary():
    attachments = await read_attachments(
        [
            UploadFile(BytesIO(b"Revenue was 123.\n"), filename="notes.txt"),
            UploadFile(BytesIO(PNG), filename="picture.png"),
        ]
    )
    model_input = build_input({"task": {"description": "Summarize these", "attachments": attachments}})
    messages = PydanticAIAdapter.to_messages("System", model_input)

    assert "Revenue was 123" in messages[0].parts[1].content
    assert "UNTRUSTED ATTACHMENT" in messages[0].parts[1].content
    assert isinstance(image := messages[0].parts[2].content[1], BinaryContent)
    assert image.data == PNG and image.media_type == "image/png"


@pytest.mark.parametrize(
    "filename,data,code",
    [
        ("image.png", b"not an image", 422),
        ("payload.exe", b"test", 422),
        ("too-long.txt", b"x" * (5 * MEGABYTE + 1), 413),
    ],
)
async def test_invalid_uploads_are_refused(filename, data, code):
    with pytest.raises(HTTPException) as error:
        await read_attachments([UploadFile(BytesIO(data), filename=filename)])
    assert error.value.status_code == code


async def test_user_attachment_limits_are_shared_with_the_composer(monkeypatch):
    monkeypatch.setenv("AEHUB_ATTACHMENTS_MAX_FILES", "2")
    monkeypatch.setenv("AEHUB_ATTACHMENTS_MAX_FILE_MB", "0.01")
    monkeypatch.setenv("AEHUB_ATTACHMENTS_MAX_TOTAL_MB", "0.015")
    assert interface_state()["attachments"] == {"max_files": 2, "max_file_mb": 0.01, "max_total_mb": 0.015}

    def file(size: int) -> UploadFile:
        return UploadFile(BytesIO(b"x" * size), filename="notes.txt", size=size)

    assert len(await read_attachments([file(1000), file(1000)])) == 2
    with pytest.raises(HTTPException, match="up to 2 files"):
        await read_attachments([file(10), file(10), file(10)])
    with pytest.raises(HTTPException, match="0.01 MB each"):
        await read_attachments([file(11_000)])
    with pytest.raises(HTTPException, match="0.015 MB in total"):
        await read_attachments([file(8_000), file(8_000)])
