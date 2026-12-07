from pathlib import Path

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).with_name("providers.yaml")

_PROVIDER_KEYS = {"name", "failure_rate", "malformed_rate",
                  "input_cost_per_1m", "output_cost_per_1m"}

# load the config and validate it at import time, so that the app fails fast if the config is bad
def load_config(path: str | Path | None = None) -> dict:
    """Load and validate the YAML config. Raises ValueError on bad config."""
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    with open(path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    _validate(config)
    return config

# validate the config and raise ValueError if it's bad.
def _validate(config: dict) -> None:
    if not isinstance(config, dict) or "providers" not in config:
        raise ValueError("config must contain a 'providers' section")

    for role in ("primary", "fallback"):
        p = config["providers"].get(role)
        if p is None:
            raise ValueError(f"missing provider: {role}")
        missing = _PROVIDER_KEYS - p.keys()
        if missing:
            raise ValueError(f"provider '{role}' missing keys: {sorted(missing)}")
        for rate in ("failure_rate", "malformed_rate"):
            if not 0.0 <= p[rate] <= 1.0:
                raise ValueError(f"{role}.{rate} must be in [0, 1], got {p[rate]}")
        for price in ("input_cost_per_1m", "output_cost_per_1m"):
            if p[price] < 0:
                raise ValueError(f"{role}.{price} must be >= 0")

    config.setdefault("seed", 42)
    config.setdefault("client", {})