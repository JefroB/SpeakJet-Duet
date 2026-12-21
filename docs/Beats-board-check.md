# Check Beats on a SpeakJet Duet A0

[Open the check song](Beats-Check.sjduet) in the updated app. The song has three patterns at 120 BPM. Connect the board through Setup on the Pi, select hardware output, and verify which output is A and B. Use the same audio capture setup for each pass. Record board revision, app revision, Pi model, Speed and sample rate with each take.

## Measure the two chips

Select **Timing** in Beats, turn off the **Beats** loop and use the adjacent Play button. One pass lasts four seconds. The first half plays A, the second plays B. At Speed 114 the expected sequence is below. Repeat at 127 on both voices.

| Sound | A start (s) | B start (s) | Component bytes | Estimated ms at 114 | Estimated ms at 127 |
|---|---:|---:|---|---:|---:|
| P F | 0.0 | 2.0 | 198, 186 | 169 | 151.7 |
| Fast P F | 0.5 | 2.5 | 7, 198, 186 | 119.5 | 107.3 |
| Sonar Ping | 1.0 | 3.0 | 252 | 125 | 125 |
| Pistol Shot | 1.5 | 3.5 | 253 | 250 | 250 |

Measure each onset and decay relative to the start of that chip's first sound. Compare the two speeds. The estimates use [SpeakJet manual Tables D and E](https://coecsl.ece.illinois.edu/se423/spring06/crickets/files/speakjetusermanual.pdf#page=15) and a speech Speed ratio. Effect lengths are held constant pending measurement. A sixteenth lasts 125 ms here. Record any case where a measured duration changes which step fits.

## Check the overlap rule

Set both Speeds to 114, select **Overlap**, enable the pattern loop and listen for four passes. On step 2 A should play K at 125 ms. B should play K at 169 ms after P F. The final Pistol on A lasts into the next pass. A's first CH plays on the first pass and is skipped on subsequent passes. A's next K fits exactly. Stop and check that no new hits start after the current component ends.

## Check song roles and save

Select **Duet**. Audition a row on each chip while stopped. Use the main transport to hear both beat parts, then change A to Sing and replay. Swap the roles and replay. Check that each chip plays only its assigned part, and that neither vocal track loses notes. Save a copy, reopen it and compare the timing, names, roles and hit positions. Check Software Preview and exported stems separately.

These are expected results. Only a physical capture can establish chip timing and audible behavior.
