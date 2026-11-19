"""Decision tools: the questions a CFO asks once the spend is attributed.

Five instruments, all standard library, all deterministic (Monte Carlo is seeded):

* ``UnitEconomics``: margin per user, breakeven, the heavy-user tail, price for a target margin.
* ``UseCase`` and ``simulate``: ROI as a distribution, with a tornado showing which assumption matters.
* ``Option`` and ``compare``: build against buy over several years, NPV, IRR, payback, crossover.
* ``rank`` and ``flip_points``: a weighted vendor matrix that reports how far a weight must move to change the winner.
* ``score`` and ``roadmap``: AI readiness across weighted dimensions, with gaps ordered by impact.

Nothing here knows a price. Every number is an input you supply, and every output is arithmetic you can redo by hand.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

Range = Union[float, Tuple[float, float, float]]


def _finite(name: str, value: float, *, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum}, got {value}")
    return float(value)


# ---------------------------------------------------------------------------
# Unit economics
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UnitEconomics:
    """Monthly economics of one user of an AI product. Prices are per one million tokens."""

    price_per_user: float
    requests_per_user: float
    input_tokens: float
    output_tokens: float
    input_price_per_1m: float
    output_price_per_1m: float
    cached_share: float = 0.0
    cached_input_price_per_1m: Optional[float] = None
    other_cost_per_user: float = 0.0

    def __post_init__(self) -> None:
        if _finite("price_per_user", self.price_per_user) <= 0:
            raise ValueError("price_per_user must be greater than zero")
        for name in ("requests_per_user", "input_tokens", "output_tokens", "input_price_per_1m", "output_price_per_1m", "other_cost_per_user"):
            _finite(name, getattr(self, name), minimum=0)
        if not 0 <= _finite("cached_share", self.cached_share) <= 1:
            raise ValueError("cached_share must be between 0 and 1")
        if self.cached_input_price_per_1m is not None:
            _finite("cached_input_price_per_1m", self.cached_input_price_per_1m, minimum=0)

    def cost_per_request(self) -> float:
        cached_price = self.input_price_per_1m if self.cached_input_price_per_1m is None else self.cached_input_price_per_1m
        blended_input = (1 - self.cached_share) * self.input_price_per_1m + self.cached_share * cached_price
        return (self.input_tokens * blended_input + self.output_tokens * self.output_price_per_1m) / 1_000_000

    def inference_cost(self) -> float:
        return self.requests_per_user * self.cost_per_request()

    def profit_per_user(self) -> float:
        return self.price_per_user - self.inference_cost() - self.other_cost_per_user

    def gross_margin(self) -> float:
        return self.profit_per_user() / self.price_per_user

    def breakeven_users(self, fixed_monthly_cost: float) -> Optional[int]:
        """Users needed to cover a fixed monthly cost, or None if each user loses money."""
        _finite("fixed_monthly_cost", fixed_monthly_cost, minimum=0)
        profit = self.profit_per_user()
        return math.ceil(fixed_monthly_cost / profit) if profit > 0 else None

    def max_requests_for_margin(self, target_margin: float) -> int:
        """Most monthly requests per user that still reach the target gross margin."""
        if not target_margin < 1:
            raise ValueError("target_margin must be below 1")
        budget = self.price_per_user * (1 - target_margin) - self.other_cost_per_user
        per_request = self.cost_per_request()
        if per_request <= 0:
            raise ValueError("cost per request is zero, so there is no request limit to find")
        return max(0, math.floor(budget / per_request))

    def price_for_margin(self, target_margin: float) -> float:
        """Lowest monthly price that reaches the target margin at the current usage."""
        if not 0 <= target_margin < 1:
            raise ValueError("target_margin must be in [0, 1)")
        return (self.inference_cost() + self.other_cost_per_user) / (1 - target_margin)

    def loss_threshold_requests(self) -> Optional[float]:
        """Monthly requests at which one user's margin reaches zero. None if requests are free."""
        per_request = self.cost_per_request()
        if per_request <= 0:
            return None
        return (self.price_per_user - self.other_cost_per_user) / per_request

    def tail_margin(self, usage_multiple: float) -> float:
        """Gross margin for a user who sends ``usage_multiple`` times the average requests."""
        _finite("usage_multiple", usage_multiple, minimum=0)
        return self.with_(requests_per_user=self.requests_per_user * usage_multiple).gross_margin()

    def with_(self, **changes: Any) -> UnitEconomics:
        return replace(self, **changes)


