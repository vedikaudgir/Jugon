#!/usr/bin/env python
"""Evaluate XTTS speaker similarity and optional paired-reference audio quality."""

import argparse
import json
from pathlib import Path

import numpy as np
import soundfile

_SAMPLE_RATE = 16000


def load_mono(path: Path) -> np.ndarray:
    audio, sample_rate = soundfile.read(path, dtype="float32", always_2d=True)
    if audio.shape[0] == 0 or not np.isfinite(audio).all():
        raise ValueError(f"{path} contains empty or invalid audio.")
    mono = audio.mean(axis=1)
    if sample_rate != _SAMPLE_RATE:
        from scipy.signal import resample_poly

        divisor = np.gcd(sample_rate, _SAMPLE_RATE)
        mono = resample_poly(
            mono, _SAMPLE_RATE // divisor, sample_rate // divisor
        ).astype(np.float32)
    return mono


def audio_diagnostics(audio: np.ndarray) -> dict[str, float]:
    peak = float(np.max(np.abs(audio)))
    return {
        "duration_seconds": round(len(audio) / _SAMPLE_RATE, 3),
        "rms": float(np.sqrt(np.mean(np.square(audio, dtype=np.float64)))),
        "peak": peak,
        "clipped_sample_fraction": float(np.mean(np.abs(audio) >= 0.999)),
        "near_silence_fraction": float(np.mean(np.abs(audio) < 0.001)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path, help="Reference speaker recording")
    parser.add_argument("--generated", required=True, type=Path, help="Generated XTTS WAV")
    parser.add_argument(
        "--quality-reference",
        type=Path,
        help="Optional clean recording of the exact generated words for PESQ/STOI",
    )
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("models/evaluation"),
        help="Local cache for the pretrained SpeechBrain speaker encoder",
    )
    args = parser.parse_args()
    try:
        import torch
        import torch.nn.functional as functional
        from speechbrain.inference.speaker import EncoderClassifier
    except ImportError as exc:
        parser.error(f"Install requirements-eval.txt to evaluate speakers: {exc}")
    if args.device == "cuda" and not torch.cuda.is_available():
        parser.error("--device=cuda was requested but CUDA is unavailable")
    device = "cuda" if args.device == "cuda" or (
        args.device == "auto" and torch.cuda.is_available()
    ) else "cpu"

    reference = load_mono(args.reference)
    generated = load_mono(args.generated)
    args.cache_dir.mkdir(parents=True, exist_ok=True)
    encoder = EncoderClassifier.from_hparams(
        source="speechbrain/spkrec-ecapa-voxceleb",
        savedir=str(args.cache_dir),
        run_opts={"device": device},
    )
    with torch.inference_mode():
        reference_embedding = encoder.encode_batch(torch.from_numpy(reference).unsqueeze(0))
        generated_embedding = encoder.encode_batch(torch.from_numpy(generated).unsqueeze(0))
        cosine = functional.cosine_similarity(
            reference_embedding.reshape(1, -1), generated_embedding.reshape(1, -1)
        ).item()

    report: dict[str, object] = {
        "speaker_embedding_cosine_similarity": cosine,
        "generated_audio_diagnostics": audio_diagnostics(generated),
        "interpretation": (
            "Cosine similarity is an embedding-based comparison, not a calibrated "
            "identity probability or a universal pass threshold."
        ),
    }
    if args.quality_reference:
        clean = load_mono(args.quality_reference)
        if clean.size != generated.size:
            parser.error(
                "--quality-reference must be time-aligned and the same duration as --generated"
            )
        try:
            from pesq import pesq
            from pystoi import stoi
        except ImportError as exc:
            parser.error(f"Install requirements-eval.txt to compute PESQ/STOI: {exc}")
        report["paired_quality"] = {
            "pesq_wideband": float(pesq(_SAMPLE_RATE, clean, generated, "wb")),
            "stoi": float(stoi(clean, generated, _SAMPLE_RATE, extended=False)),
            "note": "PESQ/STOI are meaningful only for aligned recordings of the same words.",
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
