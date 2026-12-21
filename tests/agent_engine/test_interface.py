"""
@file tests/agent_engine/test_interface.py
@description The interface of the app (ADR-034): its language, the language
of the chosen voice, the notice when they differ, the context Aurora gets
about the app, and Aurora changing the language in a real run.
"""

from __future__ import annotations

import pytest

from app.agent_engine.application import AgentEngine, NativeAgentWorker
from app.agent_engine.runtime import AgentRuntime
from app.core import interface
from app.core.runtime_config import config_value, replace_stored
from app.core.security import Principal, RoleEnum
from app.skills import interface_skill
from app.voice import languages


@pytest.fixture(autouse=True)
def clean_settings():
    replace_stored({})
    languages._elevenlabs_languages.clear()
    yield
    replace_stored({})
    languages._elevenlabs_languages.clear()


def test_english_by_default_and_the_voice_language_follows_the_voice():
    state = interface.interface_state()

    assert state["language"] == "en"
    assert state["voice_language_warning"] is True
    # The default Piper voice is it_IT-paola-medium.
    assert state["voice"]["language"] == "it"

    replace_stored({"AEHUB_TTS_VOICE": "en_GB-alba-medium", "AEHUB_UI_LANGUAGE": "it"})
    assert interface.voice_language() == "en"
    assert interface.interface_language() == "it"


def test_an_elevenlabs_voice_has_the_language_of_its_labels():
    replace_stored({"AEHUB_TTS_ENGINE": "elevenlabs", "AEHUB_ELEVENLABS_VOICE": "abcdefgh12"})
    assert interface.voice_language() is None

    languages.remember_elevenlabs_languages(
        [
            {"voice_id": "abcdefgh12", "labels": {"language": "Italian"}},
            {"voice_id": "zzzzzzzz99", "labels": {"accent": "american"}},
        ]
    )
    assert interface.voice_language() == "it"


def test_the_settings_are_validated():
    from app.core.settings_service import SettingsValidationError, validate_changes

    assert validate_changes({"AEHUB_UI_LANGUAGE": "it", "AEHUB_VOICE_LANGUAGE_WARNING": "off"})
    for name, bad in (("AEHUB_UI_LANGUAGE", "fr"), ("AEHUB_VOICE_LANGUAGE_WARNING", "maybe")):
        with pytest.raises(SettingsValidationError):
            validate_changes({name: bad})


def test_aurora_knows_the_app_she_runs_in():
    # The test environment turns voice off; here it is on.
    replace_stored({"AEHUB_VOICE": "local"})
    context = interface.app_context()

    assert "ÆHub" in context
    assert "Interface: English." in context
    assert "Voice: Italian." in context
    assert "set_interface_language" in context

    replace_stored({"AEHUB_UI_LANGUAGE": "it", "AEHUB_VOICE": "off", "AEHUB_VOICE_LANGUAGE_WARNING": "off"})
    context = interface.app_context()
    assert "Interface: Italian." in context
    assert "Voice: off." in context
    assert "Voice language notice: off." in context

    worker = NativeAgentWorker(model_provider=None, system_prompt="Fixed contract.")
    assert worker.full_system_prompt().startswith("Fixed contract.\n\nYou are Aurora")


def test_the_worker_writes_short_unless_the_setting_is_off(monkeypatch):
    # ADR-087: the writing rules are part of the fixed, cached instructions.
    from app.agent_engine.application import NativeAgentWorker
    from app.agent_engine.reply.style import STYLE_RULES

    worker = NativeAgentWorker(model_provider=None, system_prompt="Fixed contract.")  # type: ignore[arg-type]
    monkeypatch.delenv("AEHUB_TERSE_STYLE", raising=False)
    prompt = worker.full_system_prompt()
    assert STYLE_RULES in prompt
    # The same text on every turn: the provider's cache keeps it.
    assert worker.full_system_prompt() == prompt
    # Where brevity would be a risk, full sentences.
    assert "safety warnings" in STYLE_RULES and "cannot be undone" in STYLE_RULES and "questions" in STYLE_RULES
    assert "exactly" in STYLE_RULES

    monkeypatch.setenv("AEHUB_TERSE_STYLE", "off")
    assert STYLE_RULES not in worker.full_system_prompt()