def sweep(base: UnitEconomics, field: str, values: Sequence[float]) -> List[Tuple[float, float]]:
    """Gross margin as one input varies: [(value, margin), ...]."""
    return [(v, base.with_(**{field: v}).gross_margin()) for v in values]


# ---------------------------------------------------------------------------
# ROI as a distribution
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UseCase:
    """One AI use case. A field given as (low, expected, high) is sampled, a plain number is fixed."""

    name: str
    users: int
    hours_saved_per_user_month: Range
    hourly_cost: float
    adoption: Range
    monthly_run_cost: Range
    build_cost: Range

    def __post_init__(self) -> None:
        if self.users < 1:
            raise ValueError("users must be at least 1")
        _finite("hourly_cost", self.hourly_cost, minimum=0)
        for name in ("hours_saved_per_user_month", "adoption", "monthly_run_cost", "build_cost"):
            low, _mode, high = _bounds(name, getattr(self, name))
            if low < 0:
                raise ValueError(f"{name} cannot be negative")
            if name == "adoption" and high > 1:
                raise ValueError("adoption is a share between 0 and 1")


def _bounds(name: str, spec: Range) -> Tuple[float, float, float]:
    if isinstance(spec, (tuple, list)):
        if len(spec) != 3:
            raise ValueError(f"{name} must be a number or (low, expected, high)")
        low, mode, high = (_finite(name, v) for v in spec)
        if not low <= mode <= high:
            raise ValueError(f"{name}: expected low <= expected <= high, got {tuple(spec)}")
        return low, mode, high
    value = _finite(name, spec)
    return value, value, value


def _sample(rng: random.Random, name: str, spec: Range) -> float:
    low, mode, high = _bounds(name, spec)
    return mode if low == high else rng.triangular(low, high, mode)


def _net(case: UseCase, months: int, hours: float, adoption: float, run: float, build: float) -> float:
    value = case.users * adoption * hours * case.hourly_cost
    return (value - run) * months - build


def _expected(case: UseCase) -> Dict[str, float]:
    return {
        "hours": _bounds("hours", case.hours_saved_per_user_month)[1],
        "adoption": _bounds("adoption", case.adoption)[1],
        "run": _bounds("run", case.monthly_run_cost)[1],
        "build": _bounds("build", case.build_cost)[1],
    }


def point_estimate(case: UseCase, months: int = 12) -> Dict[str, Optional[float]]:
    """ROI using the expected value of every input."""
    e = _expected(case)
    net = _net(case, months, e["hours"], e["adoption"], e["run"], e["build"])
    return {"net": round(net, 2), "roi": round(net / e["build"], 4) if e["build"] else None}


