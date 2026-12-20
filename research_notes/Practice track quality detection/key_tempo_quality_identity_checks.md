# Verifying worship practice tracks: key, tempo, audio quality, identity

Scope: checks a local Python pipeline (librosa, numpy, soundfile, torch, plus pip packages) can run to confirm that a practice track tagged e.g. "- C" or "- Bbm" matches (a) the service key on the Planning Center plan item, (b) the arrangement's BPM and meter, and (c) the original recording, and that the file is technically sound. Research done 2026-12-10. Sources range from 2011 to 2026; dates are noted where they matter. Claims I could not confirm from a primary source are marked **[unverified]**.

## Key verification (blind detection vs. hypothesis testing / transposition-offset estimation)

### Takeaway
Blind key detection is still only about 68-80% exactly correct on pop/rock, even for the best published CNNs, and most errors are the fifth, relative and parallel confusions this project has already seen. The reliable check is to **verify, not detect**. Take the original key from the chart (SongSelect/PCO). Estimate the semitone transposition between the practice track and the original recording by cross-correlating their chroma over all 12 rotations (OTI). Then confirm that `(service_key - original_key) mod 12` equals the measured offset. This turns a 24-class problem prone to fifth and relative errors into a 12-way offset test on the same music, which is far easier. That last point is my inference; I found no published accuracy figure for it.