def test_the_interface_tools_are_low_risk_and_findable():
    metadata = interface_skill.get_skill().get_tool_metadata()

    assert set(metadata) == {
        "get_voice_settings",
        "set_interface_language",
        "set_piper_voice",
        "set_voice_language_warning",
        "get_app_state",
        "set_app_setting",
    }
    assert metadata["get_app_state"].risk_level.value == "low"
    assert metadata["set_piper_voice"].requires_approval
    assert metadata["set_app_setting"].requires_approval
    assert metadata["set_interface_language"].input_schema["properties"]["language"]["enum"] == ["en", "it"]


def test_aurora_reads_configured_voice_and_cached_models(monkeypatch, tmp_path):
    monkeypatch.setenv("AEHUB_VOICE_MODELS_DIR", str(tmp_path))
    piper = tmp_path / "piper"
    piper.mkdir()
    (piper / "it_IT-paola-medium.onnx").write_bytes(b"model")
    (piper / "it_IT-paola-medium.onnx.json").write_bytes(b"{}")
    # Half a voice (no config, ADR-111) cannot speak: not offered.
    (piper / "en_GB-alan-low.onnx").write_bytes(b"model")
    replace_stored({"AEHUB_VOICE": "local", "AEHUB_TTS_VOICE": "en_US-lessac-medium"})

    settings = interface_skill.get_voice_settings()

    assert settings["interface_language"] == "en"
    assert settings["engine"] == "piper"
    assert settings["piper_voice"] == "en_US-lessac-medium"
    assert settings["downloaded_piper_voices"] == ["it_IT-paola-medium"]


async def test_aurora_selects_piper_through_the_audited_settings(agent_infrastructure, fake_model, db_session_factory):
    from app.agent_engine.approval.manager import ApprovalManager
    from app.domain.models.audit import AuditLog
    from app.domain.models.settings import AppSetting

    agent_infrastructure.use_skills(interface_skill.get_skill())
    with db_session_factory() as db:
        db.add_all(
            [AppSetting(key="AEHUB_TTS_ENGINE", value="spacexai"), AppSetting(key="AEHUB_STT_LANGUAGE", value="fr")]
        )
        db.commit()
    replace_stored({"AEHUB_TTS_ENGINE": "spacexai", "AEHUB_STT_LANGUAGE": "fr"})
    engine = AgentEngine(
        model_provider=fake_model.adapter(
            [
                fake_model.function_call("call_voice", "set_piper_voice", {"voice": "en_US-lessac-medium"}),
                fake_model.text("Lessac Medium is selected."),
            ]
        ),
        checker_provider=fake_model.checker([fake_model.accept()]),
    )
    owner = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-ui")

    parked = (await engine.run(session_id="session-ui", task="Use Lessac Medium in ÆHub.", principal=owner)).result
    assert parked["status"] == "WAITING_APPROVAL"
    assert config_value("AEHUB_TTS_ENGINE") == "spacexai"
    await ApprovalManager.grant_approval(
        parked["approval_id"], "allow", decided_by=owner.id, workspace_id=owner.workspace_id
    )
    await engine.resume(run_id=parked["run_id"], session_id="session-ui", principal=owner)

    with db_session_factory() as db:
        assert db.get(AppSetting, "AEHUB_TTS_ENGINE").value == "piper"
        assert db.get(AppSetting, "AEHUB_TTS_VOICE").value == "en_US-lessac-medium"
        assert db.query(AuditLog).filter(AuditLog.tool_name == "settings.update").count() == 1
    assert config_value("AEHUB_STT_LANGUAGE") == "fr"


