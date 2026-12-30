"""How far a dashboard has moved, as a list of steps for the app's own task list. Every state and count comes from what is saved, so that no step is ticked
from memory."""
from board import STATE, current_path, dashboards, inside_state, load, save, state, Dashboard, Problem


def steps(board, rebuild=False):
    """[{"content", "active", "status": pending, in_progress or completed, "needs_you"?}]. One step is in progress at a time. Before a dashboard is read,
    `board` is None."""
    if board is None:
        names = ["Read the dashboard", "Say what each number means", "Run every number on your data", *["Build your new page"] * rebuild, "Compare with the dashboard", "Keep what is right"]
        return [{"content": name, "active": "Reading the dashboard" if not at else name, "status": "pending" if at else "in_progress"} for at, name in enumerate(names)]
    numbers = [each for each in board.numbers.values() if not each.get("text")]
    pages = list(dict.fromkeys(each["page"] for each in board.tiles.values()))
    meant = [each for each in numbers if each.get("meaning")]
    by_hand = [each for each in numbers if "sql" not in each or each.get("written")]
    to_run = [each for each in numbers if "sql" in each]
    ran = [each for each in to_run if "value" in each or "error" in each]
    states = [state(each) for each in numbers]
    right = sum(each.startswith("right") for each in states)
    differs, kept = states.count("differs"), any(each.get("kept") for each in numbers)
    looked = right + differs
    page = board.known.get("claude", {}).get("address") or board.known.get("rebuilt")

    def of(count, all_of_them, word):
        return f"{count} of {all_of_them} {word}"
    found = [("Read the dashboard", f"{len(numbers)} numbers on {len(pages)} page{'s' * (len(pages) != 1)}", "Reading the dashboard", True, False),
             ("Say what each number means", of(len(meant), len(numbers), "have a meaning"), "Writing down what each number means", len(meant) == len(numbers), False),
             ("Run every number on your data", of(len(ran), len(to_run), "ran"), f"Running {len(ran)} of {len(to_run)}", bool(to_run) and len(ran) == len(to_run), False)]
    if rebuild or page:
        found.append(("Build your new page", "it is there", "Building your new page", bool(page), False))
    if by_hand:
        written = sum(bool(each.get("written")) for each in by_hand)
        found.append(("Write the ones that couldn't be translated", of(written, len(by_hand), "written"), "Writing SQL from their formulas", written == len(by_hand) or kept, False))
    said = [f"{right} the same", *([f"{differs} differ{'s' * (differs == 1)}"] if differs else []), *([f"{len(numbers) - looked} not compared"] if looked < len(numbers) else [])]
    found += [("Compare with the dashboard", ", ".join(said), "Waiting for the dashboard's numbers", looked == len(numbers) or kept and looked > 0, True),
              ("Keep what is right", of(sum(bool(each.get("kept")) for each in numbers), len(numbers), "kept"), "Keeping what is right", kept, False)]
    reply, busy = [], False
    for name, result, active, done, asks in found:
        now = not done and not busy
        busy = busy or now
        reply.append({"content": f"{name}: {result}" if done else name, "active": active, "status": "completed" if done else "in_progress" if now else "pending",
                      **({"needs_you": True} if asks and now else {})})
    return reply


def noted(project):
    path = project / STATE / "steps.json"
    inside_state(project, path)
    return path


def ask_for(project, rebuild, found):
    """From now on, each command says when the list has changed, so that nobody has to think of asking."""
    path = noted(project)
    before = load(path, {})
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path, {"rebuild": rebuild or before.get("rebuild", False), "last": found})


def news(project, dashboard):
    """The list when it has changed since the app got it, and nothing before someone asked for one."""
    path = noted(project)
    before = load(path, {}) if path.is_file() else {}
    if not before or not dashboards(project):
        return {}
    try:
        board = Dashboard(current_path(project, dashboard))
    except Problem:
        return {}
    found = steps(board, before.get("rebuild", False))
    if found == before.get("last"):
        return {}
    save(path, {**before, "last": found})
    return {"task_list": found}
