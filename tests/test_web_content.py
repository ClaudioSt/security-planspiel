"""WEB-02: texts of the web app (content/web.toml) and the phase-split content export for the server.

The web app may only show an attack from the start of its wave. The export therefore splits the content into
`always` (story, measures, sheets, practice, web texts), `waves` (revealed attack texts, events and headlines per
wave) and `final`; `server` holds what only the server evaluates (clues, business cases, value-to-case links).
"""
import copy

import pytest

from planspiel.config import load_config
from planspiel.export_web import build_export
from planspiel.texts import Texts, giveaway_hits, load_content
from planspiel.web_content import check_web_texts, load_web_texts
from tests.support import REPO_ROOT

CONFIG_PATH = REPO_ROOT / "simulation_config.json"


@pytest.fixture(scope="module")
def cfg():
    return load_config(CONFIG_PATH)


@pytest.fixture(scope="module")
def content():
    return load_content(REPO_ROOT / "content")


@pytest.fixture(scope="module")
def web():
    return load_web_texts(REPO_ROOT / "content" / "web.toml")


@pytest.fixture(scope="module")
def export():
    return build_export(CONFIG_PATH)


def _with(web: Texts, key: str, value) -> Texts:
    data = copy.deepcopy(web.data)
    node = data
    parts = key.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value
    return Texts(data)


def _codes(issues):
    return {issue.code for issue in issues}


def test_web_texts_pass(cfg, content, web):
    assert check_web_texts(cfg, web, content.terms, content.texts) == []


def test_digits_are_refused(cfg, content, web):
    issues = check_web_texts(cfg, _with(web, "web.mentor.planung.tier_title", "Budget in drei Stufen: 3"), content.terms)
    assert "web.digit" in _codes(issues)


def test_giveaway_before_the_wave_is_refused(cfg, content, web):
    issues = check_web_texts(cfg, _with(web, "web.mentor.analyse.title", "Achtung Ransomware"), content.terms)
    assert "web.giveaway" in _codes(issues)


def test_reveal_names_only_its_own_attack(cfg, content, web):
    issues = check_web_texts(cfg, _with(web, "web.reveal.ot.headline_case_1", "Ransomware legt Fertigung lahm"), content.terms)
    assert "web.giveaway" in _codes(issues)


def test_unknown_placeholders_are_refused(cfg, content, web):
    issues = check_web_texts(cfg, _with(web, "web.mentor.intro.title", "Willkommen bei {firma}"), content.terms)
    assert "web.placeholder" in _codes(issues)


def test_value_cases_must_exist_and_match_the_goal(cfg, content, web):
    wrong_goal = _with(web, "web.werte.buero.faelle", {"c": "single_pc"})
    unknown = _with(web, "web.werte.buero.faelle", {"a": "gibt_es_nicht"})
    assert "web.value_case" in _codes(check_web_texts(cfg, wrong_goal, content.terms))
    assert "web.value_case" in _codes(check_web_texts(cfg, unknown, content.terms))


def test_more_values_than_attacks(cfg, web):
    assert len(web.subtree("web.werte")) > len(cfg.attacks)


def test_every_attack_has_headlines(cfg, web):
    for attack_id in cfg.attacks:
        for case in (1, 2, 3):
            assert web.has(f"web.reveal.{attack_id}.headline_case_{case}")


