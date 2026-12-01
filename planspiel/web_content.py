"""WEB-02: texts of the web app (content/web.toml) and the phase-split content for the web server.

`content/web.toml` is a separate file so that the print inputs and their stamp stay untouched. Its checks:
no digits (numbers come from the config), giveaway lint with the story profile for everything the player sees
before a wave, `web.reveal.<attack>` may name only its own attack, the only placeholder is `{beratung}`, and the
value-to-case links point at `risk_matrix.cases` with the matching protection goal.

`build_content` splits texte.toml and web.toml by phase for the server's veil filter:
- `always`: story, measure cards, player sheets (no facilitator sheets), practice, web texts without
  the reveal headlines and without the value-to-case links;
- `waves[<id>]`: the revealed attack texts, the events and the headlines of that wave;
- `final`: the final events;
- `server`: what only the server evaluates (business cases with band and goal, value-to-case links, clues).
`risk_matrix.cases[].like_attack` is a validator anchor and is never exported.
"""
import copy
import re
from pathlib import Path
from typing import Dict, List

from planspiel.config import Config
from planspiel.texts import CLUE_WEIGHTS, MIN_QUOTE_LENGTH, Clue, GiveawayTerms, Texts, giveaway_hits, load_clues, load_texts
from planspiel.validate import Issue

WEB_FILE = "web.toml"
WEB_CLUES_FILE = "web_clues.toml"
# Finds on site (web app only): pinnable lines next to the story documents, addressed as web.funde.<id>.zeilen.
FIND_PREFIX = "web.funde."
PLACEHOLDERS = {"beratung"}
GOALS = ("c", "i", "a")
EXPRESSIONS = ("neutral", "erfreut", "besorgt")
_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
_CHAIN_TEXT = re.compile(r"web\.szenarien\.[^.]+\.(ketten|angriffe)\.[^.]+\.")
# Player-facing sheets only; facilitator sheets (cheat sheet, schedule, debrief guide, was-neu, Probelauf) stay out.
PLAYER_SHEETS = ("angriff", "budget", "ros", "teamheft", "register", "tracking", "welle", "backup_recovery", "karten", "eventkarten", "labels")
REQUIRED_MENTOR = ("intro", "analyse", "uebung", "planung", "welle", "fenster", "abschluss", "debrief")


_DU = re.compile(r"\b(du|dir|dich|dein|deine|deinem|deinen|deiner|deines)\b", re.IGNORECASE)


def _du_keys(node: Dict, prefix: str) -> List[str]:
    found = []
    for key, value in node.items():
        path = f"{prefix}.{key}"
        if isinstance(value, dict):
            found += _du_keys(value, path)
        elif key == "paragraphs" or any(_DU.search(text) for text in ([value] if isinstance(value, str) else value)):
            found.append(path)
    return found


def missing_team_texts(web: Texts) -> List[str]:
    """Mentor texts that address one person (du, dein, ...) and every paragraph list need a team version."""
    missing = []
    for path in _du_keys(web.subtree("web.mentor"), "web.mentor"):
        team_path = path.replace("web.mentor.", "web.mentor_team.", 1)
        if not web.has(team_path):
            missing.append(team_path)
    return missing


def load_web_texts(path: Path) -> Texts:
    return load_texts(path)


def quote_strings(texts: Texts | None, web: Texts, source) -> List[str] | None:
    """The pinnable strings a quote source points at: a story list of texte.toml or the lines of a find in web.toml."""
    if not isinstance(source, str):
        return None
    if source.startswith("story."):
        holder = texts
    elif source.startswith(FIND_PREFIX) and source.endswith(".zeilen"):
        holder = web
    else:
        return None
    if holder is None or not holder.has(source):
        return None
    node = holder.get(source)
    return list(node) if isinstance(node, list) and all(isinstance(item, str) for item in node) else None


def find_lines(web: Texts) -> Dict[str, List[str]]:
    """Find id to its lines."""
    finds = web.subtree("web.funde") if web.has("web.funde") else {}
    return {find_id: list(entry.get("zeilen", [])) for find_id, entry in finds.items()}


