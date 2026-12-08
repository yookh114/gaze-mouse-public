"""Read-only isolation-trial inventory; no profile, process, or ACL changes."""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from gaze_mouse.isolation_state import audit_trials


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--os-check", action="store_true", help="Read known trial mappings, storage and DACLs"
    )
    parser.add_argument(
        "--save-report", action="store_true", help="Save a new local aggregate JSON report in work"
    )
    args = parser.parse_args()
    inspector = None
    if args.os_check:
        from gaze_mouse.windows_residue import WindowsResidueInspector

        inspector = WindowsResidueInspector(Path(os.environ["LOCALAPPDATA"]) / "Packages")
    work = Path(__file__).resolve().parents[1] / "work"
    trials = audit_trials(work, inspector=inspector)
    observations = [trial.get("os_observation", {}).get("status") for trial in trials]
    summary = {
        "trial_count": len(trials),
        "no_residue_observed": observations.count("no_residue_observed"),
        "residue_observed": observations.count("residue_observed"),
        "incomplete": sum(
            status not in {"no_residue_observed", "residue_observed"} for status in observations
        ),
    }
    # An empty or incomplete OS check must not look like successful verification.
    exit_code = int(
        args.os_check and (not trials or summary["residue_observed"] or summary["incomplete"])
    )
    report = {
        "read_only": True,
        "os_cleanup_verified": False,
        "os_check_requested": args.os_check,
        "summary": summary,
        "exit_code": exit_code,
        "trials": trials,
    }
    if args.save_report:
        work.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="isolation-audit-",
            suffix=".json",
            dir=work,
            delete=False,
        ) as stream:
            json.dump(report, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
            report["report_file"] = stream.name
    print(json.dumps(report, indent=2))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