def _strings(node, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _strings(value, f"{path}.{key}" if path else key)
    elif isinstance(node, list):
        for item in node:
            yield from _strings(item, path)
    elif isinstance(node, str):
        yield path, node


def test_always_content_reveals_no_attack(cfg, content, export):
    always = export["content.json"]["always"]
    attack_ids = tuple(cfg.attacks)
    revealed_names = {content.texts.get(f"attacks.{a}.revealed.name").lower() for a in attack_ids}
    for path, text in _strings(always):
        if path.startswith("measures."):
            continue  # the measure deck uses the names-only profile (D-24): "Phishing" on the M6 card is a defence term
        assert giveaway_hits(text, content.terms, attack_ids, profile="story") == [], path
        assert not any(name in text.lower() for name in revealed_names), path
    for path, text in _strings(always.get("measures", {})):
        assert not any(name in text.lower() for name in revealed_names), path


def test_always_content_has_no_attack_ids_as_keys(cfg, export):
    def keys(node):
        if isinstance(node, dict):
            for key, value in node.items():
                yield key
                yield from keys(value)
        elif isinstance(node, list):
            for item in node:
                yield from keys(item)

    found = set(keys(export["content.json"]["always"]))
    assert not found & set(cfg.attacks)


def test_always_content_has_no_facilitator_sheets(export):
    sheets = set(export["content.json"]["always"]["sheets"])
    assert not sheets & {"cheatsheet", "spielleitung", "ablauf", "debrief", "was_neu", "probelauf"}
    assert {"welle", "register", "teamheft"} <= sheets


def test_waves_carry_the_revealed_texts(cfg, content, export):
    waves = export["content.json"]["waves"]
    for wave in cfg.waves:
        entry = waves[str(wave.wave_id)]
        assert entry["attack_id"] == wave.attack_id
        assert entry["attack"]["name"] == content.texts.get(f"attacks.{wave.attack_id}.revealed.name")
        assert set(entry["events"]) == {event.id for event in cfg.events.get(wave.wave_id, [])}
        assert set(entry["headlines"]) == {"headline_case_1", "headline_case_2", "headline_case_3"}


def test_server_part_never_carries_like_attack(export):
    def walk(node):
        if isinstance(node, dict):
            assert "like_attack" not in node
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(export["content.json"])


def test_server_part_has_cases_values_and_clues(cfg, export):
    server = export["content.json"]["server"]
    assert set(server["cases"]) == {case.id for case in cfg.risk_matrix.cases}
    assert {"case", "answer", "band", "goal"} <= set(next(iter(server["cases"].values())))
    assert server["value_cases"]["konstruktionsdaten"] == {"c": "design_data", "i": "data_trust"}
    # the clue list covers the attacks of every web scenario, so the world looks the same whichever is drawn
    assert {clue["attack"] for clue in server["clues"]} >= set(cfg.attacks)
    assert "faelle" not in str(export["content.json"]["always"]["web"]["werte"])


def test_team_texts_cover_every_du_text(cfg, content, web):
    """Teams read the mentor in the plural: every mentor text that addresses one person has a team version."""
    from planspiel.web_content import missing_team_texts

    assert missing_team_texts(web) == []
    broken = _with(web, "web.mentor_team.analyse", {})
    assert "web.mentor_team.analyse.paragraphs" in missing_team_texts(broken)


def test_team_texts_only_override_existing_keys(cfg, content, web):
    issues = check_web_texts(cfg, _with(web, "web.mentor_team.analyse.erfunden", "Hallo"), content.terms)
    assert "web.team_text" in _codes(issues)


def test_feedback_questions(cfg, content, web):
    questions = web.get("web.feedback.questions")
    assert len(questions) >= 3
    assert len({q["id"] for q in questions}) == len(questions)
    assert all(q["text"] for q in questions)


def test_feedback_ids_are_stable(web):
    ids = [q["id"] for q in web.get("web.feedback.questions")]
    assert ids[:3] == ["verstanden", "zusammenhang", "bedienung"]


BADGES = {
    "spurensucher", "geschlossene_kette", "lueckenlos", "volle_abwehr", "unverwundbar", "kopfrechner",
    "augenmass", "im_budget", "kurs_gehalten", "audit_bestanden", "benutzerfreundlich",
    # chat with the virtual persons
    "gute_kinderstube", "rundgang", "zielsicher", "menschenkenner", "nicht_mit_mir",
}


def test_badges_have_texts(web):
    badges = web.subtree("web.badges")
    assert set(badges) == BADGES
    for badge in badges.values():
        assert badge["name"] and badge["description"]


def test_hidden_badges_are_marked(web):
    hidden = {key for key, badge in web.subtree("web.badges").items() if badge.get("hidden")}
    assert hidden == {"kurs_gehalten", "audit_bestanden", "benutzerfreundlich", "menschenkenner", "nicht_mit_mir"}


def test_hidden_badges_name_an_event_of_the_config(cfg, content, web):
    events = {event.id for events in cfg.events.values() for event in events}
    for key, badge in web.subtree("web.badges").items():
        if badge.get("hidden"):
            assert badge.get("event") in events or badge.get("chat") is True, key
    broken = _with(web, "web.badges.kurs_gehalten.event", "gibt_es_nicht")
    assert "web.badge_event" in _codes(check_web_texts(cfg, broken, content.terms))


def test_episode_titles_for_every_chapter(web):
    episodes = web.subtree("web.episodes")
    assert set(episodes) >= {"analyse", "uebung", "planung", "welle", "fenster", "abschluss", "debrief"}


def test_scene_quotes_point_at_story_strings(cfg, content, web):
    """Scenes and dialogues never carry their own clue text: they point at a story string (source and index),
    so a pinned note is the same string as in the printed documents and clues.toml stays the only clue list."""
    from planspiel.web_content import scene_quotes

    from planspiel.web_content import quote_strings

    quotes = scene_quotes(web)
    assert quotes, "the server room scene has quotes"
    for path, source, index in quotes:
        node = quote_strings(content.texts, web, source)
        assert isinstance(node, list) and 0 <= index < len(node), path


def test_broken_scene_quote_is_an_error(cfg, content, web):
    broken = _with(web, "web.szenen.serverraum.objekte.backup.index", 99)
    assert "web.scene_quote" in _codes(check_web_texts(cfg, broken, content.terms, content.texts))


def test_server_room_reaches_clues_of_every_attack(cfg, content, web):
    from planspiel.texts import load_clues
    from planspiel.web_content import scene_quotes

    clues = load_clues(REPO_ROOT / "content" / "clues.toml")
    reachable = {content.texts.get(source)[index] for _, source, index in scene_quotes(web) if source.startswith("story.")}
    attacks = {clue.attack for clue in clues if any(clue.quote in text for text in reachable)}
    assert attacks == set(cfg.attacks)


def test_recipient_of_the_request_is_the_brand_placeholder(export):
    """The printed request goes to the consultancy of the paper round; the web app fills in its own brand."""
    always = export["content.json"]["always"]
    assert always["story"]["anfrage_mail"]["kopf"]["an"] == "{beratung_mail}"
    assert "VWI" not in str(always)


def test_dialogue_expressions_are_known(cfg, content, web):
    for figure, dialogue in web.subtree("web.dialoge").items():
        for question in dialogue["fragen"]:
            assert question.get("ausdruck", "neutral") in {"neutral", "erfreut", "besorgt"}
    broken = copy.deepcopy(web.data)
    broken["web"]["dialoge"]["it"]["fragen"][0]["ausdruck"] = "wütend"
    assert "web.expression" in _codes(check_web_texts(cfg, Texts(broken), content.terms, content.texts))


def test_scene_figures_belong_to_the_cast(cfg, content, web):
    cast = set(web.subtree("web.cast"))
    for scene_id, scene in web.subtree("web.szenen").items():
        assert scene.get("figur") in cast, scene_id
    broken = copy.deepcopy(web.data)
    broken["web"]["szenen"]["serverraum"]["figur"] = "gibt_es_nicht"
    assert "web.scene_figure" in _codes(check_web_texts(cfg, Texts(broken), content.terms, content.texts))


SCENE_FIGURES = {"serverraum": "it", "buero_weber": "weber", "werkshalle": "produktion", "konstruktion": "konstruktion"}


@pytest.mark.parametrize("scene_id", sorted(SCENE_FIGURES))
def test_every_scene_reaches_clues_of_every_attack(cfg, content, web, scene_id):
    """Each scene (objects plus the conversation with its figure) offers a clue for every attack, so no scene is
    a dead end and the order of visits does not matter."""
    from planspiel.texts import load_clues
    from planspiel.web_content import scene_quotes

    figure = SCENE_FIGURES[scene_id]
    assert web.subtree(f"web.szenen.{scene_id}")["figur"] == figure
    quotes = [
        (source, index) for path, source, index in scene_quotes(web)
        if path.startswith(f"web.szenen.{scene_id}.") or path.startswith(f"web.dialoge.{figure}.")
    ]
    assert len(quotes) >= 8
    clues = load_clues(REPO_ROOT / "content" / "clues.toml")
    reachable = {content.texts.get(source)[index] for source, index in quotes if source.startswith("story.")}
    assert {clue.attack for clue in clues if any(clue.quote in text for text in reachable)} == set(cfg.attacks)


def test_scene_objects_name_known_values(cfg, content, web):
    """Objects may name the asset (web.werte) they concern, so the player sees which value is at stake."""
    werte = set(web.subtree("web.werte"))
    tagged = [
        (scene_id, object_id, obj["wert"])
        for scene_id, scene in web.subtree("web.szenen").items()
        for object_id, obj in scene.get("objekte", {}).items()
        if "wert" in obj
    ]
    assert len(tagged) >= 15
    assert {wert for _, _, wert in tagged} <= werte
    assert {wert for _, _, wert in tagged} == werte, "every value appears in at least one scene"
    broken = copy.deepcopy(web.data)
    broken["web"]["szenen"]["serverraum"]["objekte"]["server"]["wert"] = "gibt_es_nicht"
    assert "web.scene_value" in _codes(check_web_texts(cfg, Texts(broken), content.terms, content.texts))


def test_point_labels_for_every_entry_kind(web):
    """The debrief lists where the expertise points came from; every kind of entry has a label."""
    labels = web.subtree("web.gamification.posten")
    kinds = {
        "note_hit", "note_measure", "note_measure_wrong", "note_decoy", "need_right", "need_wrong", "prognosis_right",
        "prognosis_wrong", "calc_right", "calc_wrong", "reality_right", "reality_wrong", "badge",
    }
    assert kinds <= set(labels)


CHAT_FIGURES = {"it", "weber", "produktion", "konstruktion"}


def test_chat_persons_have_persona_and_private_facts(cfg, content, web):
    """Chat with the virtual persons: each figure has a persona and private facts (small talk, easter eggs)."""
    chat = web.subtree("web.chat")
    assert set(chat) == CHAT_FIGURES
    for figure, entry in chat.items():
        assert figure in web.subtree("web.cast")
        assert entry["persona"] and entry["stil"]
        ids = [fact["id"] for fact in entry["privat"]]
        assert len(ids) >= 2 and len(set(ids)) == len(ids), figure
        assert all(fact["text"] for fact in entry["privat"])
    assert sum(fact.get("egg", False) for entry in chat.values() for fact in entry["privat"]) >= 4
    broken = copy.deepcopy(web.data)
    broken["web"]["chat"]["gibt_es_nicht"] = broken["web"]["chat"]["it"]
    assert "web.chat_figure" in _codes(check_web_texts(cfg, Texts(broken), content.terms, content.texts))
    broken = copy.deepcopy(web.data)
    broken["web"]["chat"]["it"]["privat"].append(dict(broken["web"]["chat"]["it"]["privat"][0]))
    assert "web.chat_private" in _codes(check_web_texts(cfg, Texts(broken), content.terms, content.texts))


def test_chat_knowledge_is_server_only_and_resolves(cfg, content, export):
    """What a person knows goes only to the server: the story sentences of their dialogue and scene."""
    from planspiel.web_content import quote_strings

    web = load_web_texts(REPO_ROOT / "content" / "web.toml")
    always = export["content.json"]["always"]
    server = export["content.json"]["server"]
    assert "chat" not in always["web"]
    chat = server["chat"]
    assert set(chat) == CHAT_FIGURES
    for figure, entry in chat.items():
        assert entry["persona"] and entry["stil"] and entry["name"]
        for fact in entry["facts"]:
            node = quote_strings(content.texts, web, fact["source"])
            assert isinstance(node, list) and 0 <= fact["index"] < len(node), figure
        assert len(entry["facts"]) >= 6, figure
        assert all("text" in p and "id" in p for p in entry["private"])
    # the IT lead knows every sentence his dialogue quotes
    quoted = {(q["quelle"], q["index"]) for q in web.subtree("web.dialoge.it")["fragen"] if "quelle" in q}
    assert quoted <= {(f["source"], f["index"]) for f in chat["it"]["facts"]}


def test_chat_filter_matches_the_story_giveaway_check(cfg, content, export):
    """The server filters every chat answer with the same forbidden terms as the story documents."""
    from planspiel.web_content import filter_hits

    spec = export["content.json"]["server"]["filter"]
    assert set(spec) == {"substrings", "tokens", "compounds"}
    attack_names = [content.texts.get(f"attacks.{a}.revealed.name") for a in cfg.attacks]
    story_allowed = {t.lower() for t in content.terms.story_exception_tokens}
    for name in attack_names + [a for a in cfg.attacks if a.lower() not in story_allowed]:
        assert filter_hits(spec, f"Das klingt nach {name}."), name
    for path, text in _strings(export["content.json"]["always"]["story"]):
        assert filter_hits(spec, text) == giveaway_hits(text, content.terms, tuple(cfg.attacks), profile="story"), path


# --- finds on site (web app only): more veiled clues per attack without touching the printed documents ---
WEB_CLUES_PATH = REPO_ROOT / "content" / "web_clues.toml"


@pytest.fixture(scope="module")
def pool():
    """Attacks and bonus measures over all web scenarios: a find may hint at an attack only another scenario brings."""
    from planspiel.config import read_raw_config
    from planspiel.web_scenarios import build_pool, load_scenarios

    return build_pool(read_raw_config(CONFIG_PATH), load_scenarios(REPO_ROOT / "web_scenarios.json"))


@pytest.fixture(scope="module")
def web_clues():
    from planspiel.web_content import load_web_clues

    return load_web_clues(WEB_CLUES_PATH)


def test_finds_have_a_heading_and_unique_lines(cfg, content, web):
    finds = web.subtree("web.funde")
    assert len(finds) >= 4
    for find_id, entry in finds.items():
        assert entry["heading"] and entry["ort"], find_id
        assert len(entry["zeilen"]) >= 5 and len(set(entry["zeilen"])) == len(entry["zeilen"]), find_id
    broken = _with(web, "web.funde.aushang.zeilen", [])
    assert "web.find" in _codes(check_web_texts(cfg, broken, content.terms, content.texts))


def test_web_clues_pass_and_quote_the_finds(cfg, content, web, web_clues, pool):
    import dataclasses

    from planspiel.texts import load_clues
    from planspiel.web_content import check_web_clues

    printed = load_clues(REPO_ROOT / "content" / "clues.toml")
    assert check_web_clues(cfg, web, web_clues, printed, pool) == []
    first = web_clues[0]
    for change, code in (
        ({"quote": "Dieser Satz steht in keinem Fundstück"}, "web_clues.quote_not_found"),
        ({"source": "story.steckbrief.betrieb_service.bullets"}, "web_clues.unknown_source"),
        ({"why": " "}, "web_clues.empty_why"),
        ({"measures": ("M9",)}, "web_clues.no_bonus_measure"),
        ({"attack": "gibt_es_nicht"}, "web_clues.unknown_attack"),
        ({"weight": 3}, "web_clues.weight_above_print"),
    ):
        broken = (dataclasses.replace(first, **change),)
        assert code in _codes(check_web_clues(cfg, web, broken, printed, pool)), code


def test_every_attack_has_several_find_clues_from_two_finds(pool, web_clues):
    """Several additional clues per attack, spread over at least two finds, so no single find gives an attack away."""
    for attack_id in pool.attack_ids:
        own = [clue for clue in web_clues if clue.attack == attack_id]
        assert len(own) >= 3, attack_id
        assert len({clue.source for clue in own}) >= 2, attack_id


def test_find_clues_cover_every_bonus_measure(pool, web_clues):
    """Each measure that counts as a bonus against an attack (in any scenario) is hinted at by a find, so the chain
    from a find to a measure that mitigates the attack exists for every bonus measure."""
    for attack_id, measures in pool.countermeasures.items():
        hinted = {m for clue in web_clues if clue.attack == attack_id for m in clue.measures}
        assert set(measures) <= hinted, attack_id


def test_every_find_mixes_clues_and_everyday_lines(web, web_clues):
    """A find is not a list of gaps: each has lines that are no clue (decoys), and each carries at least one clue."""
    for find_id, entry in web.subtree("web.funde").items():
        source = f"web.funde.{find_id}.zeilen"
        hits = [line for line in entry["zeilen"] if any(c.source == source and c.quote in line for c in web_clues)]
        assert 1 <= len(hits) <= len(entry["zeilen"]) - 2, find_id


def test_find_clues_reach_only_the_server(export, web_clues):
    content_json = export["content.json"]
    exported = {(clue["source"], clue["quote"]) for clue in content_json["server"]["clues"]}
    assert {(clue.source, clue.quote) for clue in web_clues} <= exported
    assert "funde" in content_json["always"]["web"]
    import json

    public = json.dumps(content_json["always"], ensure_ascii=False)
    for clue in web_clues:
        assert clue.why not in public


def test_printed_clues_stay_untouched(web_clues):
    """The finds add clues for the web app; clues.toml (print, BAL-07) keeps only story and measure sources."""
    from planspiel.texts import load_clues

    assert all(not clue.source.startswith("web.") for clue in load_clues(REPO_ROOT / "content" / "clues.toml"))
    assert all(clue.source.startswith("web.funde.") for clue in web_clues)


def test_chat_persons_know_their_finds(export, web):
    chat = export["content.json"]["server"]["chat"]
    for figure, entry in web.subtree("web.chat").items():
        known = {(fact["source"], fact["index"]) for fact in chat[figure]["facts"]}
        for find_id in entry.get("funde", []):
            lines = web.subtree("web.funde")[find_id]["zeilen"]
            assert {(f"web.funde.{find_id}.zeilen", index) for index in range(len(lines))} <= known, figure
    assert all(entry.get("funde") for entry in web.subtree("web.chat").values())
