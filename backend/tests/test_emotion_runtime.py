import threading
import time

from app.services.emotion import runtime


class CountingEmbedder:
    model_name = "counting"

    def __init__(self) -> None:
        self.build_count = 0

    def embed(self, text: str) -> list[float]:
        return [1.0, 0.0, 0.0]

    def embed_texts(self, texts):
        self.build_count += 1
        time.sleep(0.05)
        return [self.embed(t) for t in list(texts)]


class BrokenEmbedder:
    model_name = "broken"

    def embed(self, text: str) -> list[float]:
        return [1.0]

    def embed_texts(self, texts):
        raise RuntimeError("cannot embed")


def _reset(monkeypatch) -> None:
    monkeypatch.setattr(runtime, "_emotion_classifier", None)
    monkeypatch.setattr(runtime, "_emotion_classifier_key", None)


def test_none_embedder_returns_none(monkeypatch) -> None:
    _reset(monkeypatch)
    assert runtime.get_emotion_semantic_classifier(None, threshold=0.6) is None


def test_same_key_reuses_instance(monkeypatch) -> None:
    _reset(monkeypatch)
    embedder = CountingEmbedder()
    first = runtime.get_emotion_semantic_classifier(embedder, threshold=0.6)
    second = runtime.get_emotion_semantic_classifier(embedder, threshold=0.6)
    assert first is second
    assert embedder.build_count == 1


def test_threshold_change_rebuilds(monkeypatch) -> None:
    _reset(monkeypatch)
    embedder = CountingEmbedder()
    runtime.get_emotion_semantic_classifier(embedder, threshold=0.6)
    runtime.get_emotion_semantic_classifier(embedder, threshold=0.7)
    assert embedder.build_count == 2


def test_build_failure_returns_none(monkeypatch) -> None:
    _reset(monkeypatch)
    assert runtime.get_emotion_semantic_classifier(BrokenEmbedder(), threshold=0.6) is None


def test_concurrent_first_call_builds_once(monkeypatch) -> None:
    _reset(monkeypatch)
    embedder = CountingEmbedder()
    results: list[object] = []

    def worker() -> None:
        results.append(runtime.get_emotion_semantic_classifier(embedder, threshold=0.6))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert embedder.build_count == 1
    assert len({id(item) for item in results}) == 1


def test_margin_change_rebuilds(monkeypatch) -> None:
    _reset(monkeypatch)
    embedder = CountingEmbedder()
    runtime.get_emotion_semantic_classifier(embedder, threshold=0.6, margin=None)
    runtime.get_emotion_semantic_classifier(embedder, threshold=0.6, margin=0.05)
    assert embedder.build_count == 2


def test_build_failure_does_not_poison_cache(monkeypatch) -> None:
    _reset(monkeypatch)
    assert runtime.get_emotion_semantic_classifier(BrokenEmbedder(), threshold=0.6) is None
    good = CountingEmbedder()
    assert runtime.get_emotion_semantic_classifier(good, threshold=0.6) is not None
    assert good.build_count == 1
