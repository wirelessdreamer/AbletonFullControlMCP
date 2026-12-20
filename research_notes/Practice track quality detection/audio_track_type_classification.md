# Audio-signal classification of worship practice tracks (full mix vs boosted mix vs stem vs click/guide vs live vs medley)

Scope: how to classify a practice track without trusting its filename, using a local Python stack (librosa, demucs htdemucs_6s, soundfile, numpy, torch, CUDA GPU on Windows). Research done December 2026. Items under "Inferences" are my engineering proposals built from the cited material. They are NOT published thresholds unless a citation says so. Calibrate them on the church's own tracks before relying on them.

## Q1. Using separated stem energies (htdemucs_6s) to detect a boosted instrument and estimate the boost in dB; typical per-stem proportions; Demucs reliability

### Takeaway
The best published reference is Ward et al. (2017). Across 62 pop/rock songs in DSD100 (the dataset MUSDB18 is built from), mean BS.1770 relative-to-mix loudness was about -8.1 LU for bass, -6.5 for drums, -5.0 for "other" and -3.6 for vocals. Separation-based estimates of these levels carried a systematic bias of about -1.5 LU and a per-source RMSE of about 1-1.7 LU, even with the best 2016-era separator. The church's boost convention is +6 dB for the target and -3 dB for the rest, so the target gains about +9 dB relative to the other stems. Normal song-to-song spread (SD 1.3-3.0 LU) and separation error are both well under that, so an absolute-ratio detector should usually work. It is weakest for the piano/keys and "other" stems, where htdemucs_6s is known to be poor.

