"""
@file scripts/train_aurora.py
@description Train the «Aurora» wake word (Z6, ADR-067) on synthetic voices,
and measure it.

    python scripts/train_aurora.py --out aurora-out            # full run, CPU, about an hour
    python scripts/train_aurora.py --out aurora-out --quick    # a few minutes, to try the steps

1. Piper speaks «Aurora» in several voices (Italian and English, a
   many-speaker English voice for variety), at different speeds and
   expressiveness, with white, pink or brown noise at 5–25 dB.
2. The same voices speak sentences without the word, and words that sound
   close to it («ora», «allora», «Laura», «aurore», «autore»…): the
   negatives. One voice of each language is kept out of training.
   Generation 2: confusers are spoken inside the flow of the sentence, not
   only as isolated words, and the negative speech grows by half — the
   false alarms of the first model came from speech passing near the word.
3. Features as the page computes them (aurora_wake.py), a small network
   trained on them, exported to ONNX.
4. The measures, on what training did not see: the share of «Aurora»
   recognized (held-out voices) and the false alarms per hour (held-out
   speech, at each sensitivity of the VOCE page).

Out: aurora.onnx and report.json in --out. The model goes to
<AEHUB_VOICE_MODELS_DIR>/wake/aurora.onnx (the VOCE page says where).
The GitHub workflow «Train Aurora» runs this by hand and keeps both files.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))

import aurora_wake as aw  # noqa: E402

# Voices: (name, speakers to use). libritts_r has 904 speakers.
TRAIN_VOICES: List[Tuple[str, int]] = [
    ("it_IT-paola-medium", 1),
    ("en_US-libritts_r-medium", 60),
    ("en_US-lessac-medium", 1),
    ("en_GB-alba-medium", 1),
]
HELD_OUT_VOICES: List[Tuple[str, int]] = [("it_IT-riccardo-x_low", 1), ("en_US-amy-medium", 1)]
QUICK_TRAIN = [("it_IT-paola-medium", 1), ("en_US-libritts_r-medium", 6)]
QUICK_HELD_OUT = [("it_IT-riccardo-x_low", 1)]

WAKE_PHRASES = ["Aurora", "Aurora.", "Aurora!", "Aurora?", "Aurora,", "aurora"]
CONFUSERS = [
    "ora",
    "allora",
    "Laura",
    "aurore",
    "autore",
    "aula",
    "oro",
    "aurea",
    "Dora",
    "Flora",
    "a ora",
    "ancora",
    "dorata",
    "Aurelio",
    "Aurelia",
    "horror",
    "Laurora",
    "or a",
    "Cora",
    "a rare",
    "or are",
    "Lora",
    "auroral",
    "a roar",
    "aura",
    "auricolare",
    "auricolari",
    "un'ora",
    "all'ora",
    "aureola",
    "aureo",
    "aurico",
]
WORDS_IT = (
    "casa luce porta finestra cucina musica tempo domani oggi sera mattina accendi spegni apri chiudi "
    "dimmi quanto costa dove trovo il la un una che cosa come quando perché ricorda promemoria telefono "
    "lavoro riunione calendario posta messaggio scrivi leggi cerca pagina meteo pioggia sole vento "
    "temperatura grado volume alza abbassa canzone radio notizie ora minuti secondi ricetta pasta pizza"
).split()
WORDS_EN = (
    "house light door window kitchen music time tomorrow today evening morning turn on off open close "
    "tell me how much where find the a an what when why remind reminder phone work meeting calendar mail "
    "message write read search page weather rain sun wind temperature degree volume up down song radio "
    "news hour minutes seconds recipe pasta pizza"
).split()

SENSITIVITIES = {"low": 0.7, "medium": 0.5, "high": 0.35}


def log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def sentences(count: int, rng: random.Random) -> List[str]:
    out = []
    for _ in range(count):
        words = WORDS_IT if rng.random() < 0.5 else WORDS_EN
        out.append(" ".join(rng.choice(words) for _ in range(rng.randint(3, 12))).capitalize() + ".")
    return out


class Speaker:
    """Piper voices, loaded once, spoken at 16 kHz int16-scaled."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.voices: Dict[str, object] = {}

    def load(self, name: str):
        if name not in self.voices:
            from piper import PiperVoice
            from piper.download_voices import download_voice

            model = self.folder / f"{name}.onnx"
            if not model.is_file():
                log(f"downloading the voice {name}")
                download_voice(name, self.folder)
            self.voices[name] = PiperVoice.load(str(model))
        return self.voices[name]

    def say(self, name: str, text: str, speaker: int, rng: random.Random) -> np.ndarray:
        from piper import SynthesisConfig

        voice = self.load(name)
        config = SynthesisConfig(
            speaker_id=speaker if voice.config.num_speakers > 1 else None,
            length_scale=rng.uniform(0.8, 1.3),
            noise_scale=rng.uniform(0.4, 0.9),
            noise_w_scale=rng.uniform(0.5, 1.0),
            volume=rng.uniform(0.5, 1.0),
        )
        chunks = list(voice.synthesize(text, syn_config=config))
        audio = np.concatenate([chunk.audio_float_array for chunk in chunks]) if chunks else np.zeros(1)
        return aw.resample(audio, chunks[0].sample_rate if chunks else aw.SAMPLE_RATE)


