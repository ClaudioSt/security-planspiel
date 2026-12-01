"""WEB-03: scenarios of the web app. The paper game stays one fixed scenario; the web app draws one per session.

A scenario is the base config with overrides plus the chain company value -> protection goal -> business case ->
attack. These tests pin the standard scenario to the paper game and prove the mechanism with a synthetic second one.
"""
import copy
import json
import shutil
from fractions import Fraction

import pytest

from planspiel.config import load_config, read_raw_config
from planspiel.export_web import WebContentError, build_export, write_export
from planspiel.texts import Texts
from planspiel.web_content import load_web_texts
from planspiel.web_scenarios import (
    check_scenarios, load_scenarios, main_goals, merge_overrides, scenario_chains, scenario_raw_config,
)
from tests.support import REPO_ROOT

CONFIG_PATH = REPO_ROOT / "simulation_config.json"
SCENARIOS_PATH = REPO_ROOT / "web_scenarios.json"


@pytest.fixture(scope="module")
def base_raw():
    return read_raw_config(CONFIG_PATH)


@pytest.fixture(scope="module")
def data():
    return load_scenarios(SCENARIOS_PATH)


@pytest.fixture(scope="module")
def web():
    return load_web_texts(REPO_ROOT / "content" / "web.toml")


@pytest.fixture(scope="module")
def export():
    return build_export(CONFIG_PATH)


def _codes(issues):
    return {issue.code for issue in issues}


def _changed(data, path, value):
    out = copy.deepcopy(data)
    node = out
    for part in path[:-1]:
        node = node[part]
    node[path[-1]] = value
    return out


def test_scenarios_pass(base_raw, data, web):
    assert check_scenarios(base_raw, data, web) == []


def test_the_paper_scenario_is_the_paper_game(base_raw, data, web, export):
    """The default scenario is marked `paper`, has no overrides and exports exactly simulation_config.json."""
    default = data["scenarios"][data["default"]]
    assert default["paper"] is True and not default["overrides"] and not default["value_cases"]
    assert scenario_raw_config(base_raw, default) == base_raw
    exported = json.loads(json.dumps(export["config.json"]))
    from planspiel.export_web import _jsonable

    assert exported == json.loads(json.dumps(_jsonable(base_raw)))
    assert "paper_changed" in " ".join(_codes(check_scenarios(base_raw, _changed(data, ("scenarios", "standard", "overrides"), {"base_cia": {"c": 9}}), web)))


def test_merge_replaces_lists_and_merges_dicts():
    base = {"a": {"x": 1, "y": [1, 2]}, "b": [1]}
    merged = merge_overrides(base, {"a": {"y": [3]}, "b": [2, 3]})
    assert merged == {"a": {"x": 1, "y": [3]}, "b": [2, 3]}
    assert base == {"a": {"x": 1, "y": [1, 2]}, "b": [1]}


def test_every_attack_of_the_standard_scenario_has_a_chain_to_a_value(base_raw, data, web):
    """Value, goal, business case and attack hang together: the goal is one the attack weighs highest, the case is
    anchored to the attack, and no chain ends in the lowest band."""
    cfg = load_config(CONFIG_PATH)
    chains = scenario_chains(cfg, web, data["scenarios"]["standard"])
    assert [chain["attack"] for chain in chains] == [wave.attack_id for wave in cfg.waves]
    cases = {case.id: case for case in cfg.risk_matrix.cases}
    lowest, highest = cfg.risk_matrix.bands[0].id, cfg.risk_matrix.bands[-1].id
    for chain in chains:
        assert chain["goal"] in main_goals(cfg, chain["attack"])
        assert cases[chain["case"]].like_attack == chain["attack"]
        assert chain["band"] != lowest
    assert any(chain["band"] == highest for chain in chains), "a crown jewel"


