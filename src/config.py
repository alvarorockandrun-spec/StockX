"""Central configuration loader.

Loads ``config.yaml`` once and exposes it through a small attribute-access
wrapper so the rest of the codebase can write ``cfg.risk.atr_stop_multiplier``
instead of chained dictionary lookups, while still supporting ``.get()`` with
defaults.

Design notes
------------
* There is a single source of truth (``config.yaml``). No module hardcodes a
  tunable value; they all read it from here.
* Directories declared in the config (logs/cache/data) are created on load so
  downstream code never has to guard against missing folders.
* ``load_config()`` is memoised — every module calls it and gets the same
  object, so an edit-and-rerun cycle is all that is needed to retune the system.
"""

from __future__ import annotations

import os
import logging
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml


log = logging.getLogger("ibex.config")

# Project root = parent of the ``src`` package directory.
ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT_DIR / "config.yaml"


def user_file(relative: str) -> Path:
    """Where a file of the user's own records lives.

    ANALYZER_USER_DIR moves all of them elsewhere, so that tests and trial runs
    can never touch the real portfolio or watchlist.
    """
    base = os.environ.get("ANALYZER_USER_DIR")
    return (Path(base) if base else ROOT_DIR) / relative


# Optional overrides written by the self-learning auto-tuner. Deep-merged over
# config.yaml when present, so tuned parameters apply without rewriting (and
# destroying the comments in) the base file. Delete it to revert to defaults.
OVERRIDES_PATH = ROOT_DIR / "config.overrides.yaml"


class ConfigNode:
    """Thin attribute/item-access wrapper around nested dict/list config.

    Dictionaries become ``ConfigNode`` instances (so ``node.key`` works);
    lists are wrapped element-wise; scalars are returned as-is. Both
    ``node.key`` and ``node["key"]`` work, and ``node.get("key", default)``
    mirrors ``dict.get`` for optional parameters.
    """

    __slots__ = ("_data",)

    def __init__(self, data: dict[str, Any]):
        self._data = data

    def __getattr__(self, item: str) -> Any:
        try:
            return _wrap(self._data[item])
        except KeyError as exc:
            raise AttributeError(
                f"Config key '{item}' not found. Available keys: "
                f"{list(self._data.keys())}"
            ) from exc

    def __getitem__(self, item: str) -> Any:
        return _wrap(self._data[item])

    def __contains__(self, item: str) -> bool:
        return item in self._data

    def get(self, item: str, default: Any = None) -> Any:
        if item in self._data:
            return _wrap(self._data[item])
        return default

    def keys(self):
        return self._data.keys()

    def items(self):
        return ((k, _wrap(v)) for k, v in self._data.items())

    def to_dict(self) -> dict[str, Any]:
        """Return the raw (unwrapped) underlying dictionary."""
        return self._data

    def __repr__(self) -> str:
        return f"ConfigNode({list(self._data.keys())})"


def _wrap(value: Any) -> Any:
    if isinstance(value, dict):
        return ConfigNode(value)
    if isinstance(value, list):
        return [_wrap(v) for v in value]
    return value


