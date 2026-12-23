"""Demo-only ASGI entrypoint: disable research sample recording in this process."""
from app.services.evolution.recorder import EvolutionSampleRecorder


async def _disabled(*_args, **_kwargs):
    return None


EvolutionSampleRecorder.record_interaction = _disabled
EvolutionSampleRecorder.record_failure = _disabled
EvolutionSampleRecorder.attach_feedback = staticmethod(_disabled)

from main import app  # noqa: E402
