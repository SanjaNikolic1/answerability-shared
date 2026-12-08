"""User confirmation step: a human checks the grouping before any pipeline runs.

Why: the LLM's grouping is not fully stable (GSE91061: SD excluded -> 33
samples, SD as non-responder -> 49). So the agent shows its choices and warnings,
and the user can accept, change a label's group, or stop.

A changed mapping goes through check_grouping again: the user is also
"checked by code", so a change can't break the rules (two groups, enough
patients, ...).
"""

from tools.grouping import check_grouping


def show_summary(result):
    """Print what the agent decided"""
    choices = result.get("choices") or {}
    print("\n" + "=" * 60 + "\n")
    print(f"Dataset: {result.get('chosen_dataset')}")
    print(f"Filters:  {choices.get('filters')}")
    print(f"Groups by '{choices.get('group_field')}':")
    for label, group in (choices.get("mapping") or {}).items():
        print(f"  {label:<20} -> {group}")
    print(f"Samples:  {result.get('group_sizes')}")
    print(f"Patients: {result.get('patient_counts')}")

    route = (result.get("data_availability") or {}).get("route")
    print(f"Data:  {route}")
    questions = result.get("confirm_questions") or []
    if questions:                       # the agent interpreted something - please confirm
        print("\nPlease check:")
        for q in questions:
            print(f" ? {q}")
    warnings = result.get("warnings") or []
    if warnings:
        print("\nWarnings:")
        for w in warnings:
            print(f" ! {w}")
    print("=" * 60)


def choose(prompt, options, ask):
    """Ask the user to choose one of the options"""
    for i, option in enumerate(options, 1):
        print(f"  {i}. {option}")
    while True:
        answer = ask(prompt).strip()
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return options[int(answer) - 1]
        print(f"Please enter a number between 1 and {len(options)}.")


def apply_change(result, samples, label, new_group):
    """Change the group of a label and re-check the grouping"""
    choices = result.get("choices")
    mapping = {**choices["mapping"], label: new_group}
    proposal = {**choices, "mapping": mapping}
    grouping = check_grouping(samples, proposal)
    if not grouping["passed"]:
        print("The change would break the grouping rules:")
        for p in grouping["problems"]:
            print(f" - {p}")
        return None
    choices["mapping"] = mapping
    result.update(group_sizes=grouping["group_sizes"],
                  patient_counts=grouping["patient_counts"],
                  groups=grouping["groups"],
                  pairing={"shared_patients": grouping.get("shared_patients"),
                           "duplicate_patients": grouping.get("duplicate_patients")})
    return grouping


def confirm_grouping(result, samples, ask=input):
    """Ask the user to confirm or change the grouping.
    Adds result["confirmation"] = {"confirmed": True/False, "changes": {...}}.
    ask: the function that reads an answer (input by default; tests pass a fake)."""

    if result.get("verdict") != "answerable":
        return result
    changes = {}
    show_summary(result)
    while True:
        answer = ask("[Enter] accept   [c] change a label   [q] quit: ").strip().lower()
        if answer == "":
            result["confirmation"] = {"confirmed": True, "changes": changes}
            return result
        if answer == "q":
            result["confirmation"] = {"confirmed": False, "changes": changes}
            return result
        if answer != "c":
            print("   Please press Enter, c or q.")
            continue

        mapping = result["choices"]["mapping"]
        label = choose("Which label? ", list(mapping), ask)
        groups = sorted({g for g in mapping.values() if g != "exclude"})
        new_group = choose(f"New group for '{label}'? ", groups + ["exclude"], ask)
        if new_group == mapping[label]:
            print("   No change.")
            continue
        if apply_change(result, samples, label, new_group):
            changes[label] = new_group
            result.setdefault("warnings", []).append(
                f"user changed '{label}' to '{new_group}' (warnings above refer to the "
                f"agent's original choice)")
            show_summary(result)