def speaker_ids(speaker: Speaker, name: str, wanted: int, rng: random.Random) -> List[int]:
    total = speaker.load(name).config.num_speakers
    return rng.sample(range(total), min(wanted, total)) if total > 1 else [0]


def noisy(audio: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    kind = rng.choice(["white", "pink", "brown", "none"])
    return audio if kind == "none" else aw.add_noise(audio, float(rng.uniform(5, 25)), rng, str(kind))


def positive_windows(
    stream: aw.FeatureStream, audio: np.ndarray, rng: np.random.Generator
) -> Tuple[np.ndarray, np.ndarray]:
    """
    The word with silence before it and after it; the training windows are
    the ones that end just after the word (as the page scores it then). Also
    every score of the clip, for the recall.
    """
    before = int(rng.uniform(0.6, 1.2) * aw.SAMPLE_RATE)
    after = int(0.6 * aw.SAMPLE_RATE)
    clip = np.concatenate([np.zeros(before + aw.FEATURES * aw.CHUNK, np.float32), audio, np.zeros(after, np.float32)])
    clip = noisy(clip, rng)
    stream.reset()
    all_windows = aw.windows(stream.push(clip))
    # Window i ends at the chunk (i + FEATURES + WARMUP) of the clip.
    word_end = (before + aw.FEATURES * aw.CHUNK + len(audio)) / aw.CHUNK
    ends = np.arange(len(all_windows)) + aw.FEATURES + aw.WARMUP_SCORES
    near = (ends >= word_end) & (ends <= word_end + 0.4 * aw.SAMPLE_RATE / aw.CHUNK)
    return all_windows[near], all_windows


def negative_windows(stream: aw.FeatureStream, audio: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    stream.reset()
    return aw.windows(stream.push(noisy(audio, rng)))


def build(
    speaker: Speaker,
    stream: aw.FeatureStream,
    voices: Sequence[Tuple[str, int]],
    takes: int,
    negatives_seconds: float,
    seed: int,
) -> Dict[str, object]:
    rng = random.Random(seed)
    nrng = np.random.default_rng(seed)
    positives: List[np.ndarray] = []
    clip_windows: List[np.ndarray] = []
    negatives: List[np.ndarray] = []
    negative_steps = 0
    for name, wanted in voices:
        ids = speaker_ids(speaker, name, wanted, rng)
        log(f"{name}: {len(ids)} speakers")
        for speaker_id in ids:
            for _ in range(max(1, takes // len(ids))):
                near, every = positive_windows(
                    stream, speaker.say(name, rng.choice(WAKE_PHRASES), speaker_id, rng), nrng
                )
                positives.append(near)
                clip_windows.append(every)
            for word in rng.sample(CONFUSERS, 4):
                negatives.append(negative_windows(stream, speaker.say(name, word, speaker_id, rng), nrng))
        spoken = 0.0
        while spoken < negatives_seconds / len(voices):
            text = " ".join(sentences(4, rng))
            # Gen 2: a confuser inside the flow of the sentence (60%), or
            # appended at the end — the false alarms of the first model came
            # from speech that passes near the word, not from the word alone.
            roll = rng.random()
            if roll < 0.6:
                parts = text.split(" ")
                at = rng.randrange(1, max(2, len(parts) - 1))
                text = " ".join(parts[:at] + [rng.choice(CONFUSERS)] + parts[at:])
            elif roll < 0.9:
                text += " " + rng.choice(CONFUSERS) + "."
            audio = speaker.say(name, text, rng.choice(ids), rng)
            spoken += len(audio) / aw.SAMPLE_RATE
            found = negative_windows(stream, audio, nrng)
            negatives.append(found)
            negative_steps += len(found)
    return {
        "positives": np.concatenate(positives) if positives else np.zeros((0, aw.FEATURES, aw.EMBEDDING)),
        "clips": clip_windows,
        "negatives": np.concatenate(negatives) if negatives else np.zeros((0, aw.FEATURES, aw.EMBEDDING)),
        "negative_steps": negative_steps,
    }


def measure(model: aw.WordModel, held_out: Dict[str, object]) -> Dict[str, object]:
    clip_scores = [model.scores(windows) for windows in held_out["clips"]]
    negative_scores = model.scores(held_out["negatives"]) if len(held_out["negatives"]) else np.zeros(0)
    steps = int(held_out["negative_steps"])
    out: Dict[str, object] = {
        "spoken_words": len(clip_scores),
        "speech_without_the_word_hours": round(steps * aw.STEP_SECONDS / 3600, 3),
    }
    for name, threshold in SENSITIVITIES.items():
        out[name] = {
            "threshold": threshold,
            "recognized_percent": round(100 * aw.recall(clip_scores, threshold), 1),
            "false_alarms_per_hour": round(aw.per_hour(aw.false_alarms(negative_scores, threshold), steps), 2),
        }
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--voices", type=Path, default=None, help="where the Piper voices are (downloaded if missing)")
    parser.add_argument("--quick", action="store_true", help="few samples: a try of the steps, not a model to use")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    voices_dir = args.voices or args.out / "voices"
    voices_dir.mkdir(parents=True, exist_ok=True)

    import os

    os.environ.setdefault("AEHUB_VOICE_MODELS_DIR", str(args.out / "models"))
    from app.voice import wake

    mel, embed = aw.onnx_models(str(wake.model_path("melspectrogram")), str(wake.model_path("embedding_model")))
    stream = aw.FeatureStream(mel, embed)
    speaker = Speaker(voices_dir)

    train_voices, held_voices = (QUICK_TRAIN, QUICK_HELD_OUT) if args.quick else (TRAIN_VOICES, HELD_OUT_VOICES)
    takes, train_seconds, held_seconds, epochs = (24, 120, 120, 5) if args.quick else (600, 5400, 5400, 40)

    started = time.monotonic()
    log("training samples")
    train = build(speaker, stream, train_voices, takes, train_seconds, args.seed)
    log("held-out samples")
    held = build(speaker, stream, held_voices, max(takes // 4, 12), held_seconds, args.seed + 1)

    x = np.concatenate([train["positives"], train["negatives"]])
    y = np.concatenate([np.ones(len(train["positives"])), np.zeros(len(train["negatives"]))])
    log(f"training on {len(train['positives'])} positive and {len(train['negatives'])} negative windows")
    model = aw.WordModel()
    # All negatives together weigh twice the positives: a false alarm costs more than a miss.
    model.train(
        x, y, epochs=epochs, negative_weight=2 * len(train["positives"]) / max(1, len(train["negatives"])), log=log
    )

    model_path = args.out / "aurora.onnx"
    model.export_onnx(str(model_path))
    report = {
        "model": model_path.name,
        "quick": args.quick,
        "generation": 1 if args.quick else 2,
        "voices": {"train": [name for name, _ in train_voices], "held_out": [name for name, _ in held_voices]},
        "windows": {"positive": int(len(train["positives"])), "negative": int(len(train["negatives"]))},
        "held_out": measure(model, held),
        "minutes": round((time.monotonic() - started) / 60, 1),
    }
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    log(json.dumps(report["held_out"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
