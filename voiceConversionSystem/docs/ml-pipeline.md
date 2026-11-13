# XTTS-v2 voice cloning

The Celery worker uses XTTS-v2 for genuine reference-speaker-conditioned speech
generation. A request still uses the existing `voice_sample_id` and `text` API.
The worker reads only an owned voice sample with confirmed cloning consent,
normalizes and trims the sample, derives XTTS GPT conditioning latents and a
speaker embedding from that recording, synthesizes the text in the configured
language, validates the resulting WAV, and stores the playable audio through the
existing private storage service.

## Model choice and license

XTTS-v2 was selected over OpenVoice V2 because its documented API directly
accepts a reference recording and exposes speaker-conditioning latents, fitting
the current single-model `VoiceEngine` and Celery integration. OpenVoice V2 is
MIT-licensed, but its documented setup combines an OpenVoice tone-color model
with a separate base TTS model and has more installation steps. XTTS-v2 supports
cross-lingual cloning and has a straightforward `coqui-tts` Python API.

The Coqui inference package is MPL-2.0; **the XTTS-v2 model weights are under the
Coqui Public Model License (CPML), which permits non-commercial use only**,
including the model outputs. Commercial use requires a separate license from
the rights holder. Read the current [XTTS-v2 model card and license](https://huggingface.co/coqui/XTTS-v2)
and [CPML terms](https://huggingface.co/coqui/XTTS-v2/blob/main/LICENSE.txt)
before downloading or using the weights. OpenVoice V2's upstream code license
is [MIT](https://github.com/myshell-ai/OpenVoice/blob/main/LICENSE); verify each
model and base-TTS license separately before choosing to deploy that stack.

For that reason, model execution is disabled unless `VOICE_MODEL_LICENSE_ACCEPTED=true`
is explicitly set. This setting records the operator's acknowledgment; it is not
a commercial license. Do not enable it for commercial use without the required
separate rights. Model artifacts are downloaded to the Coqui/Hugging Face cache
or read from `VOICE_MODEL_PATH`; they are not stored in this repository.

## Install and configure

The Docker image installs the model dependencies from `requirements-ml.txt`.
For a host-based install, install the ML extra in the Python environment used
by the Celery worker:

```powershell
python -m pip install -r requirements-ml.txt
```

Install ffmpeg/ffprobe on the worker host for MP3, M4A, and WebM validation and
conversion. WAV and OGG can be decoded with the installed soundfile library;
OGG reference preprocessing has a native fallback when ffmpeg is unavailable.
Linux Docker installs ffmpeg/ffprobe in the provided image. The XTTS weights are downloaded on the first inference, so
workers need outbound access to the model host then, or the model must be
pre-cached. `VOICE_MODEL_PATH` can point at a local XTTS directory containing
`model.pth` and `config.json` for offline loading. Keep the vocabulary and any
other required files from the same model release alongside them.

Configure the worker environment:

```dotenv
VOICE_MODEL_LICENSE_ACCEPTED=true
VOICE_MODEL_DEVICE=auto
VOICE_MODEL_LANGUAGE=en
VOICE_MODEL_PATH=
VOICE_MODEL_CPU_THREADS=4
VOICE_REFERENCE_MAX_DURATION_SECONDS=30
```

With the license setting enabled, download/cache the weights before starting
inference if you prefer not to wait for the first job:

```powershell
python -m scripts.download_xtts
```

Each generation request can select a supported language; existing clients that
omit `language` use `VOICE_MODEL_LANGUAGE` (English by default). Supported
languages are:
Arabic (`ar`), Czech (`cs`), German (`de`), English (`en`), Spanish (`es`),
French (`fr`), Hindi (`hi`), Hungarian (`hu`), Italian (`it`), Japanese (`ja`),
Korean (`ko`), Dutch (`nl`), Polish (`pl`), Portuguese (`pt`), Russian (`ru`),
Turkish (`tr`), or Chinese (`zh-cn`).

Run a real-model smoke test with an authorized WAV after installing dependencies
and accepting the CPML for non-commercial use:

```powershell
python -m scripts.generate_voice --reference .\reference.wav --text "A short voice cloning test." --output .\generated.wav --language en
```

The script uses the same preprocessing, model adapter, and output validation
as the Celery worker. It prints the output format, sample rate, duration, and
file size only after confirming the WAV is readable.
On Windows, the inference adapter decodes XTTS's canonical reference WAV with
soundfile to avoid requiring TorchCodec's FFmpeg shared DLLs for this local WAV.

`auto` selects CUDA when PyTorch can use it and otherwise uses CPU. The normal
`requirements-ml.txt` installs the CPU PyTorch/torchaudio extras required by
Coqui. For GPU deployments, first install a PyTorch/torchaudio build matching
the host CUDA runtime, then install `requirements-ml.txt` without replacing that
compatible build. GPU memory
requirements depend on precision, text length, and concurrency; allocate several
GB of VRAM and keep the worker concurrency at one initially. CPU inference is
supported but substantially slower and needs enough RAM for the model and
runtime; expect several GB of memory use. If GPU memory is exhausted, the job
fails explicitly and the worker log advises retrying with `VOICE_MODEL_DEVICE=cpu`.
No model weights are bundled, and no speed or quality benchmark is claimed here.

Each worker process loads the model once and serializes inference to avoid
concurrent GPU-memory spikes. Run one Celery worker process with concurrency one
per GPU to start; add workers only after measuring the actual model and hardware.
Reference recordings are limited to the configured duration after trimming,
must contain at least one second of non-silent audio, and are converted to
mono/16 kHz. Generated playback/download remains WAV (`audio/wav`) through the
existing authenticated endpoints.

## Evaluation

Install the opt-in evaluation dependencies:

```powershell
python -m pip install -r requirements-eval.txt
```

Compare a generated WAV to its source speaker recording:

```powershell
python scripts/evaluate_voice.py --reference reference.wav --generated generated.wav
```

The script reports ECAPA speaker-embedding cosine similarity plus signal
diagnostics (duration, RMS, peak, clipping, near-silence). Similarity is not an
identity probability, universal quality score, or proof of consent. If a
time-aligned clean recording of the *same words* is available, pass it as
`--quality-reference` to calculate PESQ and STOI; these metrics are not valid
when the reference text differs. Evaluation downloads SpeechBrain's pretrained
speaker encoder into `models/evaluation/`, which is ignored by Git.

## Consent and failure behavior

The existing API and task check sample ownership and `consent_confirmed` before
inference; this does not establish that the uploader owns or has permission to
clone a third party's voice. Obtain and retain appropriate consent, honor
takedown requests, and apply the product's retention policy. Failed model
loading, invalid/silent input, OOM, inference failures, and invalid output fail
the job; there is no fallback to a stock speaker or fabricated audio.