@pytest.mark.parametrize(
    "path, value, code",
    [
        (("scenarios", "standard", "chains", 0, "value"), "gibt_es_nicht", "scenario.chain_value"),
        (("scenarios", "standard", "chains", 1, "goal"), "c", "scenario.chain_goal"),
        (("scenarios", "standard", "chains", 0, "value"), "buero", "scenario.chain_case"),
        (("scenarios", "standard", "chains", 2, "value"), "nachweise", "scenario.chain_anchor"),
        (("scenarios", "standard", "chains"), [], "scenario.chain_attacks"),
        (("default",), "fehlt", "scenario.default"),
        (("scenarios", "standard", "weight"), -1, "scenario.weight"),
        (("scenarios", "standard", "paper"), False, "scenario.paper"),
        (("scenarios", "standard", "zusatz"), 1, "scenario.unknown_key"),
    ],
)
def test_broken_scenarios_are_refused(base_raw, data, web, path, value, code):
    assert code in _codes(check_scenarios(base_raw, _changed(data, path, value), web))


def test_a_chain_into_the_lowest_band_is_refused(base_raw, data, web):
    """An attack on something whose loss hardly hurts does not pay off: the chain must name a value that matters."""
    broken = copy.deepcopy(data)
    broken["scenarios"]["standard"]["paper"] = False
    broken["scenarios"]["kopie"] = {**copy.deepcopy(data["scenarios"]["standard"]), "paper": True}
    raw = copy.deepcopy(base_raw)
    cases = copy.deepcopy(raw["risk_matrix"]["cases"])
    for case in cases:
        if case["id"] == "design_data":
            case["band"] = "low"
    # the band of an anchored case follows the attack's unprotected damage, so the damage shrinks with it
    broken["scenarios"]["standard"]["overrides"] = {"risk_matrix": {"cases": cases}, "attacks": {"exfil": {"s_unit": 5}}}
    web_data = copy.deepcopy(web.data)
    web_data["web"]["szenarien"]["kopie"] = copy.deepcopy(web_data["web"]["szenarien"]["standard"])
    # the config check already refuses an attack whose unprotected damage lies in the lowest band; the chain check
    # (scenario.chain_band) is the second line for a case that is not anchored by damage
    assert _codes(check_scenarios(base_raw, broken, Texts(web_data))) == {"scenario.config.risk.attack_band"}


def test_missing_chain_texts_are_refused(base_raw, data, web):
    texts = copy.deepcopy(web.data)
    del texts["web"]["szenarien"]["standard"]["ketten"]["ot"]["motiv"]
    assert "scenario.text" in _codes(check_scenarios(base_raw, data, Texts(texts)))
    texts = copy.deepcopy(web.data)
    texts["web"]["szenarien"]["verwaist"] = {"name": "Ohne Szenario"}
    assert "scenario.text" in _codes(check_scenarios(base_raw, data, Texts(texts)))


def test_overrides_must_give_a_valid_config(base_raw, data, web):
    broken = copy.deepcopy(data)
    broken["scenarios"]["standard"]["paper"] = False
    broken["scenarios"]["kopie"] = {**copy.deepcopy(data["scenarios"]["standard"]), "paper": True}
    waves = copy.deepcopy(base_raw["waves"])
    waves[0]["weights"] = {"c": Fraction(1, 2), "i": Fraction(1, 2), "a": Fraction(1, 2)}
    broken["scenarios"]["standard"]["overrides"] = {"waves": waves}
    assert any(code.startswith("scenario.config.") for code in _codes(check_scenarios(base_raw, broken, web)))


def test_export_carries_the_chain_only_behind_the_veil(export, data):
    """The chain names the attacks: the overview is server-only, risk and motive come with their wave, and the
    always-visible part knows neither the scenario nor its texts."""
    content = export["content.json"]
    assert "szenarien" not in content["always"]["web"]
    public = json.dumps(content["always"], ensure_ascii=False)
    scenario = content["server"]["scenario"]
    assert scenario["id"] == data["default"] and scenario["paper"] is True and scenario["name"]
    assert scenario["name"] not in public
    assert [chain["wave_id"] for chain in scenario["chains"]] == [1, 2, 3]
    for wave_id, wave in content["waves"].items():
        chain = wave["chain"]
        assert chain["risk"] and chain["motive"] and chain["value"] in content["always"]["web"]["werte"]
        assert chain["risk"] not in public and chain["motive"] not in public
        assert chain["goal"] in ("c", "i", "a")