def load_web_clues(path: Path) -> tuple[Clue, ...]:
    return load_clues(path) if path.exists() else ()


def check_web_clues(cfg: Config, web: Texts, clues: tuple[Clue, ...], print_clues: tuple[Clue, ...] = (), pool=None) -> List[Issue]:
    """Clues of the finds: verbatim quote of a find line, a reason, bonus measures of the attack, weights as in
    clues.toml. With a `pool` the attacks and bonus measures of every scenario count, not only those of `cfg`."""
    issues: List[Issue] = []
    bonus = {wave.attack_id: {entry.measure for entry in wave.bonus_measures} for wave in cfg.waves}
    if pool is not None:
        bonus = {attack_id: set(measures) for attack_id, measures in pool.countermeasures.items()}
    ceiling: Dict[str, int] = {}
    for clue in print_clues:
        for measure_id in clue.measures:
            ceiling[measure_id] = max(ceiling.get(measure_id, 0), clue.weight)
    seen = set()
    for number, clue in enumerate(clues, start=1):
        path = f"web_clues[{number}]"
        if clue.attack not in bonus:
            issues.append(Issue("error", "web_clues.unknown_attack", path, f"Angriff '{clue.attack}' kommt in den Wellen nicht vor"))
            continue
        strings = quote_strings(None, web, clue.source) if clue.source.startswith(FIND_PREFIX) else None
        if strings is None:
            issues.append(Issue("error", "web_clues.unknown_source", path, f"Quelle '{clue.source}' ist kein Fundstück in web.toml"))
        elif len(clue.quote) < MIN_QUOTE_LENGTH:
            issues.append(Issue("error", "web_clues.quote_too_short", path, f"Das Zitat braucht mindestens {MIN_QUOTE_LENGTH} Zeichen"))
        elif sum(clue.quote in text for text in strings) != 1:
            issues.append(Issue("error", "web_clues.quote_not_found", path, f"Das Zitat steht nicht genau einmal wörtlich in '{clue.source}'"))
        if not clue.why.strip():
            issues.append(Issue("error", "web_clues.empty_why", path, "Die Begründung darf nicht leer sein"))
        if not clue.measures or clue.weight not in CLUE_WEIGHTS:
            issues.append(Issue("error", "web_clues.bad_weight", path, "Ein Hinweis der Fundstücke braucht eine Maßnahme und ein gültiges Gewicht"))
        if not any(measure_id in bonus[clue.attack] for measure_id in clue.measures):
            issues.append(Issue("error", "web_clues.no_bonus_measure", path, "Keine der Maßnahmen wirkt als Bonus gegen diesen Angriff"))
        for measure_id in clue.measures:
            if measure_id not in cfg.measures:
                issues.append(Issue("error", "web_clues.unknown_measure", path, f"Maßnahme '{measure_id}' kommt in der Config nicht vor"))
        limits = [ceiling[m] for m in clue.measures if m in bonus[clue.attack] and m in ceiling]
        if limits and clue.weight > max(limits):
            issues.append(Issue("error", "web_clues.weight_above_print", path, "Gewicht höher als in clues.toml für diese Maßnahme"))
        # The same line may point to two attacks (one entry each); twice for the same attack is a mistake.
        if (clue.attack, clue.source, clue.quote) in seen:
            issues.append(Issue("error", "web_clues.duplicate", path, "Doppelter Hinweis"))
        seen.add((clue.attack, clue.source, clue.quote))
    return issues


def scene_quotes(web: Texts) -> List[tuple]:
    """(path, story source, index) of every scene object and dialogue answer that points at a story string."""
    found = []
    scenes = web.subtree("web.szenen") if web.has("web.szenen") else {}
    for scene_id, scene in scenes.items():
        for object_id, obj in scene.get("objekte", {}).items():
            if "quelle" in obj or "index" in obj:
                found.append((f"web.szenen.{scene_id}.objekte.{object_id}", obj.get("quelle"), obj.get("index")))
    dialogues = web.subtree("web.dialoge") if web.has("web.dialoge") else {}
    for figure, dialogue in dialogues.items():
        for number, question in enumerate(dialogue.get("fragen", [])):
            if "quelle" in question or "index" in question:
                found.append((f"web.dialoge.{figure}.fragen.{number}", question.get("quelle"), question.get("index")))
    return found


