import argparse
import json
import sys
from pathlib import Path

from ..exchange.package import export_exchange_package, import_exchange_package, inspect_exchange_package


def build_parser():
    parser = argparse.ArgumentParser(
        prog="code-composer-exchange",
        description="Lossless Code Composer-to-Code Composer .ccx handoff packages.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    export = sub.add_parser("export", help="Checkpoint a Song + Score, Music IR or workspace")
    export.add_argument("source", type=Path, help="Song JSON with --score, Music IR JSON, or imported exchange workspace")
    export.add_argument("out_ccx", type=Path)
    export.add_argument("--author", required=True)
    export.add_argument("--message", default="")
    export.add_argument("--status", choices=("working", "review", "approved_internal"), default="working")
    export.add_argument("--request", action="append", default=[])
    export.add_argument("--lock", action="append", default=[])
    export.add_argument("--note", action="append", default=[])
    export.add_argument("--score", type=Path, help="Performance Score JSON for an editable Song project")
    export.add_argument("--revision-record", type=Path, help="Score revision record from code-composer-song revise")
    export.add_argument("--qa", action="store_true", help="Require passing QA and include the bound report in the project")
    export.add_argument("--upgrade-renderer", action="store_true", help="Explicitly accept new engine or preset pins on re-render")
    for name in ("plan", "brief"):
        group = export.add_mutually_exclusive_group()
        group.add_argument(f"--{name}", type=Path, help=f"Optional {name} JSON")
        group.add_argument(f"--remove-{name}", action="store_true", help=f"Drop the previous {name} from the workspace")
    export.add_argument("--parent", type=Path, help="Explicit parent .ccx when exporting from standalone files")
    export.add_argument("--timestamp", default=None, help="Explicit ISO timestamp for reproducible provenance fixtures")

    imp = sub.add_parser("import", help="Validate and fast-forward a local exchange workspace")
    imp.add_argument("package", type=Path)
    imp.add_argument("workspace", type=Path)

    inspect = sub.add_parser("inspect", help="Validate a .ccx package and print its manifest summary")
    inspect.add_argument("package", type=Path)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        output = _dispatch(args)
    except (ValueError, OSError) as exc:
        print(f"code-composer-exchange: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def _dispatch(args):
    if args.command == "export":
        result = export_exchange_package(
            args.source,
            args.out_ccx,
            author=args.author,
            message=args.message,
            status=args.status,
            requested_changes=args.request,
            locked_scopes=args.lock,
            notes=args.note,
            score=args.score,
            revision_record=args.revision_record,
            qa=args.qa,
            upgrade_renderer=args.upgrade_renderer,
            remove_plan=args.remove_plan,
            remove_brief=args.remove_brief,
            plan=args.plan,
            brief=args.brief,
            parent_package=args.parent,
            created_at=args.timestamp,
        )
        return {
            "package": result["package_path"],
            "format": result["manifest"]["format"],
            "package_sha256": result["package_sha256"],
            "revision_id": result["manifest"]["revision_id"],
            "parent_revision_id": result["manifest"].get("parent_revision_id"),
            "handoff_status": result["handoff"]["status"],
            "workspace_checkpointed": result["workspace_checkpointed"],
        }
    if args.command == "import":
        return import_exchange_package(args.package, args.workspace)
    return inspect_exchange_package(args.package)


if __name__ == "__main__":
    raise SystemExit(main())
