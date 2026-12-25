/**
 * @file frontend/src/app/control-plane/setup/page.tsx
 * @description First-run setup in three steps (N6; M12, spec 5.4): the
 * model (language, key, default model and Critic), the folders, the voice
 * with the final check. Everything else keeps its default value: prices,
 * budget and a chain per role are in Settings, for later. Each step saves
 * through the Settings API, so nothing needs a restart; keys are added with
 * the launcher because they never pass through the browser, except in the
 * desktop app, which has no terminal: there they are typed once and go to
 * the OS keyring.
 */
"use client";

import Link from "next/link";
import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import forms from "@/components/control-plane/forms.module.css";
import runsStyles from "@/components/control-plane/runs.module.css";
import DesktopKeys, { useKeyStore } from "@/components/control-plane/DesktopKeys";
import RoleEditor from "@/components/control-plane/RoleEditor";
import SettingsForm from "@/components/control-plane/SettingsForm";
import { IssueList, SecretList } from "@/components/control-plane/SettingsPanels";
import { TEXT } from "@/components/control-plane/setup/setupText";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import button from "@/components/ui/button.module.css";
import Card from "@/components/ui/Card";
import { Check } from "@/components/ui/Field";
import { useSettings, type SettingChanges, type SettingField } from "@/lib/api/settings";
import { absolutePath, foldersValue } from "@/lib/api/tools";
import { LANGS, chooseLanguage, useLanguage, type Lang } from "@/lib/i18n";
import SettingsLoadState from "@/components/control-plane/SettingsLoadState";
import { settingFields, settingValue } from "@/lib/settingFields";

const STEP_COUNT = 3;

const MODEL_FIELDS = ["OPENAI_MODEL", "AEHUB_CHECKER_MODEL"];

function agentFolders(settings: SettingField[]): unknown[] {
    try {
        const folders: unknown = JSON.parse(settingValue(settings, "AEHUB_AGENT_FOLDERS") || "[]");
        return Array.isArray(folders) ? folders : [];
    } catch {
        return [];
    }
}

/** Replace the first folder and keep the remaining valid paths. */
function withFirstFolder(settings: SettingField[], folder: string): string | null {
    const rest = agentFolders(settings)
        .filter((item): item is string => typeof item === "string")
        .slice(1);
    return foldersValue([folder, ...rest]);
}

function firstAgentFolder(settings: SettingField[]): string {
    const [first] = agentFolders(settings);
    return typeof first === "string" ? first : "";
}

