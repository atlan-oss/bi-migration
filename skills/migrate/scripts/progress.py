"""How far a dashboard has moved, as a list of steps for the app's own task list. Every state and count comes from what is saved, so that no step is ticked
from memory."""
from board import MOVED, STATE, from_other_days, current_path, dashboards, inside_state, load, save, not_confirmed, state, Dashboard, Problem


TELL = "Tell you what moved and what comes next"


def steps(board, rebuild=False):
    """[{"content", "active", "status": pending, in_progress or completed, "needs_you"?}]. One step is in progress at a time. Before a dashboard is read,
    `board` is None."""
    if board is None:
        names = ["Read the dashboard", "Say what each number means", "Run every number on your data", *["Build your new page"] * rebuild, "Compare with the dashboard", "Keep what is right", TELL]
        return [{"content": name, "active": "Reading the dashboard" if not at else name, "status": "pending" if at else "in_progress"} for at, name in enumerate(names)]
    numbers = [each for each in board.numbers.values() if not each.get("text")]
    pages = list(dict.fromkeys(each["page"] for each in board.tiles.values()))
    meant = [each for each in numbers if each.get("meaning")]
    by_hand = [each for each in numbers if "sql" not in each or each.get("written")]
    to_run = [each for each in numbers if "sql" in each]
    ran, failed = [each for each in to_run if "value" in each and "error" not in each], [each for each in to_run if "error" in each]
    states = [state(each) for each in numbers]
    unsure = sum(not_confirmed(each) and state(each) in MOVED for each in numbers)
    other = sum(from_other_days(each) and not not_confirmed(each) and state(each) in MOVED for each in numbers)
    right = sum(each in MOVED for each in states) - unsure - other
    differs, kept = states.count("differs"), any(each.get("kept") for each in numbers)
    looked = right + differs
    page = board.known.get("claude", {}).get("page") or "rebuilt" in board.known and (board.path.parents[2] / board.known["rebuilt"]).is_file()

    def of(count, all_of_them, word):
        return f"{count} of {all_of_them} {word}"
    found = [("Read the dashboard", f"{len(numbers)} numbers on {len(pages)} page{'s' * (len(pages) != 1)}", "Reading the dashboard", True, False),
             ("Say what each number means", of(len(meant), len(numbers), "have a meaning"), "Writing down what each number means", len(meant) == len(numbers), False),
             ("Run every number on your data", of(len(ran), len(to_run), "ran") + (f", {len(failed)} failed" if failed else ""), f"Running {len(ran)} of {len(to_run)}", bool(to_run) and len(ran) + len(failed) == len(to_run), False)]
    if rebuild or page:
        found.append(("Build your new page", "it is there", "Building your new page", bool(page), False))
    if by_hand:
        written = sum(bool(each.get("written")) for each in by_hand)
        found.append(("Write the ones that couldn't be translated", of(written, len(by_hand), "written"), "Writing SQL from their formulas", written == len(by_hand) or kept, False))
    whole = sum(each == "right" for each in states) - sum((not_confirmed(each) or from_other_days(each)) and state(each) == "right" for each in numbers)
    said = [f"{whole} the same", *([f"{right - whole} the same in total or in part"] if right > whole else []), *([f"{unsure} equal, filters not confirmed"] if unsure else []), *([f"{other} equal, from different days"] if other else []), *([f"{differs} differ{'s' * (differs == 1)}"] if differs else []), *([f"{len(numbers) - looked - unsure - other} not compared"] if looked + unsure + other < len(numbers) else [])]
    found += [("Compare with the dashboard", ", ".join(said), "Waiting for the dashboard's numbers", looked == len(numbers) or kept and looked > 0, True),
              ("Keep what is right", of(sum(bool(each.get("kept")) for each in numbers), len(numbers), "kept"), "Keeping what is right", kept, False)]
    sent, back = [each for each in numbers if each.get("in_trident")], board.known.get("read_back", 0)
    saving = bool(sent) or any(each.get("trident_next") for each in numbers)
    found.append((TELL, "done", TELL, saving, False))
    if saving:
        found.append(("Save them in Atlan Trident", f"{back} saved and read back", "Saving them in Atlan Trident", bool(back), False))
    reply, busy = [], False
    for name, result, active, done, asks in found:
        now = not done and not busy
        busy = busy or now
        reply.append({"content": f"{name}: {result}" if done else name, "active": active, "status": "completed" if done else "in_progress" if now else "pending",
                      **({"needs_you": True} if asks and now else {}), **({"ends_with_your_answer": True} if name == TELL and now else {})})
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
