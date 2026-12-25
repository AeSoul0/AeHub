# ÆHub API

Generated from the backend's OpenAPI schema by `python scripts/api_docs.py` (ADR-083): do not edit by hand.
The routes need the session cookie that `POST /api/auth/login` sets; `GET /health` is open for the container probes.

## Areas

- [approvals](#approvals) (2)
- [audit](#audit) (1)
- [auth](#auth) (4)
- [conversations](#conversations) (8)
- [desktop](#desktop) (2)
- [device access](#device-access) (3)
- [documents](#documents) (9)
- [google](#google) (4)
- [home](#home) (5)
- [instant](#instant) (1)
- [interface](#interface) (1)
- [manual](#manual) (4)
- [memory](#memory) (6)
- [notifications](#notifications) (2)
- [orchestrator](#orchestrator) (4)
- [other](#other) (1)
- [planner](#planner) (1)
- [realtime](#realtime) (1)
- [runs](#runs) (8)
- [settings](#settings) (19)
- [skills](#skills) (11)
- [system](#system) (12)
- [tools](#tools) (16)
- [voice](#voice) (9)

## approvals

### `GET /api/approvals`

Return the pending approval requests of the caller's workspace.

**Answers** 200: list of [PendingApproval](#pendingapproval)

### `POST /api/approvals/{approval_id}`

Record an allow/deny decision and resume the parked run.

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `approval_id` | path | `string` | yes |

**Takes** (application/json): [ApprovalDecision](#approvaldecision)

**Answers** 200: [ApprovalRequest](#approvalrequest)

## audit

### `GET /api/audit`

Latest audit entries of the workspace and the state of the hash chain.

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `limit` | query | `integer` | no |
| `decision` | query | `string` or `null` | no |
| `tool` | query | `string` or `null` | no |

**Answers** 200: [AuditView](#auditview)

## auth

### `POST /api/auth/login`

Login

**Answers** 200: [AuthOk](#authok)

### `POST /api/auth/logout`

Logout

**Answers** 200: [AuthOk](#authok)

### `GET /api/auth/verify`

Tell the frontend whether its session cookie is valid (401 if not).

The auth middleware skips /api/auth/*, so the check happens here.

**Answers** 200: [AuthCheck](#authcheck)

### `POST /api/v1/session`

Client Login

**Takes** (application/json): [ClientLogin](#clientlogin)

**Answers** 200: [AuthOk](#authok)

## conversations

### `GET /api/conversations`

List Conversations

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `q` | query | `string` or `null` | no |
| `limit` | query | `integer` | no |

**Answers** 200: [ConversationList](#conversationlist)

### `DELETE /api/conversations`

Delete the whole chat history of the caller: every conversation, its memory of turns and its drafts.

**Answers** 200: [ConversationsDeleted](#conversationsdeleted)

### `GET /api/conversations/{conversation_id}`

Get Conversation

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `conversation_id` | path | `string` | yes |

**Answers** 200: [Conversation](#conversation)

### `DELETE /api/conversations/{conversation_id}`

Delete one conversation: its runs, its memory of turns and its drafts.

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `conversation_id` | path | `string` | yes |

**Answers** 200: [ConversationsDeleted](#conversationsdeleted)

### `GET /api/conversations/{conversation_id}/drafts`

List Drafts

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `conversation_id` | path | `string` | yes |

**Answers** 200: [DraftList](#draftlist)

### `GET /api/conversations/{conversation_id}/drafts/{name}`

Get Draft

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `conversation_id` | path | `string` | yes |
| `name` | path | `string` | yes |

**Answers** 200: `any`

### `DELETE /api/conversations/{conversation_id}/drafts/{name}`

Delete Draft

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `conversation_id` | path | `string` | yes |
| `name` | path | `string` | yes |

**Answers** 200: [RemovedDraft](#removeddraft)

### `POST /api/conversations/{conversation_id}/drafts/{name}/save`

Save Draft

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `conversation_id` | path | `string` | yes |
| `name` | path | `string` | yes |

**Takes** (application/json): [SaveRequest](#saverequest)

**Answers** 200: [SavedDraft](#saveddraft)

## desktop

### `GET /api/desktop`

Desktop Status

**Answers** 200: [DesktopStatus](#desktopstatus)

### `PUT /api/desktop/secrets`

Save Secrets

**Takes** (application/json): `object`

**Answers** 200: [SavedSecrets](#savedsecrets)

## device access

### `GET /api/system/access-devices`

List Devices

**Answers** 200: list of [AccessDevice](#accessdevice)

### `POST /api/system/access-devices`

Enroll Device

**Takes** (application/json): [DeviceEnrollment](#deviceenrollment)

**Answers** 201: [EnrolledDevice](#enrolleddevice)

### `DELETE /api/system/access-devices/{device_id}`

Revoke Device

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `device_id` | path | `string` | yes |

**Answers** 200: [DeviceRevocation](#devicerevocation)

## documents

### `GET /api/documents`

List Documents

**Answers** 200: [DocumentsView](#documentsview)

### `GET /api/documents/browse`

A folder for the Nucleo's file picker (the + of the dock): the same
folders and refusals as the file tools (validate_path), only the files a
command can attach. Names and sizes only, for the user's screen.

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `path` | query | `string` | no |

**Answers** 200: [BrowseView](#browseview)

### `GET /api/documents/index`

Index Progress

**Answers** 200: [IndexProgress](#indexprogress)

### `POST /api/documents/index`

Start Indexing

**Answers** 200: [IndexProgress](#indexprogress)

### `DELETE /api/documents/index`

Stop Indexing

**Answers** 200: [IndexProgress](#indexprogress)

### `GET /api/documents/passage`

Citation Passage

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `path` | query | `string` | yes |
| `locator` | query | `string` | yes |

**Answers** 200: [Passage](#passage)

### `GET /api/documents/search`

Search Documents

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `q` | query | `string` | yes |
| `limit` | query | `integer` | no |

**Answers** 200: [DocumentHits](#documenthits)

### `POST /api/documents/sync`

Sync Documents

**Answers** 200: [SyncReport](#syncreport)

### `POST /api/documents/upload`

Upload Document

**Takes** (multipart/form-data): [Body_upload_document_api_documents_upload_post](#body_upload_document_api_documents_upload_post)

**Answers** 200: [Uploaded](#uploaded)

## google

### `GET /api/google`

Google Status

**Answers** 200: [GoogleStatus](#googlestatus)

### `DELETE /api/google`

Google Disconnect

**Answers** 200: [GoogleDisconnected](#googledisconnected)

### `GET /api/google/callback`

Google Callback

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `state` | query | `string` | no |
| `code` | query | `string` | no |
| `error` | query | `string` | no |

**Answers** 200: `any`

### `POST /api/google/connect`

Google Connect

**Takes** (application/json): [ConnectRequest](#connectrequest)

**Answers** 200: [GoogleSignIn](#googlesignin)

## home

### `GET /api/home`

Home Status

**Answers** 200: [HomeView](#homeview)

### `POST /api/home/broker/check`

Check Broker

**Answers** 200: [BrokerCheck](#brokercheck)

### `PUT /api/home/devices`

Update Devices

**Takes** (application/json): [DevicesIn](#devicesin)

**Answers** 200: [HomeView](#homeview)

### `POST /api/home/devices/{device_id}/command`

Command

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `device_id` | path | `string` | yes |

**Takes** (application/json): [Command](#command)

**Answers** 200: [DeviceCommanded](#devicecommanded)

### `POST /api/home/devices/{device_id}/state`

Read State

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `device_id` | path | `string` | yes |

**Answers** 200: [DeviceRead](#deviceread)

## instant

### `GET /api/instant/commands`

Slash Commands

**Answers** 200: [SlashCommands](#slashcommands)

## interface

### `GET /api/interface`

Get Interface

**Answers** 200: [InterfaceState](#interfacestate)

## manual

### `GET /api/manual`

Every page with its headings down to level 3, for the table of contents.

**Answers** 200: [ManualIndex](#manualindex)

### `GET /api/manual/image`

Manual Image

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `path` | query | `string` | yes |

**Answers** 200: `any`

### `GET /api/manual/page`

Manual Page

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `path` | query | `string` | yes |

**Answers** 200: [ManualPage](#manualpage)

### `GET /api/manual/search`

Manual Search

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `q` | query | `string` | yes |
| `limit` | query | `integer` | no |

**Answers** 200: [ManualSearch](#manualsearch)

## memory

### `GET /api/memory`

List Memories

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `kind` | query | [MemoryKind](#memorykind) or `null` | no |
| `trust` | query | `all` | `trusted` | `untrusted` | no |
| `q` | query | `string` or `null` | no |
| `limit` | query | `integer` | no |

**Answers** 200: [MemoryView](#memoryview)

### `POST /api/memory`

Add Memory

**Takes** (application/json): [MemoryIn](#memoryin)

**Answers** 201: [MemoryStored](#memorystored)

### `DELETE /api/memory`

Forget Untrusted

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `scope` | query | `string` | yes |

**Answers** 200: [MemoriesForgotten](#memoriesforgotten)

### `POST /api/memory/reembed`

Reembed

**Answers** 200: [Reembedded](#reembedded)

### `PUT /api/memory/{memory_id}`

Update Memory

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `memory_id` | path | `string` | yes |

**Takes** (application/json): [MemoryUpdate](#memoryupdate)

**Answers** 200: [Memory](#memory)

### `DELETE /api/memory/{memory_id}`

Delete Memory

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `memory_id` | path | `string` | yes |

**Answers** 200: [MemoryForgotten](#memoryforgotten)

## notifications

### `GET /api/v1/notifications`

Inbox

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `kind` | query | `reminder` | `approval` or `null` | no |

**Answers** 200: list of [Notice](#notice)

### `PUT /api/v1/notifications/{notice_id}/receipt`

Acknowledge

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `notice_id` | path | `string` | yes |

**Answers** 200: [NoticeReceipt](#noticereceipt)

## orchestrator

### `POST /api/orchestrator/ask`

Authenticate the request and execute a text command with uploaded or indexed attachments.

The client-provided X-Session-ID header is intentionally ignored.
`role` picks the worker role for this command (F8); empty lets triage
pick. `model` ("provider:model", roadmap point 6) answers first, the
role's chain after it; empty leaves the chain as it is. `output` "text"
answers in writing only (the Nucleo's voice is off, ADR-087). `mode`
"chat" answers with one model call, "agent" (or empty) runs the engine.

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `x-session-id` | header | `string` | no |

**Takes** (multipart/form-data): [Body_process_orchestration_text_api_orchestrator_ask_post](#body_process_orchestration_text_api_orchestrator_ask_post)

**Answers** 200: [CommandReply](#commandreply)

### `POST /api/orchestrator/listen`

Authenticate the request, transcribe the audio locally and execute
Aurora with the transcript as a voice instruction.

The client-provided X-Session-ID header is intentionally ignored.
Session identity is derived from the authenticated Principal.
`model` is the model chosen in the Nucleo, as for /ask (point 6), and
`mode` too.

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `x-session-id` | header | `string` | no |

**Takes** (multipart/form-data): [Body_process_orchestration_voice_api_orchestrator_listen_post](#body_process_orchestration_voice_api_orchestrator_listen_post)

**Answers** 200: [CommandReply](#commandreply)

### `POST /api/orchestrator/route`

Command Route

**Takes** (application/json): [RouteRequest](#routerequest)

**Answers** 200: [CommandRoute](#commandroute)

### `POST /api/orchestrator/steer`

A message for a live command of this principal that is running (roadmap
point 5): its run reads it at the start of its next turn. not_running
when the command ended (or ÆHub restarted): the Nucleo queues the
message and sends it as the next command.

**Takes** (application/json): [SteerRequest](#steerrequest)

**Answers** 200: [SteerReply](#steerreply)

## other

### `GET /health`

Return the application health status used by container probes.

**Answers** 200: [Health](#health)

## planner

### `POST /api/v1/planner/sync`

Sync Planner

**Takes** (application/json): [SyncRequest](#syncrequest)

**Answers** 200: [SyncReply](#syncreply)

## realtime

### `GET /api/events`

Open an authenticated SSE stream for realtime application events.

- scope=session (default): the login session, the same id the commands
  of this login use for their runs;
- scope=workspace: run states and approvals of every session of the
  caller's workspace, for the Control Plane.

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `scope` | query | `session` | `workspace` | no |

**Answers** 200: `any`

## runs

### `GET /api/runs`

List Runs

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `days` | query | `integer` | no |
| `status` | query | `string` or `null` | no |
| `q` | query | `string` or `null` | no |
| `subagents` | query | `boolean` | no |
| `limit` | query | `integer` | no |
| `offset` | query | `integer` | no |

**Answers** 200: [RunHistory](#runhistory)

### `GET /api/runs/live`

Live Runs

**Answers** 200: [LiveView](#liveview)

### `POST /api/runs/resume`

Resume Runs

**Answers** 200: [Resumed](#resumed)

### `GET /api/runs/stats`

Run Stats

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `days` | query | `integer` | no |

**Answers** 200: [RunStats](#runstats)

### `POST /api/runs/stop-all`

Stop All Runs

**Answers** 200: [StoppedAll](#stoppedall)

### `GET /api/runs/{run_id}`

Get Run

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `run_id` | path | `string` | yes |

**Answers** 200: [RunDetail](#rundetail)

### `POST /api/runs/{run_id}/cancel`

Cancel a run: a live one has its model call or tool interrupted; one
parked on an approval has the approval denied, and closes as cancelled
without running the parked call.

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `run_id` | path | `string` | yes |

**Answers** 200: [RunCancelled](#runcancelled)

### `GET /api/runs/{run_id}/events`

Get Run Timeline

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `run_id` | path | `string` | yes |

**Answers** 200: [RunTimeline](#runtimeline)

## settings

### `GET /api/models/chatgpt`

Chatgpt Plan Status

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `refresh` | query | `boolean` | no |

**Answers** 200: [ChatGPTPlan](#chatgptplan)

### `DELETE /api/models/chatgpt`

Chatgpt Disconnect

**Answers** 200: [ChatGPTDisconnected](#chatgptdisconnected)

### `POST /api/models/chatgpt/connect`

Chatgpt Connect

**Takes** (application/json): [ChatGPTConnectRequest](#chatgptconnectrequest)

**Answers** 200: [ChatGPTConnect](#chatgptconnect)

### `GET /api/models/claude-code`

Claude Code Status

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `refresh` | query | `boolean` | no |

**Answers** 200: [ClaudeCodeStatus](#claudecodestatus)

### `DELETE /api/models/claude-code`

Claude Code Disconnect

**Answers** 200: [ClaudeCodeDisconnected](#claudecodedisconnected)

### `POST /api/models/claude-code/login`

Claude Code Login

**Answers** 200: [ClaudeCodeLogin](#claudecodelogin)

### `GET /api/models/gemini-plan`

Gemini Plan Status

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `refresh` | query | `boolean` | no |

**Answers** 200: [GeminiPlanStatus](#geminiplanstatus)

### `DELETE /api/models/gemini-plan`

Gemini Plan Disconnect

**Answers** 200: [GeminiPlanDisconnected](#geminiplandisconnected)

### `POST /api/models/gemini-plan/login`

Gemini Plan Login

**Answers** 200: [GeminiPlanLogin](#geminiplanlogin)

### `GET /api/models/vibe`

Vibe Status

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `refresh` | query | `boolean` | no |

**Answers** 200: [VibeStatus](#vibestatus)

### `DELETE /api/models/vibe`

Vibe Disconnect

**Answers** 200: [VibeDisconnected](#vibedisconnected)

### `POST /api/models/vibe/login`

Vibe Login

**Answers** 200: [VibeLogin](#vibelogin)

### `GET /api/settings`

Get Settings

**Answers** 200: [SettingsView](#settingsview)

### `PUT /api/settings`

Update Settings

**Takes** (application/json): [SettingsUpdate](#settingsupdate)

**Answers** 200: [SettingsView](#settingsview)

### `POST /api/settings/onboarding`

Finish Onboarding

**Answers** 200: [SettingsView](#settingsview)

### `GET /api/settings/prices`

Get Price Catalog

**Answers** 200: [PriceCatalog](#pricecatalog)

### `POST /api/settings/prices/refresh`

Download LiteLLM's prices now; the copy on disk changes only if the new one is right.

**Answers** 200: [PriceCatalog](#pricecatalog)

### `GET /api/settings/provider-limits`

List Provider Limits

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `refresh` | query | `boolean` | no |

**Answers** 200: [ProviderLimits](#providerlimits)

### `GET /api/settings/provider-models/{provider}`

List Provider Models

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `provider` | path | `openai` | `openrouter` | `local` | `groq` | `anthropic` | `google` | `chatgpt` | `claude_code` | `mistral` | `vibe` | `gemini_plan` | yes |

**Answers** 200: [ProviderModels](#providermodels)

## skills

### `GET /api/skill-hub`

Browse

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `repo` | query | `string` | no |

**Answers** 200: [HubSource](#hubsource)

### `GET /api/skill-hub/install`

Install State

**Answers** 200: [InstallJob](#installjob)

### `POST /api/skill-hub/install`

Install

**Takes** (application/json): [InstallRequest](#installrequest)

**Answers** 200: [InstallJob](#installjob)

### `DELETE /api/skill-hub/install`

Cancel Install

**Answers** 200: [InstallJob](#installjob)

### `GET /api/skill-hub/plugin`

Plugin

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `repo` | query | `string` | yes |
| `name` | query | `string` | yes |

**Answers** 200: [HubPluginDetail](#hubplugindetail)

### `DELETE /api/skill-hub/plugin`

Uninstall

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `repo` | query | `string` | yes |
| `name` | query | `string` | yes |

**Answers** 200: [Uninstalled](#uninstalled)

### `GET /api/skills`

List Skills

**Answers** 200: [ImportedSkills](#importedskills)

### `POST /api/skills/import`

Import Skill

**Takes** (application/json): [SkillImport](#skillimport)

**Answers** 200: [SkillImported](#skillimported)

### `GET /api/skills/{skill_id}`

Get Skill

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `skill_id` | path | `string` | yes |

**Answers** 200: [ImportedSkillDetail](#importedskilldetail)

### `PUT /api/skills/{skill_id}`

Update Skill

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `skill_id` | path | `string` | yes |

**Takes** (application/json): [SkillUpdate](#skillupdate)

**Answers** 200: [ImportedSkill](#importedskill)

### `DELETE /api/skills/{skill_id}`

Remove Skill

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `skill_id` | path | `string` | yes |

**Answers** 200: [SkillRemoved](#skillremoved)

## system

### `GET /api/system`

System Status

**Answers** 200: [SystemView](#systemview)

### `POST /api/system/access-key/rotate`

The new key is in this answer only: it is not stored anywhere the API
can show it again.

**Takes** (application/json): [RotateRequest](#rotaterequest)

**Answers** 200: [RotatedKey](#rotatedkey)

### `POST /api/system/backup`

Make Backup

**Takes** (application/json): [BackupRequest](#backuprequest)

**Answers** 200: `any`

### `POST /api/system/backup/restore`

Restore

**Takes** (multipart/form-data): [Body_restore_api_system_backup_restore_post](#body_restore_api_system_backup_restore_post)

**Answers** 200: [BackupRestored](#backuprestored)

### `GET /api/system/evals`

Eval Status

**Answers** 200: [EvalState](#evalstate)

### `POST /api/system/evals`

Start Evals

**Answers** 202: [EvalState](#evalstate)

### `GET /api/system/events`

Search Events

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `q` | query | `string` or `null` | no |
| `event_type` | query | `string` or `null` | no |
| `run_id` | query | `string` or `null` | no |
| `since` | query | `string` or `null` | no |
| `until` | query | `string` or `null` | no |
| `limit` | query | `integer` | no |

**Answers** 200: [RecorderResult](#recorderresult)

### `GET /api/system/events/export`

Export Events

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `q` | query | `string` or `null` | no |
| `event_type` | query | `string` or `null` | no |
| `run_id` | query | `string` or `null` | no |
| `since` | query | `string` or `null` | no |
| `until` | query | `string` or `null` | no |

**Answers** 200: `any`

### `GET /api/system/logs`

Backend Logs

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `level` | query | `string` or `null` | no |
| `limit` | query | `integer` | no |

**Answers** 200: [Logs](#logs)

### `GET /api/system/timings`

How long the last commands took, by class (instant, simple, with tools,
agentic): medians and 95th percentiles against each class's promise (Z1,
ADR-048). Kept in memory since the backend started.

**Answers** 200: [TimingsView](#timingsview)

### `POST /api/system/timings/voice`

The Nucleo's measure of one spoken command (Z6, ADR-066): from the end
of the sentence to the first word read back. Kept with the timings.

**Takes** (application/json): [VoiceSample](#voicesample)

**Answers** 200: [VoiceKept](#voicekept)

### `POST /api/system/updates/check`

The latest published version. In the desktop app, a newer one also
opens the app's own update dialog, the one shown at start (shell.py).

**Answers** 200: [UpdateCheck](#updatecheck)

## tools

### `GET /api/tools`

List Tools

**Answers** 200: [ToolsView](#toolsview)

### `GET /api/tools/installed-apps`

List Installed Apps

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `fresh` | query | `boolean` | no |

**Answers** 200: [InstalledApps](#installedapps)

### `DELETE /api/tools/mcp/oauth`

Mcp Sign Out

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `url` | query | `string` | yes |

**Answers** 200: [McpSignedOut](#mcpsignedout)

### `GET /api/tools/mcp/oauth/callback`

Mcp Sign In Callback

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `state` | query | `string` | no |
| `code` | query | `string` | no |
| `error` | query | `string` | no |
| `iss` | query | `string` | no |

**Answers** 200: `any`

### `POST /api/tools/mcp/oauth/connect`

Mcp Sign In

**Takes** (application/json): [McpSignInRequest](#mcpsigninrequest)

**Answers** 200: [McpSignIn](#mcpsignin)

### `POST /api/tools/mcp/refresh`

Refresh Mcp

**Answers** 200: [McpRefreshed](#mcprefreshed)

### `GET /api/tools/mcp/services`

List Services

**Answers** 200: [McpServices](#mcpservices)

### `DELETE /api/tools/mcp/services`

Disconnect Service

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `url` | query | `string` | yes |

**Answers** 200: [McpDisconnected](#mcpdisconnected)

### `POST /api/tools/mcp/services/cancel`

Cancel Service

**Takes** (application/json): [McpServiceRequest](#mcpservicerequest)

**Answers** 200: [McpCancelled](#mcpcancelled)

### `POST /api/tools/mcp/services/connect`

Connect Service

**Takes** (application/json): [McpConnectRequest](#mcpconnectrequest)

**Answers** 200: [McpConnect](#mcpconnect)

### `PUT /api/tools/mcp/services/google-client`

Set Google Client

**Takes** (application/json): [McpGoogleClientRequest](#mcpgoogleclientrequest)

**Answers** 200: [McpGoogleClient](#mcpgoogleclient)

### `DELETE /api/tools/mcp/services/google-client`

Forget Google Client

**Answers** 200: [McpGoogleClient](#mcpgoogleclient)

### `GET /api/tools/trash`

List Trash

**Answers** 200: [Trash](#trash)

### `DELETE /api/tools/trash`

Empty Trash

**Answers** 200: [TrashEmptied](#trashemptied)

### `DELETE /api/tools/trash/{item_id}`

Remove Trash Item

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `item_id` | path | `string` | yes |

**Answers** 200: [TrashRemoved](#trashremoved)

### `POST /api/tools/trash/{item_id}/restore`

Restore Trash Item

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `item_id` | path | `string` | yes |

**Answers** 200: [Restored](#restored)

## voice

### `GET /api/voice`

Voice Status

**Answers** 200: [VoiceStatus](#voicestatus)

### `GET /api/voice/elevenlabs/voices`

List Elevenlabs Voices

**Answers** 200: [CloudVoices](#cloudvoices)

### `GET /api/voice/piper/install`

Download State

**Answers** 200: [PiperDownload](#piperdownload)

### `POST /api/voice/piper/install`

Download

**Takes** (application/json): [DownloadRequest](#downloadrequest)

**Answers** 200: [PiperDownload](#piperdownload)

### `DELETE /api/voice/piper/install`

Cancel Download

**Answers** 200: [PiperDownload](#piperdownload)

### `GET /api/voice/piper/voices`

List Voices

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `refresh` | query | `boolean` | no |

**Answers** 200: [PiperCatalog](#pipercatalog)

### `DELETE /api/voice/piper/voices/{name}`

Remove Voice

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `name` | path | `string` | yes |

**Answers** 200: [RemovedVoice](#removedvoice)

### `POST /api/voice/speak`

Speak Text

**Takes** (application/json): [SpeakRequest](#speakrequest)

**Answers** 200: [SpokenPiece](#spokenpiece)

### `GET /api/voice/wake/{model}`

Wake Model

| Parameter | In | Type | Required |
| --- | --- | --- | --- |
| `model` | path | `string` | yes |

**Answers** 200: `any`

## Schemas

### AccessDevice

| Field | Type | Required |
| --- | --- | --- |
| `created_at` | `string` | yes |
| `id` | `string` | yes |
| `last_used_at` | `string` or `null` | yes |
| `name` | `string` | yes |

### AccessKeyStatus

| Field | Type | Required |
| --- | --- | --- |
| `can_rotate` | `boolean` | yes |

### AppStatus

| Field | Type | Required |
| --- | --- | --- |
| `desktop` | `boolean` | yes |
| `pid` | `integer` | yes |
| `python` | `string` | yes |
| `started_at` | `string` | yes |
| `uptime_seconds` | `number` | yes |
| `version` | `string` or `null` | yes |

### ApprovalDecision

Body of a decision request.

| Field | Type | Required |
| --- | --- | --- |
| `decision` | `allow` | `deny` | `ALLOW` | `DENY` | yes |

### ApprovalRequest

| Field | Type | Required |
| --- | --- | --- |
| `arguments_hash` | `string` | yes |
| `decided_at` | `string` or `null` | yes |
| `decided_by` | `string` or `null` | yes |
| `decision` | `string` or `null` | yes |
| `expires_at` | `string` | yes |
| `id` | `string` | yes |
| `requested_at` | `string` | yes |
| `requested_by` | `string` | yes |
| `requires_screen` | `boolean` | no |
| `risk` | `string` | yes |
| `run_id` | `string` or `null` | yes |
| `session_id` | `string` | yes |
| `tool` | `string` | yes |
| `workspace_id` | `string` | yes |

### AuditChain

| Field | Type | Required |
| --- | --- | --- |
| `broken_at_seq` | `integer` or `null` | yes |
| `checked` | `integer` | yes |
| `reason` | `string` or `null` | yes |
| `signed_through` | `integer` or `null` | no |
| `valid` | `boolean` | yes |

### AuditEntry

One tool call the Tool Gateway recorded.

| Field | Type | Required |
| --- | --- | --- |
| `decision` | `string` or `null` | yes |
| `duration` | `string` or `null` | yes |
| `error` | `string` or `null` | yes |
| `id` | `string` | yes |
| `principal_id` | `string` | yes |
| `result_preview` | `string` or `null` | yes |
| `risk` | `string` | yes |
| `run_id` | `string` or `null` | yes |
| `session_id` | `string` | yes |
| `success` | `boolean` | yes |
| `timestamp` | `string` or `null` | yes |
| `tool_call_id` | `string` or `null` | yes |
| `tool_name` | `string` | yes |

### AuditRow

| Field | Type | Required |
| --- | --- | --- |
| `decision` | `string` or `null` | yes |
| `duration` | `string` or `null` | yes |
| `error` | `string` or `null` | yes |
| `id` | `string` | yes |
| `principal_id` | `string` | yes |
| `result_preview` | `string` or `null` | yes |
| `risk` | `string` | yes |
| `run_id` | `string` or `null` | yes |
| `session_id` | `string` | yes |
| `success` | `boolean` | yes |
| `timestamp` | `string` or `null` | yes |
| `tool_call_id` | `string` or `null` | yes |
| `tool_name` | `string` | yes |
| `untrusted_output` | `boolean` or `null` | yes |

### AuditView

| Field | Type | Required |
| --- | --- | --- |
| `chain` | [AuditChain](#auditchain) | yes |
| `entries` | list of [AuditRow](#auditrow) | yes |

### AuthCheck

The session cookie is valid: who it belongs to.

| Field | Type | Required |
| --- | --- | --- |
| `role` | `system` | `admin` | `member` | `user` | yes |
| `status` | `string` | yes |
| `workspace_id` | `string` | yes |

### AuthOk

Logged in or out; the session itself is only in the cookie.

| Field | Type | Required |
| --- | --- | --- |
| `status` | `string` | yes |

### BackupRequest

| Field | Type | Required |
| --- | --- | --- |
| `passphrase` | `string` | yes |

### BackupRestored

| Field | Type | Required |
| --- | --- | --- |
| `rows` | `integer` | yes |
| `tables` | map of `integer` | yes |

### Body_process_orchestration_text_api_orchestrator_ask_post

| Field | Type | Required |
| --- | --- | --- |
| `attachments` | list of `string` or `null` | no |
| `command_id` | `string` | no |
| `conversation` | `string` | no |
| `delivery` | `string` | no |
| `document_paths` | list of `string` or `null` | no |
| `file_paths` | list of `string` or `null` | no |
| `image` | `string` or `null` | no |
| `mode` | `string` | no |
| `model` | `string` | no |
| `output` | `string` | no |
| `role` | `string` | no |
| `text` | `string` | yes |
| `ui_context` | `string` | no |

### Body_process_orchestration_voice_api_orchestrator_listen_post

| Field | Type | Required |
| --- | --- | --- |
| `command_id` | `string` | no |
| `conversation` | `string` | no |
| `delivery` | `string` | no |
| `file` | `string` | yes |
| `mode` | `string` | no |
| `model` | `string` | no |
| `ui_context` | `string` | no |

### Body_restore_api_system_backup_restore_post

| Field | Type | Required |
| --- | --- | --- |
| `confirm` | `boolean` | no |
| `file` | `string` | yes |
| `passphrase` | `string` | yes |

### Body_upload_document_api_documents_upload_post

| Field | Type | Required |
| --- | --- | --- |
| `file` | `string` | yes |
| `replace` | `boolean` | no |

### Boundaries

| Field | Type | Required |
| --- | --- | --- |
| `api_hosts` | list of `string` | yes |
| `directories` | list of [Directory](#directory) | yes |
| `mcp_servers` | list of `string` | yes |

### Broker

The MQTT broker; its password only as set or not.

| Field | Type | Required |
| --- | --- | --- |
| `error` | `string` or `null` | yes |
| `password_set` | `boolean` | yes |
| `url` | `string` | yes |
| `username` | `string` | yes |

### BrokerCheck

| Field | Type | Required |
| --- | --- | --- |
| `error` | `string` or `null` | yes |
| `ok` | `boolean` | yes |

### BrowseEntry

| Field | Type | Required |
| --- | --- | --- |
| `name` | `string` | yes |
| `path` | `string` | yes |
| `size` | `integer` or `null` | yes |

### BrowseView

One folder for the Nucleo's file picker; without `path`, the allowed folders.

| Field | Type | Required |
| --- | --- | --- |
| `files` | list of [BrowseEntry](#browseentry) | yes |
| `folders` | list of [BrowseEntry](#browseentry) | yes |
| `parent` | `string` or `null` | yes |
| `path` | `string` or `null` | yes |
| `truncated` | `boolean` | yes |

### Budget

| Field | Type | Required |
| --- | --- | --- |
| `max_run_cost` | `number` | yes |
| `month_spent` | `number` or `null` | yes |
| `monthly_budget` | `number` | yes |
| `period` | `string` | yes |

### BusStatus

| Field | Type | Required |
| --- | --- | --- |
| `error` | `string` or `null` | yes |
| `kind` | `memory` | `redis` | yes |
| `ok` | `boolean` | yes |

### ChatGPTConnect

| Field | Type | Required |
| --- | --- | --- |
| `url` | `string` | yes |

### ChatGPTConnectRequest

| Field | Type | Required |
| --- | --- | --- |
| `origin` | `string` | no |

### ChatGPTDisconnected

| Field | Type | Required |
| --- | --- | --- |
| `disconnected` | `boolean` | yes |
| `revoked` | `boolean` | yes |

### ChatGPTLimit

| Field | Type | Required |
| --- | --- | --- |
| `at` | `number` | yes |
| `code` | `string` | yes |
| `kind` | `string` | yes |

### ChatGPTPlan

| Field | Type | Required |
| --- | --- | --- |
| `connected` | `boolean` | yes |
| `email` | `string` or `null` | yes |
| `limit` | [ChatGPTLimit](#chatgptlimit) or `null` | yes |
| `plan_usage` | `boolean` | yes |
| `storage` | `string` | yes |
| `usage_page` | `string` | yes |
| `windows` | list of [ChatGPTUsageWindow](#chatgptusagewindow) | yes |
| `windows_at` | `number` or `null` | yes |

### ChatGPTUsageWindow

| Field | Type | Required |
| --- | --- | --- |
| `name` | `string` | yes |
| `resets_in_seconds` | `integer` or `null` | yes |
| `used_percent` | `number` or `null` | yes |
| `window_minutes` | `integer` or `null` | yes |

### ClassTimings

| Field | Type | Required |
| --- | --- | --- |
| `count` | `integer` | yes |
| `failed` | `integer` | yes |
| `phases_median` | [PhaseMedians](#phasemedians) | yes |
| `target` | [Promise](#promise) | yes |
| `total_median` | `number` or `null` | yes |
| `total_p95` | `number` or `null` | yes |
| `visible_median` | `number` or `null` | yes |
| `visible_p95` | `number` or `null` | yes |
| `within` | `boolean` or `null` | yes |
| `word_median` | `number` or `null` | yes |

### ClassesTimings

| Field | Type | Required |
| --- | --- | --- |
| `agentic` | [ClassTimings](#classtimings) | yes |
| `instant` | [ClassTimings](#classtimings) | yes |
| `simple` | [ClassTimings](#classtimings) | yes |
| `tools` | [ClassTimings](#classtimings) | yes |

### ClaudeCodeCheck

| Field | Type | Required |
| --- | --- | --- |
| `auth_method` | `string` or `null` | yes |
| `error` | `string` or `null` | yes |
| `installed` | `boolean` | yes |
| `plan` | `boolean` | yes |
| `signed_in` | `boolean` | yes |
| `version` | `string` or `null` | yes |

### ClaudeCodeDisconnected

| Field | Type | Required |
| --- | --- | --- |
| `disconnected` | `boolean` | yes |

### ClaudeCodeLimit

| Field | Type | Required |
| --- | --- | --- |
| `at` | `number` | yes |
| `code` | `string` | yes |
| `kind` | `string` | yes |

### ClaudeCodeLogin

| Field | Type | Required |
| --- | --- | --- |
| `command` | `string` | yes |
| `opened` | `boolean` | yes |

### ClaudeCodeStatus

| Field | Type | Required |
| --- | --- | --- |
| `check` | [ClaudeCodeCheck](#claudecodecheck) | yes |
| `disconnected` | `boolean` | yes |
| `install_page` | `string` | yes |
| `limit` | [ClaudeCodeLimit](#claudecodelimit) or `null` | yes |
| `login_command` | `string` | yes |
| `usage_page` | `string` | yes |
| `windows` | list of [ClaudeCodeWindow](#claudecodewindow) | yes |
| `windows_at` | `number` or `null` | yes |

### ClaudeCodeWindow

| Field | Type | Required |
| --- | --- | --- |
| `name` | `string` | yes |
| `resets_in_seconds` | `integer` or `null` | yes |
| `status` | `string` | yes |
| `used_percent` | `number` or `null` | yes |
| `window_minutes` | `integer` or `null` | yes |

### ClientLogin

| Field | Type | Required |
| --- | --- | --- |
| `key` | `string` | yes |

### CloudVoice

| Field | Type | Required |
| --- | --- | --- |
| `id` | `string` | yes |
| `labels` | `string` | yes |
| `name` | `string` | yes |

### CloudVoices

| Field | Type | Required |
| --- | --- | --- |
| `voices` | list of [CloudVoice](#cloudvoice) | yes |

### Command

| Field | Type | Required |
| --- | --- | --- |
| `action` | `on` | `off` | `lock` | `unlock` | yes |
| `brightness` | `integer` or `null` | no |
| `confirm` | `boolean` | no |

### CommandReply

| Field | Type | Required |
| --- | --- | --- |
| `agent_proposal` | `string` or `null` | no |
| `audio_base64` | `string` | yes |
| `audio_mime` | `string` or `null` | no |
| `awaiting_approval` | `boolean` or `null` | no |
| `decision` | `allow` | `deny` or `null` | no |
| `full_in_run` | `boolean` or `null` | no |
| `heard` | `string` or `null` | no |
| `instant` | [InstantReply](#instantreply) or `null` | no |
| `run_id` | `string` or `null` | no |
| `speak` | `string` or `null` | no |
| `spoken_live` | `boolean` or `null` | no |
| `stopped` | `string` or `null` | no |
| `transcription` | `string` | yes |
| `working` | `boolean` or `null` | no |
| `written` | `boolean` or `null` | no |

### CommandRoute

| Field | Type | Required |
| --- | --- | --- |
| `images` | `boolean` or `null` | yes |
| `model` | `string` | yes |
| `role` | `string` | yes |

### ConfigIssue

| Field | Type | Required |
| --- | --- | --- |
| `code` | `string` | yes |
| `message` | `string` | yes |
| `params` | map of `string` | yes |
| `setting` | `string` or `null` | yes |
| `severity` | `error` | `warning` | `info` | yes |

### ConnectRequest

| Field | Type | Required |
| --- | --- | --- |
| `origin` | `string` | no |

### Conversation

| Field | Type | Required |
| --- | --- | --- |
| `id` | `string` | yes |
| `total` | `integer` | yes |
| `turns` | list of [ConversationTurn](#conversationturn) | yes |

### ConversationList

| Field | Type | Required |
| --- | --- | --- |
| `conversations` | list of [ConversationSummary](#conversationsummary) | yes |
| `total` | `integer` | yes |

### ConversationSummary

| Field | Type | Required |
| --- | --- | --- |
| `id` | `string` | yes |
| `match` | `string` or `null` | yes |
| `started_at` | `string` or `null` | yes |
| `title` | `string` | yes |
| `turns` | `integer` | yes |
| `updated_at` | `string` or `null` | yes |

### ConversationTurn

| Field | Type | Required |
| --- | --- | --- |
| `answer` | `string` | yes |
| `channel` | `voice` | `text` | yes |
| `created_at` | `string` or `null` | yes |
| `full_in_run` | `boolean` | yes |
| `model` | `string` or `null` | no |
| `run_id` | `string` | yes |
| `status` | `string` | yes |
| `task` | `string` | yes |

### ConversationsDeleted

| Field | Type | Required |
| --- | --- | --- |
| `conversations` | `integer` | yes |
| `runs` | `integer` | yes |

### DatabaseStatus

| Field | Type | Required |
| --- | --- | --- |
| `dialect` | `string` | yes |
| `error` | `string` or `null` | yes |
| `head` | `string` | yes |
| `latency_ms` | `number` or `null` | yes |
| `ok` | `boolean` | yes |
| `revision` | `string` or `null` | yes |

### DesktopStatus

| Field | Type | Required |
| --- | --- | --- |
| `desktop` | `boolean` | yes |
| `keyring` | `boolean` | yes |

### DeviceCommand

The last command ÆHub sent to a device.

| Field | Type | Required |
| --- | --- | --- |
| `at` | `string` | yes |
| `brightness` | `integer` or `null` | no |
| `by` | `string` | yes |
| `state` | `on` | `off` | `locked` | `unlocked` | yes |

### DeviceCommanded

| Field | Type | Required |
| --- | --- | --- |
| `audit_id` | `string` or `null` | yes |
| `device` | [HomeDevice](#homedevice) | yes |
| `output` | `any` | yes |

### DeviceEnrollment

| Field | Type | Required |
| --- | --- | --- |
| `confirm` | `boolean` | no |
| `name` | `string` | yes |

### DeviceIn

| Field | Type | Required |
| --- | --- | --- |
| `format` | `string` | no |
| `id` | `string` | yes |
| `name` | `string` or `null` | no |
| `topic` | `string` | yes |
| `type` | `string` | yes |

### DeviceRead

| Field | Type | Required |
| --- | --- | --- |
| `device` | [HomeDevice](#homedevice) | yes |

### DeviceReading

What the device last said; state is None when it was unreadable.

| Field | Type | Required |
| --- | --- | --- |
| `at` | `string` | yes |
| `brightness` | `integer` or `null` | no |
| `state` | `on` | `off` | `locked` | `unlocked` or `null` | yes |

### DeviceRevocation

| Field | Type | Required |
| --- | --- | --- |
| `revoked` | `boolean` | yes |

### DevicesIn

| Field | Type | Required |
| --- | --- | --- |
| `devices` | list of [DeviceIn](#devicein) | yes |

### Directory

| Field | Type | Required |
| --- | --- | --- |
| `exists` | `boolean` | yes |
| `kind` | `working` | `agent` | yes |
| `path` | `string` | yes |

### DocumentFileInfo

| Field | Type | Required |
| --- | --- | --- |
| `chunks` | `integer` or `null` | yes |
| `error` | `string` or `null` | yes |
| `indexed_at` | `string` or `null` | yes |
| `path` | `string` | yes |
| `size` | `integer` | yes |

### DocumentHit

| Field | Type | Required |
| --- | --- | --- |
| `citation` | `string` | yes |
| `content` | `string` | yes |
| `locator` | `string` | yes |
| `path` | `string` | yes |
| `score` | `number` | yes |

### DocumentHits

| Field | Type | Required |
| --- | --- | --- |
| `hits` | list of [DocumentHit](#documenthit) | yes |

### DocumentTotals

| Field | Type | Required |
| --- | --- | --- |
| `chunks` | `integer` | yes |
| `errors` | `integer` | yes |
| `files` | `integer` | yes |

### DocumentsView

| Field | Type | Required |
| --- | --- | --- |
| `files` | list of [DocumentFileInfo](#documentfileinfo) | yes |
| `folders` | list of [Folder](#folder) | yes |
| `max_file_mb` | `number` | yes |
| `ocr` | [OcrState](#ocrstate) | yes |
| `root` | `string` | yes |
| `root_exists` | `boolean` | yes |
| `stale_vectors` | `integer` | yes |
| `suffixes` | list of `string` | yes |
| `totals` | [DocumentTotals](#documenttotals) | yes |

### DownloadRequest

| Field | Type | Required |
| --- | --- | --- |
| `voice` | `string` | yes |

### DownloadedModel

| Field | Type | Required |
| --- | --- | --- |
| `bytes` | `integer` | yes |
| `name` | `string` | yes |

### DownloadedModels

| Field | Type | Required |
| --- | --- | --- |
| `piper` | list of [DownloadedModel](#downloadedmodel) | yes |
| `whisper` | list of [DownloadedModel](#downloadedmodel) | yes |

### DraftList

| Field | Type | Required |
| --- | --- | --- |
| `downloads` | `string` | yes |
| `drafts` | list of [DraftView](#draftview) | yes |
| `folders` | list of `string` | yes |

### DraftView

| Field | Type | Required |
| --- | --- | --- |
| `kind` | `string` | yes |
| `mime` | `string` | yes |
| `modified` | `number` | yes |
| `name` | `string` | yes |
| `size` | `integer` | yes |

### Efficiency

What ADR-087 saved over the period, measured from the runs' own usage.

| Field | Type | Required |
| --- | --- | --- |
| `average_context_fill` | `number` | yes |
| `cache_hit_ratio` | `number` | yes |
| `cache_read_tokens` | `integer` | yes |
| `cache_saved` | `number` | yes |
| `cache_write_tokens` | `integer` | yes |
| `compact_at` | `number` | yes |
| `input_tokens` | `integer` | yes |
| `long_first_try` | `number` | yes |
| `long_runs` | `integer` | yes |
| `peak_context_fill` | `number` | yes |
| `runs_compacted` | `integer` | yes |
| `runs_measured` | `integer` | yes |
| `short_first_try` | `number` | yes |
| `short_runs` | `integer` | yes |
| `terse_style` | `boolean` | yes |

### EnrolledDevice

| Field | Type | Required |
| --- | --- | --- |
| `device` | [AccessDevice](#accessdevice) | yes |
| `key` | `string` | yes |

### EvalCase

| Field | Type | Required |
| --- | --- | --- |
| `category` | `string` | yes |
| `cost` | `number` | yes |
| `critical` | `boolean` | yes |
| `failures` | list of `string` | yes |
| `id` | `string` | yes |
| `passed` | `boolean` | yes |
| `status` | `string` | yes |

### EvalState

| Field | Type | Required |
| --- | --- | --- |
| `baseline` | `boolean` | yes |
| `cases` | list of [EvalCase](#evalcase) | yes |
| `error` | `string` or `null` | yes |
| `finished_at` | `string` or `null` | yes |
| `gate` | `boolean` | yes |
| `metrics` | map of `number` | yes |
| `problems` | list of `string` | yes |
| `started_at` | `string` or `null` | yes |
| `started_by` | `string` or `null` | yes |
| `status` | `idle` | `running` | `passed` | `failed` | `error` | yes |

### FailedFile

| Field | Type | Required |
| --- | --- | --- |
| `error` | `string` | yes |
| `path` | `string` | yes |

### FailedToolCalls

| Field | Type | Required |
| --- | --- | --- |
| `by_tool` | map of `integer` | yes |
| `total` | `integer` | yes |

### Folder

| Field | Type | Required |
| --- | --- | --- |
| `exists` | `boolean` | yes |
| `path` | `string` | yes |

### GeminiPlanCheck

| Field | Type | Required |
| --- | --- | --- |
| `error` | `string` or `null` | yes |
| `installed` | `boolean` | yes |
| `signed_in` | `boolean` or `null` | yes |
| `version` | `string` or `null` | yes |

### GeminiPlanDisconnected

| Field | Type | Required |
| --- | --- | --- |
| `disconnected` | `boolean` | yes |

### GeminiPlanLimit

| Field | Type | Required |
| --- | --- | --- |
| `at` | `number` | yes |
| `code` | `string` | yes |
| `kind` | `string` | yes |

### GeminiPlanLogin

| Field | Type | Required |
| --- | --- | --- |
| `command` | `string` | yes |
| `opened` | `boolean` | yes |

### GeminiPlanStatus

| Field | Type | Required |
| --- | --- | --- |
| `check` | [GeminiPlanCheck](#geminiplancheck) | yes |
| `disconnected` | `boolean` | yes |
| `install_page` | `string` | yes |
| `limit` | [GeminiPlanLimit](#geminiplanlimit) or `null` | yes |
| `login_command` | `string` | yes |
| `usage_page` | `string` | yes |
| `windows` | list of [GeminiPlanWindow](#geminiplanwindow) | yes |
| `windows_at` | `number` or `null` | yes |

### GeminiPlanWindow

| Field | Type | Required |
| --- | --- | --- |
| `name` | `string` | yes |
| `resets_in_seconds` | `number` or `null` | yes |
| `used_percent` | `number` | yes |
| `window_minutes` | `integer` or `null` | yes |

### GoogleDisconnected

| Field | Type | Required |
| --- | --- | --- |
| `disconnected` | `boolean` | yes |
| `remove_secret` | `string` or `null` | yes |

### GoogleSignIn

| Field | Type | Required |
| --- | --- | --- |
| `url` | `string` | yes |

### GoogleStatus

| Field | Type | Required |
| --- | --- | --- |
| `account` | `string` or `null` | yes |
| `client_configured` | `boolean` | yes |
| `connected` | `boolean` | yes |
| `problem` | `string` or `null` | yes |
| `redirect_uri` | `string` | yes |
| `scopes` | list of `string` | yes |
| `token_source` | `keyring` | `environment` | `memory` or `null` | yes |
| `token_to_save` | `string` or `null` | yes |

### HTTPValidationError

| Field | Type | Required |
| --- | --- | --- |
| `detail` | list of [ValidationError](#validationerror) | no |

### Health

| Field | Type | Required |
| --- | --- | --- |
| `status` | `string` | yes |

### HistoryRun

| Field | Type | Required |
| --- | --- | --- |
| `chosen_role` | `string` or `null` | yes |
| `created_at` | `string` or `null` | yes |
| `error` | `string` or `null` | yes |
| `parent_run_id` | `string` or `null` | yes |
| `role` | `string` | yes |
| `run_id` | `string` | yes |
| `session_id` | `string` | yes |
| `status` | `string` | yes |
| `task` | `string` or `null` | yes |
| `updated_at` | `string` or `null` | yes |
| `usage` | [RunUsage](#runusage) | yes |

### HomeDevice

| Field | Type | Required |
| --- | --- | --- |
| `command` | [DeviceCommand](#devicecommand) or `null` | no |
| `format` | `zigbee2mqtt` | `tasmota` | yes |
| `id` | `string` | yes |
| `name` | `string` | yes |
| `reading` | [DeviceReading](#devicereading) or `null` | no |
| `source` | `file` | `app` | yes |
| `topic` | `string` | yes |
| `type` | `light` | `lock` | yes |

### HomeLimits

| Field | Type | Required |
| --- | --- | --- |
| `formats` | list of `zigbee2mqtt` | `tasmota` | yes |
| `max_devices` | `integer` | yes |
| `types` | list of `light` | `lock` | yes |

### HomeToolStatus

| Field | Type | Required |
| --- | --- | --- |
| `disabled` | `boolean` | yes |
| `registered` | `boolean` | yes |

### HomeView

| Field | Type | Required |
| --- | --- | --- |
| `broker` | [Broker](#broker) | yes |
| `desktop` | `boolean` | yes |
| `devices` | list of [HomeDevice](#homedevice) | yes |
| `errors` | map of `string` | yes |
| `file` | `string` or `null` | yes |
| `limits` | [HomeLimits](#homelimits) | yes |
| `tools` | map of [HomeToolStatus](#hometoolstatus) | yes |

### HubFailedFile

| Field | Type | Required |
| --- | --- | --- |
| `path` | `string` | yes |
| `reason` | `string` | yes |

### HubPlugin

| Field | Type | Required |
| --- | --- | --- |
| `available` | `boolean` | yes |
| `category` | `string` or `null` | yes |
| `description` | `string` | yes |
| `installed` | `integer` | yes |
| `listed_skills` | `integer` or `null` | yes |
| `name` | `string` | yes |
| `origin` | `string` or `null` | yes |

### HubPluginDetail

| Field | Type | Required |
| --- | --- | --- |
| `available` | `boolean` | yes |
| `category` | `string` or `null` | yes |
| `description` | `string` | yes |
| `installed` | `integer` | yes |
| `left_out` | [LeftOut](#leftout) | yes |
| `listed_skills` | `integer` or `null` | yes |
| `name` | `string` | yes |
| `origin` | `string` or `null` | yes |
| `skills` | list of [HubSkill](#hubskill) | yes |
| `truncated` | `boolean` | yes |

### HubSkill

| Field | Type | Required |
| --- | --- | --- |
| `chars` | `integer` or `null` | yes |
| `description` | `string` or `null` | yes |
| `error` | `string` or `null` | yes |
| `folder` | `string` | yes |
| `installed` | `boolean` | yes |
| `name` | `string` or `null` | yes |
| `path` | `string` | yes |
| `warnings` | list of `string` | yes |

### HubSource

| Field | Type | Required |
| --- | --- | --- |
| `description` | `string` or `null` | yes |
| `marketplace` | `boolean` | yes |
| `plugins` | list of [HubPlugin](#hubplugin) | yes |
| `repo` | `string` | yes |
| `sources` | list of `string` | yes |
| `title` | `string` | yes |

### ImportedSkill

An imported SKILL.md skill, without its text.

| Field | Type | Required |
| --- | --- | --- |
| `chars` | `integer` | yes |
| `created_at` | `string` or `null` | yes |
| `description` | `string` | yes |
| `enabled` | `boolean` | yes |
| `id` | `string` | yes |
| `name` | `string` | yes |
| `sha256` | `string` | yes |
| `source` | `string` | yes |
| `updated_at` | `string` or `null` | yes |
| `warnings` | list of `download_and_run` | `encoded_payload` | `instruction_override` | `secrets` | `bundled_files` | `external_links` | yes |

### ImportedSkillDetail

| Field | Type | Required |
| --- | --- | --- |
| `chars` | `integer` | yes |
| `content` | `string` | yes |
| `created_at` | `string` or `null` | yes |
| `description` | `string` | yes |
| `enabled` | `boolean` | yes |
| `id` | `string` | yes |
| `name` | `string` | yes |
| `sha256` | `string` | yes |
| `source` | `string` | yes |
| `updated_at` | `string` or `null` | yes |
| `warnings` | list of `download_and_run` | `encoded_payload` | `instruction_override` | `secrets` | `bundled_files` | `external_links` | yes |

### ImportedSkills

| Field | Type | Required |
| --- | --- | --- |
| `max_chars` | `integer` | yes |
| `skills` | list of [ImportedSkill](#importedskill) | yes |

### IndexProgress

The background indexing of the caller's workspace (ADR-069).

| Field | Type | Required |
| --- | --- | --- |
| `current` | `string` or `null` | yes |
| `done` | `integer` | yes |
| `error` | `string` or `null` | yes |
| `finished_at` | `string` or `null` | yes |
| `report` | [SyncReport](#syncreport) or `null` | yes |
| `started_at` | `string` or `null` | yes |
| `state` | `idle` | `running` | `done` | `failed` | `cancelled` | yes |
| `total` | `integer` | yes |

### InstallJob

| Field | Type | Required |
| --- | --- | --- |
| `bytes` | `integer` | no |
| `current` | `string` or `null` | no |
| `done` | `integer` | no |
| `error` | `string` or `null` | no |
| `failed` | list of [HubFailedFile](#hubfailedfile) | no |
| `finished_at` | `number` or `null` | no |
| `id` | `string` or `null` | no |
| `imported` | list of `string` | no |
| `plugin` | `string` or `null` | no |
| `repo` | `string` or `null` | no |
| `started_at` | `number` or `null` | no |
| `state` | `idle` | `running` | `done` | `partial` | `failed` | `cancelled` | yes |
| `total` | `integer` | no |
| `unchanged` | list of `string` | no |

### InstallRequest

| Field | Type | Required |
| --- | --- | --- |
| `plugin` | `string` | yes |
| `repo` | `string` | yes |

### InstalledAppView

| Field | Type | Required |
| --- | --- | --- |
| `name` | `string` | yes |
| `target` | `string` | yes |

### InstalledApps

| Field | Type | Required |
| --- | --- | --- |
| `apps` | list of [InstalledAppView](#installedappview) | yes |
| `available` | `boolean` | yes |

### InstantReply

The command ran at once, without the engine (ADR-035).

| Field | Type | Required |
| --- | --- | --- |
| `ms` | `integer` | yes |
| `success` | `boolean` | yes |
| `tool` | `string` | yes |

### InterfaceAttachments

| Field | Type | Required |
| --- | --- | --- |
| `max_file_mb` | `number` | yes |
| `max_files` | `integer` | yes |
| `max_total_mb` | `number` | yes |

### InterfaceState

| Field | Type | Required |
| --- | --- | --- |
| `attachments` | [InterfaceAttachments](#interfaceattachments) or `null` | no |
| `busy_messages` | `queue` | `steer` | `parallel` or `null` | no |
| `language` | `en` | `it` | yes |
| `languages` | list of `en` | `it` | yes |
| `voice` | [InterfaceVoice](#interfacevoice) | yes |
| `voice_language_warning` | `boolean` | yes |
| `wake` | [WakeWord](#wakeword) | yes |

### InterfaceVoice

| Field | Type | Required |
| --- | --- | --- |
| `barge_in` | `boolean` | no |
| `enabled` | `boolean` | yes |
| `engine` | `string` | yes |
| `language` | `string` or `null` | yes |
| `name` | `string` | yes |

### LeftOut

What ÆHub does not install: only the SKILL.md text is imported.

| Field | Type | Required |
| --- | --- | --- |
| `agents` | `integer` | yes |
| `bundled_files` | `integer` | yes |
| `commands` | `integer` | yes |
| `hooks` | `boolean` | yes |
| `mcp_servers` | `boolean` | yes |

### LimitBalance

| Field | Type | Required |
| --- | --- | --- |
| `currency` | `string` | yes |
| `limit` | `number` or `null` | yes |
| `remaining` | `number` or `null` | yes |
| `resets` | `string` or `null` | yes |
| `used` | `number` or `null` | yes |
| `used_month` | `number` or `null` | yes |

### LimitWindow

| Field | Type | Required |
| --- | --- | --- |
| `limit` | `number` or `null` | yes |
| `model` | `string` or `null` | no |
| `name` | `string` | yes |
| `remaining` | `number` or `null` | yes |
| `resets_at` | `string` or `null` | yes |
| `resets_in_seconds` | `integer` or `null` | yes |
| `used_percent` | `number` or `null` | yes |
| `window_minutes` | `integer` or `null` | yes |

### LiveRun

| Field | Type | Required |
| --- | --- | --- |
| `cancelling` | `boolean` | yes |
| `estimate` | [PlanEstimate](#planestimate) or `null` | yes |
| `parent_run_id` | `string` or `null` | yes |
| `plan` | list of [PlanStep](#planstep) | yes |
| `principal_id` | `string` | yes |
| `role` | `string` or `null` | yes |
| `run_id` | `string` | yes |
| `session_id` | `string` | yes |
| `started_at` | `string` | yes |
| `status` | `string` or `null` | yes |
| `task` | `string` or `null` | yes |
| `usage` | [RunUsage](#runusage) | yes |

### LiveView

| Field | Type | Required |
| --- | --- | --- |
| `halt_reason` | `string` or `null` | yes |
| `halted` | `boolean` | yes |
| `limits` | [RunLimitsView](#runlimitsview) | yes |
| `runs` | list of [LiveRun](#liverun) | yes |

### LoadedModel

A local model in memory: voice (F9) or the embedder (O1).

| Field | Type | Required |
| --- | --- | --- |
| `config` | list of `string` | yes |
| `idle_seconds` | `number` | yes |
| `kind` | `stt` | `tts` | `embedder` | yes |

### LocalProviderState

| Field | Type | Required |
| --- | --- | --- |
| `base_url` | `string` | yes |
| `key` | `boolean` | yes |
| `needs_key` | `boolean` | yes |

### LogEntry

| Field | Type | Required |
| --- | --- | --- |
| `at` | `string` | yes |
| `level` | `warning` | `error` | `critical` | yes |
| `logger` | `string` | yes |
| `message` | `string` | yes |

### Logs

| Field | Type | Required |
| --- | --- | --- |
| `logs` | list of [LogEntry](#logentry) | yes |

### MachineMemory

| Field | Type | Required |
| --- | --- | --- |
| `available_bytes` | `integer` | yes |
| `total_bytes` | `integer` | yes |

### ManualHeading

| Field | Type | Required |
| --- | --- | --- |
| `level` | `integer` | yes |
| `slug` | `string` | yes |
| `text` | `string` | yes |

### ManualHit

| Field | Type | Required |
| --- | --- | --- |
| `anchor` | `string` | yes |
| `group` | `string` | yes |
| `heading` | `string` | yes |
| `path` | `string` | yes |
| `snippet` | `string` | yes |
| `title` | `string` | yes |

### ManualIndex

| Field | Type | Required |
| --- | --- | --- |
| `available` | `boolean` | yes |
| `groups` | list of `string` | yes |
| `pages` | list of [ManualPageEntry](#manualpageentry) | yes |

### ManualPage

| Field | Type | Required |
| --- | --- | --- |
| `group` | `string` | yes |
| `headings` | list of [ManualHeading](#manualheading) | yes |
| `path` | `string` | yes |
| `text` | `string` | yes |
| `title` | `string` | yes |

### ManualPageEntry

| Field | Type | Required |
| --- | --- | --- |
| `group` | `string` | yes |
| `headings` | list of [ManualHeading](#manualheading) | yes |
| `path` | `string` | yes |
| `title` | `string` | yes |

### ManualSearch

| Field | Type | Required |
| --- | --- | --- |
| `hits` | list of [ManualHit](#manualhit) | yes |
| `query` | `string` | yes |

### McpCancelled

| Field | Type | Required |
| --- | --- | --- |
| `cancelled` | `boolean` | yes |

### McpConnect

| Field | Type | Required |
| --- | --- | --- |
| `sign_in` | `string` or `null` | yes |
| `status` | `off` | `waiting` | `pending` | `login` | `expired` | `connected` | `error` | yes |
| `url` | `string` | yes |

### McpConnectRequest

| Field | Type | Required |
| --- | --- | --- |
| `id` | `string` | no |
| `origin` | `string` | no |
| `url` | `string` | no |

### McpDisconnected

| Field | Type | Required |
| --- | --- | --- |
| `disconnected` | `boolean` | yes |

### McpGoogleClient

| Field | Type | Required |
| --- | --- | --- |
| `google_client` | `stored` | `keys` | `none` | yes |

### McpGoogleClientRequest

| Field | Type | Required |
| --- | --- | --- |
| `client_id` | `string` | yes |
| `client_secret` | `string` | yes |

### McpRefreshed

| Field | Type | Required |
| --- | --- | --- |
| `servers` | list of [McpServerStatus](#mcpserverstatus) | yes |

### McpServerStatus

What the last connection to an allowed MCP server found.

| Field | Type | Required |
| --- | --- | --- |
| `checked_at` | `string` or `null` | yes |
| `error` | `string` or `null` | yes |
| `name` | `string` | yes |
| `protocol` | `string` or `null` | no |
| `signed_in` | `boolean` | yes |
| `state` | `waiting` | `connected` | `login` | `error` | yes |
| `token` | `boolean` | yes |
| `tools` | list of `string` | yes |
| `url` | `string` | yes |

### McpService

| Field | Type | Required |
| --- | --- | --- |
| `client` | `string` | yes |
| `error` | `string` or `null` | yes |
| `expires_at` | `number` or `null` | yes |
| `id` | `string` or `null` | yes |
| `name` | `string` | yes |
| `protocol` | `string` or `null` | yes |
| `renews` | `boolean` | yes |
| `signed_in` | `boolean` | yes |
| `signed_in_at` | `number` or `null` | yes |
| `status` | `off` | `waiting` | `pending` | `login` | `expired` | `connected` | `error` | yes |
| `token` | `boolean` | yes |
| `tools` | `integer` | yes |
| `url` | `string` | yes |

### McpServiceRequest

| Field | Type | Required |
| --- | --- | --- |
| `url` | `string` | yes |

### McpServices

| Field | Type | Required |
| --- | --- | --- |
| `google_client` | `stored` | `keys` | `none` | yes |
| `google_setup` | `string` | yes |
| `redirect_uri` | `string` | yes |
| `services` | list of [McpService](#mcpservice) | yes |
| `storage` | `keyring` | `vault` | `memory` | yes |

### McpSignIn

| Field | Type | Required |
| --- | --- | --- |
| `signed_in` | `boolean` | yes |
| `url` | `string` or `null` | yes |

### McpSignInRequest

| Field | Type | Required |
| --- | --- | --- |
| `origin` | `string` | no |
| `url` | `string` | yes |

### McpSignedOut

| Field | Type | Required |
| --- | --- | --- |
| `signed_out` | `boolean` | yes |

### McpView

| Field | Type | Required |
| --- | --- | --- |
| `risk` | map of `low` | `medium` | `high` | yes |
| `servers` | list of [McpServerStatus](#mcpserverstatus) | yes |

### MemoriesForgotten

| Field | Type | Required |
| --- | --- | --- |
| `deleted` | `integer` | yes |

### Memory

One memory as the MEMORIA page shows it (MemoryHit.to_dict).

| Field | Type | Required |
| --- | --- | --- |
| `content` | `string` | yes |
| `created_at` | `string` or `null` | yes |
| `id` | `string` | yes |
| `kind` | `string` | yes |
| `score` | `number` | yes |
| `session_id` | `string` or `null` | yes |
| `source` | `string` or `null` | yes |
| `trusted` | `boolean` | yes |

### MemoryForgotten

| Field | Type | Required |
| --- | --- | --- |
| `deleted` | `string` | yes |

### MemoryGroup

| Field | Type | Required |
| --- | --- | --- |
| `bytes` | `integer` | yes |
| `processes` | `integer` | yes |

### MemoryGroups

| Field | Type | Required |
| --- | --- | --- |
| `backend` | [MemoryGroup](#memorygroup) | yes |
| `browser` | [MemoryGroup](#memorygroup) | yes |
| `other` | [MemoryGroup](#memorygroup) | yes |
| `postgres` | [MemoryGroup](#memorygroup) | yes |
| `window` | [MemoryGroup](#memorygroup) | yes |

### MemoryIn

| Field | Type | Required |
| --- | --- | --- |
| `content` | `string` | yes |
| `kind` | `fact` | `preference` | `rule` | no |

### MemoryKind

`fact` | `preference` | `rule` | `episode`

### MemoryStatus

| Field | Type | Required |
| --- | --- | --- |
| `by_kind` | map of `integer` | yes |
| `embedder` | `string` or `null` | yes |
| `embedder_kind` | `string` | yes |
| `enabled` | `boolean` | yes |
| `min_similarity` | `number` | yes |
| `stale_vectors` | `integer` | yes |
| `total` | `integer` | yes |
| `untrusted` | `integer` | yes |

### MemoryStored

| Field | Type | Required |
| --- | --- | --- |
| `content` | `string` | yes |
| `kind` | `string` | yes |
| `stored` | `integer` | yes |

### MemoryUpdate

| Field | Type | Required |
| --- | --- | --- |
| `content` | `string` or `null` | no |
| `kind` | [MemoryKind](#memorykind) or `null` | no |
| `trusted` | `boolean` or `null` | no |

### MemoryView

| Field | Type | Required |
| --- | --- | --- |
| `memories` | list of [Memory](#memory) | yes |
| `status` | [MemoryStatus](#memorystatus) | yes |

### ModelPrice

| Field | Type | Required |
| --- | --- | --- |
| `input` | `number` | yes |
| `output` | `number` | yes |

### ModelUsage

What ÆHub asked of one model over the period (roadmap point 7).

| Field | Type | Required |
| --- | --- | --- |
| `calls` | `integer` | yes |
| `cost` | `number` | yes |
| `input_tokens` | `integer` | yes |
| `last_at` | `string` or `null` | yes |
| `model` | `string` | yes |
| `plan` | `boolean` | yes |
| `priced` | `boolean` | yes |
| `provider` | `string` or `null` | yes |
| `total_tokens` | `integer` | yes |

### Notice

| Field | Type | Required |
| --- | --- | --- |
| `approval_id` | `string` or `null` | no |
| `due_at` | `string` | yes |
| `expires_at` | `string` | yes |
| `id` | `string` | yes |
| `kind` | `reminder` | `approval` | yes |
| `text` | `string` | yes |

### NoticeReceipt

| Field | Type | Required |
| --- | --- | --- |
| `accepted` | `boolean` | yes |

### Observation

| Field | Type | Required |
| --- | --- | --- |
| `arguments` | `object` | yes |
| `content` | `string` | yes |
| `modified_file` | `string` or `null` | yes |
| `succeeded` | `boolean` | yes |
| `tool_call_id` | `string` or `null` | yes |
| `tool_name` | `string` or `null` | yes |
| `trusted` | `boolean` | yes |

### OcrState

OCR of scanned PDFs (ADR-071): the setting, and whether Tesseract is installed.

| Field | Type | Required |
| --- | --- | --- |
| `available` | `boolean` | yes |
| `enabled` | `boolean` | yes |

### Onboarding

| Field | Type | Required |
| --- | --- | --- |
| `completed` | `boolean` | yes |
| `completed_at` | `string` or `null` | yes |

### Passage

| Field | Type | Required |
| --- | --- | --- |
| `content` | `string` | yes |
| `locator` | `string` | yes |
| `path` | `string` | yes |

### PendingApproval

| Field | Type | Required |
| --- | --- | --- |
| `arguments` | `object` or `null` | yes |
| `arguments_hash` | `string` | yes |
| `decided_at` | `string` or `null` | yes |
| `decided_by` | `string` or `null` | yes |
| `decision` | `string` or `null` | yes |
| `estimate` | [PlanEstimate](#planestimate) or `null` | no |
| `expires_at` | `string` | yes |
| `id` | `string` | yes |
| `requested_at` | `string` | yes |
| `requested_by` | `string` | yes |
| `requires_screen` | `boolean` | no |
| `risk` | `string` | yes |
| `run_id` | `string` or `null` | yes |
| `session_id` | `string` | yes |
| `tool` | `string` | yes |
| `workspace_id` | `string` | yes |

### PhaseMedians

| Field | Type | Required |
| --- | --- | --- |
| `critic` | `number` or `null` | yes |
| `model` | `number` or `null` | yes |
| `tools` | `number` or `null` | yes |

### PiperCatalog

| Field | Type | Required |
| --- | --- | --- |
| `error` | `string` or `null` | yes |
| `fetched_at` | `number` | yes |
| `languages` | list of [PiperLanguage](#piperlanguage) | yes |
| `offline` | `boolean` | yes |
| `selected` | `string` | yes |
| `voices` | list of [PiperVoice](#pipervoice) | yes |

### PiperDownload

| Field | Type | Required |
| --- | --- | --- |
| `current` | `string` or `null` | no |
| `done` | `integer` | no |
| `error` | `string` or `null` | no |
| `finished_at` | `number` or `null` | no |
| `id` | `string` or `null` | no |
| `started_at` | `number` or `null` | no |
| `state` | `string` | yes |
| `total` | `integer` | no |
| `voice` | `string` or `null` | no |

### PiperLanguage

| Field | Type | Required |
| --- | --- | --- |
| `english` | `string` | yes |
| `family` | `string` | yes |
| `native` | `string` | yes |
| `voices` | `integer` | yes |

### PiperVoice

| Field | Type | Required |
| --- | --- | --- |
| `bytes` | `integer` | yes |
| `country` | `string` | yes |
| `family` | `string` | yes |
| `installed` | `boolean` | yes |
| `key` | `string` | yes |
| `language` | `string` | yes |
| `language_english` | `string` | yes |
| `language_native` | `string` | yes |
| `name` | `string` | yes |
| `quality` | `string` | yes |
| `speakers` | `integer` | yes |

### PlanEstimate

What a long task will cost and take, the part already spent included (Z4).

| Field | Type | Required |
| --- | --- | --- |
| `cost_usd` | `number` | yes |
| `seconds` | `number` | yes |
| `steps` | `integer` | yes |

### PlanStep

One step of a run's plan (N7).

| Field | Type | Required |
| --- | --- | --- |
| `note` | `string` | yes |
| `status` | `pending` | `doing` | `done` | `failed` | `skipped` | yes |
| `text` | `string` | yes |

### PriceCatalog

The providers' prices from LiteLLM (roadmap point 8, ADR-107).

| Field | Type | Required |
| --- | --- | --- |
| `enabled` | `boolean` | yes |
| `models` | `integer` | yes |
| `source_url` | `string` | yes |
| `state` | `string` | yes |
| `updated_at` | `number` or `null` | yes |

### PriceInUse

The price a model is charged at now, USD per 1M tokens (point 8).

| Field | Type | Required |
| --- | --- | --- |
| `input` | `number` or `null` | yes |
| `output` | `number` or `null` | yes |
| `source` | `string` or `null` | yes |

### ProcessMemory

| Field | Type | Required |
| --- | --- | --- |
| `groups` | [MemoryGroups](#memorygroups) | yes |
| `machine` | [MachineMemory](#machinememory) | yes |
| `total_bytes` | `integer` | yes |
| `voice` | list of [LoadedModel](#loadedmodel) | yes |

### Promise

How soon something shows and how long the whole command may take; None: it depends on the task.

| Field | Type | Required |
| --- | --- | --- |
| `total` | `number` or `null` | yes |
| `visible` | `number` or `null` | yes |

### ProviderLimit

What can be known of one provider's limits (ADR-099).

| Field | Type | Required |
| --- | --- | --- |
| `at` | `number` or `null` | yes |
| `balance` | [LimitBalance](#limitbalance) or `null` | yes |
| `kind` | `string` | yes |
| `manage_url` | `string` or `null` | yes |
| `provider` | `string` | yes |
| `reason` | `string` | yes |
| `source` | `string` | yes |
| `state` | `string` | yes |
| `windows` | list of [LimitWindow](#limitwindow) | yes |

### ProviderLimits

| Field | Type | Required |
| --- | --- | --- |
| `providers` | list of [ProviderLimit](#providerlimit) | yes |

### ProviderModel

One model a provider offers, for the role editor (F4).

| Field | Type | Required |
| --- | --- | --- |
| `context` | `integer` or `null` | yes |
| `id` | `string` | yes |
| `images` | `boolean` or `null` | no |
| `name` | `string` | yes |
| `price` | [ModelPrice](#modelprice) or `null` | yes |

### ProviderModels

| Field | Type | Required |
| --- | --- | --- |
| `models` | list of [ProviderModel](#providermodel) | yes |
| `provider` | `string` | yes |

### ProviderState

| Field | Type | Required |
| --- | --- | --- |
| `key` | `boolean` | yes |
| `needs_key` | `boolean` | yes |

### ProviderStates

| Field | Type | Required |
| --- | --- | --- |
| `anthropic` | [ProviderState](#providerstate) | yes |
| `chatgpt` | [ProviderState](#providerstate) | yes |
| `claude_code` | [ProviderState](#providerstate) | yes |
| `gemini_plan` | [ProviderState](#providerstate) | yes |
| `google` | [ProviderState](#providerstate) | yes |
| `groq` | [ProviderState](#providerstate) | yes |
| `local` | [LocalProviderState](#localproviderstate) | yes |
| `mistral` | [ProviderState](#providerstate) | yes |
| `openai` | [ProviderState](#providerstate) | yes |
| `openrouter` | [ProviderState](#providerstate) | yes |
| `vibe` | [ProviderState](#providerstate) | yes |

### PythonWithoutDocker

| Field | Type | Required |
| --- | --- | --- |
| `available` | `boolean` | yes |
| `downloaded` | `boolean` | yes |
| `memory_mb` | `integer` | yes |
| `python` | `string` | yes |

### RecordChange

| Field | Type | Required |
| --- | --- | --- |
| `changed_at` | `integer` | yes |
| `data` | `object` or `null` | yes |
| `id` | `string` | yes |
| `kind` | `category` | `budget` | `plan` | `expense` | `preset` | yes |

### RecordState

| Field | Type | Required |
| --- | --- | --- |
| `changed_at` | `integer` | yes |
| `data` | `object` or `null` | yes |
| `id` | `string` | yes |
| `kind` | `category` | `budget` | `plan` | `expense` | `preset` | yes |

### RecorderResult

| Field | Type | Required |
| --- | --- | --- |
| `events` | list of [TimelineEvent](#timelineevent) | yes |
| `file_bytes` | `integer` | yes |
| `matched` | `integer` | yes |
| `truncated` | `boolean` | yes |

### Reembedded

| Field | Type | Required |
| --- | --- | --- |
| `documents` | `integer` | yes |
| `memories` | `integer` | yes |

### RemovedDraft

| Field | Type | Required |
| --- | --- | --- |
| `removed` | `string` | yes |

### RemovedVoice

| Field | Type | Required |
| --- | --- | --- |
| `removed` | `string` | yes |

### Restored

| Field | Type | Required |
| --- | --- | --- |
| `restored` | `string` | yes |

### Resumed

| Field | Type | Required |
| --- | --- | --- |
| `halted` | `boolean` | yes |

### RoleChain

A role's chain as the engine uses it now; custom when set in AEHUB_MODEL_ROLES.

| Field | Type | Required |
| --- | --- | --- |
| `chain` | list of `string` | yes |
| `custom` | `boolean` | yes |

### RoleChains

| Field | Type | Required |
| --- | --- | --- |
| `architect` | [RoleChain](#rolechain) | yes |
| `critic` | [RoleChain](#rolechain) | yes |
| `fast_worker` | [RoleChain](#rolechain) | yes |
| `research` | [RoleChain](#rolechain) | yes |
| `triage` | [RoleChain](#rolechain) | yes |

### RotateRequest

| Field | Type | Required |
| --- | --- | --- |
| `confirm` | `boolean` | no |

### RotatedKey

The new key, in this answer only.

| Field | Type | Required |
| --- | --- | --- |
| `key` | `string` | yes |
| `sessions_closed` | `integer` | yes |

### RouteRequest

| Field | Type | Required |
| --- | --- | --- |
| `role` | `string` | no |
| `text` | `string` | no |

### RoutedModel

| Field | Type | Required |
| --- | --- | --- |
| `catalog_price` | map of `number` or `null` | no |
| `model` | `string` | yes |
| `price` | [PriceInUse](#priceinuse) or `null` | no |
| `priced` | `boolean` | yes |
| `providers` | list of `string` | yes |
| `roles` | list of `string` | yes |

### RunCancelled

| Field | Type | Required |
| --- | --- | --- |
| `run_id` | `string` | yes |
| `status` | `cancelled` | `cancelling` | yes |

### RunDetail

| Field | Type | Required |
| --- | --- | --- |
| `attempts` | `integer` | yes |
| `audit` | list of [AuditEntry](#auditentry) | yes |
| `created_at` | `string` or `null` | yes |
| `error` | `string` or `null` | yes |
| `errors` | list of `string` | yes |
| `estimate` | [PlanEstimate](#planestimate) or `null` | yes |
| `exposed_tools` | list of `string` or `null` | yes |
| `last_feedback` | `string` or `null` | yes |
| `observations` | list of [Observation](#observation) | yes |
| `parent_run_id` | `string` or `null` | yes |
| `pending_tool_call` | [ToolCall](#toolcall) or `null` | yes |
| `plan` | list of [PlanStep](#planstep) | yes |
| `principal_id` | `string` | yes |
| `queued_tool_calls` | list of [ToolCall](#toolcall) | yes |
| `result` | `any` | yes |
| `role` | `string` | yes |
| `run_id` | `string` | yes |
| `session_id` | `string` | yes |
| `status` | `string` | yes |
| `subagents` | list of [SubagentSummary](#subagentsummary) | yes |
| `task` | `any` | yes |
| `turn` | `integer` or `null` | yes |
| `untrusted_context` | `boolean` | yes |
| `updated_at` | `string` or `null` | yes |
| `usage` | `object` | yes |

### RunHistory

| Field | Type | Required |
| --- | --- | --- |
| `limit` | `integer` | yes |
| `offset` | `integer` | yes |
| `runs` | list of [HistoryRun](#historyrun) | yes |
| `total` | `integer` | yes |

### RunLimitsView

The per-run limits; 0 turns one off.

| Field | Type | Required |
| --- | --- | --- |
| `max_failed_tool_calls` | `integer` | yes |
| `max_files_modified` | `integer` | yes |
| `max_run_cost` | `number` | yes |
| `max_run_seconds` | `number` | yes |
| `max_subagents` | `integer` | yes |
| `monthly_budget` | `number` | yes |

### RunStats

| Field | Type | Required |
| --- | --- | --- |
| `budget` | [Budget](#budget) | yes |
| `cost_by_model` | map of `number` | yes |
| `cost_by_role` | map of `number` | yes |
| `cost_by_session` | map of `number` | yes |
| `cost_estimated` | `boolean` | yes |
| `days` | `integer` | yes |
| `efficiency` | [Efficiency](#efficiency) | yes |
| `failed_tool_calls` | [FailedToolCalls](#failedtoolcalls) | yes |
| `inferences_per_day` | map of map of `integer` | yes |
| `read_at` | `string` | yes |
| `runs` | list of [StatsRun](#statsrun) | yes |
| `usage_by_model` | list of [ModelUsage](#modelusage) | yes |

### RunTimeline

| Field | Type | Required |
| --- | --- | --- |
| `events` | list of [TimelineEvent](#timelineevent) | yes |
| `limits` | [RunLimitsView](#runlimitsview) | yes |
| `run_id` | `string` | yes |
| `truncated` | `boolean` | yes |

### RunUsage

The run totals the per-run limits apply to (F2).

| Field | Type | Required |
| --- | --- | --- |
| `active_seconds` | `number` | yes |
| `cost` | `number` | yes |
| `failed_tool_calls` | `integer` | yes |
| `files_modified` | `integer` | yes |
| `model_calls` | `integer` | yes |
| `subagent_cost` | `number` | yes |
| `subagents` | `integer` | yes |
| `tool_calls` | `integer` | yes |
| `total_tokens` | `integer` | yes |

### SandboxStatus

| Field | Type | Required |
| --- | --- | --- |
| `docker` | `boolean` | yes |
| `image` | `string` | yes |
| `memory_limit` | `string` | yes |
| `network` | `boolean` | yes |
| `python_without_docker` | [PythonWithoutDocker](#pythonwithoutdocker) | yes |
| `state` | `service` | `ready` | `not_running` | `not_installed` | yes |

### SaveRequest

| Field | Type | Required |
| --- | --- | --- |
| `folder` | `string` or `null` | no |

### SavedDraft

| Field | Type | Required |
| --- | --- | --- |
| `path` | `string` | yes |

### SavedSecrets

| Field | Type | Required |
| --- | --- | --- |
| `saved` | list of `string` | yes |

### SecretStatus

A secret: whether it is set, never its value.

| Field | Type | Required |
| --- | --- | --- |
| `configured` | `boolean` | yes |
| `label` | `string` | yes |
| `name` | `string` | yes |
| `used_for` | `string` | yes |

### SettingField

One editable setting, its value and where the value comes from.

| Field | Type | Required |
| --- | --- | --- |
| `default` | `string` | yes |
| `group` | `models` | `prices` | `limits` | `engine` | `voice` | `tools` | `memory` | `documents` | `home` | `interface` | yes |
| `help` | `string` | yes |
| `kind` | `text` | `roles` | `prices` | `price_pair` | `number` | `integer` | `ratio` | `choice` | `apps` | `folders` | yes |
| `label` | `string` | yes |
| `name` | `string` | yes |
| `options` | list of `string` | yes |
| `source` | `database` | `environment` | `default` | yes |
| `value` | `string` | yes |

### SettingsUpdate

| Field | Type | Required |
| --- | --- | --- |
| `confirm_mcp_downgrade` | `boolean` | no |
| `values` | map of `string` or `null` | no |

### SettingsView

What the settings pages read: never a secret's value.

| Field | Type | Required |
| --- | --- | --- |
| `issues` | list of [ConfigIssue](#configissue) | yes |
| `models` | list of [RoutedModel](#routedmodel) | yes |
| `onboarding` | [Onboarding](#onboarding) | yes |
| `providers` | [ProviderStates](#providerstates) | yes |
| `ready` | `boolean` | yes |
| `roles` | [RoleChains](#rolechains) | yes |
| `secrets` | list of [SecretStatus](#secretstatus) | yes |
| `settings` | list of [SettingField](#settingfield) | yes |
| `workspace` | [Workspace](#workspace) | yes |

### SkillGroup

| Field | Type | Required |
| --- | --- | --- |
| `description` | `string` | yes |
| `name` | `string` | yes |
| `source` | `builtin` | `imported` | `mcp` | yes |
| `tools` | list of [ToolInfo](#toolinfo) | yes |
| `version` | `string` | yes |

### SkillImport

| Field | Type | Required |
| --- | --- | --- |
| `content` | `string` or `null` | no |
| `filename` | `string` or `null` | no |
| `url` | `string` or `null` | no |

### SkillImported

| Field | Type | Required |
| --- | --- | --- |
| `changed` | `boolean` | yes |
| `chars` | `integer` | yes |
| `content` | `string` | yes |
| `created_at` | `string` or `null` | yes |
| `description` | `string` | yes |
| `enabled` | `boolean` | yes |
| `id` | `string` | yes |
| `name` | `string` | yes |
| `replaced` | `boolean` | yes |
| `sha256` | `string` | yes |
| `source` | `string` | yes |
| `updated_at` | `string` or `null` | yes |
| `warnings` | list of `download_and_run` | `encoded_payload` | `instruction_override` | `secrets` | `bundled_files` | `external_links` | yes |

### SkillRemoved

| Field | Type | Required |
| --- | --- | --- |
| `deleted` | `string` | yes |

### SkillUpdate

| Field | Type | Required |
| --- | --- | --- |
| `enabled` | `boolean` | yes |

### SlashCommand

| Field | Type | Required |
| --- | --- | --- |
| `args` | `none` | `optional` | `required` | yes |
| `en` | `string` | yes |
| `id` | `string` | yes |
| `it` | `string` | yes |
| `kind` | `instant` | `model` | `interface` | yes |
| `where` | `anywhere` | `computer` | yes |

### SlashCommands

| Field | Type | Required |
| --- | --- | --- |
| `commands` | list of [SlashCommand](#slashcommand) | yes |
| `computer` | `boolean` | yes |
| `model_problem` | `string` or `null` | no |

### SpeakRequest

| Field | Type | Required |
| --- | --- | --- |
| `preview` | `boolean` | no |
| `reply_chars` | `integer` | no |
| `text` | `string` | yes |

### SpeechToText

| Field | Type | Required |
| --- | --- | --- |
| `language` | `string` | yes |
| `model` | `string` | yes |

### SpokenPiece

| Field | Type | Required |
| --- | --- | --- |
| `audio_base64` | `string` | yes |
| `audio_mime` | `string` | yes |

### StartupParameter

| Field | Type | Required |
| --- | --- | --- |
| `name` | `string` | yes |
| `source` | `environment` | `default` | `unset` | yes |
| `value` | `string` or `null` | yes |

### StatsRun

| Field | Type | Required |
| --- | --- | --- |
| `cost` | `number` | yes |
| `created_at` | `string` or `null` | yes |
| `model_calls` | `integer` | yes |
| `run_id` | `string` | yes |
| `session_id` | `string` | yes |
| `status` | `string` | yes |
| `tool_calls` | `integer` | yes |
| `total_tokens` | `integer` | yes |

### SteerReply

| Field | Type | Required |
| --- | --- | --- |
| `status` | `accepted` | `not_running` | `full` | yes |

### SteerRequest

A message for a command that is running (roadmap point 5).

| Field | Type | Required |
| --- | --- | --- |
| `command_id` | `string` | yes |
| `note_id` | `string` | yes |
| `text` | `string` | yes |

### StoppedAll

| Field | Type | Required |
| --- | --- | --- |
| `cancelled_runs` | `integer` | yes |
| `halted` | `boolean` | yes |

### SubagentSummary

A subagent of the run (the run tree, F8).

| Field | Type | Required |
| --- | --- | --- |
| `cost` | `number` | yes |
| `created_at` | `string` or `null` | yes |
| `role` | `string` or `null` | yes |
| `run_id` | `string` | yes |
| `status` | `string` | yes |
| `task` | `string` or `null` | yes |

### SyncReply

| Field | Type | Required |
| --- | --- | --- |
| `changes` | list of [RecordState](#recordstate) | yes |
| `count` | `integer` | yes |
| `more` | `boolean` | yes |
| `rev` | `integer` | yes |

### SyncReport

One sync; `pending` counts changed files left for the next one.

| Field | Type | Required |
| --- | --- | --- |
| `added` | list of `string` | yes |
| `busy` | `boolean` | no |
| `failed` | list of [FailedFile](#failedfile) | yes |
| `folders` | list of `string` | yes |
| `pending` | `integer` | yes |
| `removed` | list of `string` | yes |
| `root` | `string` | yes |
| `root_exists` | `boolean` | yes |
| `truncated` | `boolean` | yes |
| `unchanged` | `integer` | yes |
| `updated` | list of `string` | yes |

### SyncRequest

| Field | Type | Required |
| --- | --- | --- |
| `changes` | list of [RecordChange](#recordchange) | yes |
| `since` | `integer` | yes |

### SystemView

| Field | Type | Required |
| --- | --- | --- |
| `access_key` | [AccessKeyStatus](#accesskeystatus) | yes |
| `app` | [AppStatus](#appstatus) | yes |
| `database` | [DatabaseStatus](#databasestatus) | yes |
| `event_bus` | [BusStatus](#busstatus) | yes |
| `memory` | [ProcessMemory](#processmemory) | yes |
| `startup` | list of [StartupParameter](#startupparameter) | yes |

### TextToSpeech

| Field | Type | Required |
| --- | --- | --- |
| `elevenlabs_key` | `boolean` | yes |
| `elevenlabs_voice` | `string` | yes |
| `engine` | `piper` | `elevenlabs` | `spacexai` | yes |
| `max_cloud_chars` | `integer` | yes |
| `piper_voice` | `string` | yes |
| `spacexai_key` | `boolean` | yes |
| `spacexai_usd_per_million_chars` | `number` | yes |

### TimelineEvent

One event of a run, as the flight recorder keeps it.

| Field | Type | Required |
| --- | --- | --- |
| `attempt` | `integer` or `null` | yes |
| `cost` | `number` or `null` | yes |
| `details` | `object` | yes |
| `event_type` | `string` | yes |
| `latency` | `number` or `null` | yes |
| `model` | `string` or `null` | yes |
| `parent_run_id` | `string` or `null` | yes |
| `provider` | `string` or `null` | yes |
| `risk` | `string` or `null` | yes |
| `role` | `string` or `null` | yes |
| `run_id` | `string` | yes |
| `session_id` | `string` | yes |
| `task_id` | `string` or `null` | yes |
| `timestamp` | `string` | yes |
| `tokens` | `integer` or `null` | yes |
| `tool` | `string` or `null` | yes |
| `workspace_id` | `string` | yes |

### TimingsView

| Field | Type | Required |
| --- | --- | --- |
| `classes` | [ClassesTimings](#classestimings) | yes |
| `commands` | `integer` | yes |
| `kept` | `integer` | yes |
| `voice` | [VoiceTimings](#voicetimings) | yes |

### ToolCall

A tool call the engine is waiting on or has queued.

| Field | Type | Required |
| --- | --- | --- |
| `approval_id` | `string` or `null` | no |
| `arguments` | `object` | yes |
| `tool_call_id` | `string` | yes |
| `tool_name` | `string` | yes |

### ToolInfo

| Field | Type | Required |
| --- | --- | --- |
| `description` | `string` | yes |
| `enabled` | `boolean` | yes |
| `filesystem` | `boolean` | yes |
| `modifies_files` | `boolean` | yes |
| `name` | `string` | yes |
| `network` | `boolean` | yes |
| `requires_approval` | `boolean` | yes |
| `risk` | `low` | `medium` | `high` | yes |
| `untrusted_output` | `boolean` | yes |

### ToolSelection

Only the tools closest to the request reach the model (AEHUB_TOOL_SELECTION).

| Field | Type | Required |
| --- | --- | --- |
| `active` | `boolean` | yes |
| `enabled` | `boolean` | yes |
| `tools` | `integer` | yes |
| `top_k` | `integer` | yes |

### ToolsView

| Field | Type | Required |
| --- | --- | --- |
| `boundaries` | [Boundaries](#boundaries) | yes |
| `disabled` | list of `string` | yes |
| `mcp` | [McpView](#mcpview) | yes |
| `sandbox` | [SandboxStatus](#sandboxstatus) | yes |
| `selection` | [ToolSelection](#toolselection) | yes |
| `skills` | list of [SkillGroup](#skillgroup) | yes |
| `sources` | map of `database` | `environment` | `default` | yes |

### Trash

| Field | Type | Required |
| --- | --- | --- |
| `days` | `integer` | yes |
| `items` | list of [TrashItem](#trashitem) | yes |

### TrashEmptied

| Field | Type | Required |
| --- | --- | --- |
| `removed` | `integer` | yes |

### TrashItem

| Field | Type | Required |
| --- | --- | --- |
| `deleted_at` | `string` | yes |
| `id` | `string` | yes |
| `kind` | `file` | `folder` | yes |
| `original` | `string` | yes |
| `size` | `integer` | yes |

### TrashRemoved

| Field | Type | Required |
| --- | --- | --- |
| `removed` | `string` | yes |

### Uninstalled

| Field | Type | Required |
| --- | --- | --- |
| `removed` | list of `string` | yes |

### UpdateCheck

| Field | Type | Required |
| --- | --- | --- |
| `current` | `string` or `null` | yes |
| `error` | `string` or `null` | yes |
| `latest` | `string` or `null` | yes |
| `newer` | `boolean` or `null` | yes |
| `notes` | `string` or `null` | yes |
| `published_at` | `string` or `null` | yes |

### Uploaded

| Field | Type | Required |
| --- | --- | --- |
| `path` | `string` | yes |
| `sync` | [SyncReport](#syncreport) | yes |

### ValidationError

| Field | Type | Required |
| --- | --- | --- |
| `ctx` | `object` | no |
| `input` | `any` | no |
| `loc` | list of `string` or `integer` | yes |
| `msg` | `string` | yes |
| `type` | `string` | yes |

### VibeCheck

| Field | Type | Required |
| --- | --- | --- |
| `error` | `string` or `null` | yes |
| `installed` | `boolean` | yes |
| `signed_in` | `boolean` | yes |
| `version` | `string` or `null` | yes |

### VibeDisconnected

| Field | Type | Required |
| --- | --- | --- |
| `disconnected` | `boolean` | yes |

### VibeLimit

| Field | Type | Required |
| --- | --- | --- |
| `at` | `number` | yes |
| `code` | `string` | yes |
| `kind` | `string` | yes |

### VibeLogin

| Field | Type | Required |
| --- | --- | --- |
| `command` | `string` | yes |
| `opened` | `boolean` | yes |

### VibeStatus

| Field | Type | Required |
| --- | --- | --- |
| `check` | [VibeCheck](#vibecheck) | yes |
| `disconnected` | `boolean` | yes |
| `install_page` | `string` | yes |
| `limit` | [VibeLimit](#vibelimit) or `null` | yes |
| `login_command` | `string` | yes |
| `usage_page` | `string` | yes |
| `windows` | list of `any` | yes |
| `windows_at` | `number` or `null` | yes |

### VoiceKept

| Field | Type | Required |
| --- | --- | --- |
| `kept` | `boolean` | yes |

### VoiceSample

| Field | Type | Required |
| --- | --- | --- |
| `seconds` | `number` | yes |

### VoiceStatus

| Field | Type | Required |
| --- | --- | --- |
| `downloaded` | [DownloadedModels](#downloadedmodels) | yes |
| `enabled` | `boolean` | yes |
| `missing` | list of `string` | yes |
| `stt` | [SpeechToText](#speechtotext) | yes |
| `tts` | [TextToSpeech](#texttospeech) | yes |
| `wake` | [WakeStatus](#wakestatus) | yes |

### VoiceTimings

From the end of a spoken command to the first word read back (Z6, ADR-066).

| Field | Type | Required |
| --- | --- | --- |
| `count` | `integer` | yes |
| `median` | `number` or `null` | yes |
| `p95` | `number` or `null` | yes |
| `target` | `number` | yes |
| `within` | `boolean` or `null` | yes |

### WakeStatus

| Field | Type | Required |
| --- | --- | --- |
| `downloaded` | map of `boolean` | yes |
| `label` | `string` | yes |
| `own_model_path` | `string` | yes |
| `threshold` | `number` | yes |
| `word` | `string` | yes |

### WakeWord

The wake word (N2, ADR-041); "off" when the microphone must be pressed.

| Field | Type | Required |
| --- | --- | --- |
| `label` | `string` | yes |
| `threshold` | `number` | yes |
| `word` | `string` | yes |

### Workspace

| Field | Type | Required |
| --- | --- | --- |
| `exists` | `boolean` | yes |
| `path` | `string` | yes |
