# bot-comment-acceptance

Measure developer acceptance rate of bot review comments (e.g., CodeRabbit) by counting thumbs-up/thumbs-down reactions on bot comments across GitHub PRs.

## Prerequisites

- [GitHub CLI (`gh`)](https://cli.github.com/) installed and authenticated
- Python 3.7+

## Usage

```
python3 bot-comment-acceptance.py --org <org> --start-date <YYYY-MM-DD> [options]
```

### Required arguments

| Argument | Description |
|---|---|
| `--org` | GitHub organization name |
| `--start-date` | Start date in `YYYY-MM-DD` format |

### Optional arguments

| Argument | Description |
|---|---|
| `--end-date` | End date in `YYYY-MM-DD` format (default: today) |
| `--repos` | Comma-separated list of repo names (default: all non-archived repos in org) |
| `--bots` | Comma-separated list of bot usernames to track (default: `coderabbitai`) |
| `--all-reviews` | Include comments from all bot reviews (default: first review per PR only) |
| `--include-general` | Also include general PR comments, not just inline review comments |
| `--data` | Save a CSV file with per-comment detail |
| `--help` | Show help message and exit |

## Defaults

- **Inline comments only** — only inline review comments (code suggestions) are counted. Use `--include-general` to also count the bot's summary comments.
- **First review only** — only comments from the bot's first review on each PR are counted. This avoids double-counting when the bot re-reviews after new commits. Use `--all-reviews` to include all reviews.

## Examples

Scan all repos in an org since January 2025:
```bash
python3 bot-comment-acceptance.py --org myorg --start-date 2025-01-01
```

Scan specific repos with a date range:
```bash
python3 bot-comment-acceptance.py --org myorg --start-date 2025-01-01 --end-date 2025-06-01 --repos api,web
```

Track multiple bots, include all reviews and general comments, export CSV:
```bash
python3 bot-comment-acceptance.py --org myorg --start-date 2025-01-01 --all-reviews --include-general --bots coderabbitai,copilot --data
```

## Output

```
Bot comment acceptance (2025-01-01 to 2026-03-04)
Bots tracked: coderabbitai
Mode: inline only, first review only

Repo                                PR   Total Comments      👍      👎
---------------------------------------------------------------------
api                                 #42               8       3       0
web                                #108               5       2       1
---------------------------------------------------------------------
TOTAL                                                13       5       1

Acceptance rate (👍/total): 38.5%
Rejection rate (👎/total):  7.7%
```

With `--data`, a CSV file is saved as `bot_comments_<start>_to_<end>.csv` containing per-comment detail: repo, PR number, comment type, review ID, comment URL, creation date, body preview, and reaction counts.
