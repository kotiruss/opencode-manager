# Scripts

Standalone developer utilities and bat files.

**Rule:** do not import from here into `src/`. These are one-off tools.

## pi-harness-timer.py

Optional full-screen countdown that covers OPM for the configured number of
seconds and shows the two repository links. Off by default: it runs only when
`pi-harness-timer.json` next to the script contains `"enabled": true`.
The mouse keeps working (the links are clickable), the window closes itself.

OPM starts it by itself: about a second after opencode was launched successfully,
as a detached process (`src/opencode_manager/harness_timer.py`), so the manager
does not wait for the countdown and the countdown outlives a failing opencode.
Running the script by hand works exactly as before.

```
python scripts/pi-harness-timer.py            # obeys the config
python scripts/pi-harness-timer.py --status   # print the config and exit
```

