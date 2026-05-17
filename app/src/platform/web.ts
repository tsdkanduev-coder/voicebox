import type {
  AudioDevice,
  Platform,
  ServerLogEntry,
  UpdateStatus,
} from './types';

const webUpdateStatus: UpdateStatus = {
  checking: false,
  available: false,
  downloading: false,
  installing: false,
  readyToInstall: false,
};

let currentAudio: HTMLAudioElement | null = null;

function unsupported(feature: string): Error {
  return new Error(`${feature} is only available in the desktop app.`);
}

export const webPlatform: Platform = {
  filesystem: {
    async saveFile(filename, blob) {
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = filename;
      anchor.style.display = 'none';
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
    async openPath(path) {
      window.open(path, '_blank', 'noopener,noreferrer');
    },
    async pickDirectory() {
      return null;
    },
  },
  updater: {
    async checkForUpdates() {
      return undefined;
    },
    async downloadAndInstall() {
      return undefined;
    },
    async restartAndInstall() {
      return undefined;
    },
    getStatus() {
      return webUpdateStatus;
    },
    subscribe() {
      return () => undefined;
    },
  },
  audio: {
    async isSystemAudioSupported() {
      return false;
    },
    async startSystemAudioCapture() {
      throw unsupported('System audio capture');
    },
    async stopSystemAudioCapture() {
      throw unsupported('System audio capture');
    },
    async listOutputDevices(): Promise<AudioDevice[]> {
      return [];
    },
    async playToDevices(audioData) {
      const audioBuffer = new ArrayBuffer(audioData.byteLength);
      new Uint8Array(audioBuffer).set(audioData);
      const blob = new Blob([audioBuffer]);
      const url = URL.createObjectURL(blob);
      currentAudio?.pause();
      currentAudio = new Audio(url);
      currentAudio.addEventListener('ended', () => URL.revokeObjectURL(url), { once: true });
      await currentAudio.play();
    },
    stopPlayback() {
      currentAudio?.pause();
      currentAudio = null;
    },
  },
  lifecycle: {
    async startServer() {
      throw unsupported('Bundled server startup');
    },
    async stopServer() {
      return undefined;
    },
    async restartServer() {
      throw unsupported('Bundled server restart');
    },
    async setKeepServerRunning() {
      return undefined;
    },
    async setupWindowCloseHandler() {
      return undefined;
    },
    subscribeToServerLogs(_callback: (entry: ServerLogEntry) => void) {
      return () => undefined;
    },
  },
  metadata: {
    async getVersion() {
      return 'web-dev';
    },
    isTauri: false,
  },
};
