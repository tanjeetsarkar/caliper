from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class CancellationObservation:
    warehouse_interrupted: bool = False


warehouse_cancellation: ContextVar[CancellationObservation | None] = ContextVar(
    "warehouse_cancellation", default=None
)


def record_warehouse_interruption() -> None:
    observation = warehouse_cancellation.get()
    if observation is not None:
        observation.warehouse_interrupted = True
