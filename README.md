# jobscan

A Claude Code plugin that scans job boards, rates every opening against your resume from 1 to
5 stars, and keeps the results in a CSV you own.

The plugin is free and open source. Claude Code does the rating, so there is no separate LLM
API key to buy. Scanning runs on [Apify](https://apify.com), which bills your own account.

## What you need

- [Claude Code](https://code.claude.com)
- An Apify account and [API token](https://console.apify.com/account/integrations)
- Python 3.9 or newer, as `python3` (the Indeed board needs 3.10 or newer)
- Your resume. Markdown or plain text works best; Claude can convert a PDF or Word file.

Tested on macOS. Linux should work. Windows is untested.

## Install

1. Add your Apify token to your shell profile (such as `~/.zshrc`):

   ```bash
   export APIFY_TOKEN=your_token_here
   ```

2. Open a new terminal, go to the folder where you want to keep your job search, and start
   Claude Code there. It only sees the token if it starts after you set it.

3. Inside Claude Code, run:

   ```
   /plugin marketplace add notanmay/jobscan
   /plugin install jobscan@jobscan
   ```

There is nothing to `pip install`.

## Use it

```
/jobscan:jobscan
```

The first time, Claude helps you set up `config.yaml` from your resume. After that, each run
scans the boards, rates the new jobs, and shows you the best matches.

You can also just ask, for example "scan only Wellfound for the last 7 days" or "score the
next 20 jobs".

A full scan can take half an hour. It runs in the background, so leave Claude Code open until
it finishes.

## What it costs

jobscan is free and open source. Running it uses two services you pay for yourself:

- **Apify** charges your account for the scrapers (called Actors) that jobscan runs, based
  mostly on how many jobs they return. Prices are on each Actor's Apify page. Indeed is free.
- **Claude** usage counts toward your normal plan limits. Rating hundreds of jobs uses a lot,
  so Claude skims the day's new jobs, picks the best 50 and rates only those. Change that
  with `rate_per_day`.

To spend less, lower `results_wanted`, remove some `keywords`, or turn off a board.

## Boards

| Board | Searches by | Cost | Source |
|---|---|---|---|
| LinkedIn | `keywords` | paid | Apify `curious_coder/linkedin-jobs-scraper` |
| Naukri (India only) | `keywords` | paid | Apify `valig/naukri-jobs-scraper` |
| Indeed | `keywords` | free | [JobSpy](https://github.com/speedyapply/JobSpy), installed automatically on the first scan |
| Wellfound | `roles` | paid | Apify `memo23/wellfound-jobs-scraper` |
| Company career pages | `roles` | paid | Apify `spool/job-search` |

If one board fails, the others still run and their results are saved.

Most Wellfound jobs come without a description, because the site blocks it. Those are capped at
3 stars and marked "No description", so open the link to judge them yourself.

## Settings

These are the `config.yaml` settings you are most likely to change.
[`config.example.yaml`](config.example.yaml) has all of them.

| Setting | What it does |
|---|---|
| `resume` | Path to your resume (`.md` or `.txt`) |
| `keywords` | Specific phrases, such as "backend engineer nodejs typescript". A few narrow ones beat one broad one. |
| `roles` | Plain job titles, such as "backend engineer" |
| `search_location` | The area to search, such as `India` |
| `locations` | Cities you prefer. They don't limit the search; they help decide which jobs get rated first. |
| `experience` | Your range in years |
| `freshness_days` | How recent a posting must be |
| `results_wanted` | Maximum results per search |
| `rate_per_day` | How many of each day's new jobs Claude picks and rates. The rest stay in the tracker, unrated. `0` rates all. |
| `min_stars` | Only show jobs rated this high or better, such as `3` |
| `sources` | Turn boards on or off |

**Outside India:** the defaults are for India, the only place jobscan has been tested. For
another country, change `search_location`, `country` and `country_indeed` together, and set
`naukri: false`.

## Your results

Everything is saved in a `tracking` folder next to your `config.yaml`:

- `tracker.csv` has one row per job, with its rating, the reason, and matched and missing
  skills.
- `tracker.csv.descriptions.json` has the full job descriptions.

You can edit the `status` and `notes` columns yourself. Set `status` to `applied`,
`interested`, `rejected` or `ignored`, and later scans will keep it. Jobs that are clearly a
poor fit are marked `filtered` and never rated.

## Privacy

- Your resume goes to Claude for rating. It is never sent to Apify or the job boards.
- Your Apify token is read from the environment and sent only to Apify. jobscan never saves
  or prints it.
- **If you keep your job search in a git repository**, add this to its `.gitignore`:

  ```
  config.yaml
  resume.md
  tracking/
  ```

## If something goes wrong

| Problem | Fix |
|---|---|
| `APIFY_TOKEN is not set` | Set it in your shell profile, then restart Claude Code from a new terminal. |
| `HTTP 401` | The Apify token is wrong or expired. |
| `HTTP 402`, or every paid board fails | Your Apify credit has probably run out. |
| `Indeed needs Python 3.10+` | Install a newer Python, for example `brew install python`. |
| One board failed | Ask Claude to scan just that board again, so you don't pay for the others twice. |
| Few or no results | Raise `freshness_days`, or use fewer words in each `keywords` phrase. |

## Use it without Claude Code

The scanner also works as a normal command-line tool. You then need your own way to produce
the ratings.

```bash
git clone https://github.com/notanmay/jobscan
cd jobscan && pip install -e .

jobscan init                                # write a config.yaml
jobscan scan                                # scan and update the tracker
jobscan scan --source wellfound --days 7    # one board, looking further back
jobscan shortlist                           # the day's new jobs, one line each
jobscan pick <job_id> <job_id>              # choose which ones to rate
jobscan pending --pretty --limit 4          # resume and the picked jobs, as JSON
jobscan apply-scores scores.json            # save ratings
jobscan show                                # list jobs rated min_stars or better
```

To run the tests: `pip install pytest && pytest`.

## Good to know

jobscan is not affiliated with any of these job boards. It relies on third-party scrapers,
which can break when a site changes. Check that your use fits each site's terms.

## License

[MIT](LICENSE)
