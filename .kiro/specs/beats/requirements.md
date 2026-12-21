# Beats for two SpeakJets

Plan for CodeFire #1000207 · [Design](design.md) · [Implementation tasks](tasks.md)

Each chip has one job for the whole song. Players build rhythms from spoken sounds and effects while keeping both vocal parts available for later edits. The current app has two singing tracks. Everything below describes planned behavior.

## 1. Give each voice a role

As a songwriter, I can lend either chip to Beats and recover my vocal part intact.

- **1.1** Older songs and new starter duets open as Sing / Sing. Either tab can change A or B independently. Both tabs show the same role after switching, undo, redo and reopening. All four combinations work.
- **1.2** Beatbox dims and labels that voice's piano-roll notes, prevents note edits and vocal preview, and leaves the other singer editable. Sing similarly locks that chip's beat rows. Neither lock hides the role switch. If both beatbox, the roll explains how to restore editing.
- **1.3** Switching roles preserves notes, lyric anchors, modifiers, controllers, presets, mix settings, sounds and hits. Playback, seek, live input and WAV export cannot send a parked part to its chip. A change cannot leave queued events from the old role playing over the new one.

## 2. Build a beatbox sound

As a performer, I can hear a short phrase on either idle chip and turn it into a row.

- **2.1** Offer B, T S, K, P F, CH, SH, B R, Pistol Shot and Sonar Ping with an empty grid. Browse Robot, Alarm, Beeps, Biological, Miscellaneous and phone tones. A project nickname survives reload without changing the effect code.
- **2.2** Accept ordered speech sounds and effects, with Fast, Slow, Stress or Relax on individual phonemes. Show the resolved components, count and estimated milliseconds. Unknown, incomplete or oversized input highlights the problem and sends no bytes or partial edit.
- **2.3** Audition A or B without altering roles, lyrics, notes or undo history. A busy target or disconnected board gives a visible reason. Add as row commits to the selected Beatbox chip. Cancel leaves the pattern intact.

## 3. Edit a repeating pattern

As a player, I can place a sound on the beat, see when it will run late and vary a copy.

- **3.1** One column allows one hit per chip. Click again to clear, or choose another row on that chip to replace in one undo step. The other chip's hit survives. A row can be muted, auditioned or assigned to another eligible chip without silent loss of hits.
- **3.2** Display step groups, chip, row name, current pattern, playhead and distinct edit focus. Create, select and duplicate independent patterns. Persist the active choice, lengths, speeds, rows and hits. Undo restores destructive edits.
- **3.3** Tails and overlap warnings follow estimated duration, tempo, modifiers, chip Speed, mute and loop wrap. Flag only the affected chip. Explain amber with a symbol and predicted delay. Exact end-to-start contact is on time.

## 4. Play and export

As a musician, I can jam on a pattern or hear it alongside the song.

- **4.1** Pattern Play runs only the selected pattern once or in a loop. Song Play repeats the active pattern against the existing transport, even with two beatboxers. Seek and loop restart maintain song phase without replaying previous attacks. Stop cancels future hits.
- **4.2** Hardware sends the intended bytes to the designated port. A busy chip cannot push the other chip off time or accumulate an unlimited queue. Show players which hits are delayed or cannot play.
- **4.3** Software preview and WAV mix and stems follow the same hits, timing, roles, mute and solo. Label approximated sounds. Confirm board behavior separately.

## Proposed defaults

Start at 16 sixteenths with a 32-step option, one active pattern per song and Speed per chip. Allow stopped builder auditions on either free chip even while its grid is locked. Stop transport before changing roles. The [design](design.md) proposes a limit on late hits. These are planning choices open to adjustment. Pattern chains, bar-by-bar role changes, swing and an accent editor are deferred.
