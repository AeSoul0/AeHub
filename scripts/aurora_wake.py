"""
@file scripts/aurora_wake.py
@description The parts of the «Aurora» wake word training (Z6, ADR-067) that
need no voice and no network: the browser's feature pipeline in Python, the
small network, its export to ONNX, and the two measures.

The model scores exactly what the Nucleo computes in the page (wake.ts):
- the microphone at 16 kHz, int16-scaled, in chunks of 1280 samples with
  the 480 before them;
- openWakeWord's melspectrogram model, frames transformed as x / 10 + 2,
  the last 76 frames (starting as ones);
- openWakeWord's embedding model: one vector of 96 per chunk;
- the word model: the last 16 vectors -> a score from 0 to 1.

Only the last step is trained here: a network of 1536 -> 64 -> 64 -> 1, in
numpy, written as an ONNX graph with input [1, 16, 96] and output [1, 1].

train_aurora.py uses these with Piper voices to make the samples.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence

import numpy as np

SAMPLE_RATE = 16000
CHUNK = 1280
MEL_CONTEXT = 480
MEL_BINS = 32
MEL_WINDOW = 76
EMBEDDING = 96
FEATURES = 16
WARMUP_SCORES = 5
STEP_SECONDS = CHUNK / SAMPLE_RATE

Model = Callable[[np.ndarray], np.ndarray]


def resample(audio: np.ndarray, from_rate: int, to_rate: int = SAMPLE_RATE) -> np.ndarray:
    """
    Float audio in [-1, 1] at `from_rate` to `to_rate`, int16-scaled, as the
    browser's Resampler does it: a moving average as low-pass, then linear
    interpolation.
    """
    audio = np.asarray(audio, dtype=np.float64)
    if from_rate != to_rate:
        width = max(1, round(from_rate / to_rate))
        if width > 1:
            audio = np.convolve(audio, np.ones(width) / width, mode="full")[: len(audio)]
        positions = np.arange(0, len(audio) - 1, from_rate / to_rate)
        audio = np.interp(positions, np.arange(len(audio)), audio)
    return np.clip(np.round(audio * 32767), -32768, 32767).astype(np.float32)


class FeatureStream:
    """The browser's pipeline up to the embeddings: one vector of 96 per chunk."""

    def __init__(self, mel: Model, embed: Model) -> None:
        self.mel_model = mel
        self.embed_model = embed
        self.reset()

    def reset(self) -> None:
        self.pending = np.zeros(0, dtype=np.float32)
        self.context = np.zeros(0, dtype=np.float32)
        self.frames = np.ones((MEL_WINDOW, MEL_BINS), dtype=np.float32)

    def push(self, samples: np.ndarray) -> List[np.ndarray]:
        self.pending = np.concatenate([self.pending, np.asarray(samples, dtype=np.float32)])
        out = []
        while len(self.pending) >= CHUNK:
            chunk, self.pending = self.pending[:CHUNK], self.pending[CHUNK:]
            data = np.concatenate([self.context, chunk])
            self.context = data[-MEL_CONTEXT:]
            raw = np.asarray(self.mel_model(data), dtype=np.float32).reshape(-1, MEL_BINS)
            self.frames = np.concatenate([self.frames, raw / 10 + 2])[-MEL_WINDOW:]
            out.append(
                np.asarray(self.embed_model(self.frames.reshape(1, MEL_WINDOW, MEL_BINS, 1)), dtype=np.float32).reshape(
                    EMBEDDING
                )
            )
        return out


def windows(embeddings: Sequence[np.ndarray]) -> np.ndarray:
    """
    The inputs of the word model, one per chunk once 16 vectors are there:
    [n, 16, 96]. The first WARMUP_SCORES are left out, as the browser zeroes them.
    """
    if len(embeddings) < FEATURES:
        return np.zeros((0, FEATURES, EMBEDDING), dtype=np.float32)
    stacked = np.stack(embeddings)
    out = np.stack([stacked[end - FEATURES : end] for end in range(FEATURES, len(stacked) + 1)])
    return out[WARMUP_SCORES:]


def onnx_models(mel_path: str, embed_path: str):
    """openWakeWord's two shared models on onnxruntime, as functions."""
    import onnxruntime as ort

    def run(path: str) -> Model:
        session = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
        name = session.get_inputs()[0].name

        def call(data: np.ndarray) -> np.ndarray:
            data = np.asarray(data, dtype=np.float32)
            if data.ndim == 1:
                data = data.reshape(1, -1)
            return session.run(None, {name: data})[0]

        return call

    return run(mel_path), run(embed_path)


# THE WORD MODEL


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(x, -40, 40)))