def test_chain_texts_name_only_their_own_attack(web):
    from planspiel.texts import load_content
    from planspiel.web_content import check_web_texts

    content = load_content(REPO_ROOT / "content")
    cfg = load_config(CONFIG_PATH)
    texts = copy.deepcopy(web.data)
    texts["web"]["szenarien"]["standard"]["ketten"]["ot"]["motiv"] += " Am Ende steht ein Lösegeld."
    assert "web.giveaway" in _codes(check_web_texts(cfg, Texts(texts), content.terms, content.texts))


def test_export_index_lists_the_scenarios(export, data):
    index = export["scenarios.json"]
    assert index["default"] == data["default"]
    assert index["scenarios"]["standard"] == {"weight": 1, "paper": True, "dir": ""}
    assert export["manifest.json"]["scenarios"] == sorted(data["scenarios"])


def test_a_second_scenario_gets_its_own_config_and_content(tmp_path, base_raw, data):
    """Mechanism check with a synthetic scenario: other weights for the first attack move its main goal, so its
    chain must name a value and a case for that goal. The export writes its own config and content."""
    for name in ("simulation_config.json", "web_scenarios.json"):
        shutil.copy(REPO_ROOT / name, tmp_path / name)
    shutil.copytree(REPO_ROOT / "content", tmp_path / "content")
    waves = json.loads((tmp_path / "simulation_config.json").read_text(encoding="utf-8"))["waves"]
    waves[0]["weights"] = {"c": 0.2, "i": 0.2, "a": 0.6}
    cases = json.loads((tmp_path / "simulation_config.json").read_text(encoding="utf-8"))["risk_matrix"]["cases"]
    for case in cases:
        if case["id"] == "data_trust":
            del case["like_attack"]
        if case["id"] == "production_days":
            case["like_attack"] = "ransomware"
    scenarios = json.loads((tmp_path / "web_scenarios.json").read_text(encoding="utf-8"))
    scenarios["scenarios"]["probe"] = {
        "weight": 2,
        # the attack type decides the goal: with availability hit hardest, the case for availability may anchor it
        "overrides": {
            "waves": waves, "risk_matrix": {"cases": cases},
            "attacks": {"ransomware": {"cia_impact": {"c": -1, "i": -1, "a": -3}}},
        },
        "value_cases": {},
        "chains": [
            {"attack": "ransomware", "value": "produktionsbetrieb", "goal": "a"},
            {"attack": "ot", "value": "fertigung", "goal": "a"},
            {"attack": "exfil", "value": "konstruktionsdaten", "goal": "c"},
        ],
    }
    (tmp_path / "web_scenarios.json").write_text(json.dumps(scenarios), encoding="utf-8")
    with pytest.raises(WebContentError) as error:
        build_export(tmp_path / "simulation_config.json")
    assert {issue.code for issue in error.value.issues} == {"scenario.text"}

    web_toml = tmp_path / "content" / "web.toml"
    standard = load_web_texts(web_toml).subtree("web.szenarien.standard")
    block = ['\n[web.szenarien.probe]\nname = "Probe"\n']
    for attack_id, chain in standard["ketten"].items():
        block.append(f'[web.szenarien.probe.ketten.{attack_id}]\nrisiko = {json.dumps(chain["risiko"], ensure_ascii=False)}\nmotiv = {json.dumps(chain["motiv"], ensure_ascii=False)}\n')
    web_toml.write_text(web_toml.read_text(encoding="utf-8") + "\n".join(block), encoding="utf-8")

    out = tmp_path / "out"
    export = write_export(tmp_path / "simulation_config.json", out)
    assert export["scenarios.json"]["scenarios"]["probe"] == {"weight": 2, "paper": False, "dir": "scenarios/probe"}
    probe_config = json.loads((out / "scenarios" / "probe" / "config.json").read_text(encoding="utf-8"))
    probe_content = json.loads((out / "scenarios" / "probe" / "content.json").read_text(encoding="utf-8"))
    assert probe_config["waves"][0]["weights"]["a"] == "0.6" != export["config.json"]["waves"][0]["weights"]["a"]
    assert json.loads((out / "config.json").read_text(encoding="utf-8"))["waves"][0]["weights"] == export["config.json"]["waves"][0]["weights"]
    assert probe_content["server"]["scenario"]["id"] == "probe"
    assert probe_content["waves"]["1"]["chain"]["value"] == "produktionsbetrieb"
    assert probe_content["waves"]["1"]["chain"]["goal"] == "a"
    assert json.loads((out / "content.json").read_text(encoding="utf-8"))["waves"]["1"]["chain"]["goal"] == "i"


