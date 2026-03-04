#!/usr/bin/env python3
"""
Measure developer acceptance rate of bot review comments (e.g., CodeRabbit).
Requires: gh CLI (authenticated), Python 3.7+
"""

import argparse
import csv
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date


def gh_api(endpoint):
    """Call gh api with pagination and return parsed JSON list."""
    cmd = [
        "gh", "api", "--paginate",
        "-H", "Accept: application/vnd.github+json",
        endpoint,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"  gh api error for {endpoint}: {r.stderr.strip()}", file=sys.stderr)
        return []
    text = r.stdout.strip()
    if not text:
        return []
    # Paginated output can produce concatenated JSON arrays: [...][...]
    text = re.sub(r"\]\s*\[", ",", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        print(f"  JSON parse error: {e}", file=sys.stderr)
        return []


def get_org_repos(org):
    """Fetch all repository names in an organization."""
    repos = gh_api(f"/orgs/{org}/repos?per_page=100&type=all")
    return sorted(r["name"] for r in repos if not r.get("archived"))


def fetch_review_comments(org, repo, since):
    """Fetch inline review comments for a repo since a given date."""
    endpoint = f"/repos/{org}/{repo}/pulls/comments?per_page=100&sort=created&direction=desc&since={since}"
    return gh_api(endpoint)


def fetch_issue_comments(org, repo, since):
    """Fetch general issue/PR comments for a repo since a given date."""
    endpoint = f"/repos/{org}/{repo}/issues/comments?per_page=100&sort=created&direction=desc&since={since}"
    return gh_api(endpoint)


def filter_first_review_only(comments, bot_logins):
    """Filter review comments to only include those from each bot's first review per PR.

    Groups comments by (PR, bot) and keeps only comments belonging to the
    earliest pull_request_review_id for that group.
    """
    # Group by (pr_url, user) -> {review_id: [comments]}
    pr_bot_reviews = defaultdict(lambda: defaultdict(list))
    for c in comments:
        user = c.get("user", {}).get("login", "")
        if user not in bot_logins:
            continue
        pr_url = c.get("pull_request_url", "")
        review_id = c.get("pull_request_review_id")
        pr_bot_reviews[(pr_url, user)][review_id].append(c)

    # For each (PR, bot), pick the review with the earliest created_at
    result = []
    for (_pr_url, _user), reviews_by_id in pr_bot_reviews.items():
        earliest_id = None
        earliest_time = None
        for review_id, review_comments in reviews_by_id.items():
            min_created = min(c.get("created_at", "") for c in review_comments)
            if earliest_time is None or min_created < earliest_time:
                earliest_time = min_created
                earliest_id = review_id
        if earliest_id is not None:
            result.extend(reviews_by_id[earliest_id])

    return result


def main():
    p = argparse.ArgumentParser(
        prog="bot-comment-acceptance",
        description=(
            "Measure developer acceptance rate of bot review comments (e.g., CodeRabbit) "
            "by counting thumbs-up / thumbs-down reactions on bot comments across GitHub PRs."
        ),
        epilog=(
            "Examples:\n"
            "  %(prog)s --org myorg --start-date 2025-01-01\n"
            "  %(prog)s --org myorg --start-date 2025-01-01 --end-date 2025-06-01 --repos api,web\n"
            "  %(prog)s --org myorg --start-date 2025-01-01 --all-reviews --include-general --data\n"
            "  %(prog)s --org myorg --start-date 2025-01-01 --bots coderabbitai,copilot\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--org", required=True,
                    help="GitHub organization name")
    p.add_argument("--start-date", required=True,
                    help="Start date in YYYY-MM-DD format")
    p.add_argument("--end-date",
                    help="End date in YYYY-MM-DD format (default: today)")
    p.add_argument("--repos",
                    help="Comma-separated list of repo names to scan (default: all non-archived repos in org)")
    p.add_argument("--include-general", action="store_true",
                    help="Also include general PR comments (not just inline review comments)")
    p.add_argument("--all-reviews", action="store_true",
                    help="Include comments from all bot reviews (default: first review per PR only)")
    p.add_argument("--bots", default="coderabbitai",
                    help="Comma-separated list of bot usernames to track (default: coderabbitai)")
    p.add_argument("--data", action="store_true",
                    help="Save a CSV file with per-comment detail")
    args = p.parse_args()

    start = args.start_date
    end = args.end_date or date.today().isoformat()
    bots = {b.strip() for b in args.bots.split(",")}
    bot_logins = bots | {f"{b}[bot]" for b in bots}

    if args.repos:
        repos = [r.strip() for r in args.repos.split(",")]
    else:
        print("Fetching org repos...", file=sys.stderr)
        repos = get_org_repos(args.org)
        print(f"Found {len(repos)} repos", file=sys.stderr)

    # (repo, pr_number) -> {total, thumbs_up, thumbs_down, comments: [...]}
    pr_data = {}

    for repo in repos:
        # --- Inline review comments ---
        print(f"Scanning {args.org}/{repo} (review comments)...", file=sys.stderr)
        review_comments = fetch_review_comments(args.org, repo, start)

        # Filter to first review per PR unless --all-reviews
        if not args.all_reviews:
            review_comments = filter_first_review_only(review_comments, bot_logins)

        for c in review_comments:
            user = c.get("user", {}).get("login", "")
            if user not in bot_logins:
                continue

            created = c.get("created_at", "")[:10]
            if created < start or created > end:
                continue

            pr_url = c.get("pull_request_url", "")
            pr_num = pr_url.rstrip("/").split("/")[-1] if pr_url else "?"

            key = (repo, pr_num)
            if key not in pr_data:
                pr_data[key] = {"total": 0, "thumbs_up": 0, "thumbs_down": 0, "comments": []}

            reactions = c.get("reactions", {})
            up = reactions.get("+1", 0)
            down = reactions.get("-1", 0)

            pr_data[key]["total"] += 1
            pr_data[key]["thumbs_up"] += up
            pr_data[key]["thumbs_down"] += down
            pr_data[key]["comments"].append({
                "id": c.get("id"),
                "type": "review",
                "review_id": c.get("pull_request_review_id"),
                "url": c.get("html_url"),
                "created": created,
                "body": (c.get("body") or "")[:120].replace("\n", " "),
                "thumbs_up": up,
                "thumbs_down": down,
            })

        # --- General PR comments (if requested) ---
        if args.include_general:
            print(f"Scanning {args.org}/{repo} (general comments)...", file=sys.stderr)
            issue_comments = fetch_issue_comments(args.org, repo, start)

            for c in issue_comments:
                user = c.get("user", {}).get("login", "")
                if user not in bot_logins:
                    continue

                created = c.get("created_at", "")[:10]
                if created < start or created > end:
                    continue

                # Skip non-PR comments
                if "/pull/" not in c.get("html_url", ""):
                    continue

                pr_url = c.get("issue_url", "")
                pr_num = pr_url.rstrip("/").split("/")[-1] if pr_url else "?"

                key = (repo, pr_num)
                if key not in pr_data:
                    pr_data[key] = {"total": 0, "thumbs_up": 0, "thumbs_down": 0, "comments": []}

                reactions = c.get("reactions", {})
                up = reactions.get("+1", 0)
                down = reactions.get("-1", 0)

                pr_data[key]["total"] += 1
                pr_data[key]["thumbs_up"] += up
                pr_data[key]["thumbs_down"] += down
                pr_data[key]["comments"].append({
                    "id": c.get("id"),
                    "type": "general",
                    "review_id": None,
                    "url": c.get("html_url"),
                    "created": created,
                    "body": (c.get("body") or "")[:120].replace("\n", " "),
                    "thumbs_up": up,
                    "thumbs_down": down,
                })

    # --- Output ---
    if not pr_data:
        print("\nNo bot comments found in the specified date range.")
        return

    col_repo = 30
    col_pr = 7
    col_total = 16
    col_react = 6
    header = f"{'Repo':<{col_repo}} {'PR':>{col_pr}} {'Total Comments':>{col_total}} {'👍':>{col_react}} {'👎':>{col_react}}"
    sep = "-" * len(header)

    mode_parts = ["inline only"]
    if args.include_general:
        mode_parts = ["inline + general"]
    if not args.all_reviews:
        mode_parts.append("first review only")

    print(f"\nBot comment acceptance ({start} to {end})")
    print(f"Bots tracked: {', '.join(sorted(bots))}")
    print(f"Mode: {', '.join(mode_parts)}\n")
    print(header)
    print(sep)

    total_c, total_up, total_down = 0, 0, 0
    for (repo, pr_num), d in sorted(pr_data.items()):
        repo_display = repo if len(repo) <= col_repo else repo[: col_repo - 3] + "..."
        print(
            f"{repo_display:<{col_repo}} {'#' + str(pr_num):>{col_pr}} "
            f"{d['total']:>{col_total}} {d['thumbs_up']:>{col_react}} {d['thumbs_down']:>{col_react}}"
        )
        total_c += d["total"]
        total_up += d["thumbs_up"]
        total_down += d["thumbs_down"]

    print(sep)
    print(
        f"{'TOTAL':<{col_repo}} {'':>{col_pr}} "
        f"{total_c:>{col_total}} {total_up:>{col_react}} {total_down:>{col_react}}"
    )

    if total_c > 0:
        print(f"\nAcceptance rate (👍/total): {total_up / total_c * 100:.1f}%")
        print(f"Rejection rate (👎/total):  {total_down / total_c * 100:.1f}%")

    # CSV export
    if args.data:
        fname = f"bot_comments_{start}_to_{end}.csv"
        with open(fname, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["repo", "pr_number", "comment_type", "review_id", "comment_id",
                         "comment_url", "created_at", "body_preview", "thumbs_up", "thumbs_down"])
            for (repo, pr_num), d in sorted(pr_data.items()):
                for c in d["comments"]:
                    w.writerow([
                        repo, pr_num, c["type"], c["review_id"] or "", c["id"], c["url"],
                        c["created"], c["body"], c["thumbs_up"], c["thumbs_down"],
                    ])
        print(f"\nDetailed data saved to {fname}")


if __name__ == "__main__":
    main()
