"""Versioned, stratum-aware hierarchical S06 qualification protocol (v2).

The v1 S06 protocol (``s06_topology_recalibration``) and every receipt scored
under it are historical and remain untouched.  This module defines a separate,
prospective protocol whose groups, seeds and digests are disjoint from v1.

Model (fixed before any v2 observation):

* Unit of replication: one fresh namespace pair and veth topology (fresh UUIDv4
  ``topology_id``) inside one VM boot.  Each topology carries two consecutive
  blocks of 24 fresh client connections, one block per netem loss stratum
  (1.5% and 4.5%), in a counterbalanced ``block_order``.
* Estimand: per loss stratum ``s``, the population probability ``mu_s`` that a
  fresh client connection reports cumulative ``tcpi_total_retrans > 0`` at
  receipt, averaged over fresh topologies on one qualified boot.
* Likelihood: ``y_gs | mu_s ~ BetaBinomial(24, mu_s, rho_design)`` where
  ``rho_design`` is the preregistered intra-topology correlation.
* Fit: design-effect-scaled conjugate posterior per stratum,
  ``Beta(1 + Y_s / DE, 1 + (N_s - Y_s) / DE)`` with ``DE = 1 + 23 rho_design``.
  The fit is frozen and digested before validation is scored.
* Scoring: posterior-predictive two-sided p-values for every
  (topology, stratum) cell and every stratum total.  Bonferroni allocation keeps
  the familywise false-rejection probability at or below 0.05.

Missing data are never imputed or dropped: any gap makes the phase
inconclusive and leaves the held-out partition sealed.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np
from scipy import stats

SCHEMA_VERSION = 'active-computeference.s06-hierarchical-protocol.v2'
PROTOCOL_ID = 'S06-stratified-beta-binomial-v2'
PROTOCOL_VERSION = '2.0.0'
PROFILE_KEY = 's06_hierarchical_v2'
HISTORICAL_PROFILE_KEY = 's06_topology_recalibration'

PHASES = ('fit', 'validation', 'heldout')
LOSS_STRATA = (1.5, 4.5)
CONNECTIONS_PER_STRATUM = 24
TOPOLOGIES_PER_PARTITION = 24
DESIGN_RHO = 0.05
DESIGN_EFFECT = 1.0 + (CONNECTIONS_PER_STRATUM - 1) * DESIGN_RHO
PRIOR = (1.0, 1.0)
ALPHA_FAMILYWISE = 0.05
ALPHA_CELLS = 0.025
ALPHA_STRATA = 0.025
QUADRATURE_NODES = 201
QUADRATURE_TAIL = 1e-12
BACKEND_ROUTES = ('analytic', 'rxinfer', 'numpyro')
EXACT_ROUTES = frozenset({'analytic', 'rxinfer'})
SAMPLING_ROUTES = frozenset({'numpyro'})
PARITY_ABSOLUTE = 1e-9
PARITY_MCSE_MULTIPLE = 5.0
HISTORICAL_SEED_RANGE = range(310000, 311000)
TRANSPORT_WORKLOAD = {'payload_bytes': 40960, 'delay_ms': 14, 'reorder_percent': 25,
                      'reorder_correlation_percent': 50}

PARTITIONS = {
    phase: tuple(f'qual-s06-v2-{phase}-{index:02d}' for index in range(1, TOPOLOGIES_PER_PARTITION + 1))
    for phase in PHASES
}
SEEDS = {
    group: 320000 + 100 * partition_index + group_index
    for partition_index, phase in enumerate(PHASES)
    for group_index, group in enumerate(PARTITIONS[phase], 1)
}
GROUP_PHASE = {group: phase for phase, groups in PARTITIONS.items() for group in groups}


class ProtocolError(ValueError):
    """The v2 protocol sequence or a binding was violated."""


class HoldoutSealed(ProtocolError):
    """Held-out data was offered before validation passed and authorization."""


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _sha256(value) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def _stratum_key(stratum: float) -> str:
    return f'{stratum:g}'


def block_order(group: str) -> tuple[float, float]:
    """Odd group ordinals run 1.5->4.5; even ordinals run 4.5->1.5 (12/12 per partition)."""
    if group not in GROUP_PHASE:
        raise ProtocolError(f'unregistered v2 group: {group}')
    return LOSS_STRATA if int(group.rsplit('-', 1)[1]) % 2 else LOSS_STRATA[::-1]


def transport_design(group: str):
    """Native transport workload for a v2 group, or ``None`` for any other group."""
    if group not in GROUP_PHASE:
        return None
    return {**TRANSPORT_WORKLOAD,
            'blocks': [{'loss_percent': loss, 'connections': CONNECTIONS_PER_STRATUM} for loss in block_order(group)]}


def partitions_pairwise_disjoint() -> bool:
    """Computed seed and group disjointness across the three partitions and the v1 range."""
    group_sets = [set(PARTITIONS[phase]) for phase in PHASES]
    seed_sets = [{SEEDS[group] for group in PARTITIONS[phase]} for phase in PHASES]
    sizes_hold = all(len(groups) == len(PARTITIONS[phase]) == len(seeds) == TOPOLOGIES_PER_PARTITION
                     for phase, groups, seeds in zip(PHASES, group_sets, seed_sets))
    pairwise = all(not (group_sets[i] & group_sets[j]) and not (seed_sets[i] & seed_sets[j])
                   for i in range(len(PHASES)) for j in range(i + 1, len(PHASES)))
    historical = not any(seed in HISTORICAL_SEED_RANGE for seeds in seed_sets for seed in seeds)
    return bool(sizes_hold and pairwise and historical)


def protocol_document() -> dict:
    """The preregistered protocol, exactly as stored under ``profiles/qualification_protocols.json``."""
    seeds = list(SEEDS.values())
    disjoint = partitions_pairwise_disjoint()
    return {
        'schema_version': SCHEMA_VERSION,
        'protocol_id': PROTOCOL_ID,
        'protocol_version': PROTOCOL_VERSION,
        'historical_protocol_key': HISTORICAL_PROFILE_KEY,
        'historical_protocol_preserved': True,
        'historical_cohorts_role': (
            'Cohorts 754b1289-3514-4c05-a124-5daf7fa83cba and 8ff9ffb7-60ee-4025-84a4-f29c3b5ac488 '
            '(source 649640da78d6) are historical evidence of between-topology variability under the fixed v1 '
            'forecast and threshold; they bound the prospective rho grid and never tune this rule.'),
        'unit_of_replication': (
            'one fresh namespace pair and veth topology (fresh UUIDv4 topology_id) inside one VM boot, carrying '
            'two consecutive blocks of fresh client connections, one per loss stratum'),
        'estimand': (
            'per loss stratum, the population probability that a fresh client connection reports cumulative '
            'tcpi_total_retrans > 0 at receipt, averaged over fresh topologies on one qualified boot; '
            'block order is balanced so the estimand averages over block position'),
        'outcome': 'y = 1 when client cumulative tcpi_total_retrans exceeds the no-retransmission reference (0)',
        'binding_fields': ['boot_id', 'topology_id', 'group', 'seed', 'loss_stratum', 'block_order',
                           'block_position'],
        'loss_strata_percent': list(LOSS_STRATA),
        'loss_strata_fraction': [stratum / 100 for stratum in LOSS_STRATA],
        'allocation': {
            'topologies_per_partition': TOPOLOGIES_PER_PARTITION,
            'connections_per_stratum': CONNECTIONS_PER_STRATUM,
            'connections_per_topology': CONNECTIONS_PER_STRATUM * len(LOSS_STRATA),
            'block_order_rule': 'odd group ordinal 1.5->4.5, even group ordinal 4.5->1.5',
            'block_orders_per_partition': {'1.5->4.5': TOPOLOGIES_PER_PARTITION // 2,
                                           '4.5->1.5': TOPOLOGIES_PER_PARTITION // 2},
            'total_connections': TOPOLOGIES_PER_PARTITION * CONNECTIONS_PER_STRATUM * len(LOSS_STRATA) * len(PHASES),
            'boot_scope': 'all three partitions on one boot; a boot change makes the protocol inconclusive',
            'sizing_basis': (
                'chosen before any v2 observation from design-stage operating characteristics under the '
                'historical pooled stratum rates: 24 topologies per partition keep the exact familywise bound '
                'below 0.05 over the rho grid and give materially higher power than 12 against +/-0.10 stratum '
                'shifts at about 16 s per topology on one VM'),
        },
        'partitions': {phase: list(groups) for phase, groups in PARTITIONS.items()},
        'seeds': dict(SEEDS),
        'seed_disjointness': {
            'historical_v1_range': [HISTORICAL_SEED_RANGE.start, HISTORICAL_SEED_RANGE.stop - 1],
            'v2_range': [min(seeds), max(seeds)],
            'partitions_pairwise_disjoint': disjoint,
        },
        'transport_workload': dict(TRANSPORT_WORKLOAD),
        'model': {
            'family': 'stratified_beta_binomial',
            'prior_per_stratum': {'family': 'beta', 'alpha': PRIOR[0], 'beta': PRIOR[1]},
            'design_rho': DESIGN_RHO,
            'design_rho_basis': (
                'top of the preregistered grid {0, 0.005, 0.01, 0.02, 0.03, 0.05}; historical pooled '
                'one-sided 95% upper bound was below 0.01'),
            'design_effect': DESIGN_EFFECT,
            'fit_posterior': 'Beta(1 + Y_s / DE, 1 + (N_s - Y_s) / DE) per stratum, frozen and digested after fit',
            'predictive': ('posterior mixture over mu_s (Gauss-Legendre quadrature, '
                           f'{QUADRATURE_NODES} nodes on the central 1 - 2e-12 posterior mass, renormalized) of '
                           'BetaBinomial(n, mu_s, design_rho); stratum totals convolve independent topology cells '
                           'for each mu_s'),
        },
        'acceptance': {
            'familywise_alpha': ALPHA_FAMILYWISE,
            'cell_test': {'unit': '(topology, stratum) count of 24',
                          'alpha_total': ALPHA_CELLS,
                          'alpha_each': ALPHA_CELLS / (TOPOLOGIES_PER_PARTITION * len(LOSS_STRATA)),
                          'p_value': 'two-sided equal-tail posterior predictive'},
            'stratum_test': {'unit': 'stratum total over all topologies in the partition',
                             'alpha_total': ALPHA_STRATA,
                             'alpha_each': ALPHA_STRATA / len(LOSS_STRATA),
                             'p_value': 'two-sided equal-tail posterior predictive'},
            'decision': ('passed only if backend parity passed, the phase is complete and no cell or stratum '
                         'test rejects; any rejection is failed; any gap is inconclusive'),
            'non_gating_descriptives': ['brier_score', 'log_loss', 'stratum_rate_error', 'block_order_contrast'],
        },
        'backend_parity': {
            'routes': list(BACKEND_ROUTES),
            'exact_routes': sorted(EXACT_ROUTES),
            'sampling_routes': sorted(SAMPLING_ROUTES),
            'compared_moments': ['mean', 'variance'],
            'absolute_ceiling': PARITY_ABSOLUTE,
            'sampling_mcse_multiple': PARITY_MCSE_MULTIPLE,
            'reference_route': 'analytic',
            'missing_route': 'inconclusive; never substituted',
        },
        'missing_data_policy': (
            'No imputation, replacement or silent exclusion. A non-admitted observation, missing or extra '
            'topology, unequal or reordered block, duplicate topology_id, boot change, seed mismatch or missing '
            'backend route makes the phase inconclusive. An inconclusive or failed validation consumes the single '
            'validation check and keeps the held-out partition sealed; rerunning requires a new preregistered '
            'protocol version with fresh group names and seeds.'),
        'sequencing': ['preregister', 'fit', 'freeze_fit_digest', 'validate_once', 'authorize_holdout',
                       'score_holdout_once'],
        'operating_characteristics': 'design_verification/s06_operating_characteristics.json',
    }


def protocol_digest() -> str:
    return _sha256(protocol_document())


# --------------------------------------------------------------------------
# Observations


@dataclass(frozen=True)
class Cell:
    phase: str
    group: str
    seed: int
    boot_id: str
    topology_id: str
    loss_stratum: float
    block_order: str
    block_position: int
    ones: int
    n: int

    def record(self) -> dict:
        return {name: getattr(self, name) for name in self.__dataclass_fields__}


@dataclass(frozen=True)
class PhaseData:
    phase: str
    boot_id: str
    cells: tuple[Cell, ...]
    gaps: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return not self.gaps

    @property
    def digest(self) -> str:
        return _sha256({'phase': self.phase, 'boot_id': self.boot_id, 'cells': [c.record() for c in self.cells],
                        'gaps': list(self.gaps)})

    def stratum_cells(self, stratum: float) -> list[Cell]:
        return [cell for cell in self.cells if cell.loss_stratum == stratum]


def _count(value) -> bool:
    """A non-negative ``int`` (``bool`` is refused)."""
    return type(value) is int and value >= 0


def _canonical_uuid(value) -> bool:
    """Canonical lowercase hyphenated UUID text that round-trips exactly."""
    if not isinstance(value, str):
        return False
    try:
        return str(uuid.UUID(value)) == value
    except (ValueError, AttributeError, TypeError):
        return False


def _native_cells(phase: str, native: Mapping) -> tuple[list[Cell], list[str]]:
    if not isinstance(native, Mapping):
        return [], [f'{phase}: native result is not a record']
    group = native.get('group')
    gaps: list[str] = []
    if group not in PARTITIONS[phase]:
        return [], [f'unregistered group for {phase}: {group}']
    design = transport_design(group)
    workload = (native.get('workload') or {}).get('qualification_transport_design')
    if workload != design:
        gaps.append(f'{group}: workload design differs from preregistration')
    if (native.get('workload') or {}).get('seed') != SEEDS[group]:
        gaps.append(f'{group}: seed differs from preregistration')
    topology = (native.get('fresh_topology') or {}).get('run_id')
    if not topology:
        gaps.append(f'{group}: missing topology_id')
    elif not _canonical_uuid(topology):
        gaps.append(f'{group}: topology_id is not a canonical UUID')
    if native.get('status') != 'completed' or native.get('selected_missing'):
        gaps.append(f'{group}: native collection incomplete')
    observations = native.get('observations') or []
    if not isinstance(observations, (list, tuple)) or not all(
            isinstance(row, Mapping) and _count(row.get('attempt')) for row in observations):
        gaps.append(f'{group}: observations must be records with non-negative integer attempts')
        return [], gaps
    rows = sorted(observations, key=lambda row: row['attempt'])
    expected = [b['loss_percent'] for b in design['blocks'] for _ in range(b['connections'])]
    if [row.get('attempt') for row in rows] != list(range(len(expected))):
        gaps.append(f'{group}: attempts missing, duplicated or extra')
    elif [row.get('loss_percent') for row in rows] != expected:
        gaps.append(f'{group}: observed loss sequence differs from block order')
    for row in rows:
        if row.get('classification_admitted') is not True:
            gaps.append(f'{group}: attempt {row.get("attempt")} not admitted')
        if row.get('no_retrans_reference') != 0 or type(row.get('no_retrans_reference')) is not int \
                or not _count(row.get('tcp_total_retrans')):
            gaps.append(f'{group}: attempt {row.get("attempt")} lacks a non-negative integer counter and zero '
                        'reference')
    if gaps:
        return [], gaps
    order = '->'.join(_stratum_key(loss) for loss in block_order(group))
    cells = []
    for position, block in enumerate(design['blocks'], 1):
        start = (position - 1) * CONNECTIONS_PER_STRATUM
        chunk = rows[start:start + CONNECTIONS_PER_STRATUM]
        cells.append(Cell(phase=phase, group=group, seed=SEEDS[group], boot_id=native.get('boot_id'),
                          topology_id=topology, loss_stratum=block['loss_percent'], block_order=order,
                          block_position=position, ones=sum(int(row['tcp_total_retrans'] > 0) for row in chunk),
                          n=len(chunk)))
    return cells, gaps


def _assemble(phase: str, natives: Sequence[Mapping], boot_id: str) -> PhaseData:
    cells: list[Cell] = []
    gaps: list[str] = []
    seen_groups: list[str] = []
    for native in natives:
        if not isinstance(native, Mapping):
            seen_groups.append(None)
            gaps.append(f'{phase}: native result is not a record')
            continue
        seen_groups.append(native.get('group'))
        if native.get('boot_id') != boot_id:
            gaps.append(f'{native.get("group")}: boot_id differs from protocol boot')
        found, missing = _native_cells(phase, native)
        cells.extend(found)
        gaps.extend(missing)
    if sorted(map(str, seen_groups)) != sorted(PARTITIONS[phase]):
        gaps.append(f'{phase}: groups differ from preregistered partition')
    topologies = [cell.topology_id for cell in cells if cell.block_position == 1]
    if len(set(topologies)) != len(topologies):
        gaps.append(f'{phase}: duplicate topology_id')
    cells.sort(key=lambda cell: (cell.group, cell.block_position))
    return PhaseData(phase=phase, boot_id=boot_id, cells=tuple(cells), gaps=tuple(gaps))


# --------------------------------------------------------------------------
# Fit, predictive distributions and backend parity


@dataclass(frozen=True)
class StratumPosterior:
    stratum: float
    ones: int
    n: int
    alpha: float
    beta: float

    @property
    def mean(self) -> float:
        return self.alpha / (self.alpha + self.beta)

    @property
    def variance(self) -> float:
        total = self.alpha + self.beta
        return self.alpha * self.beta / (total * total * (total + 1))

    def record(self) -> dict:
        return {'stratum': self.stratum, 'ones': self.ones, 'n': self.n, 'alpha': self.alpha, 'beta': self.beta,
                'mean': self.mean, 'variance': self.variance}


def stratum_posterior(stratum: float, ones: int, n: int, design_rho: float = DESIGN_RHO) -> StratumPosterior:
    if not 0 <= ones <= n or n <= 0:
        raise ProtocolError('posterior counts out of range')
    effect = 1.0 + (CONNECTIONS_PER_STRATUM - 1) * design_rho
    return StratumPosterior(stratum, ones, n, PRIOR[0] + ones / effect, PRIOR[1] + (n - ones) / effect)


@dataclass(frozen=True)
class FrozenFit:
    protocol_digest: str
    boot_id: str
    fit_data_digest: str
    posteriors: tuple[StratumPosterior, ...]
    digest: str = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, 'digest', _sha256({
            'protocol_digest': self.protocol_digest, 'boot_id': self.boot_id,
            'fit_data_digest': self.fit_data_digest, 'posteriors': [p.record() for p in self.posteriors]}))

    def posterior(self, stratum: float) -> StratumPosterior:
        return next(p for p in self.posteriors if p.stratum == stratum)


def _quadrature(alpha: float, beta: float, nodes: int = QUADRATURE_NODES) -> tuple[np.ndarray, np.ndarray]:
    low, high = stats.beta.ppf([QUADRATURE_TAIL, 1 - QUADRATURE_TAIL], alpha, beta)
    points, weights = np.polynomial.legendre.leggauss(nodes)
    mu = low + (high - low) * (points + 1) / 2
    weights = weights * (high - low) / 2 * stats.beta.pdf(mu, alpha, beta)
    return np.clip(mu, 1e-12, 1 - 1e-12), weights / weights.sum()


def _cell_pmf_by_node(mu: np.ndarray, n: int, rho: float) -> np.ndarray:
    counts = np.arange(n + 1)
    if rho <= 0:
        return stats.binom.pmf(counts[None, :], n, mu[:, None])
    precision = (1.0 - rho) / rho
    return stats.betabinom.pmf(counts[None, :], n, mu[:, None] * precision, (1.0 - mu[:, None]) * precision)


def predictive_cell_pmf(alpha: float, beta: float, n: int = CONNECTIONS_PER_STRATUM,
                        rho: float = DESIGN_RHO) -> np.ndarray:
    mu, weights = _quadrature(alpha, beta)
    pmf = weights @ _cell_pmf_by_node(mu, n, rho)
    return pmf / pmf.sum()


def predictive_sum_pmf(alpha: float, beta: float, topologies: int, n: int = CONNECTIONS_PER_STRATUM,
                       rho: float = DESIGN_RHO) -> np.ndarray:
    mu, weights = _quadrature(alpha, beta)
    by_node = _cell_pmf_by_node(mu, n, rho)
    length = n * topologies + 1
    size = 1 << (length - 1).bit_length()
    summed = np.fft.irfft(np.fft.rfft(by_node, size, axis=1) ** topologies, size, axis=1)[:, :length]
    pmf = weights @ np.clip(summed, 0.0, None)
    return pmf / pmf.sum()


def two_sided_p(pmf: np.ndarray, observed: int) -> float:
    lower = float(pmf[: observed + 1].sum())
    upper = float(pmf[observed:].sum())
    return min(1.0, 2.0 * min(lower, upper))


@dataclass(frozen=True)
class ParityResult:
    status: str
    reasons: tuple[str, ...]
    max_abs_difference: float
    fit_digest: str

    @property
    def passed(self) -> bool:
        return self.status == 'passed'


def backend_parity(fit: FrozenFit, outputs: Mapping[str, Mapping]) -> ParityResult:
    """Compare per-stratum posterior moments from all three named backend routes.

    ``outputs[route]`` holds ``fit_data_digest`` and ``strata[<'1.5'|'4.5'>]`` with
    ``mean`` and ``variance`` (sampling routes add ``mcse_mean`` and ``mcse_variance``).
    The analytic route is the reference; no route is ever substituted for another.
    """
    reasons: list[str] = []
    worst = 0.0
    for route in sorted(set(outputs) - set(BACKEND_ROUTES)):
        reasons.append(f'unregistered route: {route}')
    for route in BACKEND_ROUTES:
        output = outputs.get(route)
        if output is None:
            reasons.append(f'missing route: {route}')
            continue
        if output.get('fit_data_digest') != fit.fit_data_digest:
            reasons.append(f'{route}: fit data digest differs')
            continue
        strata = output.get('strata') or {}
        for posterior in fit.posteriors:
            key = _stratum_key(posterior.stratum)
            moments = strata.get(key)
            if moments is None:
                reasons.append(f'{route}: missing stratum {key}')
                continue
            for moment in ('mean', 'variance'):
                value = moments.get(moment)
                if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
                    reasons.append(f'{route}: stratum {key} {moment} unavailable')
                    continue
                difference = abs(float(value) - getattr(posterior, moment))
                worst = max(worst, difference)
                allowance = PARITY_ABSOLUTE
                if route in SAMPLING_ROUTES:
                    mcse = moments.get(f'mcse_{moment}')
                    if not isinstance(mcse, (int, float)) or isinstance(mcse, bool) or not mcse >= 0:
                        reasons.append(f'{route}: stratum {key} {moment} lacks Monte Carlo standard error')
                        continue
                    allowance = max(PARITY_ABSOLUTE, PARITY_MCSE_MULTIPLE * float(mcse))
                if difference > allowance:
                    reasons.append(f'{route}: stratum {key} {moment} differs by {difference:.3g}')
    return ParityResult('passed' if not reasons else 'inconclusive', tuple(reasons), worst, fit.digest)


# --------------------------------------------------------------------------
# Scoring


@dataclass(frozen=True)
class Decision:
    phase: str
    status: str
    reasons: tuple[str, ...]
    fit_digest: str
    data_digest: str
    cell_tests: tuple[dict, ...] = ()
    stratum_tests: tuple[dict, ...] = ()
    descriptives: Mapping = field(default_factory=dict)
    digest: str = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, 'digest', _sha256(self.record(include_digest=False)))

    def record(self, include_digest: bool = True) -> dict:
        body = {'schema_version': SCHEMA_VERSION, 'protocol_digest': protocol_digest(), 'phase': self.phase,
                'status': self.status, 'reasons': list(self.reasons), 'fit_digest': self.fit_digest,
                'data_digest': self.data_digest, 'cell_tests': list(self.cell_tests),
                'stratum_tests': list(self.stratum_tests), 'descriptives': dict(self.descriptives)}
        if include_digest:
            body['digest'] = self.digest
        return body


def _descriptives(fit: FrozenFit, data: PhaseData) -> dict:
    brier = log_loss = 0.0
    total = 0
    rates = {}
    for stratum in LOSS_STRATA:
        mean = fit.posterior(stratum).mean
        ones = sum(cell.ones for cell in data.stratum_cells(stratum))
        n = sum(cell.n for cell in data.stratum_cells(stratum))
        brier += ones * (1 - mean) ** 2 + (n - ones) * mean ** 2
        log_loss -= ones * math.log(mean) + (n - ones) * math.log(1 - mean)
        total += n
        rates[_stratum_key(stratum)] = {'observed_rate': ones / n, 'predicted_rate': mean,
                                        'absolute_error': abs(ones / n - mean)}
    contrast = {}
    for order in ('1.5->4.5', '4.5->1.5'):
        cells = [cell for cell in data.cells if cell.block_order == order]
        by_stratum = {s: sum(c.ones for c in cells if c.loss_stratum == s) / sum(c.n for c in cells
                                                                                  if c.loss_stratum == s)
                      for s in LOSS_STRATA}
        contrast[order] = by_stratum[4.5] - by_stratum[1.5]
    return {'brier_score': brier / total, 'log_loss': log_loss / total, 'strata': rates,
            'block_order_second_position_effect': (contrast['1.5->4.5'] - contrast['4.5->1.5']) / 2,
            'gating': False}


def score(fit: FrozenFit, data: PhaseData, parity: ParityResult) -> Decision:
    reasons = []
    if data.phase not in ('validation', 'heldout'):
        raise ProtocolError('only validation or held-out data are scored')
    if parity.fit_digest != fit.digest:
        reasons.append('backend parity bound to a different fit')
    elif not parity.passed:
        reasons.extend(parity.reasons)
    if not data.complete:
        reasons.extend(data.gaps)
    if data.boot_id != fit.boot_id:
        reasons.append('phase boot differs from fit boot')
    if reasons:
        return Decision(data.phase, 'inconclusive', tuple(reasons), fit.digest, data.digest)
    topologies = len(PARTITIONS[data.phase])
    cell_alpha = ALPHA_CELLS / (topologies * len(LOSS_STRATA))
    stratum_alpha = ALPHA_STRATA / len(LOSS_STRATA)
    cell_tests, stratum_tests = [], []
    for stratum in LOSS_STRATA:
        posterior = fit.posterior(stratum)
        cell_pmf = predictive_cell_pmf(posterior.alpha, posterior.beta)
        cells = data.stratum_cells(stratum)
        for cell in cells:
            p_value = two_sided_p(cell_pmf, cell.ones)
            cell_tests.append({'group': cell.group, 'topology_id': cell.topology_id, 'loss_stratum': stratum,
                               'block_order': cell.block_order, 'block_position': cell.block_position,
                               'ones': cell.ones, 'n': cell.n, 'p_value': p_value, 'alpha': cell_alpha,
                               'rejected': p_value < cell_alpha})
        total = sum(cell.ones for cell in cells)
        p_value = two_sided_p(predictive_sum_pmf(posterior.alpha, posterior.beta, len(cells)), total)
        stratum_tests.append({'loss_stratum': stratum, 'ones': total, 'n': sum(c.n for c in cells),
                              'p_value': p_value, 'alpha': stratum_alpha, 'rejected': p_value < stratum_alpha})
    rejected = [f"cell {t['group']}/{t['loss_stratum']:g}" for t in cell_tests if t['rejected']]
    rejected += [f"stratum {t['loss_stratum']:g}" for t in stratum_tests if t['rejected']]
    return Decision(data.phase, 'failed' if rejected else 'passed', tuple(rejected), fit.digest, data.digest,
                    tuple(cell_tests), tuple(stratum_tests), _descriptives(fit, data))


# --------------------------------------------------------------------------
# Sequencing ledger

LEDGER_SCHEMA_VERSION = 'active-computeference.s06-protocol-ledger.v1'
LEDGER_STEPS = ('01-fit', '02-validation', '03-holdout-authorization', '04-holdout')


def _safe_assemble(phase: str, natives, boot_id: str) -> PhaseData:
    """Assemble one phase; a malformed payload is a gap, never an escaping exception."""
    try:
        return _assemble(phase, natives, boot_id)
    except Exception as exc:  # noqa: BLE001 - any malformed payload is inconclusive by policy
        return PhaseData(phase=phase, boot_id=boot_id, cells=(),
                         gaps=(f'{phase}: malformed native payload ({type(exc).__name__})',))


def _safe_score(fit: FrozenFit, data: PhaseData, parity) -> Decision:
    """Score once; a malformed parity result or scoring failure is an inconclusive decision."""
    if not isinstance(parity, ParityResult):
        return Decision(data.phase, 'inconclusive', ('backend parity result unavailable',), fit.digest, data.digest)
    try:
        return score(fit, data, parity)
    except ProtocolError:
        raise
    except Exception as exc:  # noqa: BLE001 - fail closed: the single check is consumed, held-out stays sealed
        return Decision(data.phase, 'inconclusive', (f'scoring failed ({type(exc).__name__})',), fit.digest,
                        data.digest)


def _fit_from_record(record: Mapping) -> FrozenFit:
    posteriors = tuple(StratumPosterior(float(p['stratum']), int(p['ones']), int(p['n']), float(p['alpha']),
                                        float(p['beta'])) for p in record['posteriors'])
    fit = FrozenFit(record['protocol_digest'], record['boot_id'], record['fit_data_digest'], posteriors)
    if fit.digest != record.get('digest'):
        raise ProtocolError('persisted fit digest does not verify')
    return fit


def _fit_record(fit: FrozenFit) -> dict:
    return {'protocol_digest': fit.protocol_digest, 'boot_id': fit.boot_id, 'fit_data_digest': fit.fit_data_digest,
            'posteriors': [p.record() for p in fit.posteriors], 'digest': fit.digest}


def _decision_from_record(record: Mapping) -> Decision:
    decision = Decision(record['phase'], record['status'], tuple(record['reasons']), record['fit_digest'],
                        record['data_digest'], tuple(record['cell_tests']), tuple(record['stratum_tests']),
                        dict(record['descriptives']))
    if decision.digest != record.get('digest') or record.get('protocol_digest') != protocol_digest():
        raise ProtocolError('persisted decision digest does not verify')
    return decision


class ProtocolLedger:
    """One-way v2 sequence: fit -> freeze -> single validation -> gated held-out.

    Without ``state_dir`` the ledger is explicitly ephemeral (in-memory, one process).  With
    ``state_dir`` every step is journalled under ``<state_dir>/<protocol_digest>/`` as one
    exclusively published, hash-chained file (``01-fit`` .. ``04-holdout``).  A new process or a
    new ``ProtocolLedger`` over the same directory restores and re-verifies the journal, so the
    single validation check and the single held-out opening cannot be repeated by restarting.
    In-memory state changes only after the step has been durably published.
    """

    def __init__(self, boot_id: str, *, state_dir: str | os.PathLike | None = None):
        if not boot_id or not isinstance(boot_id, str):
            raise ProtocolError('protocol boot_id required')
        self.boot_id = boot_id
        self.protocol_digest = protocol_digest()
        self.fit: FrozenFit | None = None
        self.validation: Decision | None = None
        self.holdout_authorization: str | None = None
        self.holdout: Decision | None = None
        self.state_path: Path | None = None
        self._chain: str | None = None
        if state_dir is not None:
            root = Path(state_dir)
            if root.is_symlink():
                raise ProtocolError('ledger state directory must not be a symlink')
            self.state_path = root / self.protocol_digest
            self.state_path.mkdir(mode=0o700, parents=True, exist_ok=True)
            if self.state_path.is_symlink() or not self.state_path.is_dir():
                raise ProtocolError('ledger journal must be a real directory')
            self._refresh()

    @property
    def persistent(self) -> bool:
        return self.state_path is not None

    @property
    def holdout_state(self) -> str:
        if self.holdout is not None:
            return 'opened'
        return 'authorized' if self.holdout_authorization else 'sealed'

    # ---- journal -----------------------------------------------------------------------------

    def _refresh(self) -> None:
        """Reload and verify the persisted journal (no-op for an ephemeral ledger)."""
        if self.state_path is None:
            return
        names = sorted(path.name for path in self.state_path.iterdir()
                       if not (path.name.startswith('.') and path.name.endswith('.tmp')))
        steps = [name[:-5] for name in names if name.endswith('.json')]
        if len(steps) != len(names) or steps != list(LEDGER_STEPS[:len(steps)]):
            raise ProtocolError('ledger journal holds unknown, missing or out-of-order steps')
        fit = validation = authorization = holdout = None
        chain = None
        for step in steps:
            path = self.state_path / f'{step}.json'
            if path.is_symlink() or not path.is_file():
                raise ProtocolError(f'ledger step {step} is not a regular file')
            raw = path.read_bytes()
            try:
                document = json.loads(raw)
            except ValueError as exc:
                raise ProtocolError(f'ledger step {step} is not valid JSON') from exc
            if not isinstance(document, dict) or raw != (_canonical(document) + '\n').encode():
                raise ProtocolError(f'ledger step {step} is not canonical')
            if (document.get('schema_version') != LEDGER_SCHEMA_VERSION or document.get('step') != step
                    or document.get('protocol_digest') != self.protocol_digest
                    or document.get('previous_sha256') != chain):
                raise ProtocolError(f'ledger step {step} does not bind this protocol and journal chain')
            if document.get('boot_id') != self.boot_id:
                raise ProtocolError('ledger journal is bound to another boot; the protocol is inconclusive')
            body = document.get('body')
            if not isinstance(body, dict):
                raise ProtocolError(f'ledger step {step} body missing')
            try:
                if step == '01-fit':
                    fit = _fit_from_record(body)
                    if fit.boot_id != self.boot_id or fit.protocol_digest != self.protocol_digest:
                        raise ProtocolError('persisted fit binds another boot or protocol')
                elif step == '02-validation':
                    validation = _decision_from_record(body)
                    if validation.phase != 'validation' or validation.fit_digest != fit.digest:
                        raise ProtocolError('persisted validation does not bind the frozen fit')
                elif step == '03-holdout-authorization':
                    expected = _sha256({'fit': fit.digest, 'validation': validation.digest,
                                        'protocol': self.protocol_digest, 'action': 'open-heldout'})
                    if validation.status != 'passed' or body.get('authorization') != expected:
                        raise ProtocolError('persisted held-out authorization does not verify')
                    authorization = expected
                else:
                    holdout = _decision_from_record(body)
                    if holdout.phase != 'heldout' or holdout.fit_digest != fit.digest:
                        raise ProtocolError('persisted held-out decision does not bind the frozen fit')
            except (KeyError, TypeError, ValueError) as exc:
                if isinstance(exc, ProtocolError):
                    raise
                raise ProtocolError(f'ledger step {step} is malformed') from exc
            chain = hashlib.sha256(raw).hexdigest()
        self.fit, self.validation, self.holdout_authorization, self.holdout = fit, validation, authorization, holdout
        self._chain = chain

    def _publish(self, step: str, body: Mapping) -> None:
        """Durably and exclusively publish one journal step (ephemeral ledgers skip this)."""
        if self.state_path is None:
            return
        document = {'schema_version': LEDGER_SCHEMA_VERSION, 'protocol_digest': self.protocol_digest,
                    'boot_id': self.boot_id, 'step': step, 'previous_sha256': self._chain, 'body': dict(body)}
        raw = (_canonical(document) + '\n').encode()
        target = self.state_path / f'{step}.json'
        handle, temporary = tempfile.mkstemp(prefix=f'.{step}.', suffix='.tmp', dir=self.state_path)
        try:
            with os.fdopen(handle, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, 0o444)
            try:
                os.link(temporary, target)
            except FileExistsError as exc:
                raise ProtocolError(f'ledger step {step} was already recorded') from exc
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
        directory = os.open(self.state_path, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        self._chain = hashlib.sha256(raw).hexdigest()

    # ---- sequence ----------------------------------------------------------------------------

    def freeze_fit(self, natives: Sequence[Mapping]) -> FrozenFit:
        self._refresh()
        if self.fit is not None:
            raise ProtocolError('fit already frozen')
        data = _safe_assemble('fit', natives, self.boot_id)
        if not data.complete:
            raise ProtocolError('fit phase incomplete: ' + '; '.join(data.gaps))
        posteriors = tuple(stratum_posterior(s, sum(c.ones for c in data.stratum_cells(s)),
                                             sum(c.n for c in data.stratum_cells(s))) for s in LOSS_STRATA)
        fit = FrozenFit(self.protocol_digest, self.boot_id, data.digest, posteriors)
        self._publish('01-fit', _fit_record(fit))
        self.fit = fit
        return fit

    def validate(self, natives: Sequence[Mapping], parity: ParityResult) -> Decision:
        self._refresh()
        if self.fit is None:
            raise ProtocolError('fit must be frozen before validation')
        if self.validation is not None:
            raise ProtocolError('the single validation check was already used')
        decision = _safe_score(self.fit, _safe_assemble('validation', natives, self.boot_id), parity)
        self._publish('02-validation', decision.record())
        self.validation = decision
        return decision

    def authorize_holdout(self, fit_digest: str, validation_digest: str) -> str:
        self._refresh()
        if self.validation is None or self.validation.status != 'passed':
            raise HoldoutSealed('held-out stays sealed unless the single validation check passed')
        if fit_digest != self.fit.digest or validation_digest != self.validation.digest:
            raise HoldoutSealed('authorization must name the frozen fit and validation decision')
        if self.holdout_authorization is not None:
            raise ProtocolError('held-out already authorized')
        token = _sha256({'fit': fit_digest, 'validation': validation_digest,
                         'protocol': self.protocol_digest, 'action': 'open-heldout'})
        self._publish('03-holdout-authorization', {'authorization': token, 'fit_digest': fit_digest,
                                                   'validation_digest': validation_digest})
        self.holdout_authorization = token
        return token

    def score_holdout(self, authorization: str, natives: Sequence[Mapping], parity: ParityResult) -> Decision:
        self._refresh()
        if self.holdout_authorization is None or authorization != self.holdout_authorization:
            raise HoldoutSealed('held-out partition is sealed')
        if self.holdout is not None:
            raise ProtocolError('held-out partition already scored')
        decision = _safe_score(self.fit, _safe_assemble('heldout', natives, self.boot_id), parity)
        self._publish('04-holdout', decision.record())
        self.holdout = decision
        return decision

    def record(self) -> dict:
        """Current custody state (digests only) for receipts."""
        return {'protocol_digest': self.protocol_digest, 'boot_id': self.boot_id, 'persistent': self.persistent,
                'fit_digest': self.fit.digest if self.fit else None,
                'validation': ({'status': self.validation.status, 'digest': self.validation.digest}
                               if self.validation else None),
                'holdout_state': self.holdout_state,
                'holdout': ({'status': self.holdout.status, 'digest': self.holdout.digest}
                            if self.holdout else None)}