# --- the second scenario and the pool of attacks ---
def _cfg(base_raw, data, scenario_id):
    from planspiel.config import config_from_raw

    return config_from_raw(scenario_raw_config(base_raw, data["scenarios"][scenario_id]), scenario_id)


def test_no_scenario_can_be_drawn_is_refused(base_raw, data, web):
    broken = copy.deepcopy(data)
    for scenario in broken["scenarios"].values():
        scenario["weight"] = 0
    assert "scenario.weight" in _codes(check_scenarios(base_raw, broken, web))
    # switching one scenario off is fine, e.g. the paper game when the web app should always differ
    assert check_scenarios(base_raw, _changed(data, ("scenarios", "standard", "weight"), 0), web) == []


def test_null_in_overrides_removes_a_key():
    assert merge_overrides({"a": {"x": 1, "y": 2}}, {"a": {"x": None}}) == {"a": {"y": 2}}


def test_second_scenario_hits_all_three_goals_and_has_an_integrity_attack(base_raw, data, web):
    """The paper game has no attack whose main goal is integrity. The second scenario brings one, and its first
    attack weighs availability highest, as that attack type does."""
    cfg = _cfg(base_raw, data, "praezision")
    chains = scenario_chains(cfg, web, data["scenarios"]["praezision"])
    assert sorted(chain["goal"] for chain in chains) == ["a", "c", "i"]
    assert [main_goals(cfg, wave.attack_id) for wave in cfg.waves] == [["a"], ["i"], ["c"]]
    by_attack = {chain["attack"]: chain for chain in chains}
    assert by_attack["manipulation"]["value"] == "auftragsdaten" and by_attack["manipulation"]["band"] == "high"
    assert "ot" not in cfg.attacks and "manipulation" in cfg.attacks


def test_every_scenario_has_the_same_unprotected_damage(base_raw, data):
    """RoS divides by the same loss without protection in every scenario, so results stay comparable and the RoS
    formula the players know holds whichever scenario is drawn."""
    from planspiel import rules

    totals = set()
    for scenario_id in data["scenarios"]:
        cfg = _cfg(base_raw, data, scenario_id)
        totals.add(rules.base_losses(cfg.waves, cfg.attacks))
    assert len(totals) == 1


def test_scenarios_keep_measures_budgets_and_events(base_raw, data):
    """A scenario changes what attacks and what they hit, never what the players can buy or what it costs."""
    for scenario in data["scenarios"].values():
        assert set(scenario["overrides"]) <= {"attacks", "waves", "risk_matrix"}


def test_pool_covers_every_attack_and_its_stems(base_raw, data):
    from planspiel.web_scenarios import build_pool

    pool = build_pool(base_raw, data)
    assert set(pool.attack_ids) == {"ransomware", "ot", "exfil", "manipulation", "uebernahme"}
    assert pool.countermeasures["manipulation"] == {"M5", "M1", "M7"}
    assert {"manipul", "manipulation", "ot"} <= set(pool.forbidden())
    assert "manipul" not in pool.forbidden("manipulation") and "ransomware" in pool.forbidden("manipulation")
    assert "scenario.giveaway" in _codes(check_scenarios(base_raw, _changed(data, ("giveaway",), {"gibt_es_nicht": ["stamm"]}), load_web_texts(REPO_ROOT / "content" / "web.toml")))