def _percentile(ordered: Sequence[float], p: float) -> float:
    pos = p * (len(ordered) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def simulate(case: UseCase, months: int = 12, trials: int = 5000, seed: int = 7) -> Dict[str, float]:
    """Monte Carlo over every uncertain input. Seeded, so the same inputs give the same answer."""
    if months < 1 or trials < 1:
        raise ValueError("months and trials must be at least 1")
    rng = random.Random(seed)
    nets = sorted(
        _net(
            case,
            months,
            _sample(rng, "hours", case.hours_saved_per_user_month),
            _sample(rng, "adoption", case.adoption),
            _sample(rng, "run", case.monthly_run_cost),
            _sample(rng, "build", case.build_cost),
        )
        for _ in range(trials)
    )
    return {
        "p10": round(_percentile(nets, 0.10), 2),
        "p50": round(_percentile(nets, 0.50), 2),
        "p90": round(_percentile(nets, 0.90), 2),
        "mean": round(sum(nets) / trials, 2),
        "prob_positive": round(sum(n > 0 for n in nets) / trials, 4),
    }


def tornado(case: UseCase, months: int = 12) -> List[Dict[str, Any]]:
    """Net value with each uncertain input at its low and high, the rest at expected. Widest swing first."""
    e = _expected(case)
    fields = {
        "hours": case.hours_saved_per_user_month,
        "adoption": case.adoption,
        "run": case.monthly_run_cost,
        "build": case.build_cost,
    }
    rows = []
    for key, spec in fields.items():
        low, _mode, high = _bounds(key, spec)
        if low == high:
            continue
        at_low = _net(case, months, **{**e, key: low})
        at_high = _net(case, months, **{**e, key: high})
        rows.append({"input": key, "net_at_low": round(at_low, 2), "net_at_high": round(at_high, 2), "swing": round(abs(at_high - at_low), 2)})
    return sorted(rows, key=lambda r: (-r["swing"], r["input"]))


def rank_cases(cases: Sequence[UseCase], months: int = 12, trials: int = 2000, seed: int = 7) -> List[Dict[str, Any]]:
    """Use cases by median net value, with the odds of losing money alongside."""
    rows = [{"name": c.name, **simulate(c, months, trials, seed)} for c in cases]
    return sorted(rows, key=lambda r: (-r["p50"], r["name"]))


# ---------------------------------------------------------------------------
# Build against buy
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Option:
    name: str
    upfront: float
    annual: float
    annual_growth: float = 0.0
    annual_benefit: float = 0.0
    delay_years: int = 0

    def __post_init__(self) -> None:
        _finite("upfront", self.upfront, minimum=0)
        _finite("annual", self.annual, minimum=0)
        _finite("annual_benefit", self.annual_benefit, minimum=0)
        if _finite("annual_growth", self.annual_growth) <= -1:
            raise ValueError("annual_growth must be above -1")
        if self.delay_years < 0:
            raise ValueError("delay_years cannot be negative")

    def costs(self, years: int) -> List[float]:
        return [self.annual * (1 + self.annual_growth) ** y for y in range(years)]

    def benefits(self, years: int) -> List[float]:
        return [self.annual_benefit if y >= self.delay_years else 0.0 for y in range(years)]


def npv(cash_flows: Sequence[float], rate: float) -> float:
    """Net present value where ``cash_flows[0]`` happens now."""
    if rate <= -1:
        raise ValueError("rate must be above -1")
    return sum(cf / (1 + rate) ** t for t, cf in enumerate(cash_flows))


def irr(cash_flows: Sequence[float], low: float = -0.99, high: float = 10.0) -> Optional[float]:
    """Rate at which NPV is zero, by bisection, or None when no sign change exists."""
    f_low, f_high = npv(cash_flows, low), npv(cash_flows, high)
    if f_low == 0:
        return low
    if f_high == 0:
        return high
    if f_low * f_high > 0:
        return None
    for _ in range(200):
        mid = (low + high) / 2
        f_mid = npv(cash_flows, mid)
        if abs(f_mid) < 1e-9:
            return mid
        if f_low * f_mid < 0:
            high = mid
        else:
            low, f_low = mid, f_mid
    return (low + high) / 2


def net_flows(option: Option, years: int) -> List[float]:
    """Yearly net cash flow. Year 0 carries the upfront cost; years run 0 to years - 1."""
    flows = [b - c for b, c in zip(option.benefits(years), option.costs(years), strict=True)]
    flows[0] -= option.upfront
    return flows


def payback(flows: Sequence[float], rate: float = 0.0) -> Optional[int]:
    """First year when cumulative (optionally discounted) net cash flow is non-negative, or None."""
    running = 0.0
    for year, flow in enumerate(flows):
        running += flow / (1 + rate) ** year
        if running >= 0:
            return year
    return None


def evaluate(option: Option, years: int, rate: float) -> Dict[str, Any]:
    flows = net_flows(option, years)
    total_cost = option.upfront + sum(option.costs(years))
    rate_of_return = irr(flows)
    return {
        "name": option.name,
        "npv": round(npv(flows, rate), 2),
        "irr": None if rate_of_return is None else round(rate_of_return, 4),
        "total_cost": round(total_cost, 2),
        "payback_year": payback(flows),
        "discounted_payback_year": payback(flows, rate),
    }


def compare(options: Sequence[Option], years: int = 5, rate: float = 0.1) -> List[Dict[str, Any]]:
    """Options ranked by net present value, best first."""
    if years < 1:
        raise ValueError("years must be at least 1")
    if not options:
        raise ValueError("no options to compare")
    return sorted((evaluate(o, years, rate) for o in options), key=lambda r: (-r["npv"], r["name"]))


def crossover_year(a: Option, b: Option, horizon: int = 15) -> Optional[int]:
    """First year when the cumulative-cost ordering of a and b flips, or None within the horizon.

    Year 0 sets the starting order, including each option's first recurring cost. A flip means the option
    that started cheaper has become the more expensive one.
    """
    cum_a, cum_b = a.upfront, b.upfront
    start: Optional[int] = None
    for year in range(horizon):
        cum_a += a.annual * (1 + a.annual_growth) ** year
        cum_b += b.annual * (1 + b.annual_growth) ** year
        order = (cum_a > cum_b) - (cum_a < cum_b)
        if start is None:
            start = order
        elif order not in (0, start):
            return year
    return None


# ---------------------------------------------------------------------------
# Weighted vendor matrix
# ---------------------------------------------------------------------------

Weights = Mapping[str, float]
Scores = Mapping[str, Mapping[str, float]]


def normalize(weights: Weights) -> Dict[str, float]:
    total = sum(weights.values())
    if total <= 0 or any(w < 0 for w in weights.values()):
        raise ValueError("weights must be non-negative and sum above zero")
    return {k: w / total for k, w in weights.items()}


def _validate(weights: Weights, scores: Scores) -> None:
    if not scores:
        raise ValueError("no vendors to rank")
    for vendor, row in scores.items():
        missing = set(weights) - set(row)
        if missing:
            raise ValueError(f"{vendor} is missing scores for: {sorted(missing)}")
        if any(not 0 <= v <= 10 for v in row.values()):
            raise ValueError(f"{vendor} has a score outside 0 to 10")


def rank(weights: Weights, scores: Scores) -> List[Tuple[str, float]]:
    """Vendors by weighted score, best first. Ties break alphabetically."""
    _validate(weights, scores)
    w = normalize(weights)
    totals = {v: sum(w[c] * row[c] for c in w) for v, row in scores.items()}
    return sorted(totals.items(), key=lambda item: (-item[1], item[0]))


def margin(weights: Weights, scores: Scores) -> float:
    """Gap between first and second place, in score points."""
    ordered = rank(weights, scores)
    return ordered[0][1] - ordered[1][1] if len(ordered) > 1 else ordered[0][1]


def flip_points(weights: Weights, scores: Scores, max_factor: float = 10.0) -> List[Dict[str, Any]]:
    """For each criterion and direction, the smallest weight change that hands the lead to someone else.

    ``pct_change`` is relative to the current weight (0.5 means 50 percent heavier, -0.5 half as heavy).
    Criteria that cannot change the winner within the search range are omitted. Smallest change first.
    """
    leader = rank(weights, scores)[0][0]
    found = []
    for criterion, current in weights.items():
        if current == 0:
            continue
        for direction, (lo, hi) in (("up", (1.0, max_factor)), ("down", (0.0, 1.0))):
            edge = hi if direction == "up" else lo
            if rank({**weights, criterion: current * edge}, scores)[0][0] == leader:
                continue
            inside, outside = (lo, hi) if direction == "up" else (hi, lo)  # inside keeps the leader
            for _ in range(60):
                mid = (inside + outside) / 2
                if rank({**weights, criterion: current * mid}, scores)[0][0] == leader:
                    inside = mid
                else:
                    outside = mid
            new_leader = rank({**weights, criterion: current * outside}, scores)[0][0]
            found.append({"criterion": criterion, "direction": direction, "pct_change": round(outside - 1, 4), "new_leader": new_leader})
    return sorted(found, key=lambda r: (abs(r["pct_change"]), r["criterion"], r["direction"]))


def win_share(weights: Weights, scores: Scores, noise: float = 0.3, trials: int = 2000, seed: int = 7) -> Dict[str, float]:
    """Share of trials each vendor wins when every weight is jittered by up to +-noise (0.3 is 30 percent)."""
    if not 0 <= noise < 1:
        raise ValueError("noise must be in [0, 1)")
    rng = random.Random(seed)
    wins: Dict[str, int] = dict.fromkeys(scores, 0)
    for _ in range(trials):
        jittered = {c: w * (1 + rng.uniform(-noise, noise)) for c, w in weights.items()}
        wins[rank(jittered, scores)[0][0]] += 1
    return {v: round(n / trials, 4) for v, n in sorted(wins.items())}


# ---------------------------------------------------------------------------
# AI readiness
# ---------------------------------------------------------------------------

DIMENSIONS: Dict[str, float] = {
    "strategy": 0.15,
    "data": 0.20,
    "technology": 0.15,
    "talent": 0.15,
    "governance": 0.20,
    "operations": 0.15,
}
LEVELS = [(80, "Leading"), (60, "Scaling"), (40, "Developing"), (0, "Emerging")]


def level(points: float) -> str:
    for floor, name in LEVELS:
        if points >= floor:
            return name
    return LEVELS[-1][1]


def score(answers: Mapping[str, Sequence[float]], weights: Optional[Weights] = None) -> Dict[str, Any]:
    """``answers`` maps each dimension to ratings from 1 to 5. Returns dimension scores out of 100, an overall score and a level."""
    weights = weights or DIMENSIONS
    if abs(sum(weights.values()) - 1.0) > 1e-9:
        raise ValueError("weights must sum to 1")
    missing = [d for d in weights if not answers.get(d)]
    if missing:
        raise ValueError(f"no ratings for: {', '.join(sorted(missing))}")
    dims = {}
    for name in weights:
        ratings = answers[name]
        if any(not 1 <= r <= 5 for r in ratings):
            raise ValueError(f"{name}: ratings must be 1 to 5")
        dims[name] = round((sum(ratings) / len(ratings) - 1) / 4 * 100, 1)
    overall = round(sum(dims[d] * weights[d] for d in weights), 1)
    return {"overall": overall, "level": level(overall), "dimensions": dims}


def gaps(result: Mapping[str, Any], target: float = 60.0) -> List[Tuple[str, float]]:
    """Dimensions below target, weakest first, with the points needed to reach it."""
    below = [(d, v) for d, v in result["dimensions"].items() if v < target]
    return [(d, round(target - v, 1)) for d, v in sorted(below, key=lambda item: (item[1], item[0]))]


def roadmap(result: Mapping[str, Any], target: float = 60.0, weights: Optional[Weights] = None) -> List[Tuple[str, float, float]]:
    """Gap work ordered by impact on the overall score: points to close times the dimension's weight."""
    weights = weights or DIMENSIONS
    items = [(d, need, round(need * weights[d], 2)) for d, need in gaps(result, target)]
    return sorted(items, key=lambda item: (-item[2], item[0]))


# ---------------------------------------------------------------------------
# JSON entry point for the command line
# ---------------------------------------------------------------------------

KINDS = ("unit-economics", "roi", "build-buy", "vendors", "readiness")


def _tuple_ranges(spec: Mapping[str, Any]) -> Dict[str, Any]:
    return {k: tuple(v) if isinstance(v, list) else v for k, v in spec.items()}


def run_spec(kind: str, spec: Mapping[str, Any]) -> Dict[str, Any]:
    """Run one instrument from a JSON-shaped spec. Raises ValueError on a malformed spec."""
    try:
        if kind == "unit-economics":
            fields = dict(spec["economics"])
            ue = UnitEconomics(**fields)
            out: Dict[str, Any] = {
                "cost_per_request": ue.cost_per_request(),
                "inference_cost_per_user": ue.inference_cost(),
                "profit_per_user": ue.profit_per_user(),
                "gross_margin": ue.gross_margin(),
                "loss_threshold_requests": ue.loss_threshold_requests(),
            }
            if "fixed_monthly_cost" in spec:
                out["breakeven_users"] = ue.breakeven_users(spec["fixed_monthly_cost"])
            if "target_margin" in spec:
                out["max_requests_for_margin"] = ue.max_requests_for_margin(spec["target_margin"])
                out["price_for_margin"] = ue.price_for_margin(spec["target_margin"])
            out["tail"] = {str(m): ue.tail_margin(m) for m in spec.get("tail_multiples", [2, 5, 10])}
            return out
        if kind == "roi":
            cases = [UseCase(**_tuple_ranges(c)) for c in spec["cases"]]
            months = int(spec.get("months", 12))
            return {
                "ranking": rank_cases(cases, months, int(spec.get("trials", 2000)), int(spec.get("seed", 7))),
                "tornado": {c.name: tornado(c, months) for c in cases},
                "point": {c.name: point_estimate(c, months) for c in cases},
            }
        if kind == "build-buy":
            options = [Option(**o) for o in spec["options"]]
            years, rate = int(spec.get("years", 5)), float(spec.get("rate", 0.1))
            result: Dict[str, Any] = {"ranking": compare(options, years, rate)}
            if len(options) == 2:
                result["crossover_year"] = crossover_year(options[0], options[1])
            return result
        if kind == "vendors":
            weights, scores = spec["weights"], spec["scores"]
            return {
                "ranking": rank(weights, scores),
                "margin": margin(weights, scores),
                "flip_points": flip_points(weights, scores),
                "win_share": win_share(weights, scores, float(spec.get("noise", 0.3))),
            }
        if kind == "readiness":
            result = score(spec["answers"], spec.get("weights"))
            target = float(spec.get("target", 60))
            result["gaps"] = gaps(result, target)
            result["roadmap"] = roadmap(result, target, spec.get("weights"))
            return result
    except (KeyError, TypeError) as exc:
        raise ValueError(f"malformed {kind} spec: {exc}") from None
    raise ValueError(f"unknown kind '{kind}', expected one of {', '.join(KINDS)}")
