"""WEB-03: scenarios of the web app (`web_scenarios.json`).

The paper game has exactly one scenario, `simulation_config.json`, and stays that way. The web app draws one scenario
per session so that a second play differs. A scenario is the base config with an `overrides` subtree laid over it
(the same rules, other values), plus the chain that explains its attacks:

    company value --protection goal--> business case (band) --> attack that pays off for an attacker

`chains` names, per attack of the scenario, the value and the goal. The check ties the chain to the numbers: the goal
is one the attack weighs highest, the value has a business case for that goal, the case is anchored to this attack
(`like_attack`) and its band is not the lowest (a damage nobody cares about attracts no attacker). At least one chain
ends in the highest band: the crown jewel of the scenario. The scenario marked `paper` is the paper game unchanged.

Texts (name for the facilitator, risk and motive per chain) live in `content/web.toml` under `web.szenarien.<id>`.
Nothing here computes a game formula.

Balance of a scenario: write its config as a candidate and hand it to the existing tools,
    uv run planspiel web-szenario --name <id> --out build/<id>.json
    uv run planspiel gate --config build/<id>.json
    uv run pytest tests -m balance --planspiel-config build/<id>.json
Two checks of tests/test_strategies.py do not apply to a scenario with other attacks than the paper game:
`test_the_configured_clue_mapping_is_complete` and `test_the_good_strategy_is_derived_from_the_clues` read the printed
clue matrix (clues.toml) and the reference strategy derived from it, which know only the paper attacks.
tests/test_web_content.py checks instead that a find hints at every bonus measure of every attack of every scenario.
What the balance runs taught so far: a measure that is a bonus in two waves of a scenario, or a cheap one that is
already popular, becomes near mandatory; a small mitigation cap makes every point of protection worth more customer
satisfaction, so overspending starts to pay; and the practice wave keeps its bonus measures to itself.
"""
import copy
import json
import re
from fractions import Fraction
from pathlib import Path
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from planspiel import rules
from planspiel.config import Config, config_from_raw
from planspiel.texts import Texts
from planspiel.validate import ConfigError, Issue

SCENARIOS_FILE = "web_scenarios.json"
SCENARIO_KEYS = {"paper", "weight", "overrides", "value_cases", "chains"}
GOALS = ("c", "i", "a")
_ID = re.compile(r"[a-z][a-z0-9_]*\Z")


@dataclass(frozen=True)
class Pool:
    """Everything the scenarios can bring, for checks that must hold whichever scenario is drawn: the attack ids,
    the bonus measures per attack and the extra giveaway stems of the web-only attacks."""

    attack_ids: Tuple[str, ...]
    countermeasures: Dict[str, frozenset] = field(default_factory=dict)
    stems: Dict[str, Tuple[str, ...]] = field(default_factory=dict)

    def forbidden(self, own: str | None = None) -> Tuple[str, ...]:
        """Attack ids and stems that give an attack away; with `own`, those of every other attack."""
        ids = [attack_id for attack_id in self.attack_ids if attack_id != own]
        return tuple(ids + [stem for attack_id, stems in self.stems.items() if attack_id != own for stem in stems])


def build_pool(base_raw: Dict, data: Dict) -> Pool:
    """Pool over all scenarios whose config is valid (invalid ones are reported by `check_scenarios`)."""
    attack_ids: List[str] = []
    bonus: Dict[str, set] = {}
    for scenario_id, scenario in data.get("scenarios", {}).items():
        try:
            cfg = config_from_raw(scenario_raw_config(base_raw, scenario), f"{SCENARIOS_FILE}:{scenario_id}")
        except (ConfigError, AttributeError, TypeError):
            continue
        for wave in cfg.waves:
            if wave.attack_id not in attack_ids:
                attack_ids.append(wave.attack_id)
            bonus.setdefault(wave.attack_id, set()).update(entry.measure for entry in wave.bonus_measures)
    stems = {attack_id: tuple(str(stem).lower() for stem in stems) for attack_id, stems in data.get("giveaway", {}).items()}
    return Pool(tuple(attack_ids), {attack_id: frozenset(measures) for attack_id, measures in bonus.items()}, stems)


