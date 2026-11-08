# Martin Garrix — Dancefloor monitor

Tracks **DANCEFLOOR** for [Martin Garrix on eticket Guatemala](https://www.eticket.gt/paso1a.aspx?idevento=8542), event `8542`, section `51668`.

The event is listed for **November 13, 2026, at 8:00 p.m. in Guatemala (UTC−6)**, at Explanada 5. Monitoring ends when the event starts.

## Monitoring

- GitHub Actions checks every **30 minutes**, at minutes `07` and `37` of each hour. GitHub may delay scheduled runs.
- The `monitor-state` branch stores the latest result and recent status changes. The default branch contains the checker and tests.
- A companion scheduled task in the originating Codex chat checks the results every 30 minutes and reports meaningful changes. It is configured separately from this repository.
- The checker only reads advertised availability. It never selects tickets, reserves inventory, enters checkout, or buys tickets.

Inspect the [workflow runs](https://github.com/RudiksChess/martin-garrix-dancefloor-monitor/actions/workflows/monitor.yml) or [latest status](https://github.com/RudiksChess/martin-garrix-dancefloor-monitor/blob/monitor-state/status.json).

## Availability rules

The event page loads its sections through the public guest API:

1. Request an anonymous guest token using the same endpoint as the site's `getGuestToken()` JavaScript.
2. Read `https://api.eticket.com.gt/v2/sections/event/8542`.
3. Match `DANCEFLOOR` and section `51668` and inspect the Boolean `isSoldOut` field.

| Result | Meaning |
| --- | --- |
| `available` | The matching section explicitly reports `isSoldOut: false`. |
| `sold_out` | The matching section explicitly reports `isSoldOut: true`. |
| `unknown` | The request failed, the section is missing or ambiguous, or the response schema changed. |
| `ended` | The scheduled monitoring window has ended. |

A listed price or positive `availablePricesQuantity` does **not** prove availability: both are present on the sold-out Dancefloor section. The page's static HTML also contains an unused `AGOTADO` template, so a text search is insufficient.

Availability can change between checks and is not a guarantee that a purchase will succeed. Guest credentials remain in memory and are never saved in results or committed.

## Run locally

Requires Python 3.9 or newer; no third-party Python packages are needed.

```sh
python3 monitor.py --output output/status.json
python3 -m unittest discover -s tests -v
```

The checker prints JSON. It exits `0` for a recognized availability status and `2` when availability could not be determined. Saved API response fixtures can be checked offline with `--input-json PATH`.

## Run or pause monitoring

Use **Actions → Monitor Dancefloor → Run workflow** for an immediate hosted check. Use **Disable workflow** to pause hosted checks. Manage the companion chat schedule separately in the app's Scheduled view.

The workflow's built-in GitHub token is used to publish status. No personal access token, ticket account password, or external notification service is required.

References: [event page](https://www.eticket.gt/paso1a.aspx?idevento=8542), [GitHub schedule behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule), [scheduled chat tasks](https://learn.chatgpt.com/docs/automations?surface=app).