def test_app_access_is_derived_from_each_user_request():
    from app.agent_engine.app_access import scope_app_tools, wants_run_status

    tools = ["get_app_state", "set_app_setting", "get_voice_settings", "set_piper_voice", "search_documents"]
    assert scope_app_tools("Summarize this document", None, tools, subagent=False) == ["search_documents"]
    assert scope_app_tools("Check my current Piper voice", [], tools, subagent=False) == ["get_voice_settings"]
    assert scope_app_tools("Change the app settings", [], tools, subagent=False) == ["get_app_state", "set_app_setting"]
    assert scope_app_tools("Change the app settings", [], tools, subagent=True) == []
    assert wants_run_status("What happened to the last run?")
    assert not wants_run_status("Translate this text")


def test_filenames_and_how_to_questions_do_not_grant_mutation_tools():
    from app.agent_engine.app_access import scope_app_tools

    tools = ["read_file", "write_file", "replace_file", "start_pomodoro"]
    for text in ("Read create.txt", "Tell me how to update a file", "Explain how to start a Pomodoro"):
        assert scope_app_tools(text, None, tools, subagent=False, file_writes=True) == ["read_file"]


async def test_aurora_changes_an_attachment_limit_only_after_approval(agent_infrastructure, fake_model):
    from app.agent_engine.approval.manager import ApprovalManager

    agent_infrastructure.use_skills(interface_skill.get_skill())
    engine = AgentEngine(
        model_provider=fake_model.adapter(
            [
                fake_model.function_call(
                    "set-limit", "set_app_setting", {"name": "AEHUB_ATTACHMENTS_MAX_FILES", "value": "8"}
                ),
                fake_model.text("Il limite è di otto allegati."),
            ]
        ),
        checker_provider=fake_model.checker([fake_model.accept()]),
    )
    owner = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-ui")
    result = await engine.run("session-ui", "Porta il numero massimo di file caricabili a 8.", owner)
    parked = result.result
    assert parked["status"] == "WAITING_APPROVAL"
    assert interface.interface_state()["attachments"]["max_files"] == 4

    await ApprovalManager.grant_approval(
        parked["approval_id"], "allow", decided_by=owner.id, workspace_id=owner.workspace_id
    )
    await engine.resume(run_id=parked["run_id"], session_id="session-ui", principal=owner)

    assert interface.interface_state()["attachments"]["max_files"] == 8


async def test_aurora_changes_the_language_in_a_run(agent_infrastructure, fake_model, db_session_factory):
    agent_infrastructure.use_skills(interface_skill.get_skill())

    engine = AgentEngine(
        model_provider=fake_model.adapter(
            [
                fake_model.function_call("call_lang", "set_interface_language", {"language": "it"}),
                fake_model.function_call("call_notice", "set_voice_language_warning", {"enabled": False}),
                fake_model.text("Fatto: l'interfaccia è in italiano."),
            ]
        ),
        checker_provider=fake_model.checker([fake_model.accept()]),
        runtime=AgentRuntime(),
    )
    owner = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="workspace-ui")

    result = await engine.run(session_id="session-ui", task="Metti l'app in italiano.", principal=owner)

    assert result.result == "Fatto: l'interfaccia è in italiano."
    assert config_value("AEHUB_UI_LANGUAGE") == "it"
    assert config_value("AEHUB_VOICE_LANGUAGE_WARNING") == "off"

    # Saved and audited like a change from IMPOSTAZIONI.
    from app.domain.models.audit import AuditLog
    from app.domain.models.settings import AppSetting

    with db_session_factory() as db:
        assert db.get(AppSetting, "AEHUB_UI_LANGUAGE").value == "it"
        assert db.query(AuditLog).filter(AuditLog.tool_name == "settings.update").count() == 2

    changed = [data for _, event_type, data in agent_infrastructure.published if event_type == "interface.changed"]
    assert changed[-1]["language"] == "it"
    assert changed[-1]["voice_language_warning"] is False

    # The model's instructions carry the app context.
    assert "You are Aurora" in engine.worker.full_system_prompt()


async def test_an_unknown_language_is_refused():
    with pytest.raises(ValueError, match="en, it"):
        await interface_skill.set_interface_language("fr")
