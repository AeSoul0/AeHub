/**
 * @file frontend/src/lib/nucleo/voiceSwitch.ts
 * @description The Nucleo's voice switch (ADR-087), remembered in this
 * browser. Off: the same engine loop, the answers come in writing only,
 * formatted, with no microphone, wake word or spoken reply.
 */
import { localSwitch } from "@/lib/storage";

export const { read: readVoiceOn, save: saveVoiceOn } = localSwitch("aehub.nucleo.voice", true);