def load_scenarios(path: Path) -> Dict:
    return json.loads(Path(path).read_text(encoding="utf-8"), parse_float=Fraction)


def merge_overrides(base: Dict, overrides: Dict) -> Dict:
    """Deep copy of `base` with `overrides` laid over it: dicts merge key by key, null removes a key, everything else
    (lists) replaces."""
    merged = copy.deepcopy(base)
    for key, value in overrides.items():
        if value is None:
            merged.pop(key, None)
        elif isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_overrides(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def scenario_raw_config(base_raw: Dict, scenario: Dict) -> Dict:
    return merge_overrides(base_raw, scenario.get("overrides", {}))


def scenario_value_cases(web: Texts, scenario: Dict) -> Dict[str, Dict[str, str]]:
    """Value id to {goal: business case}: the links of web.toml with the scenario's own links laid over them."""
    werte = web.subtree("web.werte") if web.has("web.werte") else {}
    links = {value_id: dict(entry.get("faelle", {})) for value_id, entry in werte.items()}
    for value_id, own in scenario.get("value_cases", {}).items():
        links.setdefault(value_id, {}).update(own)
    return links


def main_goals(cfg: Config, attack_id: str) -> List[str]:
    """The goals the attack's wave weighs highest (ties count for each)."""
    wave = next(wave for wave in cfg.waves if wave.attack_id == attack_id)
    sheet = rules.worksheet_constants(cfg, wave)
    by_goal = dict(zip(GOALS, (sheet.w_c, sheet.w_i, sheet.w_a)))
    top = max(by_goal.values())
    return [goal for goal in GOALS if by_goal[goal] == top]


def scenario_chains(cfg: Config, web: Texts, scenario: Dict) -> List[Dict]:
    """The checked chains in wave order: wave, attack, value, goal, business case and its band."""
    cases = {case.id: case for case in (cfg.risk_matrix.cases if cfg.risk_matrix else ())}
    links = scenario_value_cases(web, scenario)
    by_attack = {chain["attack"]: chain for chain in scenario.get("chains", [])}
    chains = []
    for wave in cfg.waves:
        chain = by_attack[wave.attack_id]
        case = cases[links[chain["value"]][chain["goal"]]]
        chains.append({
            "wave_id": wave.wave_id, "attack": wave.attack_id, "value": chain["value"], "goal": chain["goal"],
            "case": case.id, "band": case.band,
        })
    return chains


ATTACK_TEXT_KEYS = ("name", "narrative", "cia_rationale", "case_1", "case_2", "case_3")


def check_scenarios(base_raw: Dict, data: Dict, web: Texts, texts: Texts | None = None) -> List[Issue]:
    issues: List[Issue] = []
    scenarios = data.get("scenarios")
    if not isinstance(scenarios, dict) or not scenarios:
        return [Issue("error", "scenario.missing", "scenarios", "Mindestens ein Szenario ist nötig")]
    if data.get("default") not in scenarios:
        issues.append(Issue("error", "scenario.default", "default", "Das Standard-Szenario fehlt in scenarios"))
    if sum(1 for scenario in scenarios.values() if isinstance(scenario, dict) and scenario.get("paper")) != 1:
        issues.append(Issue("error", "scenario.paper", "scenarios", "Genau ein Szenario ist das Spiel vor Ort (paper)"))
    werte = set(web.subtree("web.werte")) if web.has("web.werte") else set()
    for scenario_id, scenario in scenarios.items():
        path = f"scenarios.{scenario_id}"
        if not _ID.match(str(scenario_id)) or not isinstance(scenario, dict):
            issues.append(Issue("error", "scenario.id", path, "Kennung: Kleinbuchstaben, Ziffern, Unterstrich"))
            continue
        for key in set(scenario) - SCENARIO_KEYS:
            issues.append(Issue("error", "scenario.unknown_key", f"{path}.{key}", "Unbekannter Schlüssel"))
        weight = scenario.get("weight")
        if not isinstance(weight, int) or isinstance(weight, bool) or weight < 0:
            issues.append(Issue("error", "scenario.weight", f"{path}.weight", "Gewicht der Ziehung: ganze Zahl ab null"))
        if scenario.get("paper") and (scenario.get("overrides") or scenario.get("value_cases")):
            issues.append(Issue("error", "scenario.paper_changed", path, "Das Spiel vor Ort bleibt ohne Abweichungen"))
        if not web.has(f"web.szenarien.{scenario_id}.name"):
            issues.append(Issue("error", "scenario.text", f"web.szenarien.{scenario_id}.name", "Name fehlt in web.toml"))
        try:
            cfg = config_from_raw(scenario_raw_config(base_raw, scenario), f"{SCENARIOS_FILE}:{scenario_id}")
        except ConfigError as error:
            issues += [Issue("error", f"scenario.config.{issue.code}", f"{path}.overrides.{issue.path}", issue.message) for issue in error.issues]
            continue
        issues += _check_chains(cfg, web, scenario, scenario_id, werte)
        issues += _check_attack_texts(cfg, web, texts, scenario_id)
        issues += _check_case_texts(base_raw, cfg, web, texts, scenario_id)
    if not any(isinstance(s, dict) and isinstance(s.get("weight"), int) and s["weight"] > 0 for s in scenarios.values()):
        issues.append(Issue("error", "scenario.weight", "scenarios", "Kein Szenario kann gezogen werden"))
    pool = build_pool(base_raw, data)
    for attack_id, stems in data.get("giveaway", {}).items():
        if attack_id not in pool.attack_ids or not isinstance(stems, list) or any(not isinstance(x, str) or len(x) < 5 for x in stems):
            issues.append(Issue("error", "scenario.giveaway", f"giveaway.{attack_id}", "Wortstämme (ab fünf Zeichen) eines Angriffs der Szenarien"))
    known = set(scenarios)
    for scenario_id in (set(web.subtree("web.szenarien")) if web.has("web.szenarien") else set()) - known:
        issues.append(Issue("error", "scenario.text", f"web.szenarien.{scenario_id}", "Text ohne Szenario"))
    return issues


def _check_case_texts(base_raw: Dict, cfg: Config, web: Texts, texts: Texts | None, scenario_id: str) -> List[Issue]:
    """Every business case of the scenario has its case and answer; a case whose band differs from the paper game
    needs its own answer, because the answer of the management is what tells the players how much is at stake."""
    issues: List[Issue] = []
    if texts is None or cfg.risk_matrix is None:
        return issues
    paper_bands = {case["id"]: case.get("band") for case in base_raw.get("risk_matrix", {}).get("cases", [])}
    for case in cfg.risk_matrix.cases:
        own = f"web.szenarien.{scenario_id}.faelle.{case.id}"
        if web.has(f"web.faelle.{case.id}"):
            found = dict(web.subtree(f"web.faelle.{case.id}"))
        elif texts.has(f"sheets.cheatsheet.cases.{case.id}"):
            found = dict(texts.subtree(f"sheets.cheatsheet.cases.{case.id}"))
        else:
            found = {}
        if web.has(own):
            found.update(web.subtree(own))
        for key in ("case", "answer"):
            if not str(found.get(key, "")).strip():
                issues.append(Issue("error", "scenario.case_text", f"web.faelle.{case.id}.{key}", "Text des Falls fehlt"))
        if case.id in paper_bands and paper_bands[case.id] != case.band and not web.has(f"{own}.answer"):
            issues.append(Issue("error", "scenario.case_text", f"{own}.answer", "Anderes Band als vor Ort: eigene Antwort nötig"))
    return issues


def _check_attack_texts(cfg: Config, web: Texts, texts: Texts | None, scenario_id: str) -> List[Issue]:
    """Every attack of the scenario has its revealed texts (texte.toml or web.angriffe), a reason for every bonus
    measure and the three headlines."""
    issues: List[Issue] = []
    for wave in cfg.waves:
        attack_id = wave.attack_id
        own = f"web.angriffe.{attack_id}"
        if web.has(own):
            revealed = web.subtree(own)
        elif texts is not None and texts.has(f"attacks.{attack_id}.revealed"):
            revealed = texts.subtree(f"attacks.{attack_id}.revealed")
        elif texts is None:
            continue
        else:
            issues.append(Issue("error", "scenario.attack_text", own, "Texte des Angriffs fehlen (web.angriffe)"))
            continue
        scenario_own = f"web.szenarien.{scenario_id}.angriffe.{attack_id}"
        if web.has(scenario_own):
            revealed = {**revealed, **web.subtree(scenario_own)}
        for key in ATTACK_TEXT_KEYS:
            if not str(revealed.get(key, "")).strip():
                issues.append(Issue("error", "scenario.attack_text", f"{own}.{key}", "Text des Angriffs fehlt"))
        reasons = revealed.get("bonus_reasons", {})
        for entry in wave.bonus_measures:
            if not str(reasons.get(entry.measure, "")).strip():
                issues.append(Issue("error", "scenario.attack_text", f"{own}.bonus_reasons.{entry.measure}", "Begründung des Bonus fehlt"))
        for case in (1, 2, 3):
            if not web.has(f"web.reveal.{attack_id}.headline_case_{case}"):
                issues.append(Issue("error", "scenario.attack_text", f"web.reveal.{attack_id}.headline_case_{case}", "Schlagzeile fehlt"))
    return issues


def _check_chains(cfg: Config, web: Texts, scenario: Dict, scenario_id: str, werte: set) -> List[Issue]:
    issues: List[Issue] = []
    path = f"scenarios.{scenario_id}.chains"
    chains = scenario.get("chains")
    attacks = [wave.attack_id for wave in cfg.waves]
    if not isinstance(chains, list) or sorted(str(c.get("attack")) for c in chains if isinstance(c, dict)) != sorted(attacks):
        return [Issue("error", "scenario.chain_attacks", path, "Genau eine Kette je Angriff des Szenarios")]
    cases = {case.id: case for case in (cfg.risk_matrix.cases if cfg.risk_matrix else ())}
    band_ids = [band.id for band in cfg.risk_matrix.bands] if cfg.risk_matrix else []
    links = scenario_value_cases(web, scenario)
    for value_id, own in scenario.get("value_cases", {}).items():
        for goal, case_id in own.items():
            if value_id not in werte or goal not in GOALS or case_id not in cases or cases[case_id].goal != goal:
                issues.append(Issue("error", "scenario.value_case", f"scenarios.{scenario_id}.value_cases.{value_id}.{goal}", "Fall passt nicht"))
    top = False
    for number, chain in enumerate(chains):
        where = f"{path}[{number}]"
        attack_id, value_id, goal = chain.get("attack"), chain.get("value"), chain.get("goal")
        if value_id not in werte:
            issues.append(Issue("error", "scenario.chain_value", where, f"Unbekannter Wert '{value_id}'"))
            continue
        if goal not in main_goals(cfg, attack_id):
            issues.append(Issue("error", "scenario.chain_goal", where, "Das Schutzziel ist keines, das der Angriff am höchsten gewichtet"))
        case = cases.get(links.get(value_id, {}).get(goal))
        if case is None:
            issues.append(Issue("error", "scenario.chain_case", where, "Der Wert hat keinen Fall für dieses Schutzziel"))
            continue
        if case.like_attack != attack_id:
            issues.append(Issue("error", "scenario.chain_anchor", where, f"Fall '{case.id}' ist nicht an diesen Angriff gebunden (like_attack)"))
        if band_ids and case.band == band_ids[0]:
            issues.append(Issue("error", "scenario.chain_band", where, "Ein Schaden im untersten Band lohnt sich für Angreifer nicht"))
        top = top or bool(band_ids) and case.band == band_ids[-1]
        for key in ("risiko", "motiv"):
            text_key = f"web.szenarien.{scenario_id}.ketten.{attack_id}.{key}"
            if not web.has(text_key) or not str(web.get(text_key)).strip():
                issues.append(Issue("error", "scenario.text", text_key, "Text der Kette fehlt in web.toml"))
    if not top and not issues:
        issues.append(Issue("error", "scenario.crown_jewel", path, "Kein Angriff trifft einen Wert im höchsten Band (Kronjuwel)"))
    return issues