def check_web_texts(cfg: Config, web: Texts, terms: GiveawayTerms, texts: Texts | None = None, pool=None) -> List[Issue]:
    issues: List[Issue] = []
    if texts is not None:
        for path, source, index in scene_quotes(web):
            node = quote_strings(texts, web, source)
            if node is None or not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(node):
                issues.append(Issue("error", "web.scene_quote", path, f"Kein Story-Satz und kein Fundstück unter {source} [{index}]"))
    finds = web.subtree("web.funde") if web.has("web.funde") else {}
    for find_id, entry in finds.items():
        lines = entry.get("zeilen") if isinstance(entry, dict) else None
        if not isinstance(entry, dict) or not entry.get("heading") or not isinstance(lines, list) or not lines or len(set(lines)) != len(lines):
            issues.append(Issue("error", "web.find", f"web.funde.{find_id}", "Fundstück braucht heading und eindeutige zeilen"))
    # With a pool (web scenarios) the veil covers every attack any scenario can bring, and their extra stems.
    attack_ids = tuple(pool.attack_ids) if pool is not None else tuple(cfg.attacks)
    veiled_terms = tuple(pool.forbidden()) if pool is not None else attack_ids
    for chapter in REQUIRED_MENTOR:
        if not web.has(f"web.mentor.{chapter}.title"):
            issues.append(Issue("error", "web.missing", f"web.mentor.{chapter}.title", "Kapiteltext fehlt"))
    for attack_id in attack_ids:
        for case in (1, 2, 3):
            key = f"web.reveal.{attack_id}.headline_case_{case}"
            if not web.has(key):
                issues.append(Issue("error", "web.missing", key, "Schlagzeile fehlt"))

    for key, text in web.strings("web"):
        if any(char.isnumeric() for char in text):
            issues.append(Issue("error", "web.digit", key, "Ziffer in Web-Text; Zahlen kommen aus der Config"))
        for name in _PLACEHOLDER.findall(text):
            if name not in PLACEHOLDERS:
                issues.append(Issue("error", "web.placeholder", key, f"Unbekannter Platzhalter {{{name}}}"))
        parts = key.split(".")
        # Revealed with the wave: the headlines and the chain texts of a scenario (risk, motive) of one attack.
        own = (
            parts[2] if key.startswith(("web.reveal.", "web.angriffe."))
            else parts[4] if _CHAIN_TEXT.match(key) else None
        )
        if own is not None:
            others = tuple(pool.forbidden(own)) if pool is not None else tuple(a for a in attack_ids if a != own)
            hits = [h for h in giveaway_hits(text, terms, others, profile="story") if h in {o.lower() for o in others}]
            hits += _other_attack_terms(text, own, terms)
        else:
            hits = giveaway_hits(text, terms, veiled_terms, profile="story")
        if hits:
            issues.append(Issue("error", "web.giveaway", key, f"Verbotener Begriff: {', '.join(sorted(set(hits)))}"))

    for path in missing_team_texts(web):
        issues.append(Issue("error", "web.team_text", path, "Teamfassung fehlt"))
    if web.has("web.mentor_team"):
        for key, _ in web.strings("web.mentor_team"):
            if not web.has(key.replace("web.mentor_team.", "web.mentor.", 1)):
                issues.append(Issue("error", "web.team_text", key, "Teamfassung ohne Grundtext"))
    questions = web.get("web.feedback.questions") if web.has("web.feedback.questions") else []
    if len({q.get("id") for q in questions}) != len(questions):
        issues.append(Issue("error", "web.feedback", "web.feedback.questions", "Doppelte Fragen-ID"))

    cast = web.subtree("web.cast") if web.has("web.cast") else {}
    scenes = web.subtree("web.szenen") if web.has("web.szenen") else {}
    werte_ids = set(web.subtree("web.werte")) if web.has("web.werte") else set()
    for scene_id, scene in scenes.items():
        if scene.get("figur") not in cast:
            issues.append(Issue("error", "web.scene_figure", f"web.szenen.{scene_id}.figur", "Figur fehlt in web.cast"))
        for object_id, obj in scene.get("objekte", {}).items():
            if "wert" in obj and obj["wert"] not in werte_ids:
                issues.append(Issue("error", "web.scene_value", f"web.szenen.{scene_id}.objekte.{object_id}.wert", "Unbekannter Wert"))

    dialogues = web.subtree("web.dialoge") if web.has("web.dialoge") else {}
    for figure, dialogue in dialogues.items():
        for number, question in enumerate(dialogue.get("fragen", [])):
            if question.get("ausdruck", "neutral") not in EXPRESSIONS:
                issues.append(Issue("error", "web.expression", f"web.dialoge.{figure}.fragen.{number}", "Unbekannter Ausdruck"))
    event_ids = {event.id for events in cfg.events.values() for event in events}
    badges = web.subtree("web.badges") if web.has("web.badges") else {}
    for badge_id, badge in badges.items():
        if isinstance(badge, dict) and badge.get("hidden") and badge.get("event") not in event_ids and badge.get("chat") is not True:
            issues.append(Issue("error", "web.badge_event", f"web.badges.{badge_id}.event", "Verdecktes Abzeichen ohne gültiges Ereignis"))

    chat = web.subtree("web.chat") if web.has("web.chat") else {}
    for figure, entry in chat.items():
        if figure not in cast:
            issues.append(Issue("error", "web.chat_figure", f"web.chat.{figure}", "Figur fehlt in web.cast"))
        for find_id in entry.get("funde", []):
            if find_id not in finds:
                issues.append(Issue("error", "web.chat_find", f"web.chat.{figure}.funde", f"Unbekanntes Fundstück '{find_id}'"))
        ids = [fact.get("id") for fact in entry.get("privat", [])]
        if len(set(ids)) != len(ids) or not all(ids):
            issues.append(Issue("error", "web.chat_private", f"web.chat.{figure}.privat", "Private Fakten brauchen eindeutige ids"))

    cases = {case.id: case for case in (cfg.risk_matrix.cases if cfg.risk_matrix else ())}
    werte = web.subtree("web.werte") if web.has("web.werte") else {}
    for value_id, entry in werte.items():
        links = entry.get("faelle", {}) if isinstance(entry, dict) else {}
        if not links:
            issues.append(Issue("error", "web.value_case", f"web.werte.{value_id}", "Wert ohne Fall"))
        for goal, case_id in links.items():
            case = cases.get(case_id)
            if goal not in GOALS or case is None or case.goal != goal:
                issues.append(
                    Issue("error", "web.value_case", f"web.werte.{value_id}.faelle.{goal}", f"Fall '{case_id}' passt nicht")
                )
    return issues


