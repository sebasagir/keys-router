# 88Keys mode — implementation and live trial

Status (2026-09-14): **implemented; live Roblox trial pending**. The original
planning filename is retained so earlier links still work. No piano models,
MIDI bridges, dependencies or live user configurations were changed.

## Mapping evidence and assumptions

The user supplied a full-keyboard screenshot at transpose 0: 61 ordinary notes
plus 27 underlined notes at the two ends. Its extended labels match the Ctrl
layout in the [PianoGlow QWERTY guide](https://steamcommunity.com/sharedfiles/filedetails/?id=3456441366).
The [AutoMidiPlayer author's 88-key release notes](https://github.com/Jed556/AutoMidiPlayer/releases/tag/v6.26.0)
also identify Ctrl as the Roblox extension mechanism and the two outer ranges.
These sources support the mapping choice, not a claim that we tested this
particular game's input handler or native autoplayer.

| Range at transpose 0 | Input, in ascending pitch order |
| --- | --- |
| A0–B1 (15 notes) | Ctrl + each of `1234567890qwert` |
| C2–C7 (61 notes) | Existing ordinary/Shift layout, unchanged |
| C#7–C8 (12 notes) | Ctrl + each of `yuiopasdfghj` |

The extended black notes also use **Ctrl only**, never Ctrl+Shift. The mapper
does not change the piano's transpose or infer notes outside this key map.

## Notation and timing

88Keys shares the PlayPianoSheets fixed-step clock: ordinary notes/chords take
`60 / BPM` seconds, and fast groups use `10 / BPM` seconds per note. Every `-`
adds one silent ordinary step. `--` means two of those steps; it has no separate
multiplier. Spaces, tabs and newlines add nothing. At 120 BPM, `a--b` starts b
1.5 seconds after a: one ordinary note step plus two extra silent steps.

The guide's colon/apostrophe convention is used for explicit Ctrl notes:

| Sheet | Output |
| --- | --- |
| `:1'` | Ctrl+1 (A0) |
| `:j'` | Ctrl+J (C8) |
| `:13'a` | Ctrl+1, Ctrl+3, then ordinary a, one step each |
| `[a:13'b]` | Ordinary a, Ctrl+1, Ctrl+3, ordinary b in one chord |
| `[:13]` or `:[13]` | Ctrl+1 and Ctrl+3; group end closes Ctrl scope |
| `{:yj'q}` | Ctrl+Y, Ctrl+J, ordinary q in sixth-step succession |

A colon starts Ctrl scope and an apostrophe ends it. Closing a chord/fast group
also ends it; the closing apostrophe may be omitted there or at sheet end.
**Whitespace never changes Ctrl scope**: `:1 3'a` and `:13'a` are identical.
Rests between standalone Ctrl notes preserve scope too. Put rests outside
chords/fast groups. Image underlining is not plaintext notation; an underscore
does not stand in for Ctrl.

Unsupported explicit Ctrl notes, nested groups, unclosed groups and stray
closing brackets are rejected before any requested channel starts. Other
unsupported unmodified symbols retain PlayPianoSheets' silent/filtering rules.
Current and PlayPianoSheets keep their existing behavior, including their
older permissive handling of malformed groups.

## Implementation boundaries

- `piano_modes.py`: one new mode, 27 explicit strokes, Ctrl scopes added to the
  shared timing compiler. Normal notes still use their existing character map.
- `timing.py` / `scheduler.py`: timelines accept characters or typed strokes;
  scheduling, holds, BPM scaling, mute/pause and cancellation are unchanged.
- `keyboard.py` / `windows.py`: typed strokes carry Ctrl into the same ownership
  and modifier-restoration mechanism. Foreground/editor protection still runs
  before mapping; injected notes do not invoke the router's own hotkeys.
- `gui.py` / profile persistence: the existing Mode dropdown, save/export,
  atomic changes, key release and queued-trigger invalidation are reused.
  Existing profiles are not automatically switched.

No MIDI import, audio rendering, visual keyboard, velocity/sustain inference,
automatic transposition, or Roblox source changes are part of this slice.

## Live check still needed

1. Save edits, close keys-router normally, and reopen `run.pyw` from this repo.
   Select **88Keys** in a disposable profile/channel; start at 120 BPM.
2. Enable the game's 88-key keyboard, transpose 0, shift lock off, and use a
   US/QWERTY keyboard with Caps Lock off. Focus the piano, not a chat/text field.
3. Try `:1' :t' 1m :y' :j'`: lowest note, top of low extension, both normal
   range boundaries, bottom of high extension, highest note.
4. Compare `ab`, `a b`, `a-b`, and `a--b`, then halve/double BPM. The latter two
   place b at 1 and 1.5 seconds at 120 BPM; whitespace changes nothing.
5. Compare separate `a :1' W` with `[a:1'W]`. Try two channels at different
   tempos, pause/mute, then Escape. Confirm no stuck notes or Ctrl modifiers.

Mixed Shift/Ctrl chords depend on how the target consumes keyboard events.
Windows packets set modifiers for each note-down and restore them immediately;
a game that polls only the final modifier state may interpret these differently.
If separate notes work but mixed chords fail, investigate input delivery rather
than changing rest timing. Automated tests use fake transports/API calls, not
live injected keyboard input.

**Focus caution:** explicit Ctrl notes can activate other applications' keyboard
shortcuts. Stop/pause before switching away from the piano. This app suppresses
output into its own editor but does not restrict every other foreground app.