@dataclass
class WordModel:
    """1536 -> hidden -> hidden -> 1, ReLU, sigmoid at the end."""

    hidden: int = 64
    seed: int = 7
    layers: List[np.ndarray] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.layers:
            rng = np.random.default_rng(self.seed)
            sizes = [FEATURES * EMBEDDING, self.hidden, self.hidden, 1]
            for size_in, size_out in zip(sizes, sizes[1:], strict=False):
                self.layers.append(rng.normal(0, np.sqrt(2 / size_in), (size_in, size_out)).astype(np.float32))
                self.layers.append(np.zeros(size_out, dtype=np.float32))

    def _forward(self, x: np.ndarray):
        activations = [x.reshape(len(x), -1)]
        for index in range(0, len(self.layers), 2):
            z = activations[-1] @ self.layers[index] + self.layers[index + 1]
            activations.append(np.maximum(z, 0) if index < len(self.layers) - 2 else z)
        return activations

    def scores(self, x: np.ndarray) -> np.ndarray:
        return _sigmoid(self._forward(np.asarray(x, dtype=np.float32))[-1]).reshape(-1)

    def train(
        self,
        x: np.ndarray,
        y: np.ndarray,
        epochs: int = 30,
        batch: int = 256,
        rate: float = 1e-3,
        negative_weight: float = 1.0,
        seed: int = 7,
        log: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Adam on binary cross-entropy; negatives weigh `negative_weight` (false alarms cost more)."""
        rng = np.random.default_rng(seed)
        x = np.asarray(x, dtype=np.float32).reshape(len(x), -1)
        y = np.asarray(y, dtype=np.float32).reshape(-1)
        weights = np.where(y > 0.5, 1.0, negative_weight).astype(np.float32)
        moments = [np.zeros_like(layer) for layer in self.layers]
        squares = [np.zeros_like(layer) for layer in self.layers]
        step = 0
        for epoch in range(epochs):
            order = rng.permutation(len(x))
            for start in range(0, len(x), batch):
                pick = order[start : start + batch]
                activations = self._forward(x[pick])
                # d(loss)/d(logit) of weighted binary cross-entropy.
                grad = ((_sigmoid(activations[-1]).reshape(-1) - y[pick]) * weights[pick] / len(pick)).reshape(-1, 1)
                grads: List[np.ndarray] = [np.zeros(0)] * len(self.layers)
                for index in range(len(self.layers) - 2, -1, -2):
                    grads[index] = activations[index // 2].T @ grad
                    grads[index + 1] = grad.sum(axis=0)
                    if index:
                        grad = (grad @ self.layers[index].T) * (activations[index // 2] > 0)
                step += 1
                for i, gradient in enumerate(grads):
                    moments[i] = 0.9 * moments[i] + 0.1 * gradient
                    squares[i] = 0.999 * squares[i] + 0.001 * gradient**2
                    corrected = moments[i] / (1 - 0.9**step)
                    scale = squares[i] / (1 - 0.999**step)
                    self.layers[i] -= (rate * corrected / (np.sqrt(scale) + 1e-8)).astype(np.float32)
            if log:
                log(f"epoch {epoch + 1}/{epochs}")

    def export_onnx(self, path: str) -> None:
        """The graph the browser runs: input [1, 16, 96], output [1, 1]."""
        import onnx
        from onnx import TensorProto, helper, numpy_helper

        nodes = [helper.make_node("Reshape", ["input", "shape"], ["flat"])]
        initializers = [numpy_helper.from_array(np.array([-1, FEATURES * EMBEDDING], dtype=np.int64), "shape")]
        previous = "flat"
        last = len(self.layers) // 2 - 1
        for number in range(len(self.layers) // 2):
            weight, bias = f"w{number}", f"b{number}"
            initializers += [
                numpy_helper.from_array(self.layers[2 * number], weight),
                numpy_helper.from_array(self.layers[2 * number + 1], bias),
            ]
            output = f"z{number}"
            nodes.append(helper.make_node("Gemm", [previous, weight, bias], [output]))
            if number < last:
                nodes.append(helper.make_node("Relu", [output], [f"a{number}"]))
                previous = f"a{number}"
            else:
                nodes.append(helper.make_node("Sigmoid", [output], ["score"]))
        graph = helper.make_graph(
            nodes,
            "aurora",
            [helper.make_tensor_value_info("input", TensorProto.FLOAT, [1, FEATURES, EMBEDDING])],
            [helper.make_tensor_value_info("score", TensorProto.FLOAT, [1, 1])],
            initializers,
        )
        model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)], producer_name="aehub")
        model.ir_version = 8
        onnx.checker.check_model(model)
        onnx.save(model, path)


# THE MEASURES


def recall(clip_scores: Sequence[np.ndarray], threshold: float) -> float:
    """Share of the spoken words that reach the threshold at least once."""
    if not clip_scores:
        return 0.0
    return float(np.mean([bool(len(scores)) and float(np.max(scores)) >= threshold for scores in clip_scores]))


def false_alarms(scores: np.ndarray, threshold: float, cooldown_seconds: float = 2.0) -> int:
    """Triggers on audio without the word, with the browser's pause after each (WakeTrigger)."""
    count = 0
    quiet_until = -1.0
    for index, score in enumerate(scores):
        now = index * STEP_SECONDS
        if now >= quiet_until and score >= threshold:
            count += 1
            quiet_until = now + cooldown_seconds
    return count


def per_hour(count: int, steps: int) -> float:
    hours = steps * STEP_SECONDS / 3600
    return count / hours if hours else 0.0


def add_noise(audio: np.ndarray, snr_db: float, rng: np.random.Generator, kind: str = "white") -> np.ndarray:
    """Int16-scaled audio with noise at a signal-to-noise ratio (white, pink or brown)."""
    noise = rng.normal(0, 1, len(audio))
    if kind in ("pink", "brown"):
        spectrum = np.fft.rfft(noise)
        frequencies = np.maximum(np.fft.rfftfreq(len(noise)), 1 / len(noise))
        spectrum /= np.sqrt(frequencies) if kind == "pink" else frequencies
        noise = np.fft.irfft(spectrum, len(noise))
    signal_power = float(np.mean(audio.astype(np.float64) ** 2)) or 1.0
    noise *= np.sqrt(signal_power / (10 ** (snr_db / 10)) / (np.mean(noise**2) or 1.0))
    return np.clip(audio + noise, -32768, 32767).astype(np.float32)
