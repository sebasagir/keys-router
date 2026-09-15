# Piano modes

The dropdown beside **Channels** selects the sheet dialect for the active
profile. Switching saves pending channel edits and stops that profile's playback;
it does not change BPMs or other profiles. Mode selection persists in the config
and profile exports. Old files default to **Current**.

## Current

The original parser and timing remain unchanged: brackets make chords, adjacent
events are half a beat apart, and whitespace runs add a one-beat interval.
Other symbols are passed to the keyboard output layer.

## PlayPianoSheets

Research checked the site's public sheet player on **2026-09-12**, including
its [sheet guide](https://playpianosheets.com/sheets/shape-of-you-ed-sheeran),
[tokenizer](https://playpianosheets.com/_next/static/chunks/4346-db3069e5180ca9f3.js)
and [autoplayer](https://playpianosheets.com/_next/static/chunks/7248.37625132ec4888e3.js).
These versioned asset URLs may change. No downloaded site code is bundled here.

| Notation | Interpretation in this mode |
| --- | --- |
| `abc` or `a b c` | One ordinary interval per note; spaces do not affect timing. |
| `[ab]` | Simultaneous chord, consuming one interval. |
| `{abc}` | Rapid sequence, one sixth of an interval per valid note. |
| `-`, `--` | One or two extra silent intervals. |
| `|`, en/em dash | Normalize to `-`, `--` respectively. |
| `/* comment */`, line breaks, spaces, tabs | No playback or added time. |

An ordinary interval is **60 / BPM seconds**. The site's default interval is
300 ms, so **200 BPM** matches its normal speed. Its actual fast groups use fixed
50 ms steps. At the user's request, our fast steps instead use **10 / BPM
seconds**: 50 ms at 200 BPM, 25 ms at 400 BPM. Thus ×0.5 / ×2 scales all timing.
This is an intentional difference, not a claim of exact speed-setting parity.

The site's 61-key mapping filters unsupported symbols rather than pressing them.
An unknown standalone symbol still consumes an interval, as in that player;
unknown members of a chord/fast group are not emitted. Empty chords consume an
interval; empty fast groups do not. Unclosed groups fall back to single-symbol
processing rather than swallowing the rest of the sheet. Leading/trailing rests
are preserved, including sheets containing only rests.

This mode matches sheet interpretation, not the site's sample audio, sustain,
or transposition. The existing short keyboard holds and target piano still
determine articulation. No claim is made that format differences caused a
particular reported error without an example/error message.

## Visual Pianos trial (2026-09-14)

The target is **Visual Pianos in Roblox**, not VirtualPiano.net and not a new
on-screen keyboard in keys-router. The user provided its piano screenshot and
then the PlayPianoSheets guide: `[abc]` is a chord, `{abc}` a fast sequence,
`-`/`--` are pauses, and spaces are not pauses. These rules already match the
**PlayPianoSheets** option. No duplicate parser or new saved mode is needed for
this first trial; **Current** still uses the older whitespace-sensitive rule.

This establishes the intended sheet interpretation, **not** exact compatibility
with Visual Pianos' built-in `>auto` player. The game receives the resulting
keyboard notes; its sound, sustain, transposition and input handling still need
a live check. Its [official page](https://www.roblox.com/games/5593470048/Visual-Pianos)
advertises QWERTY, MIDI and `>auto`, but does not specify the parser's timing rules.

### Quick check in the game

1. Save any pending app edits. If the Mode dropdown is absent, close keys-router
   normally and reopen `run.pyw` from this repository. Do not force-kill it.
2. Select **PlayPianoSheets** beside Channels in the profile you want to test.
   Existing/legacy configurations intentionally default to **Current**. Switching
   the mode saves pending channel edits, stops playback, and leaves BPMs unchanged.
3. Use a disposable channel or an empty profile slot so no saved song is replaced.
   Pick a free channel shortcut, then start at **200 BPM**. Keep the in-game
   transpose at 0 and any in-game shift lock off for the comparison.
4. Try these separately. Offsets below are from the start of each test, at 200 BPM:

   | Sheet | Note onsets (seconds) |
   | --- | --- |
   | `ab` or `a b` | A at 0; B at 0.3 |
   | `a-b` | A at 0; B at 0.6 |
   | `a--b` | A at 0; B at 0.9 |
   | `[ab]` | A and B together at 0 |
   | `{abc}` | A at 0; B at 0.05; C at 0.10 |

5. Try `[aW]` to compare mixed unshifted/shifted notes. If separate notes work
   but the chord does not, capture that as an input-delivery problem rather
   than adjusting the rest parser.
6. Try ×0.5 and ×2: every note interval and pause should scale, including fast
   groups. Escape must stop playback without stuck notes. With two channels,
   pausing/muting one must leave the other at its own tempo.

The table's event offsets and BPM scaling have regression tests. The agent has
not played this test into Roblox. Do not call native Visual Pianos compatibility
verified until that live check passes.

## 88Keys (2026-09-14)

Implemented after the user supplied the full-range key-map screenshot. This
option extends the PlayPianoSheets timeline with Ctrl notes, using the same
dropdown and per-profile persistence. It does not add a new renderer or MIDI
bridge. Ordinary notes still use the 61-key layout; whitespace contributes no
timing, `-` adds one silent interval, and `--` is two consecutive intervals.

See [88Keys mapping, notation and live checks](88keys-mode-plan.md). The mapping,
timelines and simulated keyboard delivery have tests; live Roblox playback
has not been verified.
