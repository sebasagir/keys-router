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

1. Open the app. The first launch provides two short example channels:
   **Melody / F6 / 120 BPM** and **Companion / F7 / 90 BPM**.
2. Select a channel, set its name, shortcut and **Tempo (BPM)**, and paste a sheet.
   **Open text file…** can also load a UTF-8 sheet, including files without an extension.
3. Click **Save channel** (or Ctrl+S). Switching channels and closing the app also
   save pending edits. Saving edits stops that channel's current playback.
4. Leave **Shortcuts armed** checked and focus Roblox's piano, Notepad, or another
   key-receiving app. Press and release F6, then F7. Both sheets play at their
   independently configured tempos.
5. Release a channel's shortcut again to stop it, or press **Escape** to stop all.

**Play in 3 seconds** gives you time to focus the target app. A disabled channel
cannot start. Disarming shortcuts or closing the app stops all playback and
releases the emitted keys. Shortcuts are suspended while editing in keys-router;
playback also stops with a visible status if a note would be sent into the editor.

Shortcut examples: `F6`, `a`, `Ctrl+1`, `Ctrl+Shift+A`, `Alt+F8`, `Space`.
Letters in shortcut names are case-insensitive; use `Shift+A` for a shifted
shortcut. Escape is reserved. Trigger key-downs, auto-repeats and key-ups are
suppressed, and playback waits for the trigger and modifiers to be released.
Generated notes never trigger shortcuts, even when a note uses the trigger key.
Channels sharing one shortcut start with exactly the same monotonic timestamp.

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

Channels, including **each channel's BPM**, sheet, shortcut and enabled state,
are saved atomically in `%APPDATA%\keys-router\channels.json`. Playback itself is
never resumed automatically on launch. Use a different configuration with:

```powershell
python -m keys_router --config C:\path\to\channels.json
```

A malformed or unknown configuration produces a startup error and is preserved.
Fix that file or choose a new path with `--config` to start fresh. Deleting all
channels saves an empty list; it does not bring the examples back on restart.

## Development and checks

```powershell
python -m unittest discover -v
```

Tests cover permissive parsing, relative spacing, per-channel tempo persistence,
long-sheet alignment, independent scheduling, cancellation, modifier semantics,
shared-key ownership, hotkey suppression and the Tk editor workflow. The parser,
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
`[6p]s[6p]0etup`; stop one channel while the other continues, then press Escape.
The native loopback verifies Windows delivery; a Roblox session still needs this
target-specific check.

The implementation separates `sheet.py` (tokens), `timing.py` (spacing policy),
`scheduler.py` (absolute channel timelines), `hotkeys.py` (routing), `keyboard.py`
(shared output ownership), `windows.py` (native I/O), and `gui.py` (editor).
