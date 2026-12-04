from __future__ import annotations

from .base import (
    argparse,
    json,
    sys,
)
from .checkpoint import cmd_fetch_sample, cmd_reset_checkpoint, cmd_vacuum
from .dedup import cmd_clean_roundup, cmd_merge, cmd_scan_duplicates
from .inspect import cmd_health, cmd_inspect
from .publish import cmd_publish_evening_digest, cmd_publish_morning_digest, cmd_test_alert
from .review import cmd_promote, cmd_prune_uncertain, cmd_review_uncertain
from .users import cmd_user_api_key, cmd_user_create, cmd_user_list, cmd_user_reset_password


def main(argv: list[str] | None = None) -> int:
    base_parser = argparse.ArgumentParser(add_help=False)
    base_parser.add_argument("--profile", "-p", default=argparse.SUPPRESS, help="Profile ID (default: mti)")
    base_parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Output results as machine-readable JSON")

    parser = argparse.ArgumentParser(
        prog="agent_ops",
        description="MBI Agent Operations & Intelligent Database Management CLI Tool",
    )
    parser.add_argument("--profile", "-p", default=argparse.SUPPRESS, help="Profile ID (default: mti)")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Output results as machine-readable JSON")
    parser.set_defaults(profile="mti", json=False)
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    # 1. Health
    subparsers.add_parser("health", parents=[base_parser], help="Check system, database, checkpoint lag and API health")

    # 2. Inspect
    inspect_p = subparsers.add_parser("inspect", parents=[base_parser], help="Inspect incidents, observations, or single incident details")
    inspect_p.add_argument("--incident-id", "-i", help="Inspect single incident detail in depth")
    inspect_p.add_argument("--hours", type=int, default=0, help="Filter incidents within last N hours")
    inspect_p.add_argument("--days", type=int, default=0, help="Filter incidents within last N days")
    inspect_p.add_argument("--cve", help="Filter incidents by CVE (e.g. CVE-2026-35273)")
    inspect_p.add_argument("--search", "-s", help="Search incidents by keyword in identities or facts")
    inspect_p.add_argument("--observations", "-o", action="store_true", help="Inspect observations instead of incidents")
    inspect_p.add_argument("--decision", choices=["matched", "excluded", "duplicate", "uncertain", "new_incident"], help="Filter observations by decision")
    inspect_p.add_argument("--message-id", "-m", type=int, help="Filter observation by specific message ID")
    inspect_p.add_argument("--limit", "-l", type=int, default=10, help="Max results to return (default: 10)")

    # 3. Scan Duplicates
    scan_p = subparsers.add_parser("scan-duplicates", parents=[base_parser], help="Scan for duplicate / fragmented incidents by CVE and semantic similarity")
    scan_p.add_argument("--hours", type=int, default=0, help="Time window in hours to scan (default: 0 for all/infinite, or specify N hours)")
    scan_p.add_argument("--threshold", type=float, default=0.72, help="Cosine similarity threshold for TF-IDF (default: 0.72)")
    scan_p.add_argument("--merge-eligible", action="store_true", help="Group and merge all eligible fragmented incidents across the database")
    scan_p.add_argument("--execute", action="store_true", help="Execute merge (omitting runs in dry-run mode)")

    # 4. Merge
    merge_p = subparsers.add_parser("merge", parents=[base_parser], help="Merge one or more duplicate incidents into a canonical incident")
    merge_p.add_argument("--canonical", "-c", required=True, help="Canonical incident ID to retain")
    merge_p.add_argument("--merge-ids", "-m", nargs="+", required=True, help="Incident IDs to merge into canonical")
    merge_p.add_argument("--reason", default="agent_curated_merge", help="Audit reason for merge")
    merge_p.add_argument("--execute", action="store_true", help="Execute merge (omitting runs in dry-run mode)")

    # 5. Clean Roundup
    clean_p = subparsers.add_parser("clean-roundup", parents=[base_parser], help="Purge false-positive roundup digest incident and mark message excluded")
    clean_p.add_argument("--incident-id", "-i", required=True, help="False positive incident ID to delete")
    clean_p.add_argument("--message-id", "-m", type=int, help="Specific message ID to mark as excluded")
    clean_p.add_argument("--reason", default="aggregate_roundup_report", help="Exclusion reason code")
    clean_p.add_argument("--execute", action="store_true", help="Execute deletion (omitting runs in dry-run mode)")

    # 6. Review Uncertain Observations
    review_p = subparsers.add_parser("review-uncertain", parents=[base_parser], help="Scan and review high-potential uncertain observations for promotion")
    review_p.add_argument("--hours", type=int, default=0, help="Time window in hours to scan (default: 0 for all/infinite, or specify N hours)")
    review_p.add_argument("--days", type=int, default=0, help="Time window in days to scan")
    review_p.add_argument("--limit", "-l", type=int, default=15, help="Max candidates to return (default: 15)")
    review_p.add_argument("--merge-eligible", action="store_true", help="Scan and merge uncertain observations matching existing confirmed incidents")
    review_p.add_argument("--execute", action="store_true", help="Execute merge (omitting runs in dry-run mode)")

    # 6b. Prune Uncertain Noise
    prune_p = subparsers.add_parser("prune-uncertain", parents=[base_parser], help="Prune non-security noise out of uncertain observations into excluded")
    prune_p.add_argument("--execute", action="store_true", help="Execute exclusion (omitting runs in dry-run mode)")

    # 7. Promote Observation to Incident
    promote_p = subparsers.add_parser("promote", parents=[base_parser], help="Promote an uncertain / unassigned observation to a verified incident")
    promote_p.add_argument("--message-id", "-m", type=int, required=True, help="Observation message ID to promote")
    promote_p.add_argument("--incident-id", "-i", help="Custom incident ID (default: inc-<message_id>)")
    promote_p.add_argument("--execute", action="store_true", help="Execute promotion (omitting runs in dry-run mode)")

    # 7. Reset Checkpoint
    cp_p = subparsers.add_parser("reset-checkpoint", parents=[base_parser], help="Reset checkpoint to latest or specified message ID")
    cp_p.add_argument("--to", default="latest", help="'latest' or integer message ID")
    cp_p.add_argument("--execute", action="store_true", help="Execute reset (omitting runs in dry-run mode)")

    # 9. Publish Morning Digest
    digest_p = subparsers.add_parser("publish-morning-digest", parents=[base_parser], help="Compile and publish 08:00 AM threat intelligence digest (2 tables sorted by severity & sources)")
    digest_p.add_argument("--hours", type=int, default=0, help="Time window in hours (default: 18h yesterday -> 8h today)")
    digest_p.add_argument("--days", type=int, default=0, help="Time window in days")
    digest_p.add_argument("--execute", action="store_true", help="Send to Telegram (omitting runs in dry-run preview mode)")

    # Publish Evening Digest
    evening_p = subparsers.add_parser("publish-evening-digest", parents=[base_parser], help="Compile and publish 18:00 PM threat intelligence digest (2 tables sorted by severity & sources)")
    evening_p.add_argument("--hours", type=int, default=0, help="Time window in hours")
    evening_p.add_argument("--days", type=int, default=0, help="Time window in days")
    evening_p.add_argument("--execute", action="store_true", help="Send to Telegram (omitting runs in dry-run preview mode)")

    # 10. Test Alert
    alert_p = subparsers.add_parser("test-alert", parents=[base_parser], help="Test Emergency Flash Alert or Event Delta Update for an incident")
    alert_p.add_argument("--type", choices=["new", "update", "emergency", "delta"], default="new", help="Alert type (new incident alert or update)")
    alert_p.add_argument("--incident-id", "-i", required=True, help="Incident ID to test")
    alert_p.add_argument("--reply-to", type=int, default=None, help="Explicit Telegram message ID to reply to")
    alert_p.add_argument("--execute", action="store_true", help="Send to Telegram (omitting runs in dry-run preview mode)")

    # 8. Vacuum
    vac_p = subparsers.add_parser("vacuum", parents=[base_parser], help="Run database vacuum and query optimization")
    vac_p.add_argument("--execute", action="store_true", help="Execute vacuum (omitting runs in dry-run mode)")

    # Fetch Sample
    fetch_p = subparsers.add_parser("fetch-sample", parents=[base_parser], help="Safely fetch recent Telegram messages for inspection")
    fetch_p.add_argument("--limit", "-l", type=int, default=30, help="Number of recent messages to fetch (1..500, default: 30)")
    fetch_p.add_argument("--preprocess", action="store_true", help="Run X-MTI-News preprocessor and show split/dedup stats")
    fetch_p.add_argument("--output", "-o", help="Optional JSON output path to save fetched messages")

    # User Management Commands
    u_create_p = subparsers.add_parser("user-create", parents=[base_parser], help="Create a new user")
    u_create_p.add_argument("username", help="Username")
    u_create_p.add_argument("password", help="User password")
    u_create_p.add_argument("--role", default="viewer", choices=["admin", "operator", "viewer"], help="User role")

    subparsers.add_parser("user-list", parents=[base_parser], help="List all system users")

    u_reset_p = subparsers.add_parser("user-reset-password", parents=[base_parser], help="Reset password for an existing user")
    u_reset_p.add_argument("username", help="Username")
    u_reset_p.add_argument("password", help="New password")

    u_key_p = subparsers.add_parser("user-api-key", parents=[base_parser], help="Generate API key for a user")
    u_key_p.add_argument("username", help="Username")
    u_key_p.add_argument("--description", "-d", default="CLI API Key", help="Key description")

    args = parser.parse_args(argv)

    handlers = {
        "health": cmd_health,
        "inspect": cmd_inspect,
        "scan-duplicates": cmd_scan_duplicates,
        "merge": cmd_merge,
        "clean-roundup": cmd_clean_roundup,
        "review-uncertain": cmd_review_uncertain,
        "prune-uncertain": cmd_prune_uncertain,
        "promote": cmd_promote,
        "reset-checkpoint": cmd_reset_checkpoint,
        "vacuum": cmd_vacuum,
        "publish-morning-digest": cmd_publish_morning_digest,
        "publish-evening-digest": cmd_publish_evening_digest,
        "test-alert": cmd_test_alert,
        "fetch-sample": cmd_fetch_sample,
        "user-create": cmd_user_create,
        "user-list": cmd_user_list,
        "user-reset-password": cmd_user_reset_password,
        "user-api-key": cmd_user_api_key,
    }

    try:
        handlers[args.subcommand](args)
        return 0
    except Exception as error:
        if args.json:
            print(json.dumps({"status": "error", "error": str(error)}, ensure_ascii=False))
        else:
            print(f"Error executing agent_ops {args.subcommand}: {error}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
