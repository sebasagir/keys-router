# keys-router

A small Windows desktop app that routes shortcuts to timed key sequences.
Paste Roblox-style piano sheets, give each channel its own BPM, and play
several channels at once into the focused application.

## Run

Requires **Windows 10/11 and Python 3.11+ with Tkinter** (included in the standard
Windows Python installer). There are no third-party runtime dependencies.

```powershell
python -m keys_router
```

You can also double-click `run.pyw`. Optional installation:

```powershell
python -m pip install -e .
keys-router
```

## Play

1. Open the app. Profile **0 · Default** provides two short example channels:
   **Melody / 4 / 120 BPM** and **Companion / 5 / 90 BPM**.
2. Select a channel, set its name, shortcut and **Tempo (BPM)**, and paste a sheet.
   **Open text file…** can also load a UTF-8 sheet, including files without an extension.
   **×0.5** and **×2** under Tempo halve or double the selected channel's BPM.
   These buttons save pending edits immediately and stop only that channel's playback.
3. Click **Save channel** (or Ctrl+S). Switching channels and closing the app also
   save pending edits. Saving edits stops that channel's current playback.
4. Leave **Shortcuts armed** checked and focus Roblox's piano, Notepad, or another
   key-receiving app. Press and release 4, then 5. Both sheets play at their
   independently configured tempos.
5. Release a channel's shortcut again to stop it, or press **Escape** to stop all.
   Use **Shift + its play key** to mute/unmute and **Ctrl + its play key** to
   pause/resume that channel.

**Play in 3 seconds** gives you time to focus the target app. A disabled channel
cannot start. Disarming shortcuts or closing the app stops all playback and
releases the emitted keys. Shortcuts are suspended while editing in keys-router.
While the editor has focus, due notes are skipped so control clicks and editing
cannot type a sheet into the app. Unpaused timelines keep advancing; returning
focus to the target resumes output at the current position without replaying
those skipped notes. Use pause first when you want to preserve your place.

**Play bindings accept one available digit or lowercase letter `a–z`.**
The top-row keys **0–3 are reserved for the four default profiles**, leaving
**4–9 and a–z** for channels. Profile keys are distinct from the numeric keypad.
Function keys, uppercase letters and modified play bindings are not accepted.
Escape remains the dedicated global stop key. This restriction applies to
bindings; sheets still support the full playable character set below.

Each channel has optional editable **Mute shortcut** and **Pause shortcut**
fields. Blank fields derive `Shift + play key` and `Ctrl + play key`. Explicit
control shortcuts also use a digit or lowercase letter, optionally combined with
Ctrl, Alt or Shift (for example `Alt+m` or `Ctrl+n`). Duplicate/conflicting
bindings across enabled channels or actions are reported before saving.

Trigger key-downs, auto-repeats and key-ups are suppressed. The base play key
starts/stops on release. Mute and pause toggle once on the key-down edge, then
re-arm after key-up; holding a control chord does not repeatedly toggle it.
Generated notes never trigger shortcuts, even when a note uses the trigger key.

## Profiles

Four independent profiles are available by default: **0 · Default**, **1**, **2**,
and **3**. Click a profile button, or leave shortcuts armed and press its key on
the **top number row** while the target app has focus. The active button has a
checkmark and a blue background. Profile switching fires once on key-down;
holding the key does not repeatedly switch. Number entry works normally inside
keys-router and its file dialogs; use the profile buttons while editing.

Switching profiles saves pending channel edits, stops all outgoing playback
(including muted, paused, and queued channels), and releases its synthetic keys.
The selected profile starts idle. Invalid edits or a failed save keep the current
profile open. Channel shortcuts only control the active profile, so bindings may
be reused in different profiles. Old queued shortcuts cannot start a previous
profile after a switch.

- **Save profile JSON…** exports only the active profile, including pending edits,
  to a separate file. It contains each channel's sheet, individual BPM, bindings,
  and enabled state. Running/muted/paused state is not exported.
- Choose a destination **Slot**, then **Load JSON into slot…** to replace that
  slot with an exported profile. Other slots are preserved. Loading an inactive
  slot leaves the active editor's pending edits and playback alone. Loading the
  active slot stops playback and refreshes the editor. Malformed files and
  conflicting enabled bindings are rejected before the destination changes.
- Enter a positive **Set all to [X] BPM** value and click **Apply**
  to save X into every channel of the active profile, including disabled channels.
  Pending channel edits are included in that same atomic save. Playback stops;
  other profiles retain their BPMs. Each channel remains individually editable.
