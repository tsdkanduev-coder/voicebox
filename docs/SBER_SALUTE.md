# Sber SaluteSpeech

This fork adds Sber SaluteSpeech as a cloud voice provider for Russian ASR and
TTS. It is intentionally opt-in: audio/text is sent to Sber when this provider
is selected.

## Environment

Set at least:

```bash
export SBER_SALUTE_AUTH_KEY="base64-basic-auth-key"
```

Optional:

```bash
export SBER_SALUTE_SCOPE="SALUTE_SPEECH_CORP"
export SBER_SALUTE_TTS_VOICE="Erm-Lifelike_24000"
export SBER_SALUTE_TTS_FORMAT="opus"
export SBER_SALUTE_RECOGNITION_MODEL="general"
```

Useful overrides for staging/custom gateways:

```bash
export SBER_SALUTE_OAUTH_URL="https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
export SBER_SALUTE_SYNTH_URL="https://smartspeech.sber.ru/rest/v1/text:synthesize"
export SBER_SALUTE_RECOGNIZE_URL="https://smartspeech.sber.ru/rest/v1/speech:recognize"
export SBER_SALUTE_INSECURE="false"
```

## TTS

Create a preset voice profile in the UI:

1. Voices -> New profile
2. Source: Built-in voice
3. Engine: Sber SaluteSpeech
4. Pick a voice, for example `Erm-Lifelike_24000`

Then choose `Sber SaluteSpeech` in the generation engine selector.

## ASR

For one-off transcription, call `/transcribe` with `model=sber_salute`.

For dictation/captures, open Settings -> Captures -> Transcription and select
`Sber SaluteSpeech Cloud`.
