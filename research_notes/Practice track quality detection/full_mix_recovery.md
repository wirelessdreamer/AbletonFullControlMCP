# Recovering a balanced full mix in the service key from instrument-boosted rehearsal mixes or an off-key original

Scope: worship-team assets such as "Bass Mix", "EG Mix", "Keys Mix", "AG Mix" (each one instrument featured, already in the service key and arrangement) and/or the original recording (often a different key and arrangement). Project building blocks assumed: Demucs `htdemucs_6s` (`stems_split`), Ableton Live 11 Complex Pro transposition (`song_transpose`), and gain-based stem remixing (`song_make_variations`).

Notation used throughout (derived here, not from a source): stems S_j (time-domain, per channel), neutral mix N = sum_j S_j. A boosted mix for instrument i is modelled as
M_i = c_i * N + (b_i - c_i) * S_i,
where c_i is the linear gain of the non-featured stems ("common level") and b_i the linear gain of the featured stem. dB to linear: g = 10^(dB/20). "Bed" R = sum of stems never featured in any mix (typically drums + vocals); F = sum of featured stems; N = R + F.

---

## 1. Linear reconstruction from N instrument-boosted mixes (algebra, gain estimation, limits)

### Takeaway
Plain averaging of n boosted mixes is artifact-free but is NOT a neutral mix unless every stem (including drums and vocals) was featured in some mix: featured instruments end up 20*log10(1 + (b/c - 1)/n) dB above the bed (about +1.9 dB for four +6 dB mixes; +3.3 dB for four mixes using the project's own "+6/-3" convention). With a never-featured bed, the neutral mix is provably outside the linear span of the mixes (rank deficiency of one), so exact recovery needs one more independent mix or a separation-based correction (see section 3, "hybrid").

### Cited Findings
- Least squares can recover the exact mixing gains of a target mix when the individual tracks are available and linearly independent; time-invariant gains, delays, panning and filtering can be estimated this way — [Barchiesi & Reiss, "Reverse Engineering of a Mix", JAES 2010](https://joshreiss.github.io/documents/2010/BarchiesiReiss-ReverseEngineeringofaMix.pdf); summary also at [C4DM project page](https://c4dm.github.io/isophonics.net/content/reverse-engineering-mix.html).
- In the companion DAFx 2009 paper, an FIR-filter least-squares estimator recovered gain + EQ settings better than a sub-band estimator — [Automatic Target Mixing using Least-Squares Optimization of Gains and Equalization Settings (DAFx)](https://dafx.de/paper-archive/details/FDYjjLucWMxKZGT8tWDluQ).
- Later work extends mix reverse-engineering to dynamic range compression and reverb via differentiable DSP, i.e. pure least squares is insufficient once nonlinear dynamics are involved — [Colonel & Reiss 2021](https://joshreiss.github.io/documents/2021/10.0005622.pdf).
- Mixes that differ in level or processing do not cancel cleanly: a slightly lower instrumental level leaves a quiet copy of the instrumental in the residue, and a separately EQ'd instrumental is not identical to the bed in the full mix — [Sound On Sound: extracting vocals from a stereo mix](https://www.soundonsound.com/techniques/extract-vocals-stereo-mix); [Audacity forum thread](https://forum.audacityteam.org/t/extracting-vocals-using-instrumental-again/3696).

### Inferences (math derived here; unverified against real worship rehearsal mixes)

**1a. Averaging n mixes with a common convention (b_i = b, c_i = c).**
avg = (1/n) * sum_i M_i = c*N + ((b - c)/n) * F = c*R + (c + (b - c)/n) * F.
Featured-vs-bed tilt: T = 20*log10(1 + (b/c - 1)/n) dB.

| Convention | b/c (linear) | n=2 | n=3 | n=4 |
|---|---|---|---|---|
| featured +3 dB, others 0 dB | 1.413 | +1.63 dB | +1.12 dB | +0.85 dB |
| featured +6 dB, others 0 dB | 2.0 | +3.52 dB | +2.50 dB | +1.94 dB |
| featured +6 dB, others -3 dB (this project's practice-pack convention) | 2.825 | n/a | +4.13 dB | +3.27 dB |
| featured +10 dB, others 0 dB | 3.162 | n/a | +4.71 dB | +3.75 dB |

So "average the Bass, EG, Keys, AG mixes" yields a mix where bass/EG/keys/AG are all ~2 dB (at +6 dB boosts) louder relative to drums+vocals than the neutral mix. Relative balance *among* featured instruments is preserved exactly (each gets the same extra (b-c)/n).

Special case: if the featured set covers every stem (R = 0, e.g. a Drum Mix and Vocal Mix also exist), avg = (c + (b - c)/n) * N, i.e. an exactly scaled neutral mix; divide by that scalar (or loudness-match). This is the only case where averaging alone is exact.

**1b. Why the neutral mix cannot be solved linearly with a bed.** Unknowns: R, S_1..S_n (n+1 signals). Equations: M_i = c*R + c*sum_j S_j + (b - c)*S_i (n equations). Coefficient matrix A = [c*1 | c*11^T + (b-c)*I] has rank n. Seek weights w with sum_i w_i M_i = N: coefficient on R requires c*sum(w) = 1; coefficient on each S_j requires c*sum(w) + (b - c)*w_j = 1, so (b - c)*w_j = 0, so w_j = 0 for b != c, contradicting c*sum(w) = 1. Hence N is not in span{M_i}. The null space of A is the direction v_S = t (equal added to every featured stem), v_R = -t*(n*c + b - c)/c: "move a common component out of the bed and into every featured stem". The neutral mix changes along this direction by -t*(b - c)/c, so exactly one unknown signal (per TF bin) is missing. Equivalently: N = (avg - k*F)/c with k = (b - c)/n; knowledge of either F or R closes the system.
- Pairwise differences D_ik = M_i - M_k = (b - c)*(S_i - S_k) are exact and contain no bed at all; they constrain separation (section 3) but do not isolate any single stem.
- One additional independent same-key, same-arrangement mix (a true "Full Mix", "Instrumental", "Click+Guide", a "Drum Mix", or a "Vocal Mix") makes the system full rank.

**1c. Unequal or unknown gains per mix (b_i, c_i), e.g. from per-mix loudness normalization.** Normalize each mix: estimate c_i, then M_i' = M_i/c_i = N + (beta_i - 1)*S_i with beta_i = b_i/c_i. Then avg' = N + (1/n)*sum_i (beta_i - 1)*S_i (each featured instrument gets its own tilt 20*log10(1 + (beta_i - 1)/n)).
Estimating gains (procedures, unverified in practice):
1. Relative common level c_i/c_k: least-squares ratio alpha = <M_i, M_k>/<M_k, M_k> computed only over sections where both S_i and S_k are silent (e.g. intro before bass enters), where M_i = (c_i/c_k)*M_k exactly. Silence of a stem can be detected from Demucs estimates or RMS of D_ik.
2. Boost (b - c): regress D_ik on Demucs estimates [S_i_hat, S_k_hat]; the coefficients should be +(b - c) and -(b - c). Do this per STFT band (or with an FIR, per Barchiesi & Reiss) to capture EQ applied with the boost. Use robust regression (Huber) since Demucs estimates contain bleed.
3. Alternative without Demucs: Barchiesi-Reiss style LS of M_i onto a basis of Demucs stems from avg gives the full gain vector g_i per band; sanity check that the non-featured gains are approximately equal (if not, the "common level" model is wrong; e.g. the producer also lowered competing instruments).

**1d. Nonlinearities and lossy coding (see section 2 for measurements).**
- Master-bus compression/limiting: rendered boosted mixes go through the bus chain separately, so M_i = L_i(c*N + (b - c)*S_i) with a different gain-reduction trajectory each time. A slow bus compressor approximates a time-varying scalar gamma_i(t); estimate it by short-window (e.g. 50-200 ms) LS against the cross-mix average and divide out. A fast peak limiter is not well modelled by a scalar and leaves a residue that is non-cancelling. Averaging tolerates this (errors are small and roughly symmetric); subtraction-based methods (D_ik, acapella-by-inversion) expose it.
- MP3: each file carries its own quantization noise, shaped to be masked by *that file's* signal. Averaging keeps the signal, so noise stays largely masked (and independent noise adds only as power: sum of n noises / n^2 in power). Differencing cancels the music but not the noise, which is then unmasked; this is the main reason subtraction-based extraction from MP3s sounds "swirly". Recommendation: only use D_ik as a constraint/diagnostic, never as program material.

### Gaps
- No public documentation found for how common worship rehearsal-mix vendors (or team-produced "Bass Mix"/"EG Mix" files) set b and c (pure +x dB on one bus vs. also ducking or re-EQ, whether they are loudness-normalized afterwards). Must be estimated per song.
- No measured data found on how much a typical bus limiter degrades null depth between two renders of slightly different mixes.

---

## 2. Practical alignment of multiple MP3s and null-test verification

### Takeaway
Decode with a LAME-tag-aware decoder (ffmpeg honors the tag) so the 576-sample encoder delay (1105 total with decoder delay) and end padding are trimmed, resample to a common rate, then refine alignment with cross-correlation plus sub-sample interpolation and check drift at both ends. Verify "same underlying stems" with a gain-compensated null test restricted to sections where the two featured instruments differ least, or by regression against Demucs stems; an unexplained residue means different takes, arrangement or processing.

### Cited Findings
- LAME's encoder delay constant ENCDELAY defaults to 576; total decoder-side skip is encoder delay + 528 + 1 — [LAME encoder.h (Android mirror)](https://android.googlesource.com/platform/external/lame/+/c4cbe47910d2ece1617411206c6b5e4ffbe09360/libmp3lame/encoder.h).
- A LAME-decoded file skips 1105 samples of encoder+decoder delay and trims padding (263 samples in the reported example); a decoder that ignores this produces a longer file — [FFmpeg ticket 3576](https://trac.ffmpeg.org/ticket/3576).
- Delay/padding are stored in the LAME (Xing/Info) tag; gapless players skip the start delay and play frames*1152 - delay - padding samples; padding can exceed one frame — [libZPlay LAME tag notes](https://libzplay.sourceforge.net/LAMETAG.html); [GNOME bug 620323](https://bugzilla.gnome.org/show_bug.cgi?id=620323).
- Remuxing an MP3 with `ffmpeg -c copy` altered the trailing metadata and changed the decoded length — [FFmpeg ticket 9755](https://trac.ffmpeg.org/ticket/9755). (Unresolved mailing-list claim that delay behavior differs between files: [LAME mailing list](https://sourceforge.net/p/lame/mailman/message/27315501/) - treat as unverified.)
- Phase-inversion extraction requires the two mixes to be perfectly aligned; any timing, level, or processing mismatch leaves residue — [Sound On Sound](https://www.soundonsound.com/techniques/extract-vocals-stereo-mix); [MusicRadar: acapella from instrumental](https://www.musicradar.com/tuition/tech/how-to-extract-an-acapella-from-a-track-using-its-instrumental-version-578773).
- One reported phase-inverted null test of WAV vs 320 kbps MP3 peaked around -28 dB (AAC 320: about -22 dB). Single uncontrolled test; alignment/level-matching method not stated — [Sage Audio](https://www.sageaudio.com/articles/aac-or-mp3-whats-the-best-lossy-file-type). Forum users stress that files must be level-balanced before nulling — [Head-Fi thread](https://www.head-fi.org/threads/what-equipment-would-i-need-to-hear-the-difference-between-a-320kbps-file-and-a-losless-file-like-flac.694720/page-5).

### Inferences (procedure proposed here; not taken from a single source)
1. **Decode**: ffmpeg to float32 WAV, never stream-copy first. Record decoded lengths; if lengths differ by exactly ~1105 or by padding amounts, a decoder ignored the tag.
2. **Resample** all to one rate (44.1 or 48 kHz) with a high-quality resampler before correlation.
3. **Coarse lag**: FFT cross-correlation of mono, high-passed (>100 Hz) signals over the first ~30 s; GCC-PHAT weighting sharpens the peak when the mixes have different spectral tilt (boosted bass vs boosted EG).
4. **Sub-sample lag**: parabolic interpolation around the correlation peak; apply via frequency-domain linear phase (fractional delay). Sub-sample precision matters: a 0.5-sample error at 44.1 kHz is a phase error of pi/2 at ~11 kHz, which ruins high-frequency cancellation in difference signals (it is harmless for plain averaging below a few kHz, but causes mild HF comb filtering/dulling in the average).
5. **Drift check**: repeat lag estimation on a window near the end; non-zero drift means different render rate/clock (e.g. live-captured or resampled sources) and requires time-varying alignment (piecewise lags or resampling by the drift ratio). Files exported from one DAW session should show zero drift.
6. **Null / same-stems test** (per pair i,k, per channel):
   - Gain-compensated residual: NR = 10*log10(||M_i - alpha*M_k||^2 / ||M_i||^2), alpha by LS. For boosted mixes this is not expected to null globally (D_ik = (b - c)(S_i - S_k)); compute it in windows and take a low percentile (sections where i and k are quiet should null).
   - Model-based residual: regress M_i on [M_k, S_i_hat, S_k_hat] (Demucs estimates); a residual near the MP3 floor (order of -25 to -30 dB per the single Sage Audio data point) suggests the same stems and processing; a residual within ~10 dB of the signal suggests different takes, arrangement edits or different mastering. Thresholds are heuristics to be calibrated on known-good material.
   - Also compare section structure (lengths between onsets) to catch edits before nulling.

### Gaps
- No authoritative, controlled measurement found for typical null-floor levels between two MP3 encodes of near-identical mixes at common bitrates (128/192/320 kbps); thresholds above need calibration.
- Non-LAME encoders (iTunes/Fraunhofer) use different delay conventions; I found no consolidated table in this research pass.

---

## 3. Demucs-based rebalance vs linear reconstruction (and the hybrid)

### Takeaway
Separating one boosted mix and turning the featured stem down by g dB is viable for a ~6 dB correction: listening tests show good separators change a vocal by 6 dB with little sound-quality loss but fail at 12 dB. The error of the rebalanced mix is (1 - 1/beta) times the separation error (half of it for a 6 dB boost). A hybrid "average all boosted mixes, then use Demucs only to lift drums+vocals by the residual tilt" cuts the separation error's contribution by a further ~6-8 dB and only relies on Demucs' strongest stems, so it should be the default when 3+ boosted mixes exist.

### Cited Findings
- Wierstorf et al. (AES 143, 2017): five SiSEC-2016 separators were used to remix six songs by raising the vocals 0, 6 or 12 dB; MUSHRA-style test, 15 listeners. "Some source separation algorithms are able to increase the level of the vocals by up to 6 dB at the cost of introducing a small but perceptible degradation in sound quality." At 6 dB, UHL3, OZE and GRA3 (vocal SDR 5.3, 1.3, -2.2 dB) achieved average sound-quality ratings >= 0.95 (scale 0-1); at 12 dB all five introduced perceptible artifacts and struggled to reach the target balance; results were strongly song-dependent (heavy metal and electronic worst) — [Wierstorf et al. 2017 (PDF)](https://hagenw.github.io/pubs/wierstorf_et_al-2017-evaluation_of_source_separation_for_remixing.pdf); [AES e-library 19277](https://aes2.org/publications/elibrary-page/?id=19277).
- The same paper cites prior findings that artifact audibility increases with the applied level change (Yoshii et al.) and that a trade-off exists between level increase and artifact audibility (Pons et al.) — [Wierstorf et al. 2017](https://hagenw.github.io/pubs/wierstorf_et_al-2017-evaluation_of_source_separation_for_remixing.pdf).
- Demucs v4 (HT Demucs) public models: SDR 9.00 dB on MUSDB-HQ test; the 9.20 dB sparse model is not released; `htdemucs_ft` is 4x slower and "might be a bit better" — [Demucs README](https://github.com/facebookresearch/demucs); [Rouard et al., arXiv 2211.08553](https://arxiv.org/abs/2211.08553).
- The 6-source model: "okay quality for guitar, but a lot of bleeding and artifacts for the piano source"; "the piano source is not working great at the moment" — [Demucs README](https://github.com/facebookresearch/demucs).
- A 2025 large-scale listening study found SDR remains the best metric for vocal estimates, while scale-invariant SAR better predicts listener ratings for drums and bass — [Musical Source Separation Bake-Off, arXiv 2507.06917](https://arxiv.org/html/2507.06917v3).
- Naive separate-then-remix pipelines remain artifact-prone, motivating end-to-end remixing models — [arXiv 2107.13634](https://arxiv.org/pdf/2107.13634v2.pdf). Evidence that remixing separated parts back together masks artifacts comes mainly from speech enhancement, not music (same source summary) — treat "artifacts are masked in the remix" as plausible but not established for music.

### Inferences (derived here)
**3a. Single-mix rebalance error.** Take c = 1, featured gain beta = b/c. M = N + (beta - 1)*S_i. Demucs gives S_i_hat = beta*S_i + E (E = bleed + artifacts). Rebalanced N_hat = (M - S_i_hat) + S_i_hat/beta = M - (1 - 1/beta)*S_i_hat. Error N_hat - N = -(1 - 1/beta)*E.
- beta = 2 (+6 dB): error = 0.5*E (-6.0 dB relative to the separation error). beta = 2.825 (+6/-3 convention): 0.646*E (-3.8 dB).
- Use the residual "M - S_i_hat" for everything else (rather than summing Demucs' other outputs) so that only the featured stem's error enters.
- Bleed in E consists of other instruments; they get pulled down by (1 - 1/beta) in the bands where they leaked, i.e. a frequency-dependent dip in neighbours (guitar/keys share midrange; worst for keys/piano per the README).
- Featured instruments are +6 dB in their own mix, which should make that stem easier to separate than in a neutral mix (higher input SIR) - plausible but unmeasured.
- Per Wierstorf's results, a 6 dB change is in the "small degradation" regime for a good separator; Demucs v4 (vocal SDR far above the 2016 systems) should do at least as well for vocals/drums/bass; EG is "okay"; keys/piano is the risky case.

**3b. Hybrid (recommended when n >= 2 boosted mixes).** From 1a: avg = c*R + (c + k)*F, k = (b - c)/n. Separate avg with 4-stem Demucs into R_hat = drums + vocals (two strongest, most mature stems) and F_hat = avg - R_hat. Then N_hat = R_hat/c + F_hat/(c + k), i.e. lower "everything except drums+vocals" by 20*log10(1 + k/c) dB. With R_hat = c*R + E: error = E*(1/c - 1/(c + k)).
| c=1, b=2 (+6 dB) | error factor | relative to E |
|---|---|---|
| single-mix rebalance | 0.50 | -6.0 dB |
| hybrid, n=2 | 0.333 | -9.5 dB |
| hybrid, n=3 | 0.25 | -12.0 dB |
| hybrid, n=4 | 0.20 | -14.0 dB |
Caveat: assumes separation error magnitude E is similar in avg as in a single mix; the correction needed is only 1.9-3.5 dB, well inside Wierstorf's safe range. The "other" stem (bass/guitar/keys/AG) is never separated, so its errors don't matter.

**3c. Constrained (informed) variant.** Use Demucs estimates from every mix plus the exact linear model (section 1b) and solve per STFT bin for (R, S_1..S_n) minimizing distance to the Demucs estimates subject to A*x = [M_1..M_n]. Solution = particular solution + t*null vector; only one scalar t per bin is chosen from Demucs. This forces outputs to be consistent with every mix (no "lost" energy) and is an instance of informed source separation. More complex than 3b and probably marginal over it; a research option.

**3d. Linear vs Demucs comparison summary.**
- Linear average: zero separation artifacts, exact relative balance among featured instruments, fixed known tilt (+1.9 dB at n=4, +6 dB). Needs >= 2 aligned mixes from the same render pipeline.
- Single-mix Demucs: works with one file; quality bounded by stem bleed; risky for keys/piano.
- Hybrid: best of both; Demucs touches only drums+vocals by 2-4 dB.

### Gaps
- Per-source SDR for HT Demucs / htdemucs_6s (guitar, piano) on MUSDB or other sets was not found in sources fetched this pass (README gives overall 9.00 dB only).
- No listening test found specifically for *attenuating* a stem (as opposed to boosting vocals) after separation; symmetry with Wierstorf's +6 dB result is assumed.

---

## 4. Using the original recording: transposition quality, stem-only shifting, arrangement mismatch

### Takeaway
Use the original recording only when no same-key rehearsal material exists or to supply a missing reference (e.g. vocals/drums tone). Complex Pro (Formants, Envelope controls) and Rubber Band R3 "finer" are the high-quality offline options; no published listening test was found that quantifies quality vs semitone distance, so any "+/-2-3 semitones is safe" rule must be labeled a heuristic. Shift pitched stems (and vocals with formant preservation) separately and consider leaving the drum stem unshifted. Arrangement mismatches (live vs studio, edits, repeats) usually make the original a poor substitute for the team's arrangement.

### Cited Findings
- Complex Pro exposes Formants (how far formants are compensated) and Envelope (default 128; lower values may suit very high-pitched material, higher values low-pitched material) — [Ableton Live manual: Audio Clips, Tempo and Warping](https://ableton.com/de/live-manual/12/audio-clips-tempo-and-warping).
- In a pitch-down vocal example, Complex Pro's formant compensation still "sounds a little unnatural" and the author set Formants to 0 for the effect intended — [MusicRadar: pitch-shifted vocal effects in Live](https://www.musicradar.com/tuition/tech/how-to-create-pitchshifted-vocal-effects-in-ableton-live-611382).
- Complex modes use roughly ten times the CPU of other warp modes; Ableton advises freezing/rendering — [Ableton Help: Warping in Simpler](https://help.ableton.com/hc/en-us/articles/209072629-Warping-in-Simpler) / [Live manual](https://cdn-downloads.ableton.com/manuals/82/ableton_live_manual_en.pdf).
- Rubber Band's finer engine (v3.0, "R3") is described as delivering "near-hi-fi quality adaptation even of acoustic ensembles and complete mixes"; the vendor says shifts "up to three octaves is entirely practical" but also that no stretcher is transparent — [Breakfast Quay: why Rubber Band](https://breakfastquay.com/rubberband/why.html).
- R3 gives higher quality than R2 "especially complex mixes, vocals and other sounds that have soft onsets and smooth pitch changes, and music with substantial bass content", at much higher CPU; formant shifting independent of pitch is R3-only (v3.0.0); a formant-preservation option exists since v1.2 — [Rubber Band CHANGELOG](https://raw.githubusercontent.com/breakfastquay/rubberband/default/CHANGELOG).
- Phase-vocoder pitch shifting alters the spectral envelope; MathWorks' example of a +4 semitone shift produces an unnatural "chipmunk effect" without formant preservation — [MathWorks shiftPitch](https://au.mathworks.com/help/audio/ref/shiftpitch.html).
- A 2008-era multi-product comparison tested shifts of 2, 5 and 12 semitones (Ableton used zplane elastique) — test design only; pitch conclusions not retrieved — [Audiofanzine comparison part I](https://en.audiofanzine.com/pitch-shifter-time-stretcher/editorial/articles/time-stretching-pitch-shifting-comparison-part-i.html).

### Inferences
- Shift magnitude: always choose the smaller direction (e.g. +5 semitones vs -7: pick -7 only if vocal range/brightness requires it; otherwise +5). Common heuristic (unverified): +/-1-2 semitones generally clean on full mixes; +/-3-5 noticeable on vocals (formant/timbre) and transients; beyond that, label as "audible processing".
- Stem-wise shifting: separate first, shift bass/guitar/keys/other with high quality, shift vocals with formant preservation on, and leave drums unshifted (unpitched; shifting smears transients and changes cymbal color). Risks: tuned toms/808s and pitched bleed in the drum stem will be in the old key; separation artifacts get added to shift artifacts. For the practice-pack "No Vocals" use case, vocal shift quality is irrelevant.
- Shift before or after separation? Separating the original (natural signal, in-distribution for Demucs) then shifting stems is likely better than separating a shifted mix (shift artifacts are out-of-distribution). Unverified.
- Arrangement mismatch: original studio versions vs the team's live arrangement (extra choruses, bridges repeated, tags, shortened intros, different tempo). Requires section-level alignment (chroma/DTW or the project's lead-sheet section correlation) and editing; any edit points should be labeled. Live recordings add crowd noise and tempo drift.

### Gaps
- No controlled published listening test found relating pitch-shift distance to quality for Complex Pro, Rubber Band R3 or elastique Pro; the semitone thresholds above are heuristics.
- No primary documentation found for Complex Pro's internals (it is generally reported to be zplane-based, not verified here).

---

## 5. Published work: mixture recovery, informed source separation, instrumental-pair vocal extraction

### Takeaway
The closest literature is (a) mix reverse-engineering by least squares (Barchiesi & Reiss), (b) informed source separation, where side information known at mix time makes separation robust (Liutkus, Ozerov, Richard et al.), and (c) perceptual evaluation of separation-for-remixing (Wierstorf et al.). Vocal extraction by subtracting an aligned instrumental from a full mix is a long-standing practitioner technique whose quality is limited entirely by identity of the bed (level, EQ, processing, coding). I found no paper specifically on reconstructing a neutral mix from several single-instrument-boosted mixes; the algebra in sections 1/3 appears to be original to these notes.

### Cited Findings
- Informed source separation (ISS) review: side information split into model-based and signal-based; ISS makes separation robust when the objects are known at the encoding stage — [Liutkus, Durrieu, Daudet, Richard, WIAMIS 2013 (core.ac.uk)](https://core.ac.uk/download/47094357.pdf); [EUSIPCO 2012 comparative ISS study](https://pageperso.univ-lr.fr/sylvain.marchand/Publications/eusipco12-1.pdf).
- Coding-based ISS (Ozerov, Liutkus, Badeau, Richard, IEEE TASLP 2013) encodes sources given the mixture and reportedly outperforms both conventional ISS and pure source coding — [IP Paris research portal](https://researchportal.ip-paris.fr/en/publications/informed-source-separation-source-coding-meets-source-separation/).
- Remixing (changing volume, color or spatialization of an instrument) is termed "active listening" in this literature — [Liutkus et al., spectrogram coding and data embedding](https://www.academia.edu/12988537/Informed_source_separation_through_spectrogram_coding_and_data_embedding); overview keynote on ISS trends — [Richard, AES Semantic Audio 2014](https://www.telecom-paris.fr/wp-content-EvDsK19/uploads/2020/01/2014-AES-SemanticAudio.pdf).
- Least-squares mix reverse-engineering (gains, delays, pan, FIR EQ) — [Barchiesi & Reiss 2010](https://joshreiss.github.io/documents/2010/BarchiesiReiss-ReverseEngineeringofaMix.pdf).
- Vocal extraction with an instrumental: invert polarity of the aligned instrumental and sum; works only when the instrumental is identical to the bed; fallback is copying a vocal-free loop to cancel repeated sections — [Sound On Sound](https://www.soundonsound.com/techniques/extract-vocals-stereo-mix); [MusicRadar](https://musicradar.com/how-to/how-to-quickly-extract-vocals-from-a-song-using-phase-cancellation).
- Perceptual evaluation of separation for remixing (0/6/12 dB vocal changes) — [Wierstorf et al. 2017](https://hagenw.github.io/pubs/wierstorf_et_al-2017-evaluation_of_source_separation_for_remixing.pdf).

### Inferences
- Boosted rehearsal mixes are a natural ISS setting: the "side information" is the known mixing structure (same stems, one gain changed). Section 3c is the ISS-style formulation; 3b is its cheap approximation.
- The instrumental-pair trick generalizes: any two same-render mixes give an exact bed-free difference D_ik; useful as a diagnostic (does it contain only two instruments?) and as a constraint, but not as audio because of unmasked coding noise.

### Gaps
- No published work found on "remixing from multiple rehearsal/boost mixes" or "stem recovery from karaoke/instrumental pairs" as a formal method beyond practitioner guides; a more targeted search (e.g. ISMIR/DAFx 2023-2026) may find newer work.

---

## 6. Decision guide and honest quality labeling

### Takeaway
Prefer same-key, same-arrangement rehearsal material over transposing the original; prefer linear operations over separation; use separation only for the smallest needed correction. Label every output with its method and the residual imbalance or processing it contains.

### Cited Findings
- 6 dB separation-based level changes are near-transparent for good separators; 12 dB is not — [Wierstorf et al. 2017](https://hagenw.github.io/pubs/wierstorf_et_al-2017-evaluation_of_source_separation_for_remixing.pdf).
- htdemucs_6s piano/keys stem has heavy bleed/artifacts; guitar "okay" — [Demucs README](https://github.com/facebookresearch/demucs).
- Subtraction requires identical beds; mismatched processing leaves residue — [Sound On Sound](https://www.soundonsound.com/techniques/extract-vocals-stereo-mix).

### Inferences (proposed automatic policy; thresholds unverified)

Pre-checks for any multi-file strategy: decode (tag-aware), align (section 2), verify same arrangement/length, estimate c_i, b_i (section 1c), run the null/regression test. If the test fails, treat files as unrelated (fall to single-file strategies).

| Assets available | Strategy | Expected quality | Label |
|---|---|---|---|
| Same-key full mix or instrumental exists | Use it directly | Reference | `ORIGINAL_MIX` |
| Boosted mixes covering every stem incl. drums and vocals (or one extra neutral/drum/vocal mix making system full-rank) | Solve linear system / scaled average | Exact up to MP3/limiter residue | `LINEAR_EXACT (null residual X dB)` |
| >= 3 boosted mixes, same render, bed never featured | Hybrid 3b: average + Demucs drums+vocals lift of 20*log10(1+k/c) dB | Near-neutral; separation error scaled by 0.2-0.25 | `HYBRID_REBALANCED (corrected +Y dB bed; est. residual)` |
| Same, but Demucs unavailable/declined | Plain average | Artifact-free, featured instruments +T dB vs drums/vocals (table in 1a) | `AVERAGE_TILTED (+T dB featured vs bed)` |
| 2 boosted mixes | Hybrid (n=2) or average | Tilt 3.5 dB (at +6 dB) or separation error x0.33 | as above |
| 1 boosted mix only | Demucs rebalance: featured stem down by estimated g dB | Good for bass/drums/vocals/EG; risky for Keys/Piano mix | `SEPARATION_REBALANCED (stem, -g dB, model)` |
| Only original, off-key, matching arrangement | Separate, shift pitched stems (Complex Pro / R3), drums optionally unshifted, remix | Depends on semitone distance; label distance | `TRANSPOSED (+/-n st, engine, stemwise)` |
| Only original, arrangement differs | As above + section edit to the service arrangement | Edit points audible risk | `TRANSPOSED_EDITED (n edits)` |
| Boosted mixes (right key) + off-key original | Use boosted-mix strategy; optionally use the original only for diagnostics (e.g. checking bed balance) | Prefer boosted mixes | as per boosted row |

Quality metadata to emit alongside the file (all measurable by the tool): method; number of source mixes; estimated b/c per mix; alignment lag and drift; null/regression residual (dB); applied separation correction in dB and which stems; pitch shift in semitones and engine; source formats/bitrates. A human-readable line, e.g. "Reconstructed from 4 rehearsal mixes (MP3 320). Drums+vocals raised 1.9 dB via Demucs to undo boost tilt. Residual vs. model -27 dB."

Failure modes to detect and surface:
- Mixes from different takes/renders (null test fails) -> do not average (comb filtering, flamming).
- Mixes with different arrangements or lengths -> section align or refuse.
- Non-uniform "others" level (producer ducked competing instruments) -> LS gain fit shows unequal non-featured gains; fall back to separation-based correction per stem.
- Heavy bus limiting differences -> time-varying gain correction; flag reduced confidence.
- Keys/Piano boosted mix as the only source -> warn about piano separation quality.
- Large transposition (>= ~4 semitones, heuristic) -> warn, prefer instrumental-only output.

### Gaps
- All numeric thresholds (null residual cutoffs, safe semitone range) need calibration on the user's real rehearsal-mix sets; no external benchmark exists for this specific scenario.
