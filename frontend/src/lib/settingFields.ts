/**
 * @file frontend/src/lib/settingFields.ts
 * @description Read settings in display order, keeping the first match and the existing remount key.
 */
import type { SettingField } from "@/lib/api/settings";

/** The fields with these names, in the order of the names. */
export function pick(fields: SettingField[], names: readonly string[]): SettingField[] {
    return names
        .map((name) => fields.find((field) => field.name === name))
        .filter((field): field is SettingField => Boolean(field));
}

export function settingValue(fields: SettingField[] | undefined, name: string) {
    return fields?.find((field) => field.name === name)?.value;
}

export function settingFields(fields: SettingField[]) {
    const version = fields.map((field) => `${field.name}=${field.value}:${field.source}`).join("|");
    return { version, pick: (names: readonly string[]) => pick(fields, names) };
}