def test_web_texts_never_name_an_attack_of_any_scenario(base_raw, data, web):
    """The veil covers the whole pool: a text the players see before a wave must not name an attack that only another
    scenario brings, and a revealed text names only its own attack."""
    from planspiel.texts import load_content
    from planspiel.web_content import check_web_texts
    from planspiel.web_scenarios import build_pool

    content = load_content(REPO_ROOT / "content")
    cfg = load_config(CONFIG_PATH)
    pool = build_pool(base_raw, data)
    assert check_web_texts(cfg, web, content.terms, content.texts, pool) == []
    texts = copy.deepcopy(web.data)
    texts["web"]["mentor"]["analyse"]["paragraphs"][0] += " Achte auf manipulierte Programme."
    assert "web.giveaway" in _codes(check_web_texts(cfg, Texts(texts), content.terms, content.texts, pool))
    texts = copy.deepcopy(web.data)
    texts["web"]["angriffe"]["manipulation"]["narrative"] += " Dahinter steckt Ransomware."
    assert "web.giveaway" in _codes(check_web_texts(cfg, Texts(texts), content.terms, content.texts, pool))


def test_web_only_attack_needs_all_its_texts(base_raw, data, web):
    from planspiel.texts import load_content

    texts = load_content(REPO_ROOT / "content").texts
    assert check_scenarios(base_raw, data, web, texts) == []
    for path in (("angriffe", "manipulation", "narrative"), ("angriffe", "manipulation", "bonus_reasons", "M1"), ("reveal", "manipulation", "headline_case_2")):
        broken = copy.deepcopy(web.data)
        node = broken["web"]
        for part in path[:-1]:
            node = node[part]
        del node[path[-1]]
        assert "scenario.attack_text" in _codes(check_scenarios(base_raw, data, Texts(broken), texts)), path


def test_export_of_the_second_scenario(export, data):
    """Own config, content and golden cases; the same always-visible world, clue list, chat knowledge and answer
    filter as the paper game, so nothing tells the scenarios apart before the first wave."""
    standard = export["content.json"]
    second = export["scenarios/praezision/content.json"]
    assert second["always"] == standard["always"]
    for part in ("clues", "chat", "filter"):
        assert second["server"][part] == standard["server"][part], part
    assert "angriffe" not in standard["always"]["web"]
    assert "manipul" in standard["server"]["filter"]["substrings"]
    assert second["waves"]["2"]["attack_id"] == "manipulation"
    assert second["waves"]["2"]["attack"]["name"] and second["waves"]["2"]["headlines"]["headline_case_1"]
    assert set(second["waves"]["2"]["attack"]["bonus_reasons"]) == {"M5", "M1", "M7"}
    # the first attack is the same type as on paper, but this scenario weighs its goals differently and says so
    assert second["waves"]["1"]["attack"]["cia_rationale"] != standard["waves"]["1"]["attack"]["cia_rationale"]
    assert second["waves"]["1"]["attack"]["narrative"] == standard["waves"]["1"]["attack"]["narrative"]
    golden = export["scenarios/praezision/golden.json"]
    assert len(golden["cases"]) > 100
    assert "golden.json" in export and export["golden.json"]["cases"] != golden["cases"]
    assert export["scenarios.json"]["scenarios"]["praezision"]["dir"] == "scenarios/praezision"


def test_cli_writes_a_scenario_config_the_balance_tools_can_load(tmp_path, capsys):
    from planspiel.cli import main

    out = tmp_path / "praezision.json"
    assert main(["web-szenario", "--name", "praezision", "--out", str(out)]) == 0
    assert "praezision" in capsys.readouterr().out
    cfg = load_config(out)
    assert [wave.attack_id for wave in cfg.waves] == ["ransomware", "manipulation", "exfil"]
    assert main(["web-szenario", "--name", "gibt_es_nicht", "--out", str(out)]) == 1