@lru_cache(maxsize=4)
def load_config(path: str | os.PathLike | None = None) -> ConfigNode:
    """Load and cache the configuration.

    Parameters
    ----------
    path:
        Optional explicit path. Defaults to ``<project root>/config.yaml``.
    """
    env_path = os.environ.get("IBEX_CONFIG_PATH") if path is None else None
    cfg_path = Path(path or env_path) if (path or env_path) else DEFAULT_CONFIG_PATH
    if not cfg_path.exists():
        raise FileNotFoundError(
            f"Configuration file not found at {cfg_path}. "
            "Copy config.yaml to the project root and edit it."
        )
    with open(cfg_path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, dict):
        raise ValueError(f"Configuration root in {cfg_path} must be a YAML mapping")

    # Merge auto-tuner overrides on top of the base config, if present.
    if path is None and env_path is None and OVERRIDES_PATH.exists():
        try:
            with open(OVERRIDES_PATH, "r", encoding="utf-8") as fh:
                overrides = yaml.safe_load(fh) or {}
            candidate = deepcopy(raw)
            _deep_merge(candidate, overrides)
            _validate_config(candidate)
            raw = candidate
        except Exception as exc:  # noqa: BLE001 - base config remains usable
            log.warning("Ignoring invalid config overrides at %s: %s", OVERRIDES_PATH, exc)

    _validate_config(raw)
    node = ConfigNode(raw)
    _ensure_directories(node)
    return node


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge ``override`` into ``base`` in place."""
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], val)
        else:
            base[key] = val
    return base


def _validate_config(raw: dict[str, Any]) -> None:
    """Validate high-impact invariants before calculations start."""
    required = ("general", "symbols", "timeframes", "indicators", "scoring", "risk")
    missing = [key for key in required if key not in raw]
    if missing:
        raise ValueError(f"Missing required configuration sections: {missing}")

    symbols = raw["symbols"]
    if not isinstance(symbols, list) or not symbols:
        raise ValueError("symbols must be a non-empty list")
    tickers = [str(s.get("ticker", "")).strip() for s in symbols if isinstance(s, dict)]
    if len(tickers) != len(symbols) or any(not t for t in tickers):
        raise ValueError("Every symbol needs a non-empty ticker")
    if len(set(tickers)) != len(tickers):
        raise ValueError("Symbol tickers must be unique")

    enabled_weights = []
    for name, tf in raw["timeframes"].items():
        if float(tf.get("seconds", 0)) <= 0:
            raise ValueError(f"timeframes.{name}.seconds must be positive")
        weight = float(tf.get("weight", 0))
        if weight < 0:
            raise ValueError(f"timeframes.{name}.weight cannot be negative")
        if bool(tf.get("enabled", False)):
            enabled_weights.append(weight)
    if not enabled_weights or sum(enabled_weights) <= 0:
        raise ValueError("At least one enabled timeframe with positive total weight is required")

    ind = raw["indicators"]
    periods = list(ind.get("ema_periods", []))
    period_keys = ("rsi_period", "macd_fast", "macd_slow", "macd_signal",
                   "bb_period", "atr_period", "adx_period", "stoch_k")
    if not periods or any(int(p) <= 0 for p in periods):
        raise ValueError("indicators.ema_periods must contain positive integers")
    for key in period_keys:
        if int(ind.get(key, 0)) <= 0:
            raise ValueError(f"indicators.{key} must be positive")
    if int(ind["macd_fast"]) >= int(ind["macd_slow"]):
        raise ValueError("indicators.macd_fast must be less than macd_slow")

    thr = raw["scoring"]["thresholds"]
    ordered = [float(thr[k]) for k in ("strong_sell", "sell", "buy", "strong_buy")]
    if not (ordered[0] <= ordered[1] < 0 < ordered[2] <= ordered[3]):
        raise ValueError("Scoring thresholds must satisfy strong_sell <= sell < 0 < buy <= strong_buy")

    risk = raw["risk"]
    positive = ("account_capital", "risk_per_trade_pct", "atr_stop_multiplier",
                "atr_target_multiplier", "max_open_positions", "max_portfolio_risk_pct")
    for key in positive:
        if float(risk.get(key, 0)) <= 0:
            raise ValueError(f"risk.{key} must be positive")
    for key in ("risk_per_trade_pct", "max_portfolio_risk_pct",
                "max_sector_exposure_pct", "max_position_notional_pct"):
        if key in risk and not 0 < float(risk[key]) <= 100:
            raise ValueError(f"risk.{key} must be in (0, 100]")

    for key in ("log_dir", "cache_dir", "data_dir"):
        value = Path(str(raw["general"].get(key, "")))
        if value.is_absolute() or ".." in value.parts:
            raise ValueError(f"general.{key} must stay inside the project directory")


def _ensure_directories(cfg: ConfigNode) -> None:
    """Create the log/cache/data directories declared in the config."""
    for key in ("log_dir", "cache_dir", "data_dir"):
        rel = cfg.general.get(key)
        if rel:
            (ROOT_DIR / rel).mkdir(parents=True, exist_ok=True)


def resolve_path(relative: str) -> Path:
    """Resolve a config-relative path against the project root."""
    return ROOT_DIR / relative