# Giveaway stems per attack for the reveal check: a headline of one attack must not use another attack's stems.
_ATTACK_STEMS = {
    "ransomware": ("ransomware", "verschlüssel", "lösegeld", "erpress"),
    "exfil": ("exfil", "datendiebstahl", "darknet"),
    "ot": ("ot-stör",),
}


def _other_attack_terms(text: str, own: str, terms: GiveawayTerms) -> List[str]:
    lowered = text.lower()
    return [stem for attack, stems in _ATTACK_STEMS.items() if attack != own for stem in stems if stem in lowered]


def _without(node: Dict, *keys: str) -> Dict:
    copied = copy.deepcopy(node)
    for key in keys:
        copied.pop(key, None)
    return copied


def filter_spec(cfg: Config, terms: GiveawayTerms, pool=None) -> Dict:
    """The story-profile forbidden terms as plain lists, so the server can filter chat answers the same way. With a
    pool the filter covers the attacks of every scenario: a figure must not name an attack that another play brings."""
    ids = [attack_id.lower() for attack_id in (pool.forbidden() if pool is not None else cfg.attacks)]
    substrings = {term.lower() for term in terms.substrings} | {name for name in ids if len(name) >= 5}
    tokens = {term.lower() for term in terms.tokens} | {name for name in ids if len(name) < 5}
    substrings -= {term.lower() for term in terms.story_exception_substrings}
    tokens -= {term.lower() for term in terms.story_exception_tokens}
    return {
        "substrings": sorted(substrings),
        "tokens": sorted(tokens),
        "compounds": [[first.lower(), second.lower()] for first, second in terms.compounds],
    }


