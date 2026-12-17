# keys-router

A small Windows desktop app that routes shortcuts to timed key sequences.
Paste Roblox-style piano sheets, give each channel its own BPM, and play
several channels at once into the focused application.

<img width="1692" height="1377" alt="image" src="https://github.com/user-attachments/assets/1916fd16-9210-4d9e-8115-8398d63c7053" />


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

1. Open the app. The first launch provides two short example channels:
   **Melody / 1 / 120 BPM** and **Companion / 2 / 90 BPM**.
2. Select a channel, set its name, shortcut and **Tempo (BPM)**, and paste a sheet.
   **Open text file…** can also load a UTF-8 sheet, including files without an extension.
3. Click **Save channel** (or Ctrl+S). Switching channels and closing the app also
   save pending edits. Saving edits stops that channel's current playback.
4. Leave **Shortcuts armed** checked and focus Roblox's piano, Notepad, or another
   key-receiving app. Press and release 1, then 2. Both sheets play at their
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

**Play bindings currently accept only one digit `0–9` or lowercase letter `a–z`.**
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
state can interpret mixed-shift chords differently from apps that process each
key event. If a Roblox piano assumes US/QWERTY keys, select an English (US)
keyboard layout and turn Caps Lock off. A target that rejects synthetic input
cannot be controlled by this app. Windows also restricts input into applications
running with higher privileges; run the target and keys-router at the same level.
See Microsoft's [SendInput documentation](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendinput).

## Saved channels

Channels, including **each channel's BPM**, sheet, play key, control overrides and enabled state,
are saved atomically in `%APPDATA%\keys-router\channels.json`. Playback itself is
never resumed automatically on launch. Use a different configuration with:

```powershell
python -m keys_router --config C:\path\to\channels.json
```

A malformed or unknown configuration produces a startup error and is preserved.
Fix that file or choose a new path with `--config` to start fresh. Deleting all
channels saves an empty list; it does not bring the examples back on restart.

Existing version 1 files load without control fields; blank/absent controls use
the derived defaults. Older F-key or modified play bindings, and binding
collisions, leave shortcuts disarmed with an explanation in the editor. Fix
those channels one at a time, then arm shortcuts again. Sheets and tempos are
preserved.

Named profiles are a future idea recorded in [issue #2](https://github.com/sebasagir/keys-router/issues/2).
Profile save/load and function-key profile switching are not implemented.

## Development and checks

```powershell
python -m unittest discover -v
```

Tests cover permissive parsing, relative spacing, per-channel tempo persistence,
long-sheet alignment, independent scheduling, mute/pause boundaries, frozen
playheads, skipped-note suppression, cancellation, modifier semantics,
physical/shared-key ownership, binding collisions, hotkey suppression and the Tk editor workflow. The parser,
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

The implementation separates `sheet.py` (tokens), `timing.py` (spacing policy),
`scheduler.py` (absolute channel timelines), `hotkeys.py` (routing), `keyboard.py`
(shared output ownership), `windows.py` (native I/O), and `gui.py` (editor).
