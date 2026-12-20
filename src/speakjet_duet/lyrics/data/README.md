# Pronunciation data

`cmudict.dict` is the CMU US English Pronouncing Dictionary from
[`cmusphinx/cmudict`](https://github.com/cmusphinx/cmudict), pinned to SHA-256
`81917843c7f44ce2b094ac63873c2c7a4cf802040792c455ba3ca406891c3d22`.
Its original license is retained in `CMUDICT_LICENSE`.

The app converts ARPAbet pronunciations to the finite SpeakJet MSA allophone
set. The conversion and syllable boundaries are approximate: CMUdict supplies
phonemes and stress, not spelling-based syllable labels. Project pronunciation
overrides take precedence, followed by the app's curated entries, then CMUdict.
Unknown words still use the flagged spelling fallback. Auditioning remains
necessary for dialect differences and the physical chips' actual sound.