### Cited Findings
- Ward et al. measured each source's loudness relative to the mix, b_i = L_i - L_mix, with ITU-R BS.1770 programme loudness (400 ms windows, K-weighting, absolute and relative gating). Measuring relative to the mix cancels any overall level offset. — [Ward et al. 2017, WIMP (CC BY 4.0)](https://hagenw.github.io/pubs/ward_et_al-2017-estimating_loudness_balance_of_music_mixtures_using_source_separation.pdf)
- For the 62 pop/rock songs in DSD100, mean relative-to-mix loudness was: bass -8.1 LU (SD 3.0), drums -6.5 LU (SD 2.5), other -5.0 LU (SD 1.9), vocals -3.6 LU (SD 1.3). — [Ward et al. 2017](https://hagenw.github.io/pubs/ward_et_al-2017-estimating_loudness_balance_of_music_mixtures_using_source_separation.pdf)
- Vocals vary least between songs. Bass is generally lowest in the mix but has "considerable inter-song variation and no obvious representative value" (a flat distribution). The vocal figure agrees with about -3 LU reported in earlier work (Pestana & Reiss 2014; De Man et al. ISMIR 2014; Wilson & Fazenda 2015). Metal songs cluster at lower vocal levels, so balance depends on genre. — [Ward et al. 2017](https://hagenw.github.io/pubs/ward_et_al-2017-estimating_loudness_balance_of_music_mixtures_using_source_separation.pdf)
- All 12 SiSEC-2016 separators underestimated relative-to-mix loudness. The proposed cause is cross-source interference lowering the BS.1770 relative gating threshold. The best system (NUG3) had a mean error of -1.46 LU and an average song RMSE of about 1.2 LU after bias correction. Cross-validated per-source RMSE was 1.7 LU for bass, 1.2 for drums, 1.1 for other and 0.9 for vocals. The worst single song still reached an RMSE of 2.9 LU, and quiet sources (especially bass) were not captured well. — [Ward et al. 2017](https://hagenw.github.io/pubs/ward_et_al-2017-estimating_loudness_balance_of_music_mixtures_using_source_separation.pdf)
- A loudness-matching listening test found vocals placed about 2 LU below the kick drum and piano about 8 LU below when judged equally loud (search-result summary; I did not open the primary text). — [repositorio.ucp.pt thesis](https://repositorio.ucp.pt/bitstreams/1c9322a9-804b-4997-a250-b83a271d47bb/download)
- de Clercq argues that vocal prominence is better measured against "mix minus vocal" than against the full mix, expressed in LU on a K-weighted LUFS scale. — [de Clercq, MTO 30.1 (2024)](https://mtosmt.org/issues/mto.24.30.1/mto.24.30.1.declercq.html)
- Whole-mixture loudness of the original musdb-hq ranges from -18.84 to -13.52 LUFS (median -16.02). The authors say these training mixtures are quieter than commercial music, which motivated the louder musdb-L/XL variants. — [Jeon et al., musdb-XL, arXiv 2208.14355](https://arxiv.org/pdf/2208.14355.pdf)
- Demucs README:
  - Hybrid Transformer Demucs reaches 9.00 dB SDR on the MUSDB HQ test set (HT Demucs fine-tuned: 9.0).
  - For htdemucs_6s, the piano source "is not working great at the moment". Quick testing showed "okay quality for guitar, but a lot of bleeding and artifacts for the piano source".
  - The code is MIT. The repo was archived on 2025-01-01 and is no longer maintained; bug fixes go to github.com/adefossez/demucs.
  - The README states no separate license for the weights.
  — [facebookresearch/demucs](https://github.com/facebookresearch/demucs)
- MVSep benchmark rows labelled "Demucs4HT (6 stems)" (I am inferring this is htdemucs_6s; the pages do not name it):
  - Piano SDR 2.23 dB, against 6.19 dB for the best MVSep ensemble. — [MVSep Piano](https://mvsep.com/algorithms/14)
  - Guitar SDR 5.22 dB (other 12.19) on MVSep's guitar validation set, against 7.18 dB for the best ensemble. — [MVSep Guitar](https://mvsep.com/algorithms/17?lang=en)
- MVSep describes the htdemucs_6s guitar/piano stems as "quality for them is still so-so" (search snippet). — [MVSep algorithms](https://www.mvsep.com/algorithms)

### Inferences
- **Recommended feature.** For each htdemucs_6s stem s, compute r_s = L_s - L_mix, where L is BS.1770 integrated loudness (e.g. `pyloudnorm`; ITU gating as in Ward et al.). Also compute a "stem vs mix-minus-stem" ratio (L_s - L_{mix minus s}), following de Clercq. On the 6-stem model, combine guitar + piano + other into one "other-like" group before comparing to Ward's 4-group norms, because those norms only exist for 4 groups.
- **Expected boost signature.** Under the church convention (target +6 dB, others -3 dB), the target's relative-to-mix level should rise by roughly +5 to +8 LU. The exact amount depends on how much of the mix the target already was, because the mix loudness itself moves. All other stems drop together.
- **Absolute-test thresholds (proposal).**
  - Bass: flag a boost if r_bass > about -3 LU. Normal mean is -8.1 and SD is 3.0, so -3 is about +1.7 SD; a +9 dB relative change moves a typical bass to about -1 LU.
  - Drums: flag if r_drums > about -2 LU.
  - Vocals: flag if r_vocals > about 0 LU.
  - Guitar, piano and other: absolute tests are unreliable (SDR 2-5 dB, heavy bleed). Use the pairwise method in Q2 instead.
- **Boost amount.** Estimate the boost for a stem as Δ = (r_s,candidate - r_s,reference). Use the full-mix candidate as reference if one exists, otherwise the Ward prior mean. Report it with a ±2 LU uncertainty band, based on Ward's per-source RMSE of 0.9-1.7 LU plus the worse htdemucs_6s guitar/piano quality.
- **Bias.** Separation bias is roughly common to all stems (Ward found the error is systematic per algorithm). Comparing r_s differences between stems, or between tracks (Q2), cancels most of it.
- **Worship caveat.** Worship mixes often have pads/synths and keys as continuous beds. Those land in htdemucs_6s "other" or "piano", so "other" may sit higher than the DSD100 pop/rock prior. Build a local prior from any known-good full mixes in the church library.

### Gaps
- I found no published per-stem loudness statistics for MUSDB18-HQ or MedleyDB, and none specific to worship/CCM. Ward's DSD100 numbers are the closest. They can be recomputed locally from MUSDB18-HQ stems using the `musdb` package.
- I found no published SDR for htdemucs_6s guitar or piano on a public benchmark. The MVSep numbers come from MVSep's private validation sets, and I am inferring the model identity.
- I did not verify a license for the Demucs pretrained weights (the README is silent).
- I found no study that quantifies how BS.1770 loudness estimates from htdemucs (as opposed to the 2016 separators) deviate from ground truth. Expect a smaller error than NUG3, but this is unverified.

## Q2. Comparing two candidate tracks of the same song (e.g. "Bass Mix" vs "Keys Mix") by stem-ratio differences

### Takeaway
No paper addresses this exact task. However, Ward et al.'s finding that separation error is mostly a systematic, per-algorithm offset, and that relative-to-mix measures cancel global level, supports differential comparison: same song, same separator, different balance. That should be much more robust than absolute ratios, especially for the weak guitar and piano stems.

### Cited Findings
- Separator errors were systematic (all negative mean error; SD across songs about 1.3 LU for the best system). Expressing levels relative to the mix "circumvents any error ... introduced by an overall level offset". — [Ward et al. 2017](https://hagenw.github.io/pubs/ward_et_al-2017-estimating_loudness_balance_of_music_mixtures_using_source_separation.pdf)
- htdemucs_6s guitar has moderate SDR (5.22 dB) and piano has poor SDR (2.23 dB) with bleed. Absolute levels for these stems therefore include leakage from other stems. — [MVSep Guitar](https://mvsep.com/algorithms/17?lang=en), [MVSep Piano](https://mvsep.com/algorithms/14), [Demucs README](https://github.com/facebookresearch/demucs)

### Inferences
- **Differential matrix.** For N candidate tracks of one song, separate each one, compute r_s for each, and form D[t, s] = r_s(t) - median_over_tracks(r_s).
  - A boosted mix shows one strongly positive entry (about +5 to +9 LU) and slightly negative entries for every other stem.
  - A true full mix has all |D| small, under about 2 LU (proposal), and sits at the median.
  - With 4+ rehearsal mixes plus one full mix, the full mix is the track whose stem vector is closest to the median and has no dominant stem.
- **Time alignment.** Cross-correlate the tracks (e.g. onset envelopes or chroma) and analyse only the overlapping region. Rehearsal mixes from the same session are usually sample-aligned, so the residual (track A - g·track B) after least-squares gain fitting is also informative: it should look like the boosted stem.
- **Stronger, separator-free test.** If two tracks are sample-aligned renders from the same multitrack, then A - B ≈ (g_A,i - g_B,i)·stem_i summed over i. Since the church convention changes only gains, a least-squares fit of the boosted mix against the full mix plus its separated stems can recover per-stem gain ratios directly. Separation leakage cancels partly because the same separation is used on both sides.
- **Keys vs EG ambiguity.** htdemucs_6s often routes electric guitar and keys/pads into "other". So "EG Mix" vs "Keys Mix" may differ mostly in "other" plus guitar or piano. Use the sign pattern across guitar, piano and other together rather than a single stem. Consider a second opinion from an instrument tagger (Q6) run on the difference signal.
- **Missing full mix.** If every candidate has exactly one dominant stem (a different one each time), conclude that "no balanced full mix exists". A synthetic reference can be estimated as the per-stem median of the candidates.

### Gaps
- I found no published method, dataset or threshold for pairwise mix-variant identification. The proposals above need validation on the church's own tracks.

## Q3. Stereo-field methods: hard-panned instruments, mono/single-stem tracks, missing instruments

### Takeaway
I found no authoritative sources in this session that give thresholds for stereo-field classification. The methods below are standard DSP, offered as inferences to calibrate locally.

### Cited Findings
- Demucs separates stereo input and outputs stereo stems (implied by MUSDB/DSD100 "four stereo sources" used in its evaluations). Per-stem L/R analysis is therefore possible. — [Ward et al. 2017, DSD100 description](https://hagenw.github.io/pubs/ward_et_al-2017-estimating_loudness_balance_of_music_mixtures_using_source_separation.pdf)
- Ward et al. note that separation "fails to capture the quietest elements", which matters when declaring a stem "absent" from separated energy alone. — [Ward et al. 2017](https://hagenw.github.io/pubs/ward_et_al-2017-estimating_loudness_balance_of_music_mixtures_using_source_separation.pdf)

### Inferences
- **Mono / dual-mono.** Compute the inter-channel correlation ρ = Σ(L·R)/sqrt(ΣL²·ΣR²) and the side/mid ratio S/M in dB (M = (L+R)/2, S = (L-R)/2).
  - ρ > 0.999 and S/M < -40 dB: effectively mono. Typical of a single bounced stem or a click/guide track.
  - Commercial stereo mixes usually show ρ of about 0.3-0.9 and S/M around -6 to -15 dB. These figures are unverified and need calibration.
- **One channel silent or polarity-inverted.** Check channel RMS imbalance (|L_dB - R_dB| > 20 dB means one-sided) and ρ < -0.5 (polarity problem).
- **Hard-panned instrument.** For each separated stem, compute a pan index p = (E_R - E_L)/(E_R + E_L), plus per-frequency-bin panning from STFT magnitude ratios (an Avendano-style panning index).
  - |p| > 0.8 on a stem: hard-panned.
  - Comparing p across candidate tracks shows whether a "mix" was made by panning, which some practice-track products do (instrument on one side, band on the other).
  - A track where most energy of one stem sits in one channel and the rest of the band in the other channel is an "L/R split" rehearsal track. This is common for in-ear click/cue rigs.
- **Missing instrument.** Flag a stem as absent if it stays below about -30 LU relative to the mix, or below -50 dBFS RMS, in more than 95% of frames (proposal). Because separators leak, a "present" stem should also show its own onset or harmonic activity, e.g. bass-stem chroma correlated with the mix's low-frequency chroma.
- **Single-stem track.** Mix energy is dominated by one separated stem (r_s > about -1 LU and all other stems < -15 LU), often combined with mono and low spectral flatness/bandwidth. Bass-only stems also have a spectral centroid well below about 500 Hz. That value is unverified and should be tuned locally.

### Gaps
- I found no published distributions of inter-channel correlation or S/M ratio for commercial pop/worship mixes. The panning-index literature (Avendano 2003; Barry et al. ADRess) was not retrieved in this session.

## Q4. Detecting metronome click tracks and spoken guide cues

### Takeaway
A click track is a strongly periodic train of short, broadband or narrow-band transients with near-silence between them. It can be found with an energy-onset detector plus inter-onset-interval (IOI) stability checks (as the open-source mtrack project does) and autocorrelation periodicity. Spoken cues ("Verse 1", "Chorus", count-ins) can be found with a speech/music segmenter (inaSpeechSegmenter, MIT) or a VAD (Silero VAD, MIT per README). The cue words can then be confirmed with Whisper transcription; Demucs's vocal stem helps isolate them.

### Cited Findings
- **mtrack click analysis** (Rust, open source), from its code:
  - Onsets come from short-time RMS energy with an adaptive noise floor: WINDOW_SIZE 512, HOP_SIZE 256, threshold = max(noise_floor × 3.0, 0.001), noise-floor EMA alpha 0.001, 30 ms lockout after each onset.
  - Accents (downbeats) are classified by zero-crossing rate in a 10 ms window, or by amplitude, split at the largest gap; the minority class is treated as accented.
  - The beat grid uses stable sections of at least 8 beats within ±4 BPM, snapping beats only when they are within 15 ms of the grid.
  - At least 4 onsets are required.
  — [mtrack click_analysis.rs](https://docs.rs/crate/mtrack/0.12.0/source/src/audio/click_analysis.rs)
- Periodicity of an event train can be tested by autocorrelation and comparing the normalized peak R(m)/R(0) with a threshold (patent description). — [US patent 9882927 "Periodicity detection"](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/9882927)
- **inaSpeechSegmenter** (ina-foss): MIT-licensed CNN segmenter.
  - The 'smn' engine splits audio into speech, music and noise. Speech over music is tagged as speech; singing is tagged as music.
  - It won the MIREX 2018 speech detection challenge.
  - It is TensorFlow-based and supports Python 3.7-3.12.
  — [ina-foss/inaSpeechSegmenter](https://github.com/ina-foss/inaSpeechSegmenter), [PyPI](https://pypi.org/project/inaSpeechSegmenter)
- **Silero VAD**: the README and the Praat-bundled license text say MIT. Some PyPI/GitHub badges show CC BY-NC 4.0, a conflict to resolve by checking the LICENSE in snakers4/silero-vad. — [Praat: Silero VAD MIT License](https://www.fon.hum.uva.nl/praat/manual/Silero_VAD_MIT_License.html), [PyPI silero-vad](https://pypi.org/project/silero-vad/)
- **Essentia "voice/instrumental" classifier.** Essentia ships a voice/instrumental model, but all MTG models are CC BY-NC-SA 4.0 (proprietary license on request). — [Essentia models](https://essentia.upf.edu/models.html)

### Inferences
- **Click detector** (proposal; calibrate locally):
  1. Compute an onset envelope on the full mix and on a high-passed (>1.5 kHz) version.
  2. Pick onsets and compute IOIs.
  3. Click-like if all of these hold: the IOI coefficient of variation is below about 2% over stable sections (human-played drums are typically looser, and tempo-mapped tracks change in steps); the median onset decay to -20 dB is under about 30 ms; and the energy between onsets is more than 30 dB below the onset peaks (a "click-only" track).
  4. For a click mixed into music, check whether a fixed periodic comb of narrow transients persists through quiet intro/outro sections and does not follow arrangement dynamics.
  5. Optional: matched filtering against a template from the first few isolated clicks, then measuring how consistent the template correlation stays.
- **Click inside a mix.** htdemucs_6s will usually route clicks into "drums" or "other". A "drums" stem whose spectral content is one or two narrow peaks (high spectral crest), stable and identical per hit, suggests a metronome rather than a kit.
- **Guide/cue detection.**
  1. Run inaSpeechSegmenter on the Demucs vocals stem (or on the mix).
  2. Short speech segments (0.5-2 s) that occur just before section boundaries (Q5), and not over sustained singing, are likely spoken cues.
  3. Confirm with Whisper on those segments only, using a vocabulary match on {"intro", "verse", "chorus", "bridge", "tag", "outro", "pre-chorus", "turnaround", "instrumental", "build", "breakdown", "vamp", "ending", "one, two, three, four"}.
  4. Restricting Whisper to VAD-detected speech segments reduces hallucination on music. This is a known Whisper failure mode but was not sourced in this session.
- **Count-ins.** Speech, or click onsets at a steady tempo, in the first 1-4 bars before music energy rises.
- **Worship-specific.** Multitrack services (e.g. Loop Community/Prime-style "Click" and "Guide" stems) usually deliver click and guide as separate mono stems. A dual-mono file with periodic narrow transients plus intermittent speech is very likely a "Click+Guide" stem. This product-practice claim is unverified.

### Gaps
- I found no published click-track detector with validated thresholds beyond mtrack's code constants (which are for onset detection on a known click file, not for classification).
- I could not confirm whether the AudioSet/YAMNet ontology has a "Metronome" class (the class-map fetch failed). Check yamnet_class_map.csv locally.
- I did not verify Whisper keyword-spotting accuracy on cue words over music.

## Q5. Live-crowd recordings vs studio; medleys/transitions; truncated tracks

### Takeaway
AudioSet-trained taggers detect crowd and applause directly:
- YAMNet (Apache 2.0) has Applause, Cheering and Crowd classes.
- PANNs Cnn14 (MIT code, mAP 0.431) gives clip-level tags, and Cnn14_DecisionLevelMax gives framewise sound event detection.

For medleys, use structural novelty (Foote checkerboard kernel, available in MSAF) together with key/tempo change-point detection. For truncation, compare duration to the arrangement and check for fade-outs or abrupt endings. Those methods are standard but I found no thresholds for them in this session.

### Cited Findings
- **YAMNet** outputs 521 AudioSet classes, including Clapping (index 58), Cheering (61), Applause (62) and Crowd (64). Several sources report Apache 2.0 for code and weights; AudioSet labels are CC BY 4.0. — [YAMNet README](https://github.com/tensorflow/models/blob/master/research/audioset/yamnet/README.md), [class map mirror](https://huggingface.co/camstack/camstack-models/blob/main/audioClassification/yamnet/tf/assets/yamnet_class_map.csv), [YAMNet tutorial](https://tensorflow.org/hub/tutorials/yamnet)
- **PANNs** (Kong et al.): trained on AudioSet (1.9 M clips, 527 classes).
  - The repo is MIT-licensed (LICENSE.MIT); no separate weights license is stated.
  - Cnn14 reaches mAP 0.431 at 32 kHz, and Cnn14_16k 0.438.
  - Cnn14_DecisionLevelMax (mAP 0.385) produces framewise sound event detection output.
  — [audioset_tagging_cnn](https://github.com/qiuqiangkong/audioset_tagging_cnn), [PANNs paper arXiv 1912.10211](https://arxiv.org/abs/1912.10211)
- **MSAF** provides boundary algorithms, including Foote's checkerboard-kernel novelty (`-bid foote`), using librosa features. Foote's method correlates a checkerboard kernel along the self-similarity matrix diagonal to find abrupt changes. — [urinieto/msaf](https://github.com/urinieto/msaf), [MSAF LBD ISMIR 2015](https://www.ismir2015.uma.es/LBD/LBD30.pdf)
- **Essentia** has no live-vs-studio classifier among its listed models (only partly verified: the model page was read up to about 100k characters). — [Essentia models](https://essentia.upf.edu/models.html)

### Inferences
- **Live detection** (proposal):
  1. Run PANNs Cnn14_DecisionLevelMax (or YAMNet) over 1 s frames.
  2. Live if the mean of max(Applause, Cheering, Crowd, Clapping) exceeds about 0.2 in the first or last 20 s, or if more than 10% of frames exceed 0.3.
  3. Secondary cues: long reverb tails (in-room crowd singing shows as YAMNet "Choir"/"Crowd" during choruses); a higher noise floor in gaps (no digital silence; spectral flatness in quiet sections); and speech segments between songs (worship-leader talk) from inaSpeechSegmenter.
  4. Studio rehearsal mixes typically start and end in digital silence or near it.
- **Medley/transition detection** (proposal):
  - Key: estimate key per window (e.g. 15 s windows, 5 s hop, Krumhansl-Schmuckler on chroma, or Ableton `song_analyze`). A sustained key change (≥2 windows) not explained by a final-chorus lift (+1 or +2 semitones near the end) suggests a medley.
  - Tempo: run `librosa.beat.beat_track` per window. A tempo change above about 5% persisting more than 20 s suggests a medley.
  - Structure: Foote novelty (MSAF) plus a lyric/chroma self-similarity check. A medley shows two blocks with low cross-similarity.
  - Duration: a duration far above the arrangement length (e.g. above 1.5 times the PCO/SongSelect arrangement) suggests a medley or a live extended version.
- **Truncation and fades** (proposal):
  - Compare duration with the expected arrangement length from the chart/PCO arrangement (this repo has PCO tools). Below about 0.8 times expected suggests shortened.
  - Abrupt ending: final 50 ms RMS above about -30 dBFS with no decay.
  - Fade-out: fit a line to the dB short-term loudness over the last 10-20 s. A steady negative slope of about -1.5 to -6 dB/s ending near silence means faded.
  - A fade-in or a start mid-phrase (high onset energy at t=0) suggests an excerpt.

### Gaps
- I found no published applause/crowd score thresholds for distinguishing live worship recordings from studio ones. The thresholds above are untested.
- I found no published medley-detection method. Change-point detection on key and tempo is a reasonable composite but unvalidated.
- I did not retrieve librosa or Essentia fade-detection documentation (Essentia has a FadeDetection algorithm, as I recall; not verified this session).

## Q6. Existing tools/papers for "mix balance" or "instrument prominence" estimation

### Takeaway
The most directly relevant published method is "estimating loudness balance using source separation" (Ward et al. 2017). That is exactly the htdemucs-stems-plus-BS.1770 approach, with quantified error. Instrument taggers (PANNs, YAMNet, Essentia mtg_jamendo_instrument / nsynth_instrument, MusiCNN, OpenL3 embeddings) indicate instrument presence or activity but not calibrated dB balance. Essentia models are CC BY-NC-SA 4.0, which matters if the tool is ever commercial.

### Cited Findings
- Ward et al.: separation-based loudness balance prediction reached about 1.2 LU average RMSE with the best separator, "with superior performance obtained on vocals". The tool can be used "to investigate the level-balancing trends of commercial rock and pop music". — [Ward et al. 2017](https://hagenw.github.io/pubs/ward_et_al-2017-estimating_loudness_balance_of_music_mixtures_using_source_separation.pdf)
- De Man, Leonard, King & Reiss (ISMIR 2014) analyse audio features of multitrack mixes using loudness relative to the mix (snippet; not read in full). — [ISMIR 2014 paper](https://archives.ismir.net/ismir2014/paper/000293.pdf)
- **Essentia** offers mtg_jamendo_instrument, music_loop_instrument_role, nsynth_instrument, nsynth_acoustic_electronic, voice/instrumental, voice gender, tonal/atonal and other classifiers. "All the models created by the MTG are licensed under CC BY-NC-SA 4.0", with a proprietary license on request. — [Essentia models](https://essentia.upf.edu/models.html)
- MTG-Jamendo includes 40 instrument tags (the source for mtg_jamendo_instrument). — [MTG-Jamendo dataset](https://mtg.github.io/mtg-jamendo-dataset)
- AudioSet-based taggers (PANNs: MIT code; YAMNet: Apache 2.0) include instrument classes such as guitar, piano, bass guitar and drum kit, and support framewise output (PANNs DecisionLevelMax). — [audioset_tagging_cnn](https://github.com/qiuqiangkong/audioset_tagging_cnn), [YAMNet README](https://github.com/tensorflow/models/blob/master/research/audioset/yamnet/README.md)

### Inferences
- **Primary engine.** Demucs stems plus BS.1770 relative-to-mix loudness (Ward's method) with pairwise differencing (Q2). All of it runs locally on CUDA, under an MIT code license.
- **Secondary check for weak stems (keys vs EG).** Run PANNs Cnn14 on (a) each candidate track and (b) the difference signal between two aligned candidates. Compare probabilities for Electric guitar, Acoustic guitar, Piano, Keyboard (musical), Synthesizer, Organ and Bass guitar. The difference signal should be dominated by the boosted instrument. Tag probabilities are not dB; use them only for rank/identity, not magnitude.
- **Acoustic vs electric guitar.** htdemucs_6s has a single "guitar" stem. To tell "AG Mix" from "EG Mix", use AudioSet "Acoustic guitar" vs "Electric guitar" tags on the separated guitar stem or on the difference signal. Essentia nsynth_acoustic_electronic is non-commercial.
- **Avoid MusiCNN/Essentia in the default path** if the project's license must stay permissive. Keep them as optional and research-only.
- **Proposed overall decision order** (all thresholds are proposals):
  1. Check silence, mono and channels (Q3). This flags click/guide and single-stem tracks early.
  2. Run click and speech detection (Q4).
  3. Run crowd/applause detection (Q5) to flag live recordings.
  4. Check novelty, key and tempo change points plus duration vs arrangement (Q5) to flag medley or truncation.
  5. Separate with htdemucs_6s, take relative-to-mix loudness per stem, and form a cross-candidate difference matrix (Q1/Q2) to label "full mix" vs "<instrument> boosted (+X ± 2 dB)".
  6. If no candidate has |D| < about 2 LU on every stem, report "no balanced full mix found".

### Gaps
- I found no off-the-shelf model or paper that classifies "rehearsal/boosted mix vs balanced mix" directly, and no GitHub project doing this exact classification.
- I did not obtain OpenL3 or MusiCNN license or accuracy details in this session.
- I did not obtain the AudioSet instrument class indices for PANNs (527-class ontology) or YAMNet (521). Read them from the class-map CSV shipped with each model.