- **×0.5** and **×2** in **All channels (active profile)** scale each channel's
  own BPM, preserving their tempo differences (120/90 becomes 60/45 with ×0.5).
  This includes disabled channels and pending edits. The change saves once and
  stops the active profile's playback; other profiles are untouched. These are
  saved tempo changes, not live playback-speed overrides.

The model stores profiles in an array that can grow later. This UI starts with
four slots; there is no Add profile action yet. Additional saved slots are retained
and displayed, with number-row keys assigned through 9.

## Mute and pause

The playback contract follows [communication-hub issue #5](https://github.com/sebasagir/my-agents-communication-hub/issues/5):

| Control | Playhead | Output |
| --- | --- | --- |
| Playing | Advances at the channel's own BPM | Due notes are emitted once |
| Muted | Continues advancing | Due notes are permanently discarded |
| Paused | Freezes at its exact offset | No new note becomes due |
| Paused + muted | Remains frozen | Resuming keeps output muted |

Unmuting never catches up skipped notes, and a sheet can finish while muted.
Resuming preserves the remaining delay to the next note, including when paused
during the three-second start delay. Pause and mute are independent per-channel
flags; changing either leaves other channels' clocks and BPMs alone. The editor
also exposes both controls for the selected active channel.

Entering mute or pause immediately releases that channel's synthetic key holds.
Keys still owned by another channel or physically held by the user are preserved.
Consumed hotkeys are excluded from physical hold tracking because their key-downs
never reached the target. Later scheduled releases for safety-released holds
become no-ops. Unmute/resume never re-presses a hold cut short by a control change.
The same ownership rules apply to stop, completion, failure and shutdown.

The base play key keeps the existing start/stop behavior, including while paused
or muted. Control shortcuts on an idle channel do nothing. A new playback starts
unmuted and unpaused; these transient flags are not saved in the configuration.
The current player emits keyboard input only; mouse macros are outside this work.

## Sheets and timing

The **Mode** dropdown beside **Channels** applies to the active profile.
**Current** preserves the original behavior described below. **PlayPianoSheets**
supports that site's rests, fast groups and comments, ignores spacing for timing,
and saves with the profile. Switching saves pending edits and stops playback,
without changing any BPMs. Use **200 BPM** for the site's normal base interval;
fast groups use BPM-derived sixth-beat steps, so ×0.5 / ×2 scales them too.
**88Keys** uses the same timing and adds the full-range piano's Ctrl notes.
See [piano modes and researched differences](docs/piano-modes.md).

### 88Keys mode

Choose **88Keys** beside Channels. Normal sheets keep the usual 61-key mapping;
the extra 27 notes use explicit Ctrl notation:

- `:1'` = Ctrl+1, the lowest note; `:j'` = Ctrl+J, the highest.
- `[a:13'b]` = ordinary a, Ctrl+1, Ctrl+3, ordinary b in one chord.
- `[:13]` = Ctrl+1 and Ctrl+3; the closing bracket ends the Ctrl scope.
- `{abc}` remains a fast sequence. Spaces and line breaks add **no time**.
- Every `-` is one extra silent step of `60 / BPM` seconds. `--` is exactly two
  such steps, not a different pause type. Thus `ab`, `a-b`, and `a--b` put b at
  one, two, and three steps after a, respectively.

A colon starts Ctrl notes; an apostrophe returns to normal notes. **Spaces do
not end Ctrl scope**, so use the apostrophe before following ordinary notes.
Unsupported explicit Ctrl keys and malformed groups produce an error before
playback starts. Current and PlayPianoSheets modes remain unchanged.

Enable the target's full 88-key keyboard, use transpose 0, and focus the piano
before starting. These are real Ctrl key combinations: playing them into a
browser/editor can invoke that application's shortcuts. Stop or pause before
leaving the piano. The mapping and simulated playback are tested; **live Roblox
acceptance is still pending**. See the [88Keys map and trial](docs/88keys-mode-plan.md).

### Current mode

```text
[3a] 0 W y s a
[6p] 0 e a s d
[6p]s[6p]0etup[3a]0Wusa[6p]
```

- A character is a note; `[3a]` is one chord event.
- A whitespace boundary (spaces, tabs or newlines) puts the next event **one
  base interval** later. Runs of whitespace count as one boundary.
- Adjacent notes or groups use **half a base interval**.
- One base interval is `60 / channel BPM` seconds; the first event starts at zero.
- Leading/trailing whitespace adds no delay. Whitespace inside a chord is ignored.
- Sheets are deliberately not validated. Empty groups and stray closing brackets
  are ignored; an unclosed group consumes the remaining characters as a chord.
  Other characters are passed to the keyboard output layer.

The full playable set works both individually and inside chords:

```text
0123456789!@#$%^&*()abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ
```

The output layer maps characters through the focused application's keyboard
layout and emits scan-code key events with the required modifiers. Mixed shifted
and unshifted chords change modifier state at each key-down in one input packet.
Distinct note keys stay held together for up to 35 ms; releases are scheduled
without blocking other channels. If a chord includes two notes on the same
physical key (`[aA]` or `[1!]`), that key is retriggered with the corresponding
modifier. Overlapping channels also retrigger shared keys and track ownership
so one channel's release does not cut off another channel's hold.

Windows and the target application's input handling determine the final timing;
this is not an audio-precision sequencer. Games that poll only the final modifier
state can interpret mixed Shift/Ctrl chords differently from apps that process each
key event. If a Roblox piano assumes US/QWERTY keys, select an English (US)
keyboard layout and turn Caps Lock off. A target that rejects synthetic input
cannot be controlled by this app. Windows also restricts input into applications
running with higher privileges; run the target and keys-router at the same level.
See Microsoft's [SendInput documentation](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput).

## Saved configuration

All profiles and the selected slot are saved atomically in the version 2 file
`%APPDATA%\keys-router\channels.json`. Profile 0 is selected on first launch;
later launches restore the last selected slot without starting playback.
Use a different configuration with:

```powershell
python -m keys_router --config C:\path\to\channels.json
```

A malformed or unknown configuration produces a startup error and is preserved.
Fix that file or choose a new path with `--config` to start fresh. Deleting all
channels in a profile preserves its empty list on restart.

Existing version 1 channel files load into **profile 0**, with three empty slots
alongside it. Reading the old file does not rewrite it; the next successful save
uses version 2. Sheets, tempos, names, IDs, enabled settings, and binding overrides
are preserved. Blank/absent control fields still use their derived defaults.

Older bindings that use **0–3** now conflict with profile selection. These and
other invalid/colliding bindings leave shortcuts disarmed with an explanation.
Reassign or disable the affected channels one at a time, then arm shortcuts
again. No channels are silently removed or rebound during migration.

Profile exports use a distinct `keys-router-profile` JSON format. Load them with
**Load JSON into slot…**, rather than passing them as the entire `--config` file.

## Development and checks

```powershell
python -m unittest discover -v
```

Tests cover permissive parsing, relative spacing, per-channel tempo persistence,
long-sheet alignment, independent scheduling, mute/pause boundaries, frozen
playheads, skipped-note suppression, cancellation, modifier semantics,
physical/shared-key ownership, binding collisions, hotkey suppression, profile
migration/import/export, slot isolation, number-row routing, atomic bulk tempo
changes, 88Keys Ctrl mapping/cleanup and fixed-step rests, and the Tk editor workflow. The parser,
timing, routing and scheduler tests also run on Linux; the output backend is
currently Windows-only.

For a real Windows input loopback, run the following and focus the temporary test
window when it appears. It emits the entire character set as solo notes and one
mixed chord while two other channels play at different tempos, then closes itself.
Input stops if its receiving process loses focus.

```powershell
$env:KEYS_ROUTER_NATIVE_TESTS = '1'
python -m unittest tests.test_windows -v
Remove-Item Env:\KEYS_ROUTER_NATIVE_TESTS
```

Manual Roblox acceptance: open a piano with keyboard input active, assign two
different shortcuts and BPMs, then trigger both. Check `[3a]`, `[!Wa]`, and
`[6p]s[6p]0etup`; mute one channel and unmute after several notes, then pause it
for a few seconds and resume. Confirm no catch-up notes and that the other
channel continues at its original BPM. Stop one channel, then press Escape.
The native loopback verifies Windows delivery; a Roblox session still needs this
target-specific check.

Manual profile acceptance: with a key-receiving app focused and shortcuts armed,
press top-row 1, 2, 3, and 0 to select each profile. Hold a profile key briefly to
check that it switches once. Confirm that numpad keys do not select profiles and
that typing numbers in a BPM field does not switch slots. Start two channels,
pause/mute one, then switch profiles: both must stop without held notes. Export
one profile, load it into a different slot, and compare settings. Apply a shared
BPM in one slot and confirm the other slots' tempos remain unchanged.

The implementation separates `sheet.py` (tokens), `timing.py` (spacing policy),
`scheduler.py` (absolute channel timelines), `hotkeys.py` (routing), `keyboard.py`
(shared output ownership), `windows.py` (native I/O), and `gui.py` (editor).
