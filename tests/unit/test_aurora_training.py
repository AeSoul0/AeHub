"""
@file tests/unit/test_aurora_training.py
@description Z6 (ADR-067): the parts of the Aurora training that need no
voice and no network. The features follow the browser's pipeline step by
step; the network learns, and its ONNX file scores as it does in numpy with
the shapes the page uses; the two measures count as the page triggers.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("aurora_wake", ROOT / "scripts" / "aurora_wake.py")
aw = importlib.util.module_from_spec(spec)
sys.modules["aurora_wake"] = aw
spec.loader.exec_module(aw)


def test_resampling_to_16_khz_int16_scaled():
    seconds = 0.5
    tone = np.sin(2 * np.pi * 440 * np.arange(int(22050 * seconds)) / 22050)
    out = aw.resample(tone, 22050)
    assert abs(len(out) - 16000 * seconds) <= 2
    assert 30000 < np.max(np.abs(out)) <= 32767


def test_the_feature_stream_follows_the_browser():
    seen = []

    def mel(data):
        seen.append(len(data.reshape(-1)))
        return np.full((1, 1, 8, aw.MEL_BINS), 10.0, dtype=np.float32)

    def embed(window):
        assert window.shape == (1, aw.MEL_WINDOW, aw.MEL_BINS, 1)
        # The frames transformed as x / 10 + 2: 10 -> 3, the starting ones stay 1.
        return np.full(aw.EMBEDDING, window.mean(), dtype=np.float32)

    stream = aw.FeatureStream(mel, embed)
    embeddings = stream.push(np.zeros(aw.CHUNK * 3 + 100, dtype=np.float32))

    assert len(embeddings) == 3
    # The first chunk alone, then each with the 480 samples before it.
    assert seen == [aw.CHUNK, aw.CHUNK + aw.MEL_CONTEXT, aw.CHUNK + aw.MEL_CONTEXT]
    assert embeddings[0][0] == pytest.approx((8 * 3 + 68 * 1) / 76)
    assert len(stream.push(np.zeros(aw.CHUNK - 100, dtype=np.float32))) == 1


def test_windows_skip_the_warmup_like_the_page():
    embeddings = [np.full(aw.EMBEDDING, i, dtype=np.float32) for i in range(30)]
    out = aw.windows(embeddings)
    assert out.shape == (30 - aw.FEATURES + 1 - aw.WARMUP_SCORES, aw.FEATURES, aw.EMBEDDING)
    # The first kept window ends at the 16 + 5 = 21st vector.
    assert out[0, -1, 0] == aw.FEATURES + aw.WARMUP_SCORES - 1
    assert aw.windows(embeddings[:10]).shape[0] == 0


def _data(rng, count):
    positives = rng.normal(0.5, 0.3, (count, aw.FEATURES, aw.EMBEDDING))
    negatives = rng.normal(-0.5, 0.3, (count * 4, aw.FEATURES, aw.EMBEDDING))
    return positives.astype(np.float32), negatives.astype(np.float32)


def test_the_word_model_learns_and_its_onnx_scores_the_same(tmp_path):
    pytest.importorskip("onnx")
    import onnxruntime as ort

    rng = np.random.default_rng(1)
    positives, negatives = _data(rng, 200)
    model = aw.WordModel(hidden=16)
    x = np.concatenate([positives, negatives])
    y = np.concatenate([np.ones(len(positives)), np.zeros(len(negatives))])
    model.train(x, y, epochs=5, negative_weight=0.5)

    test_pos, test_neg = _data(np.random.default_rng(2), 50)
    assert np.mean(model.scores(test_pos) > 0.5) > 0.95
    assert np.mean(model.scores(test_neg) > 0.5) < 0.05

    path = tmp_path / "aurora.onnx"
    model.export_onnx(str(path))
    session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    # As the page runs it: one window [1, 16, 96], the score is the first value.
    sample = test_pos[:1]
    output = session.run(None, {session.get_inputs()[0].name: sample})[0]
    assert output.shape == (1, 1)
    assert output[0][0] == pytest.approx(model.scores(sample)[0], abs=1e-5)


def test_false_alarms_count_as_the_page_triggers():
    step = aw.STEP_SECONDS
    scores = np.zeros(int(10 / step))
    # Two loud moments 0.5 s apart: one trigger (2 s pause), then one more later.
    scores[[10, 16, 100]] = 0.9
    assert aw.false_alarms(scores, 0.5) == 2
    assert aw.false_alarms(scores, 0.95) == 0
    assert aw.per_hour(2, int(3600 / step)) == pytest.approx(2.0)


def test_recall_is_the_share_of_words_heard():
    clips = [np.array([0.1, 0.8]), np.array([0.2, 0.3]), np.array([])]
    assert aw.recall(clips, 0.5) == pytest.approx(1 / 3)
