"""tracker reports import: "Tell us" reports -> DRAFT entries in config/reports_inbox.toml (never corrections.toml).

Attached to the shared `reports` group in cli.py (`reports_app.command("import")(import_cmd)`), beside `reports pull`,
which writes data/reports/<date>.json in the format this reads.
"""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

from . import config, reports_inbox

console = Console()


def import_cmd(
    path: Path = typer.Argument(..., exists=True, help="data/reports/<date>.json (from `tracker reports pull`), another "
                                                       ".json export of /api/tellus rows, an .eml file, or a directory of them."),
    inbox: Path = typer.Option(reports_inbox.INBOX, "--inbox", help="Inbox file (TOML) to append drafts to."),
    data: Path = typer.Option(config.CITIZEN_OUT, "--data", help="Citizen export, to name the page each report is about."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what would be added; write nothing."),
):
    """Add received reports to the inbox as drafts (deduplicated by report id). A person checks each one against a
    public source before anything becomes a correction."""
    s = reports_inbox.import_reports(path, inbox, data_dir=data, dry_run=dry_run)
    verb = "would add" if dry_run else "added"
    console.print(f"{s['read']} read; {verb} {s['added']} draft(s) to {inbox}; {s['skipped_existing']} already in the "
                  f"inbox; {s['skipped_empty']} empty; {s['with_problems']} with problems noted", highlight=False,
                  markup=False)
    for rid in s["ids"]:
        console.print(f"  {rid}", highlight=False, markup=False)
