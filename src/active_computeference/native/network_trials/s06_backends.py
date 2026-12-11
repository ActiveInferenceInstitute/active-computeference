"""Three-route backend parity inputs for the preregistered S06 v2 protocol.

The v2 stratum posterior is the design-effect-tempered conjugate update
``Beta(a0 + Y/DE, b0 + (N - Y)/DE)``. Fractional pseudo-counts are not Bernoulli
observations, so each route receives the same exact effective representation:
the fractional part of each pseudo-count is moved into the prior and the integer
part becomes deterministic 0/1 observations. Every route then performs an
ordinary ``beta_bernoulli`` update whose posterior equals the frozen v2 posterior.

Analytic is the reference. RxInfer and NumPyro run only in their own native
processes through :func:`active_computeference.inference.infer`; a missing or
failed route is reported as missing, never substituted.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Callable, Mapping

from . import s06_protocol as protocol

REPRESENTATION = 'active-computeference.s06-effective-beta-bernoulli.v1'
NUMPYRO_DEFAULTS = {'timeout': 600}
RXINFER_DEFAULTS = {'timeout': 900}

Infer = Callable[..., Mapping[str, Any]]


def _sha256(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()


def effective_representation(posterior: protocol.StratumPosterior) -> tuple[dict, list[int]]:
    """Return ``(prior, observations)`` whose conjugate update is ``posterior``."""
    ones_effective = posterior.alpha - protocol.PRIOR[0]
    zeros_effective = posterior.beta - protocol.PRIOR[1]
    if not (math.isfinite(ones_effective) and math.isfinite(zeros_effective)) or min(
            ones_effective, zeros_effective) < 0:
        raise protocol.ProtocolError('posterior pseudo-counts out of range')
    ones, zeros = math.floor(ones_effective), math.floor(zeros_effective)
    prior = {'alpha': protocol.PRIOR[0] + (ones_effective - ones),
             'beta': protocol.PRIOR[1] + (zeros_effective - zeros)}
    return prior, [1] * ones + [0] * zeros


def _default_infer() -> Infer:
    from ...inference import infer

    return infer


def _moments(route: str, result: Mapping[str, Any]) -> dict | None:
    if result.get('status') != 'completed' or result.get('used_backend') != route or not result.get('executed'):
        return None
    posterior = result.get('posterior') or {}
    moments = {'mean': posterior.get('mean'), 'variance': posterior.get('variance')}
    if route in protocol.SAMPLING_ROUTES:
        theta = ((result.get('diagnostics') or {}).get('sampling_diagnostics') or {}).get('theta') or {}
        moments.update(mcse_mean=theta.get('mcse_mean'), mcse_variance=theta.get('mcse_variance'))
    return moments


def route_output(fit: protocol.FrozenFit, route: str, *, seed: int = 0, infer: Infer | None = None,
                 config: Mapping[str, Any] | None = None) -> dict:
    """Run one registered route over every frozen stratum and return its parity output."""
    if route not in protocol.BACKEND_ROUTES:
        raise protocol.ProtocolError(f'unregistered route: {route}')
    infer = infer or _default_infer()
    options = dict(config or {})
    if route == 'analytic' and options:
        raise protocol.ProtocolError('analytic route accepts no configuration')
    strata: dict[str, dict] = {}
    receipts = []
    for index, posterior in enumerate(fit.posteriors):
        prior, observations = effective_representation(posterior)
        result = infer('beta_bernoulli', prior, observations, backend=route, seed=seed + index, **options)
        key = protocol._stratum_key(posterior.stratum)
        moments = _moments(route, result)
        receipts.append({'stratum': key, 'status': result.get('status'), 'used_backend': result.get('used_backend'),
                         'executed': bool(result.get('executed')), 'model_sha256': result.get('model_sha256'),
                         'input_sha256': result.get('input_sha256'),
                         'error': None if moments is not None else result.get('error')})
        if moments is not None:
            strata[key] = moments
    return {'route': route, 'representation': REPRESENTATION, 'fit_data_digest': fit.fit_data_digest,
            'fit_digest': fit.digest, 'strata': strata, 'receipts': receipts}


def parity_outputs(fit: protocol.FrozenFit, *, seed: int = 0, infer: Infer | None = None,
                   routes: tuple[str, ...] = protocol.BACKEND_ROUTES,
                   config: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, dict]:
    config = dict(config or {})
    defaults = {'numpyro': NUMPYRO_DEFAULTS, 'rxinfer': RXINFER_DEFAULTS}
    return {route: route_output(fit, route, seed=seed, infer=infer,
                                config=config.get(route, defaults.get(route, {})))
            for route in routes}


def run_parity(fit: protocol.FrozenFit, **options: Any) -> tuple[protocol.ParityResult, dict]:
    """Return the protocol parity decision and a digest-bound receipt of every route."""
    outputs = parity_outputs(fit, **options)
    result = protocol.backend_parity(fit, outputs)
    receipt = {'schema_version': 'active-computeference.s06-backend-parity.v1',
               'protocol_digest': fit.protocol_digest, 'fit_digest': fit.digest,
               'representation': REPRESENTATION, 'status': result.status, 'reasons': list(result.reasons),
               'max_abs_difference': result.max_abs_difference, 'outputs': outputs}
    receipt['digest'] = _sha256(receipt)
    return result, receipt
