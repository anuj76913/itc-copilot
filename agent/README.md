# ITC Copilot pickup agent

Sends your monthly exports to ITC Copilot without anyone uploading them by hand. Runs on
the computer that has Tally, or that receives your SAP / ERP exports.

- **One file, standard Python.** Needs Python 3.10 or later; nothing else to install.
- **Two ways to work:** watch an export folder, or fetch the month straight from Tally.
- ITC Copilot files each upload under the right month, replaces an earlier export of the
  same file, and runs matching once both files are in.

## 1. Get an import token

In ITC Copilot, an admin opens **Settings > Automatic import**, enters the computer's name
and clicks **Create token**. Copy the token: it is shown once. Create one token per computer,
so one can be revoked without affecting the others.

## 2. Set up the computer

Copy `itc_agent.py` to the computer, then set two environment variables (Windows: System >
Advanced > Environment Variables; or in the scheduled task):

```bat
set ITC_URL=https://itc.example.com
set ITC_TOKEN=itc_...your token...
python itc_agent.py ping
```

`ping` prints the organisation and token name when everything is right. The token is never
printed by the agent. Use `https`: the agent refuses to send the token over plain `http`
except to this computer.

## 3a. Watch an export folder (Tally, SAP, any ERP)

Export the Purchase Register (CSV, Excel or Tally XML) and download the GSTR-2B JSON into
one folder. Put the month in the Purchase Register's file name, e.g.
`purchases_2026-11.xlsx` or `DayBook 11-2026.xml` (GSTR-2B files carry their own month).

```bat
python itc_agent.py watch "D:\GST Exports" --gstin 27ZZZCB0001B1Z1 --match --once
```

New or changed files are sent; files already sent are remembered in
`.itc-agent-state.json` in that folder. `--match` runs matching when both files are in.

**SAP:** schedule the Purchase Register report (for example a variant of your GST purchase
report) to write a CSV or Excel file into the folder each month. The first upload of a new
layout asks someone to confirm the columns once in ITC Copilot (tick *Remember this
mapping*); after that the same layout imports by itself.

## 3b. Fetch from Tally directly

In Tally, turn on the XML server (F1 Help > Settings > Connectivity: *TallyPrime acts as
Server*, port 9000). With the company open:

```bat
python itc_agent.py tally --gstin 27ZZZCB0001B1Z1 --period 2026-11 --match
```

The agent asks Tally for the month's Day Book and sends it. Only purchase vouchers, debit
notes and credit notes are imported; others (sales, payments, cancelled or optional
vouchers) are counted and skipped. The import report shows which ledgers were read as
taxable value, CGST, SGST, IGST or cess: check it the first time.

*The Tally request is the standard Day Book export; it has been tested against a stand-in
server, not yet a live Tally. Verify it with the first pilot.*

## 4. Schedule it

Windows Task Scheduler (daily at 9 pm):

```bat
schtasks /Create /SC DAILY /ST 21:00 /TN "ITC Copilot export" ^
  /TR "python C:\itc\itc_agent.py watch \"D:\GST Exports\" --gstin 27ZZZCB0001B1Z1 --match --once"
```

Linux / macOS cron (`ITC_URL` and `ITC_TOKEN` set in the crontab):

```cron
0 21 * * * python3 /opt/itc/itc_agent.py watch /srv/gst-exports --gstin 27ZZZCB0001B1Z1 --match --once
```

## Messages

| Message | Meaning |
|---|---|
| `added` / `replaced` / `unchanged` | The file went into that month; `unchanged` means the same file was already there. |
| `open ITC Copilot once to confirm the columns` | A new Purchase Register layout: map it once and tick *Remember this mapping*. |
| `not matched yet: Upload the GSTR-2B` | The other file has not arrived yet. |
| `409 PERIOD_LOCKED` | The month is locked; an admin must unlock it first. |
| `401 TOKEN_INVALID` | The token was revoked or mistyped. |

Exit code 0 means everything was sent; 1 means some files failed; 2 means a setup error.