export default function SetupPage() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const { view, error, refresh, save, finishOnboarding } = useSettings();
    const [step, setStep] = useState(0);
    const [errors, setErrors] = useState<Record<string, string>>({});
    const [message, setMessage] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    // The folder typed in step 2; null until it is touched.
    const [folder, setFolder] = useState<string | null>(null);
    const desktop = useKeyStore();

    if (!view) {
        return <SettingsLoadState error={error} refresh={refresh} loading={t.loading} />;
    }
    const { version, pick } = settingFields(view.settings);
    const savedFolder = firstAgentFolder(view.settings);
    const folderText = folder ?? savedFolder;
    const folderValid = !folderText.trim() || absolutePath(folderText);
    const voiceOn = (settingValue(view.settings, "AEHUB_VOICE") ?? "local") !== "off";
    // The engine knows which providers the roles use: a key is missing only
    // when one of them needs a key that is not set. Local models (Ollama),
    // the plans and any other provider with its key start without OpenAI's.
    const modelKeyMissing = view.issues.some((issue) => issue.code === "provider_key_missing");
    // Keys the first start does not ask for: they belong to the tools and the
    // home devices, which ask for their own ones when they are set up (Google
    // Calendar and Gmail, MCP servers, the MQTT broker).
    const SETUP_KEY_LESS = new Set([
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_REFRESH_TOKEN",
        "AEHUB_MCP_TOKENS",
        "AEHUB_MQTT_PASSWORD",
    ]);
    const setupSecrets = view.secrets.filter((secret) => !SETUP_KEY_LESS.has(secret.name));

    const next = () => {
        setErrors({});
        setMessage(null);
        setStep((current) => Math.min(current + 1, STEP_COUNT - 1));
    };

    const saveOnly = async (changes: SettingChanges) => {
        setBusy(true);
        const outcome = await save(changes);
        setBusy(false);
        setErrors(outcome.errors);
        setMessage(outcome.ok ? null : (outcome.message ?? null));
        return outcome.ok;
    };

    const saveAndContinue = async (changes: SettingChanges) => {
        if (Object.keys(changes).length === 0 || (await saveOnly(changes))) {
            next();
        }
    };

    const finish = async () => {
        setBusy(true);
        const outcome = await finishOnboarding();
        setBusy(false);
        if (!outcome.ok) {
            setMessage(outcome.message ?? null);
            setErrors(outcome.errors);
        }
    };

    const switchLanguage = (next: Lang) => {
        chooseLanguage(next);
        void saveOnly({ AEHUB_UI_LANGUAGE: next });
    };

    if (view.onboarding.completed) {
        return (
            <main className={styles.page}>
                <h1 className={styles.title}>{t.doneTitle}</h1>
                <p className={styles.muted}>{t.done}</p>
                <div className={styles.row}>
                    <Link href="/" className={`${button.btn} ${button.go}`}>
                        {t.openNucleo}
                    </Link>
                    <Link href="/control-plane/approvals" className={styles.link}>
                        {t.approvals}
                    </Link>
                    <Link href="/control-plane/settings" className={styles.link}>
                        {t.settings}
                    </Link>
                </div>
            </main>
        );
    }

    return (
        <main className={styles.page}>
            <div className={styles.stack} style={{ gap: 8 }}>
                <h1 className={styles.title}>{t.title}</h1>
                <p className={styles.muted}>{t.intro}</p>
            </div>

            <ol className={runsStyles.steps} aria-label={t.stepsLabel}>
                {t.steps.map((label, index) => (
                    <li key={label}>
                        <button
                            type="button"
                            onClick={() => setStep(index)}
                            aria-current={index === step ? "step" : undefined}
                        >
                            {index + 1}. {label}
                        </button>
                    </li>
                ))}
            </ol>

            {message && (
                <p className={styles.error} role="alert">
                    {message}
                </p>
            )}
            {errors.routing && (
                <p className={styles.error} role="alert">
                    {errors.routing}
                </p>
            )}

            {step === 0 && (
                <section className={styles.stack}>
                    <Card>
                        <h2 className={styles.h2}>{t.language}</h2>
                        <div className={styles.row} role="radiogroup" aria-label={t.language}>
                            {LANGS.map((option) => (
                                <Check
                                    key={option.value}

                                    lang={option.value}
                                >
                                    <input
                                        type="radio"
                                        name="setup-language"
                                        checked={lang === option.value}
                                        disabled={busy}
                                        onChange={() => switchLanguage(option.value)}
                                    />
                                    {option.label}
                                </Check>
                            ))}
                        </div>
                        <p className={styles.help}>{t.languageHelp}</p>
                    </Card>
                    <Card>
                        <h2 className={styles.h2}>{t.keys}</h2>
                        <SecretList secrets={setupSecrets} desktop={desktop} />
                        {desktop && (
                            <DesktopKeys secrets={setupSecrets} onSaved={() => void refresh()} />
                        )}
                        {modelKeyMissing && <p className={styles.warn}>{t.noModelKey}</p>}
                        <div className={styles.row}>
                            <Button onClick={() => void refresh()}>{t.recheck}</Button>
                        </div>
                    </Card>
                    <Card>
                        <h2 className={styles.h2}>{t.models}</h2>
                        <p className={styles.help}>{t.modelsHelp}</p>
                        <SettingsForm
                            key={version}
                            fields={pick(MODEL_FIELDS)}
                            errors={errors}
                            busy={busy}
                            onSave={(changes) => void saveAndContinue(changes)}
                            submitLabel={t.saveContinue}
                        />
                    </Card>
                    <Card as="details" className={styles.details}>
                        <summary>{t.perRole}</summary>
                        <RoleEditor
                            key={version}
                            view={view}
                            busy={busy}
                            onSave={(changes) => void saveOnly(changes)}
                        />
                    </Card>
                    <div className={styles.row}>
                        <Button onClick={next} variant="go">
                            {t.continue}
                        </Button>
                    </div>
                </section>
            )}

            {step === 1 && (
                <section className={styles.stack}>
                    <Card>
                        <h2 className={styles.h2}>{t.workspace}</h2>
                        <p className={`${styles.muted} ${styles.row}`}>
                            <span className={styles.mono}>{view.workspace.path}</span>
                            <Badge tone={view.workspace.exists ? "ok" : "bad"}>
                                {view.workspace.exists ? t.exists : t.missing}
                            </Badge>
                        </p>
                        <p className={styles.help}>{t.workspaceHelp}</p>
                    </Card>
                    <Card
                        as="form"
                        onSubmit={(event) => {
                            event.preventDefault();
                            if (!folderValid) {
                                return;
                            }
                            if (folderText.trim() === savedFolder.trim()) {
                                next();
                                return;
                            }
                            void saveAndContinue({
                                AEHUB_AGENT_FOLDERS: withFirstFolder(view.settings, folderText),
                            });
                        }}
                    >
                        <label className={styles.h2} htmlFor="setup-folder">
                            {t.extraFolder}
                        </label>
                        <input
                            id="setup-folder"
                            className={forms.input}
                            value={folderText}
                            placeholder={"C:\\Users\\me\\Documents"}
                            spellCheck={false}
                            aria-invalid={!folderValid}
                            aria-describedby="setup-folder-help"
                            onChange={(event) => setFolder(event.target.value)}
                        />
                        <p className={styles.help} id="setup-folder-help">
                            {t.extraFolderHelp}
                        </p>
                        {!folderValid && (
                            <p className={styles.error} role="alert">
                                {t.folderInvalid}
                            </p>
                        )}
                        {errors.AEHUB_AGENT_FOLDERS && (
                            <p className={styles.error}>{errors.AEHUB_AGENT_FOLDERS}</p>
                        )}
                        <div className={styles.row}>
                            <Button type="submit" disabled={busy || !folderValid} variant="go">
                                {folderText.trim() === savedFolder.trim()
                                    ? t.continue
                                    : t.saveContinue}
                            </Button>
                        </div>
                    </Card>
                </section>
            )}

            {step === 2 && (
                <section className={styles.stack}>
                    <Card>
                        <h2 className={styles.h2}>{t.voice}</h2>
                        <div className={styles.row} role="radiogroup" aria-label={t.voice}>
                            {[
                                { value: "local", label: t.voiceOn, on: true },
                                { value: "off", label: t.voiceOff, on: false },
                            ].map((option) => (
                                <Check key={option.value}>
                                    <input
                                        type="radio"
                                        name="setup-voice"
                                        checked={voiceOn === option.on}
                                        disabled={busy}
                                        onChange={() =>
                                            void saveOnly({ AEHUB_VOICE: option.value })
                                        }
                                    />
                                    {option.label}
                                </Check>
                            ))}
                        </div>
                        <p className={styles.help}>{t.voiceHelp}</p>
                        <div className={styles.row}>
                            <Link href="/control-plane/voice" className={styles.link}>
                                {t.voicePage}
                            </Link>
                        </div>
                    </Card>
                    <Card>
                        <h2 className={styles.h2}>{t.check}</h2>
                        <IssueList issues={view.issues} />
                        <div className={styles.row}>
                            <Button
                                onClick={() => void finish()}
                                disabled={busy || !view.ready}
                                variant="go"
                            >
                                {t.finish}
                            </Button>
                            {!view.ready && <span className={styles.muted}>{t.solveFirst}</span>}
                            <Link href="/control-plane/settings" className={styles.link}>
                                {t.settings}
                            </Link>
                        </div>
                    </Card>
                </section>
            )}
        </main>
    );
}
