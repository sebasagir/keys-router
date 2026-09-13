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
