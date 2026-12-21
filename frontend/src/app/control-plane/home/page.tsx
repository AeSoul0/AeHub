/**
 * @file frontend/src/app/control-plane/home/page.tsx
 * @description Home (F7, ADR-021, ADR-028): the devices, their commands and
 * the broker.
 *
 * Reads GET /api/home and the "home" group of GET /api/settings. The broker
 * address and user save through PUT /api/settings, the password goes to the
 * OS keyring (PUT /api/desktop/secrets) and is never shown again. A command
 * is the agent's own tool through the Tool Gateway. The devices of the file
 * AEHUB_HOME_DEVICES are read only; those declared here go to
 * PUT /api/home/devices as one whole list.
 */
"use client";

import React, { useMemo, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { FieldError } from "@/components/control-plane/FieldError";
import lists from "@/components/control-plane/lists.module.css";
import DeviceForm from "@/components/control-plane/home/DeviceForm";
import { TEXT } from "@/components/control-plane/home/homeText";
import HomeDeviceCard from "@/components/control-plane/HomeDeviceCard";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import { LoadError, Loading } from "@/components/ui/LoadState";
import { postJson, putJson } from "@/lib/api/client";
import {
    ownDevices,
    withDevice,
    withoutDevice,
    type DeviceEntry,
    type HomeAction,
    type HomeDevice,
    type HomeView,
} from "@/lib/api/home";
import { useSettings } from "@/lib/api/settings";
import type { Schemas } from "@/lib/api/types";
import { useLanguage } from "@/lib/i18n";
import { settingValue } from "@/lib/settingFields";
import { errorMessage } from "@/lib/errors";
import { useJsonView } from "@/lib/api/useJsonView";

function useHomeDevices(lang: ReturnType<typeof useLanguage>, setBusy: (busy: boolean) => void) {
    // The backend localizes errors, so refresh when the language changes.
    const {
        view: home,
        setView: setHome,
        error: loadError,
        refresh,
    } = useJsonView<HomeView>("/api/home", lang);
    const [problem, setProblem] = useState<{ id: string; text: string } | null>(null);
    const [editing, setEditing] = useState<DeviceEntry | null>(null);
    const [formError, setFormError] = useState<string | null>(null);
    const [formKey, setFormKey] = useState(0);

    const runOnDevice = async (device: HomeDevice, path: string, body: unknown) => {
        setBusy(true);
        setProblem(null);
        try {
            const result = await postJson<Schemas["DeviceRead"]>(path, body);
            setHome((current) =>
                current
                    ? {
                          ...current,
                          devices: current.devices.map((item) =>
                              item.id === device.id ? result.device : item
                          ),
                      }
                    : current
            );
        } catch (err) {
            setProblem({ id: device.id, text: errorMessage(err) });
        } finally {
            setBusy(false);
        }
    };

    const command = (
        device: HomeDevice,
        action: HomeAction,
        options: { brightness?: number; confirm?: boolean } = {}
    ) => runOnDevice(device, `/api/home/devices/${device.id}/command`, { action, ...options });

    const read = (device: HomeDevice) =>
        runOnDevice(device, `/api/home/devices/${device.id}/state`, {});

    const saveList = async (entries: DeviceEntry[]): Promise<boolean> => {
        setBusy(true);
        setFormError(null);
        try {
            setHome(await putJson<HomeView>("/api/home/devices", { devices: entries }));
            return true;
        } catch (err) {
            setFormError(errorMessage(err));
            return false;
        } finally {
            setBusy(false);
        }
    };

    const editDevice = (entry: DeviceEntry | null) => {
        setEditing(entry);
        setFormError(null);
        setFormKey((key) => key + 1);
    };

    const saveDevice = async (entry: DeviceEntry) => {
        if (home && (await saveList(withDevice(ownDevices(home.devices), entry)))) {
            editDevice(null);
        }
    };

    const removeDevice = async (device: HomeDevice) => {
        if (home) {
            await saveList(withoutDevice(ownDevices(home.devices), device.id));
        }
    };

    return {
        home,
        loadError,
        refresh,
        problem,
        editing,
        command,
        read,
        removeDevice,
        editor: { formError, formKey, editDevice, saveDevice },
    };
}

export default function HomePage() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const { view: settings, error: settingsError, refresh: refreshSettings, save } = useSettings();
    const [busy, setBusy] = useState(false);
    const devices = useHomeDevices(lang, setBusy);
    const { home, loadError, refresh, problem, editing, editor } = devices;
    const [url, setUrl] = useState<string | null>(null);
    const [username, setUsername] = useState<string | null>(null);
    const [password, setPassword] = useState("");
    const [errors, setErrors] = useState<Record<string, string>>({});
    const [note, setNote] = useState<string | null>(null);
    const [check, setCheck] = useState<{ ok: boolean; text: string } | null>(null);
    const saved = useMemo(() => {
        const value = (name: string) => settingValue(settings?.settings, name) ?? "";
        return { url: value("AEHUB_MQTT_URL"), username: value("AEHUB_MQTT_USERNAME") };
    }, [settings]);

    const urlValue = url ?? saved.url;
    const usernameValue = username ?? saved.username;
    const dirty = urlValue.trim() !== saved.url || usernameValue.trim() !== saved.username;

    const saveBroker = async (event: React.FormEvent) => {
        event.preventDefault();
        setBusy(true);
        const outcome = await save({
            AEHUB_MQTT_URL: urlValue.trim(),
            AEHUB_MQTT_USERNAME: usernameValue.trim(),
        });
        setBusy(false);
        setErrors(outcome.errors);
        setCheck(null);
        setNote(outcome.ok ? t.saved : (outcome.message ?? t.notSaved));
        if (outcome.ok) {
            setUrl(null);
            setUsername(null);
            await refresh();
        }
    };

    const savePassword = async () => {
        if (!password) {
            return;
        }
        setBusy(true);
        try {
            await putJson("/api/desktop/secrets", { AEHUB_MQTT_PASSWORD: password });
            setPassword("");
            setCheck(null);
            setNote(t.passwordSaved);
            await refresh();
        } catch (err) {
            setNote(errorMessage(err));
        } finally {
            setBusy(false);
        }
    };

    const checkBroker = async () => {
        setBusy(true);
        setCheck(null);
        try {
            const result = await postJson<Schemas["BrokerCheck"]>("/api/home/broker/check", {});
            setCheck({
                ok: result.ok,
                text: result.ok ? t.brokerOk : (result.error ?? t.brokerDown),
            });
        } catch (err) {
            setCheck({ ok: false, text: errorMessage(err) });
        } finally {
            setBusy(false);
        }
    };

    if (loadError || settingsError) {
        return (
            <main className={styles.page}>
                <LoadError
                    error={(loadError ?? settingsError) as string}
                    onRetry={() => void Promise.all([refresh(), refreshSettings()])}
                >
                    {t.unavailable}
                </LoadError>
            </main>
        );
    }

    if (!home || !settings) {
        return (
            <main className={styles.page}>
                <Loading>{t.loading}</Loading>
            </main>
        );
    }

    const offline = home.broker.error !== null;
    const deviceError = home.errors.file ?? home.errors.all ?? home.errors.app;

    return (
        <main className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
                <Badge tone={offline ? "warn" : "ok"}>
                    {offline ? t.brokerMissing : t.brokerSet}
                </Badge>
                <Badge>{t.devices(home.devices.length)}</Badge>
            </div>

            {deviceError && (
                <p className={styles.error} role="alert">
                    {t.stopped} {deviceError}
                </p>
            )}

            <Card as="section">
                <h2 className={styles.h2}>{t.devicesTitle}</h2>
                {home.devices.length ? (
                    <ul className={lists.devices}>
                        {home.devices.map((device) => (
                            <React.Fragment key={device.id}>
                                <HomeDeviceCard
                                    device={device}
                                    busy={busy}
                                    tools={home.tools}
                                    offline={offline}
                                    onCommand={devices.command}
                                    onRead={devices.read}
                                    onEdit={({ id, name, type, topic, format }) =>
                                        editor.editDevice({ id, name, type, topic, format })
                                    }
                                    onRemove={devices.removeDevice}
                                />
                                {problem?.id === device.id && (
                                    <li className={styles.error} role="alert">
                                        {device.name}: {problem.text}
                                    </li>
                                )}
                            </React.Fragment>
                        ))}
                    </ul>
                ) : (
                    <p className={styles.muted}>{t.noDevices}</p>
                )}
                {offline && home.devices.length > 0 && <p className={styles.warn}>{t.noBroker}</p>}
                {home.file && (
                    <p className={styles.help}>
                        {t.file} <code className={styles.mono}>{home.file}</code>
                    </p>
                )}
            </Card>

            <Card as="section">
                <h2 className={styles.h2}>{editing ? t.edit(editing.name) : t.addDevice}</h2>
                <DeviceForm
                    key={editor.formKey}
                    editing={editing}
                    busy={busy}
                    error={editor.formError}
                    onSave={editor.saveDevice}
                    onCancel={() => editor.editDevice(null)}
                />
            </Card>

            <Card as="section">
                <h2 className={styles.h2}>{t.broker}</h2>
                <form onSubmit={saveBroker} className={styles.stack} aria-label={t.broker}>
                    <div className={styles.filters}>
                        <Field className={styles.grow}>
                            {t.address}
                            <input
                                value={urlValue}
                                placeholder="mqtt://192.168.1.10:1883"
                                spellCheck={false}
                                onChange={(event) => {
                                    setUrl(event.target.value);
                                    setNote(null);
                                }}
                            />
                            <FieldError errors={errors} name="AEHUB_MQTT_URL" />
                        </Field>
                        <Field>
                            {t.user}
                            <input
                                value={usernameValue}
                                autoComplete="off"
                                spellCheck={false}
                                onChange={(event) => {
                                    setUsername(event.target.value);
                                    setNote(null);
                                }}
                            />
                            <FieldError errors={errors} name="AEHUB_MQTT_USERNAME" />
                        </Field>
                    </div>
                    <div className={styles.row}>
                        <Button type="submit" variant="go" disabled={busy || !dirty}>
                            {t.save}
                        </Button>
                        <Button disabled={busy || dirty || offline} onClick={checkBroker}>
                            {t.test}
                        </Button>
                        {note && (
                            <span className={styles.muted} role="status">
                                {note}
                            </span>
                        )}
                        {check && (
                            <span className={check.ok ? styles.muted : styles.error} role="status">
                                {check.text}
                            </span>
                        )}
                    </div>
                </form>

                <div className={styles.row}>
                    <Badge tone={home.broker.password_set ? "ok" : undefined}>
                        {home.broker.password_set ? t.passwordSet : t.noPassword}
                    </Badge>
                    {home.desktop ? (
                        <>
                            <Field>
                                {t.password}
                                <input
                                    type="password"
                                    autoComplete="off"
                                    value={password}
                                    onChange={(event) => setPassword(event.target.value)}
                                />
                            </Field>
                            <Button onClick={savePassword} disabled={busy || !password}>
                                {t.savePassword}
                            </Button>
                        </>
                    ) : (
                        <span className={styles.muted}>
                            {t.setWith}{" "}
                            <code className={styles.mono}>python scripts/aehub.py setup</code>
                            {t.setWithRest}
                        </span>
                    )}
                </div>
                <p className={styles.help}>{t.passwordHelp}</p>
            </Card>
        </main>
    );
}