### Cited Findings
- MIREX key scoring gives partial credit: 1.0 for the exact key, 0.5 for a fifth in the same mode, 0.3 for relative major/minor, 0.2 for parallel major/minor, 0 otherwise. Weighted score = r_c + 0.5·r_f + 0.3·r_r + 0.2·r_p. This scheme exists because the error types are common and say more than raw accuracy does. — [Korzeniowski & Widmer 2017, End-to-End Musical Key Estimation Using a CNN](https://arxiv.org/pdf/1706.02921)
- Korzeniowski & Widmer, ISMIR 2018 ("Genre-agnostic key classification with CNNs", AllConv model). Results in percent (weighted / correct / fifth / relative / parallel / other) — [ar5iv 1808.05340](https://ar5iv.arxiv.org/html/1808.05340):
  - **McGill Billboard (pop):** AllConv 85.1 / 79.9 / 5.6 / 4.2 / 6.2 / 4.2. The earlier CNN (CK2) scores 83.9 / 77.1 / 9.0 / 4.9 / 4.2 / 4.9.
  - **Isophonics (Beatles etc.):** AllConv 82.5 / 76.3 / 7.6 / 5.4 / 3.7 / 7.1. Baseline BD1 scores 75.1 / 66.0 / **13.6 fifth** / 5.1 / 3.9 / 9.2.
  - **Rock corpus:** AllConv 74.3 / 69.3 / 6.5 / 1.7 / 6.0 / **16.5 other**.
  - **Robbie Williams (pop):** AllConv 81.2 / 72.4 / 10.8 / 10.3 / 1.3 / 5.2.
  - **GiantSteps (EDM):** AllConv 74.6 / 67.9 / 7.0 / 8.1 / 4.1 / 12.9.
  - **KeyFinder set:** AllConv 76.1 / 70.0. The template baseline **bgate (Faraldo et al., the Essentia default profile)** scores 72.4 / 65.0 / 8.6 fifth / 6.5 / 5.4 / 14.4.
- Essentia's `Key`/`KeyExtractor` profiles: the docs say the Krumhansl profiles "should work generally fine for pop music". Temperley's do best on classical, especially in minor. 'edma' profiles were extracted automatically from an EDM corpus and "normally perform better" than Shaath's. 'bgate' is the default (braw with the four least relevant elements zeroed). The docs give no pop benchmark. — [Essentia std_Key reference](https://essentia.upf.edu/reference/std_Key.html); [Essentia KeyExtractor](https://essentia.upf.edu/reference/std_KeyExtractor.html)
- A 2026 arXiv paper says bgate beat the Krumhansl-Kessler profile on broad tonal repertoire, citing Faraldo et al. 2016. That is a secondary citation I did not verify. — [arXiv 2605.06685](https://arxiv.org/pdf/2605.06685)
- OTI (Optimal Transposition Index; Serrà, Gómez & Herrera 2008, "Transposing chroma representations to a common key") is the standard key-invariance step in cover-song ID. Essentia ships it in its cover-song tutorial pipeline. — [Essentia cover-song tutorial](https://essentia.upf.edu/tutorial_similarity_cover.html); [Serrà et al., UPF repository](https://repositori.upf.edu/items/8da678c4-09d5-4a27-9a7e-ae0ba276545a)
- A pitch shift appears as a **circular shift along the chroma axis**, and octave shifts leave chroma unchanged. That is why a 12-rotation search recovers transposition. — [Local fingerprinting for audio copy detection, arXiv 1304.0793](https://arxiv.org/pdf/1304.0793)
- Newer self-supervised key models exist (S-KEY, 2025), but I did not retrieve their numbers. — [S-KEY, arXiv 2501.12907](https://web3.arxiv.org/pdf/2501.12907)

### Inferences
- **Recommended check (implementable):**
  1. Load both files mono at 22,050 Hz. Optionally run HPSS and keep the harmonic part (`librosa.effects.hpss`) to cut drum leakage into chroma.
  2. Compute `librosa.feature.chroma_cqt` (or `chroma_cens`), L1-normalize each frame, and take the time-average 12-vector for each file: `p` (practice), `o` (original).
  3. For k = 0..11, take `score[k] = corr(p, np.roll(o, k))`. The best k is the measured transposition in semitones, mod 12.
  4. Confidence margin = `score[best] - score[second]`. Also check whether the runner-up is k±5 or k±7 (a fifth-related ghost).
  5. Expected k = `(pc(service_key_tonic) - pc(original_key_tonic)) mod 12`. Fail if measured ≠ expected and the margin is clear. Mark "uncertain" if the runner-up equals the expected value and the margin is small. Calibrate the margin threshold on 20-30 known-good pairs; I found no published threshold.
- A stronger variant uses frame-level chroma with DTW: run DTW for each of the 12 rotations and take the rotation with the lowest alignment cost. This resists arrangement differences (e.g. an extra bridge) better than the global average, and it is the same machinery as identity/structure matching (section 4).
- **Relative major/minor cannot be resolved by the offset test, and it doesn't need to be.** "Bbm" vs "Db" share a pitch-class set. Mode should come from the chart or tag, not the audio. This agrees with the project memory that chart metadata beats audio histograms.
- **Fifth-related false keys mostly disappear.** Both chroma vectors come from the same song, so harmonic leakage is the same in both and cancels in the correlation. A ±5/±7 runner-up then points to a real difference, such as a capo/re-voiced arrangement or a medley. **[unverified]** I found no study that measured offset-estimation accuracy on its own; Serrà's system-level 73.5% figure is for cover ID, not OTI.
- **No reference recording?** Fall back to template matching against only the claimed key: compare the KS/bgate correlation of the claimed key with the best alternative. Treat a fifth, relative or parallel winner as "inconclusive", not "fail". The CNN error tables above show these classes account for roughly 15-20% of pop outputs.
- **Tuning offset:** a practice track rendered at a non-A440 reference, or slightly sped up, will smear chroma. Estimate it first with `librosa.estimate_tuning` and pass `tuning=` into chroma_cqt. Flag deviations above about ±30 cents as a likely speed or varispeed change rather than a key transposition **[threshold is my suggestion, unverified]**.

### Gaps
- I could not retrieve current MIREX Audio Key Detection leaderboards (the 2012-2021 NEMA pages returned only navigation). I also found no 2025-2026 head-to-head of Essentia profiles vs madmom CNN vs S-KEY on pop/worship material.
- I found no published accuracy figure for OTI or chroma cross-correlation as a stand-alone transposition estimator, so it needs local calibration.
- I did not confirm that madmom's `CNNKeyRecognitionProcessor` is the Korzeniowski 2017 model, nor its current Windows/Python 3.11+ install status. The beat_this README says madmom's PyPI release is "limited to older Python and numpy versions", which suggests installing from GitHub. — [beat_this README](https://raw.githubusercontent.com/CPJKU/beat_this/main/README.md)

## Tempo and meter verification

### Takeaway
Use **beat_this** (CPJKU, ISMIR 2024, MIT license, pure PyTorch, so it runs on the existing CUDA torch) to get beats and downbeats. Derive BPM from the median inter-beat interval, and derive meter from beats per downbeat. Compare with the arrangement BPM, allowing for octave (×2, ×½) and 3:2 (6/8 vs 3/4) ambiguity: flag those as "metrical-level mismatch" rather than "wrong tempo". Pop/rock beat F1 is around 94-96%, but octave/metrical-level errors still occur on about 8% of hard tracks.

### Cited Findings
- beat_this results (8-fold CV beat F1 / downbeat F1): RWC Pop 96.1 / 93.7, Beatles 94.5 / 88.8, Harmonix 95.8 / 90.7, Ballroom 97.5 / 95.3. Hard sets: SMC 62.7, RWC Classical 77.1 / 66.3. — [Foscarin et al., "Beat this!", arXiv 2407.21658](https://arxiv.org/html/2407.21658v1)
- On the held-out GTZAN set, beat_this without DBN scores beat F1 89.1, CMLt 79.8, AMLt 89.8, downbeat F1 78.3. With DBN: 88.1 / 80.5 / 91.1 / 77.4. AMLt "also accepts different metrical levels such as half or double time, and offbeats". The gap between CMLt and AMLt (about 10 points) is a rough measure of how often the metrical level or phase is off. — [arXiv 2407.21658](https://arxiv.org/html/2407.21658v1)
- The DBN postprocessor "cannot easily switch to another metrical level", and its default beats-per-measure is limited to 3 or 4. The authors avoided tempo multi-task training because it assumes an almost constant tempo. — [arXiv 2407.21658](https://arxiv.org/html/2407.21658v1)
- A 2026 failure analysis of SOTA beat tracking on SMC found octave errors (right phase, wrong metrical level) on 17 tracks (8%), continuity errors on 38 (18%) and total failure on 11 (5%). In one case beat_this fired at double tempo with an offset phase. Failures trace to the activation function, not the postprocessing. — [The SMC Blind Spot, arXiv 2605.12287](https://arxiv.org/html/2605.12287)
- beat_this API: `File2Beats(checkpoint_path='final0', device='cuda', dbn=False)(path)` returns `(beats, downbeats)` in seconds. The CLI is `beat_this file -o out.beats`, with `--gpu`, `--float16` and `--dbn` (the DBN needs madmom from GitHub). Dependencies: torch≥2.0, soxr, einops, rotary-embedding-torch, tqdm. Non-WAV input needs ffmpeg. Main checkpoints are about 78 MB; "small" ones are about 8 MB. Code and weights are MIT, but users must judge the training-data licences themselves. — [beat_this README](https://raw.githubusercontent.com/CPJKU/beat_this/main/README.md)

### Inferences
- **Recommended check:**
  1. Compute `ibi = np.diff(beats)` and `bpm_est = 60/np.median(ibi)`.
  2. Measure tempo stability as the coefficient of variation of the IBI (a click-tracked worship track should be under about 2%; live-feel tracks run higher) **[threshold suggested, unverified]**.
  3. Compute `ratio = bpm_est / bpm_stated`. PASS if |ratio − 1| ≤ 2%. METRICAL if the ratio is within 4% of 2, ½, 3/2 or 2/3. FAIL otherwise.
  4. A uniform ratio of ~1.03-1.06 with **matching** key suggests a time-stretched track. A ratio ≠ 1 with a key shift of the same proportion (12·log2(ratio) semitones) suggests a varispeed/resampled track rather than an independent transpose.
- The ±2% pass band is my suggestion. Practice tracks are usually made from a DAW at a fixed tempo, so real deviations are either ~0 or deliberate. MIREX tempo evaluation reportedly uses an ±8% window **[unverified; source not retrieved]**, which is too loose here.
- **Meter:** take the mode of the beat count between consecutive downbeats (3 → 3/4 or 6/8 felt in two, 4 → 4/4). PCO typically writes "6/8 at 60" or "6/8 at 120" for the same song, so normalize the stated value: when the meter is 6/8 or 12/8, accept bpm_stated, ×2 or ×3, as well as ÷2 and ÷3. beat_this has no explicit compound-meter model; its DBN variant assumes 3 or 4 beats per bar.
- Cross-check with `librosa.beat.beat_track`/`librosa.feature.tempo` only as a tiebreaker. I found no recent accuracy figures for librosa's tracker in this pass.

### Gaps
- I found no published 6/8-vs-3/4 disambiguation accuracy for any tracker, and no tempo-only (BPM) accuracy figures for beat_this (the paper evaluates beat/downbeat F1, not tempo).
- MIREX tempo tolerance (±8%) and the beat F-measure window (±70 ms) are from memory, not retrieved.

## Audio quality: lossy/transcode detection, pitch-shift/time-stretch artifacts, clipping/limiting, truncation/silence, loudness

### Takeaway
The cheapest high-value checks are:
- **spectral cutoff frequency**, which identifies low-bitrate or transcoded MP3s (LAME's default lowpass is 17 kHz at 128 kbps and 18.6 kHz at 192 kbps);
- **integrated loudness and an oversampled true-peak estimate** (pyloudnorm, plus 4× oversampling for true peak);
- **runs of samples at full scale** (clipping);
- **leading/trailing silence and duration vs. the original** (truncation).

No standard, validated metric exists for detecting pitch-shift or time-stretch artifacts. Forensic work uses learned detectors on STFT phase, so the practical route is indirect: compare tuning, tempo ratio and duration against the reference.

### Cited Findings
- **LAME lowpass table:** `optimum_bandwidth()` in `libmp3lame/lame.c` holds a 17-entry `freq_map[]` running from 8 kbps→2000 Hz to 320 kbps→20500 Hz. It includes 128→17000, 160→17500, 192→18600, 224→19400 and 320→20500 Hz. The source calls the bitrates "only indicative". For VBR, the default lowpass is interpolated from an 11-value table starting at 19,500 Hz (V0) and falling to 3,950 Hz. Mono CBR/ABR multiplies the lowpass by 1.5. The result is capped at 20,500 Hz and at Nyquist. — [LAME lame.c (AOSP mirror)](https://android.googlesource.com/platform/external/lame/+/a65d37f85fa906853f11aa2463ea086d4fec1f30/libmp3lame/lame.c); [LAME lame.c (Launchpad mirror)](https://bazaar.launchpad.net/~x3lectric/xbmc/svn-trunk/revision/22289/lib/liblame/libmp3lame/lame.c)
- LAME documentation says the default lowpass "depends on the target bitrate/quality". — [LAME detailed.html (Debian)](https://sources.debian.org/src/lame/3.100-2/doc/html/detailed.html/)
- A Hydrogenaudio user reports that newer LAME's psychoacoustic processing can remove content above 16 kHz even when the lowpass is higher (anecdotal). — [Hydrogenaudio](https://hydrogenaud.io/index.php?msg=874380)
- So the common belief "128 kbps = 16 kHz cutoff" does **not** match LAME's table (17 kHz). 16 kHz is typical of older or other encoders **[unverified]**. One forum poster argues there is no theoretical link between bitrate and cutoff, so cutoff is a hint, not proof of bitrate. — [Hydrogenaudio topic 71398](https://hydrogenaudio.org/index.php/topic,71398.0.html)
- D'Alessandro & Shi (2009), "MP3 bit rate quality detection through frequency spectrum analysis", is the academic reference for cutoff-based bitrate detection. Only the metadata was retrieved. — [NJIT Digital Commons](https://digitalcommons.njit.edu/fac_pubs/11841)
- **Phase-vocoder artifacts:** standard phase vocoders produce "phasiness" and "transient smearing". Artifacts get worse as the pitch-scale factor grows. Large FFTs give smoother spectra but audible phase smearing. — [Phase vocoder on nonstationary Gabor frames, arXiv 1612.05156](https://arxiv.org/pdf/1612.05156); [Wikipedia: Audio time stretching and pitch scaling](https://en.wikipedia.org/wiki/Audio_time_stretching_and_pitch_scaling)
- Harmonic-bandwidth-extension style processing degrades transients because "vertical phase coherence across subbands is not preserved". — [US patent 9230557](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/9230557)
- Forensic time-scaling detection (a Politecnico di Milano thesis) uses a CNN on log-mel spectrogram plus STFT phase, because time-scaling disturbs inter-frame phase relationships. I found no off-the-shelf model. — [Pilia, Time Scaling Detection (PoliMi thesis)](https://www.politesi.polimi.it/retrieve/8b96f271-93e4-46e2-8138-5854afbdc2ee/Time_Scaling_Detection_Michele_pilia.pdf)
- **Loudness:** pyloudnorm implements ITU-R BS.1770-4. Its `Meter(rate).integrated_loudness(data)` covers integrated loudness and loudness range, and it includes peak and loudness normalization. Its documented feature list has no true-peak meter: an early release listed "Add true peak measurement" as a to-do, and I could not confirm current status. — [pyloudnorm GitHub](https://www.github.com/csteinmetz1/pyloudnorm); [pyloudnorm 0.0.1 on PyPI](https://pypi.org/project/pyloudnorm/0.0.1)
- BS.1770-5 (11/2023) defines both programme loudness and true-peak level. The usual implementation oversamples about 4× before taking the absolute maximum. — [ITU-R BS.1770-5](https://www.itu.int/dms_pubrec/itu-r/rec/bs/R-REC-BS.1770-5-202311-I!!MSW-E.docx); [EBU Tech 3341](https://tech.ebu.ch/docs/tech/tech3341.pdf); [EBU R128 v4](https://tech.ebu.ch/docs/r/r128v4_0.pdf)

### Inferences (implementable recipes; thresholds are suggestions to calibrate)
- **Cutoff detector:**
  1. Compute a long-term average power spectrum (Welch, nfft 8192) in dB.
  2. Take the reference level as the median over 10-14 kHz.
  3. The cutoff is the lowest frequency above 12 kHz beyond which the next 500 Hz stays more than 30-40 dB below the reference.
  4. Map it to a nominal LAME class with the table above: ≤16.5 kHz → "≤128 kbps or non-LAME low quality"; ~17 kHz → 128 kbps; ~17.5 → 160; ~18.6 → 192; ~19.4-19.5 → 224/V0; ≥20 kHz → 256-320 or lossless.
  5. A **WAV/FLAC with a hard cutoff** is a transcode (lossy → lossless container). That is the main thing "Lossless Audio Checker"/Spek-style tools look for **[tool behaviour unverified; not retrieved]**.
  6. Also flag a sharp "shelf" or holes above 16 kHz (sfb21 artifacts) as lossy origin.
- Material sourced from YouTube (this user's library, per project memory) arrives as AAC/Opus, not LAME MP3. Its cutoff will not follow the LAME table, so record "lossy origin" rather than a bitrate.
- **Duplicate at a different bitrate:** same duration within about 50 ms, Chromaprint bit-error rate near 0 (section 4), and different cutoffs. Keep the one with the higher cutoff or the lossless one.
- **Clipping:**
  - Count runs of ≥3 consecutive samples with |x| ≥ 0.999 FS (or within 1 LSB of the file's maximum, which catches clipping that was normalized down afterwards).
  - Report clipped-sample ratio; > 1e-4 is noticeable **[suggestion]**.
  - Flag true-peak (4× oversampled via `scipy.signal.resample_poly`) above −1 dBTP.
- **Heavy limiting:** crest factor (peak/RMS in dB) under about 8 dB, or PLR (true peak − integrated loudness) under about 8 dB, suggests heavy limiting **[suggestion]**. Also report the loudness-range figure.
- **Loudness consistency:** report integrated LUFS per track. Worship practice tracks in one set should fall within about ±2 LU of each other so musicians don't chase volume **[suggestion]**.
- **Truncation and silence padding:**
  - Leading and trailing silence: frames below −60 dBFS RMS. Flag > 2 s.
  - Abrupt ending: last 100 ms RMS more than −30 dBFS with no fade.
  - Duration mismatch vs. the original after tempo-ratio correction: anything over ~5% means sections are missing or added (confirm with DTW in section 4).
- **Pitch-shift/time-stretch artifacts (indirect):**
  - non-zero tuning offset from `librosa.estimate_tuning`;
  - tempo ratio ≠ 1 vs. the original;
  - transposition ≠ 0 combined with high-band loss;
  - onset sharpness (median spectral-flux peak width, or attack time of detected onsets) noticeably worse than in the original.

  Compare all of these **relative to the original**, not in absolute terms. There is no validated absolute threshold.

### Gaps
- I found no published, validated "phasiness" or "transient smearing" metric and no pretrained open detector for pitch-shift or time-stretch.
- I did not retrieve the "Lossless Audio Checker" method paper or Spek documentation, or cutoff tables for FhG, iTunes AAC or YouTube Opus.
- pyloudnorm's current true-peak support is unconfirmed (latest release notes not retrieved).

## Identity, version and duplicate matching (Chromaprint vs. cover-song ID; DTW for arrangement and edit detection)

### Takeaway
**Chromaprint/AcoustID suits exact-recording and duplicate checks** (same mix at different bitrates), but it is **not transposition- or tempo-invariant**: even small speed changes break matches. To confirm that a transposed or re-tempoed practice track is "the same song/arrangement", use key-invariant chroma methods:
- OTI-rotated chroma with DTW or Qmax for alignment and structure diffs;
- optionally a learned cover-ID embedding (CoverHunter, ByteCover2) for a single similarity score.

DTW alignment on chroma also exposes missing sections (edits), added sections and medleys.

### Cited Findings
- **Chromaprint algorithm (Lalinský, 2011):**
  - Audio is resampled to 11,025 Hz with 4096-sample frames (0.371 s) and 2/3 overlap. The spectrum is folded to 12 chroma bins (octave-invariant).
  - A 16×12 window slides over the chroma image. 16 learned Haar-like filters, each quantized to 2 bits (Gray code), give one 32-bit integer per step.
  - Fingerprints are compared by bit error rate.
  - The representation is "pretty robust" to lossy codecs: FLAC vs. a 32 kbps MP3 showed few differences.
  - The post does not address pitch or tempo changes.
  — [How does Chromaprint work? (2011)](https://oxygene.sk/2011/01/how-does-chromaprint-work/)
- Chromaprint "is designed to identify near-identical audio". — [Chromaprint README](https://github.com/acoustid/chromaprint/blob/master/README.md)
- An AcoustID user reports that fingerprints fail to match when playback speed is off "by just a small factor" (vinyl digitizations), and match again once speed is corrected. — [pg_acoustid issue #8](https://github.com/acoustid/pg_acoustid/issues/8)
- Fingerprinting systems generally "are not designed to handle queries with modified time-scale or pitch". Purpose-built systems tolerate about ±4-10% (Philips-style ±6%, Panako −6% to +6% pitch). — [ISMIR 2014 paper](https://archives.ismir.net/ismir2014/paper/000122.pdf); [arXiv 1304.0793](https://arxiv.org/pdf/1304.0793); [Panako README](https://github.com/mediainbox/Panako/blob/master/README.textile)
- **Classical cover-song ID benchmark (Da-TACOS, Yesiler et al., ISMIR 2019; 15,000-song benchmark subset; acoss framework, which uses shared OTI and Qmax implementations).** MAP figures, with H = HPCP and C = CREMA chord features:
  - Qmax: H 0.333 / C 0.365
  - Dmax: H 0.292 / C 0.322
  - LateFusion: H 0.410 / C 0.454
  - EarlyFusion (Tralie): H 0.426 / C 0.416
  - FTM2D: H 0.126 / C 0.275
  - SiMPle: H 0.165 / C 0.332
  - SSM (MFCC): 0.096

  CREMA generally beat HPCP. — [Yesiler et al. 2019, Da-TACOS (Zenodo PDF), Table 2](https://zenodo.org/records/3527810/files/ismir2019_paper_000038.pdf); [acoss on GitHub](https://www.github.com/furkanyesiler/acoss); [Da-TACOS](https://github.com/MTG/da-tacos)
- **Learned cover-ID:**
  - CoverHunter (2023; Conformer, open PyTorch code) reports Da-TACOS mAP 0.845 (128-d) and 0.865 (256-d), against ByteCover2 at 0.791 (1536-d) and 0.718 (128-d). On SHS100K-test: CoverHunter-256 0.875, ByteCover2-1536 0.864.
  - The original ByteCover reports 0.714 on Da-TACOS.
  - A 2026 benchmark (Discogs-VI/SHS100K) reportedly finds CoverHunter far below ByteCover2 in its setting, so rankings are protocol-dependent. That claim is secondary and unverified.

  — [CoverHunter, arXiv 2306.09025](https://arxiv.org/pdf/2306.09025); [CoverHunter code](https://github.com/liu-feng-deeplearning/coverhunter); [ByteCover, arXiv 2010.14022](https://arxiv.org/pdf/2010.14022); [Unified Music Identification, arXiv 2608.19919](https://arxiv.org/pdf/2608.19919)
- In Serrà's 2009 system, OTI plus local alignment identified 2,426 of 3,300 covers (73.5%). — [Essentia cover-song tutorial](https://essentia.upf.edu/tutorial_similarity_cover.html); [Serrà et al.](https://repositori.upf.edu/items/8da678c4-09d5-4a27-9a7e-ae0ba276545a)

### Inferences
- **Why Chromaprint breaks on transposition** (reasoning from the algorithm, not tested): transposition circularly shifts the chroma image, but the learned filters are not rotation-invariant, so the 32-bit codes change. Tempo change alters frame-to-music alignment. Neither is compensated.
  - Possible workaround: undo the measured transposition and tempo ratio (from sections 1-2) with a high-quality resample or stretch before fingerprinting **[untested]**.
  - Alternative: compute a raw Chromaprint-like chroma yourself and rotate it by the OTI before comparing.
- **Duplicate detection** (same mix, different bitrate or container):
  1. Run `fpcalc -raw -length 0 file` (the Chromaprint CLI ships Windows binaries; `pyacoustid` wraps it, and AcoustID lookups need no account for fingerprinting).
  2. Compare the two 32-bit sequences: XOR, popcount, then mean bit error over the best integer offset in ±N frames.
  3. BER below ~0.10-0.15 means the same recording; ~0.5 means unrelated **[thresholds are common folk values, unverified; calibrate]**.
  4. No network call is needed for local file-vs-file comparison.
- **Arrangement, edit and medley detection (implementable):**
  1. Rotate the original's chroma by the measured OTI. Beat-synchronize both chromagrams with beat_this beats, which removes tempo differences.
  2. Run subsequence DTW (`librosa.sequence.dtw(..., subseq=True)`) or Qmax/cross-recurrence (`librosa.segment.cross_similarity` + `librosa.sequence.rqa`).
  3. Read the result:
     - long horizontal or vertical runs in the warping path mean a section was added or deleted;
     - a path that covers only part of the original means a shortened edit;
     - a practice track whose second half aligns to nothing in the original (or aligns to a different reference) means a medley.

     Map the gaps onto the project's existing section detection and PCO arrangement sequence to name the missing section (e.g. "Bridge ×2 missing").
  4. Score with normalized alignment cost and percentage of original covered. Below about 85% coverage, flag "different arrangement" **[suggestion]**.
- A learned embedding (CoverHunter) is optional. For a 1-to-1 "is this the same song" check, OTI plus Qmax/DTW is interpretable, local, CPU-friendly and already in librosa. CoverHunter adds value mainly for search across a library (e.g. finding which original a mislabeled track belongs to).

### Gaps
- I found no official Chromaprint/AcoustID statement or measurement of tolerance to pitch shift or time-stretch, only the user issue and the algorithm description. Empirical BER-vs-semitone and BER-vs-tempo curves would need a local test.
- I found no published BER thresholds from the AcoustID maintainers.
- The licence and pretrained-checkpoint availability of CoverHunter/ByteCover were not verified (ByteCover's official weights are probably not public **[unverified]**).
- I found no published study of DTW-based "missing section" detection accuracy; it needs local calibration on known edits.