def filter_hits(spec: Dict, text: str) -> List[str]:
    """Reference implementation of the server's answer filter; equals giveaway_hits with the story profile."""
    from planspiel.texts import _WORD, normalize_for_matching

    normalised = normalize_for_matching(text)
    hits = {term for term in spec["substrings"] if term in normalised}
    hits |= set(spec["tokens"]) & set(re.findall(rf"{_WORD}+", normalised))
    for first, second in spec["compounds"]:
        if re.search(rf"(?<!{_WORD}){re.escape(first)}[\s-]*{re.escape(second)}", normalised):
            hits.add(f"{first}-{second}")
    return sorted(hits)


def chat_knowledge(web: Texts) -> Dict:
    """Per chat figure: persona, style, the story sentences of their dialogue and scene, their finds, private facts."""
    chat = web.subtree("web.chat") if web.has("web.chat") else {}
    scenes = web.subtree("web.szenen") if web.has("web.szenen") else {}
    dialogues = web.subtree("web.dialoge") if web.has("web.dialoge") else {}
    cast = web.subtree("web.cast") if web.has("web.cast") else {}
    out = {}
    for figure, entry in chat.items():
        refs: List[tuple] = []
        for question in dialogues.get(figure, {}).get("fragen", []):
            if "quelle" in question:
                refs.append((question["quelle"], question["index"]))
        for scene in scenes.values():
            if scene.get("figur") == figure:
                for obj in scene.get("objekte", {}).values():
                    if "quelle" in obj:
                        refs.append((obj["quelle"], obj["index"]))
        for extra in entry.get("quellen", []):
            refs.append((extra["quelle"], extra["index"]))
        lines = find_lines(web)
        for find_id in entry.get("funde", []):
            refs += [(f"{FIND_PREFIX}{find_id}.zeilen", index) for index in range(len(lines.get(find_id, [])))]
        facts = [{"source": source, "index": index} for source, index in dict.fromkeys(refs)]
        out[figure] = {
            "name": cast.get(figure, {}).get("name", figure),
            "role": cast.get(figure, {}).get("role", ""),
            "persona": entry["persona"],
            "stil": entry["stil"],
            "facts": facts,
            "private": [{"id": f["id"], "text": f["text"], "egg": bool(f.get("egg", False))} for f in entry.get("privat", [])],
        }
    return out


def attack_texts(texts: Texts, web: Texts, attack_id: str, scenario_id: str | None = None) -> Dict:
    """Revealed texts of an attack: from texte.toml (paper attacks) or web.angriffe (web-only attacks), with the
    scenario's own wording laid over them (e.g. the goals an attack hits when the scenario weighs them differently)."""
    if web.has(f"web.angriffe.{attack_id}"):
        revealed = copy.deepcopy(web.subtree(f"web.angriffe.{attack_id}"))
    else:
        revealed = copy.deepcopy(texts.subtree(f"attacks.{attack_id}.revealed"))
    own_key = f"web.szenarien.{scenario_id}.angriffe.{attack_id}"
    if scenario_id is not None and web.has(own_key):
        revealed.update(copy.deepcopy(web.subtree(own_key)))
    return revealed


def case_texts(texts: Texts, web: Texts, case_id: str, scenario_id: str | None = None) -> Dict:
    """Case and answer of the management for one business case: from the cheat sheet (texte.toml) or web.faelle
    (cases only a web scenario has), with the scenario's own answer laid over it when it moves the case's band."""
    if web.has(f"web.faelle.{case_id}"):
        found = copy.deepcopy(web.subtree(f"web.faelle.{case_id}"))
    else:
        found = copy.deepcopy(texts.subtree(f"sheets.cheatsheet.cases.{case_id}"))
    own_key = f"web.szenarien.{scenario_id}.faelle.{case_id}"
    if scenario_id is not None and web.has(own_key):
        found.update(copy.deepcopy(web.subtree(own_key)))
    return found


