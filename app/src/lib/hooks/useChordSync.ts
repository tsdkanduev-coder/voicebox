import { invoke } from '@tauri-apps/api/core';
import { useEffect } from 'react';
import { useDictationReadiness } from '@/lib/hooks/useDictationReadiness';
import { useCaptureSettings } from '@/lib/hooks/useSettings';
import { usePlatform } from '@/platform/PlatformContext';

/**
 * Spawn (or quiet) the global hotkey monitor based on the saved
 * `capture_settings.hotkey_enabled` flag and the recording readiness gates,
 * and keep its bindings in sync with the user's chord choices.
 *
 * Boot sequence:
 *  - hotkey_enabled = false OR a required model is missing → call
 *    `disable_hotkey` (no-op if monitor was never spawned). This prevents
 *    the "stuck pill" failure mode where dictation triggers but has nowhere
 *    to land.
 *  - hotkey_enabled = true AND models are ready → call `enable_hotkey` with
 *    the saved chords. On macOS this is also the user-initiated point that
 *    calls IOHIDRequestAccess, adding Voicebox to the Input Monitoring pane
 *    and/or showing the system prompt. The key tap itself only starts working
 *    after the user grants Input Monitoring, so we rerun when that gate flips.
 *
 * Call once from the main app shell.
 */
export function useChordSync() {
  const platform = usePlatform();
  const { settings } = useCaptureSettings();
  const readiness = useDictationReadiness();
  const enabled = settings?.hotkey_enabled;
  const pushKeys = settings?.chord_push_to_talk_keys;
  const toggleKeys = settings?.chord_toggle_to_talk_keys;
  const modelsReady =
    !readiness.missing.includes('stt') && !readiness.missing.includes('llm');

  useEffect(() => {
    if (!platform.metadata.isTauri) return;
    if (enabled === undefined || !pushKeys || !toggleKeys) return;
    const shouldArm = enabled && modelsReady;
    const command = shouldArm ? 'enable_hotkey' : 'disable_hotkey';
    const args = shouldArm ? { pushToTalk: pushKeys, toggleToTalk: toggleKeys } : {};
    invoke(command, args).catch((err) => {
      console.warn(`[chord-sync] ${command} failed:`, err);
    });
  }, [
    platform.metadata.isTauri,
    enabled,
    modelsReady,
    readiness.inputMonitoring,
    // Stringify so a referentially-new array with the same content
    // doesn't fire a redundant invoke on every settings refetch.
    pushKeys?.join(','),
    toggleKeys?.join(','),
  ]);
}