# --- third scenario: the design data are the crown jewel ---
def test_third_scenario_moves_the_crown_jewel_to_the_design_data(base_raw, data, web):
    """Same attack on the design data as on paper, but here it is the big one: its unprotected damage puts the
    business case into the highest band, and the management says so in its own answer."""
    cfg = _cfg(base_raw, data, "entwicklung")
    paper = load_config(CONFIG_PATH)
    chains = {chain["attack"]: chain for chain in scenario_chains(cfg, web, data["scenarios"]["entwicklung"])}
    assert chains["exfil"]["value"] == "konstruktionsdaten" and chains["exfil"]["band"] == "high"
    paper_chains = {chain["attack"]: chain for chain in scenario_chains(paper, web, data["scenarios"]["standard"])}
    assert paper_chains["exfil"]["band"] == "medium"
    from planspiel import rules

    assert rules.unprotected_damage(cfg.attacks["exfil"]) > rules.unprotected_damage(paper.attacks["exfil"])
    assert main_goals(cfg, "uebernahme") == ["c"] and chains["uebernahme"]["value"] == "kundenbeziehung"
    # IAM/PAM is hardly asked for on paper; here it is the main answer to the first attack
    assert {entry.measure for entry in cfg.waves[0].bonus_measures} == {"M1", "M3"}
    assert web.get("web.szenarien.entwicklung.faelle.design_data.answer")


def test_practice_wave_is_the_same_in_every_scenario(base_raw, data):
    """The practice wave comes before the first attack; a scenario that changed it would give itself away. Its bonus
    measures therefore stay out of every real wave of every scenario (the config check enforces that per scenario)."""
    practice_bonus = {entry["measure"] for entry in base_raw["practice"]["wave"]["bonus_measures"]}
    for scenario_id, scenario in data["scenarios"].items():
        assert "practice" not in scenario["overrides"], scenario_id
        cfg = _cfg(base_raw, data, scenario_id)
        assert not practice_bonus & {entry.measure for wave in cfg.waves for entry in wave.bonus_measures}, scenario_id


def test_case_texts_of_a_scenario(base_raw, data, web):
    """A business case only a scenario has needs its texts; a case whose band differs from paper needs its own answer."""
    from planspiel.texts import load_content
    from planspiel.web_content import case_texts

    texts = load_content(REPO_ROOT / "content").texts
    assert case_texts(texts, web, "customer_data", "entwicklung")["answer"]
    assert case_texts(texts, web, "design_data", "entwicklung")["answer"] != case_texts(texts, web, "design_data", "standard")["answer"]
    assert case_texts(texts, web, "design_data", "entwicklung")["case"] == case_texts(texts, web, "design_data")["case"]
    for path in (("faelle", "customer_data"), ("szenarien", "entwicklung", "faelle", "design_data")):
        broken = copy.deepcopy(web.data)
        node = broken["web"]
        for part in path[:-1]:
            node = node[part]
        del node[path[-1]]
        assert "scenario.case_text" in _codes(check_scenarios(base_raw, data, Texts(broken), texts)), path


def test_every_scenario_shows_the_same_world_before_the_first_wave(export, data):
    """Documents, finds, clue list, chat knowledge and answer filter are the same in every scenario. What differs
    before the first wave is only what the management answers about the damage of a loss: that is the signal the
    players are meant to read."""
    standard = export["content.json"]
    for scenario_id in data["scenarios"]:
        if scenario_id == data["default"]:
            continue
        content = export[f"scenarios/{scenario_id}/content.json"]
        assert content["always"] == standard["always"], scenario_id
        for part in ("clues", "chat", "filter"):
            assert content["server"][part] == standard["server"][part], (scenario_id, part)
        assert "faelle" not in content["always"]["web"]
        assert len(export[f"scenarios/{scenario_id}/golden.json"]["cases"]) > 100
    third = export["scenarios/entwicklung/content.json"]["server"]
    assert third["cases"]["design_data"]["band"] == "high" and standard["server"]["cases"]["design_data"]["band"] == "medium"
    assert third["value_cases"]["kundenbeziehung"]["c"] == "customer_data"
    assert "customer_data" not in standard["server"]["cases"]