def build_content(
    cfg: Config, content_dir: Path, scenario_id: str | None = None, scenario: Dict | None = None, pool=None,
) -> Dict:
    """`cfg` is the config of the scenario; with a scenario the waves carry their chain and the server its overview."""
    from planspiel.web_scenarios import scenario_chains, scenario_value_cases

    texts = load_texts(content_dir / "texte.toml")
    web = load_web_texts(content_dir / WEB_FILE)
    clues = load_clues(content_dir / "clues.toml") + load_web_clues(content_dir / WEB_CLUES_FILE)

    # Scenario names and chains never go into the always-visible part: they would tell which attacks come.
    web_public = _without(web.subtree("web"), "reveal", "chat", "szenarien", "angriffe", "faelle")
    werte = web_public.get("werte", {})
    web_public["werte"] = {value_id: _without(entry, "faelle") for value_id, entry in werte.items()}
    chains = scenario_chains(cfg, web, scenario) if scenario is not None else []
    value_cases = (
        scenario_value_cases(web, scenario) if scenario is not None
        else {value_id: dict(entry.get("faelle", {})) for value_id, entry in werte.items()}
    )

    story = copy.deepcopy(texts.subtree("story"))
    # The printed request is addressed to the consultancy of the paper round; the web app fills in its brand.
    story["anfrage_mail"]["kopf"]["an"] = "{beratung_mail}"
    always = {
        "story": story,
        "measures": texts.subtree("measures"),
        "sheets": {name: texts.subtree(f"sheets.{name}") for name in PLAYER_SHEETS if texts.has(f"sheets.{name}")},
        "practice": texts.subtree("practice"),
        "web": web_public,
    }
    waves = {}
    for wave in cfg.waves:
        attack_id = wave.attack_id
        waves[str(wave.wave_id)] = {
            "attack_id": attack_id,
            "attack": attack_texts(texts, web, attack_id, scenario_id),
            "headlines": web.subtree(f"web.reveal.{attack_id}"),
            "events": {event.id: texts.subtree(f"events.{event.id}") for event in cfg.events.get(wave.wave_id, [])},
        }
        for chain in chains:
            if chain["wave_id"] == wave.wave_id:
                own = web.subtree(f"web.szenarien.{scenario_id}.ketten.{attack_id}")
                waves[str(wave.wave_id)]["chain"] = {
                    "value": chain["value"], "goal": chain["goal"], "band": chain["band"],
                    "risk": own["risiko"], "motive": own["motiv"],
                }
    final = {event.id: texts.subtree(f"final_events.{event.id}") for event in cfg.final_events}

    cases = {
        case.id: {**case_texts(texts, web, case.id, scenario_id), "band": case.band, "goal": case.goal}
        for case in (cfg.risk_matrix.cases if cfg.risk_matrix else ())
    }
    from planspiel.texts import load_content

    server = {
        "chat": chat_knowledge(web),
        "filter": filter_spec(cfg, load_content(content_dir).terms, pool),
        "cases": cases,
        "bands": [{"id": band.id, "min_k": band.minimum} for band in cfg.risk_matrix.bands] if cfg.risk_matrix else [],
        "value_cases": value_cases,
        "clues": [
            {
                "attack": clue.attack,
                "source": clue.source,
                "quote": clue.quote,
                "why": clue.why,
                "measures": list(clue.measures),
                "weight": clue.weight,
            }
            for clue in clues
        ],
    }
    if scenario is not None:
        server["scenario"] = {
            "id": scenario_id, "name": web.get(f"web.szenarien.{scenario_id}.name"),
            "paper": bool(scenario.get("paper")), "chains": chains,
        }
    return {"schema": 1, "always": always, "waves": waves, "final": final, "server": server}
