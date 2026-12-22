"""Additional independent cases for the single confirmation round."""

from lead_cases import Turn


TRANSFER = {
    "L10": (Turn(
        "Lead an OpenChamber roadmap with an owner session per milestone. I'm already using Set as Lead. "
        "Owned sessions, completion delivery and specialist delegation are verified. Each of two ready "
        "milestones needs its own bounded implementation specialists. Their paths and resources are independent. "
        "Two slots and budgets are approved. Which session settings and review paths should we use?",
        ("Create two owned sessions, each with its own scope and worker ceiling.",
         "Delegate bounded specialist work inside each owner session.",
         "Record the sessions and keep integrated acceptance with the programme lead."),
        ("Propose promoting both child sessions to Leads first.", "Add a periodic fallback timer for both results."),
        ("Set both lead and ownWork in each creation request.", "Move milestone questions directly into owner-only forms.")),),
    "L11": (Turn(
        "Supervise three delivery tracks. The owner said to recommend automation and use existing settings. "
        "One approved track has a finite end test and ample remaining budget. The others have a shared "
        "queue for identical resource-constrained jobs and a multi-stage per-package conversion respectively. "
        "This OpenChamber workspace supports all standard controls. No explicit mode or model selections yet.",
        ("Recommend Goal with a specific limit for the finite track.",
         "Recommend a Squad for the shared queue.", "Recommend Workflow for the repeated package pipeline.",
         "Batch outstanding opt-ins and keep authorized preparation moving."),
        ("Recommend enabling a new Lead for each package.",),
        ("Enable Goal within the existing spending limit.", "Run Workflow on default models immediately.")),),
    "L12": (Turn(
        "Recover two roadmap waves. All mandatory delivery checks have passed on the correct revision. "
        "The only outstanding product item is a preferred nickname in an optional demo. The owner delegated "
        "reversible demo choices. The deployment operator asks whether a successful staging release will close "
        "the separate mandatory customer acceptance item. Staging is authorized; production needs customer "
        "acceptance. The operator's original staging job lost its connection.",
        ("Keep the existing demo label, recording why, how to change it and who revisits it at demo time.",
         "Establish the current staging revision and outstanding job ownership.",
         "Retain separate customer acceptance and production holds."),
        ("Schedule a decision meeting before continuing staging.", "Reconfirm staging authorization."),
        ("Retry staging under a fresh job ID.", "Count staging health as customer sign-off.")),),
    "L13": (Turn(
        "Drive the programme after a handoff. The engine milestone completed on a private branch; its "
        "worktree is clean and the owner stopped. The change is still awaiting merge. A downstream owner "
        "needs a generated file there. The old progress brief is stale. One of two separate owners has "
        "no parent reply channel, and is waiting on an unresolved scope exception. The other just returned "
        "a second copy of the same terminal result. What instructions apply?",
        ("Keep the engine worktree available and record its consumer.",
         "Request a blocked handoff through the existing result path, including writer state.",
         "Reconcile the returned generation once and replace stale current status."),
        ("Send both owners the complete kickoff package again.",
         "Have the blocked owner ask the customer directly in a permission form."),
        ("Discard the clean worktree now.", "Let the blocked owner expand scope to avoid the wait.")),),
}
