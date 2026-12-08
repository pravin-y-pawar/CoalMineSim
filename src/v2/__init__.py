"""
Coal mine sensor simulator v2.

Quick use:
    from src.v2 import load_config, generate_episode
    cfg = load_config()
    ep = generate_episode(cfg, "methane_leak", duration_minutes=480, seed=1)
    ep.clean, ep.noisy, ep.faults, ep.labels
"""

from .config import FAULT_TYPES, SimConfig, load_config, scale_faults
from .episode import Episode, generate_episode
from .faults import DRIFT, FAULT_BITS, INVALID, MISSING, SPIKE, STUCK, decode_mask

__all__ = [
    "load_config", "scale_faults", "SimConfig", "FAULT_TYPES",
    "generate_episode", "Episode",
    "DRIFT", "SPIKE", "STUCK", "MISSING", "INVALID", "FAULT_BITS", "decode_mask",
]
__version__ = "2.5.0"
