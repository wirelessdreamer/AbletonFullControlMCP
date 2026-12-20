// Services page: Planning Center setlists, "My mix" preferences, and
// choosing a practice track per song. Data comes from pco_flow.py.

const MIX_TYPES = [
  { id: "full", label: "As recorded" },
  { id: "boost", label: "Boost me" },
  { id: "minus", label: "Without me" },
  { id: "solo", label: "Just me" },
];

// Up-mix names the church uses -> the instrument they boost.
const UP_MIX_INSTRUMENT = { eg: "Electric Guitar", ag: "Acoustic Guitar", keys: "Keys", bass: "Bass", drums: "Drums" };

function servicesApp() {
  return {
    services: [],
    current: null,       // the selected schedule entry
    plan: null,          // /api/pco/plans view for it
    song: null,          // song open in the chooser
    progress: {},        // plan_id -> sidebar progress
    prefs: { instrument: null, mix: "boost", vocals: false, boost_db: 6 },
    instruments: [],
    mixTypes: MIX_TYPES,
    loading: false,
    notConfigured: false,
    setupHelp: "",
    syncedAt: null,
    syncedLabel: "",
    offline: false,
    showDuplicates: false,
    tab: "church",       // song screen tab: church | find | mine
    query: "",
    results: [],
    searching: false,
    searched: false,
    jobs: {},            // "yt:<id>" | "upload" | "src:<id>" -> running job
    compareWith: {},     // source id -> church attachment id
    shiftOverride: {},   // source id -> semitones chosen with − / +
    toast: "",
    toastError: false,

    async init() {
      const p = await this.api("/api/prefs");
      if (p) {
        this.instruments = p.instruments;
        delete p.instruments;
        this.prefs = p;
      }
      setInterval(() => this.updateSyncedLabel(), 30000);
      await this.loadSchedule(false);
      if (!this.prefs.instrument && this.instruments.length) {
        // First visit: start from the position you're scheduled on.
        const pos = this.services.map((s) => s.position).find((p) => this.instruments.includes(p));
        this.prefs.instrument = pos || this.instruments[0];
        await this.savePrefs();
      }
    },

    async api(url, opts = {}) {
      try {
        const res = await fetch(url, opts);
        const body = await res.json().catch(() => null);
        if (res.status === 503 && body?.detail?.code === "not_configured") {
          this.notConfigured = true;
          this.setupHelp = body.detail.help;
          return null;
        }
        if (!res.ok) throw new Error(body?.detail?.error || body?.detail || res.statusText);
        return body;
      } catch (e) {
        this.flash(`Couldn't reach Planning Center: ${e.message}`, true);
        return null;
      }
    },

    async loadSchedule(refresh) {
      this.loading = true;
      const data = await this.api(`/api/pco/schedule${refresh ? "?refresh=1" : ""}`);
      if (data) {
        this.notConfigured = false;
        this.services = data.services;
        this.offline = data.cache?.source === "cache";
        this.syncedAt = data.cache?.fetched_at ? Date.parse(data.cache.fetched_at) : Date.now();
        this.updateSyncedLabel();
        const readable = this.services.filter((s) => s.setlist_available);
        const keep = readable.find((s) => s.plan_id === this.current?.plan_id);
        await Promise.all(readable.map((s) => this.loadPlan(s, refresh, s === (keep || readable[0]))));
      }
      this.loading = false;
    },

    async loadPlan(svc, refresh, select) {
      const view = await this.api(`/api/pco/plans/${svc.service_type_id}/${svc.plan_id}${refresh ? "?refresh=1" : ""}`);
      if (!view) return;
      this.setProgress(view);
      if (select || this.current?.plan_id === svc.plan_id) {
        this.current = svc;
        this.plan = view;
        if (this.song) this.song = view.songs.find((s) => s.item_id === this.song.item_id) || null;
      }
    },

    setProgress(view) {
      const total = view.songs.length;
      const ready = (view.counts.ready || 0) + (view.counts.own_track || 0);
      const pick = view.counts.choose || 0;
      const picked = view.counts.chosen || 0;
      const need = view.counts.needs_track || 0;
      const parts = [`${ready} of ${total} have a track`];
      if (picked) parts.push(`${picked} picked`);
      if (pick) parts.push(`${pick} to pick`);
      if (need) parts.push(`${need} need a track`);
      this.progress[view.plan_id] = { title: view.title, total, ready, pct: total ? Math.max(4, (ready / total) * 100) : 0, label: parts.join(" · ") };
    },

    refresh() { this.loadSchedule(true); },

    openService(svc) {
      this.song = null;
      this.loadPlan(svc, false, true);
    },

    openSong(s) {
      this.song = s;
      this.showDuplicates = false;
      this.tab = s.sources.length ? "mine" : s.audit.files.length ? "church" : "find";
      this.query = [s.title, (s.author || "").split(/,|\s+and\s+/)[0]].filter(Boolean).join(" ");
      this.results = [];
      this.searched = false;
      window.scrollTo(0, 0);
    },
    songTabs() {
      const files = this.song.audit.files.filter((f) => f.role !== "reference_link" && !f.duplicate_of).length;
      return [
        { id: "church", label: `Church tracks (${files})` },
        { id: "find", label: "Find a track" },
        { id: "mine", label: `Your tracks (${this.song.sources.length})` },
      ];
    },
    closeSong() { this.song = null; },
    songIndex() { return this.plan.songs.findIndex((s) => s.item_id === this.song?.item_id); },
    prevSong() { return this.plan.songs[this.songIndex() - 1] || null; },
    nextSong() { return this.plan.songs[this.songIndex() + 1] || null; },
    openSongs() { return this.plan ? this.plan.songs.filter((s) => s.state === "choose" || s.state === "needs_track") : []; },
    openCount() { return this.openSongs().length; },
    firstOpen() { return this.openSongs()[0] || null; },

    async choose(choice) {
      const s = this.song;
      const res = await this.api(`/api/pco/choices/${this.plan.plan_id}/${s.item_id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ choice }),
      });
      if (!res) return;
      // Re-read the plan so states and counts come from the server.
      await this.loadPlan(this.current, false, true);
      this.flash(choice === null ? "Choice cleared" : choice === "none" ? "Marked: none of these work" : "Track chosen");
    },

    async savePrefs() {
      const saved = await this.api("/api/prefs", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(this.prefs),
      });
      if (!saved) return;
      this.prefs = saved;
      // "Your track" depends on the preferences.
      await Promise.all(this.services.filter((s) => s.setlist_available).map((s) => this.loadPlan(s, false, false)));
    },

    // --- preferences -------------------------------------------------------
    instrumentLabel() { return this.prefs.instrument || "your instrument"; },
    mixSummary() {
      const inst = this.prefs.instrument ? this.prefs.instrument.toLowerCase() : "your part";
      const what = {
        full: "The track as recorded",
        boost: `${this.prefs.instrument || "Your part"} +${this.prefs.boost_db} dB, everything else −3 dB`,
        minus: `${inst[0].toUpperCase() + inst.slice(1)} removed — play along`,
        solo: `Only ${inst}, to learn it`,
      }[this.prefs.mix];
      return `${what} · vocals ${this.prefs.vocals ? "on" : "off"}`;
    },
    shortMix() {
      const inst = (this.prefs.instrument || "Part").split(" ").pop();
      const what = { full: "As recorded", boost: `${inst} +${this.prefs.boost_db}`, minus: `Without ${inst.toLowerCase()}`, solo: `${inst} only` }[this.prefs.mix];
      return `${what} · ${this.prefs.vocals ? "vocals" : "no vocals"}`;
    },

    // --- setlist table ----------------------------------------------------------
    songSubtitle(s) {
      const names = (s.author || "").split(/,\s*|\s+and\s+/).filter(Boolean);
      const who = names.length > 2 ? `${names.slice(0, 2).join(", ")} + ${names.length - 2} more` : names.join(" & ");
      const bits = [who || s.arrangement, s.bpm && `${s.bpm} BPM${s.meter ? " " + s.meter : ""}`, s.plan_length_sec && this.mmss(s.plan_length_sec)];
      return bits.filter(Boolean).join(" · ");
    },
    churchSummary(s) {
      const files = s.audit.files.filter((f) => !f.duplicate_of && f.role !== "reference_link");
      if (!files.length) {
        const link = s.audit.files.some((f) => f.role === "reference_link");
        return { main: link ? "Only a YouTube link" : "None uploaded", muted: true };
      }
      const n = (role) => files.filter((f) => f.role === role).length;
      const parts = [];
      const full = n("full_mix_candidate");
      if (full) parts.push(`${full} full mix${full > 1 ? "es" : ""}`);
      if (n("medley")) parts.push(n("medley") > 1 ? `${n("medley")} medleys` : "medley");
      if (n("original_reference")) parts.push("original");
      if (n("up_mix")) parts.push(`${n("up_mix")} instrument mix${n("up_mix") > 1 ? "es" : ""}`);
      const sub = !full && !n("medley") ? "no full mix in key" : files.every((f) => f.reasons.includes("stream_only")) ? "all stream-only" : "";
      return { main: parts.join(", ") || `${files.length} file${files.length > 1 ? "s" : ""}`, sub };
    },
    actionLabel(s) {
      if (s.sources.length) return "Open";
      return s.audit.files.length ? "Choose" : "Find track";
    },
    yourTrack(s) {
      if (s.state === "ready") return { main: this.shortMix() };
      const own = s.sources.find((x) => x.in_key);
      if (own) return { main: `Your track in ${this.prettyKey(s.key)}`, sub: own.verified ? "key checked ✓" : "key not checked yet" };
      if (s.sources.length) return { main: "Your track added", sub: `not in ${this.prettyKey(s.key)} yet` };
      if (s.local && !s.local.key_ok) return { main: "Practice pack made", sub: "key not recorded — check it", muted: true };
      if (s.local) return { main: "Practice pack made", sub: `not in your mix (${this.shortMix()})`, muted: true };
      if (s.state === "chosen") {
        const f = s.audit.files.find((x) => x.attachment_id === s.choice);
        return { main: "Church track picked", sub: f && f.reasons.includes("stream_only") ? "play it in Planning Center" : "your mix not made yet" };
      }
      if (s.choice === "none") return { main: "Looking for another track", muted: true };
      return { main: "—", muted: true };
    },
    stateChip(state) {
      return {
        ready: { label: "✓ Ready", cls: "bg-good-900 text-good-400" },
        own_track: { label: "✓ Have a track", cls: "bg-good-900 text-good-400" },
        chosen: { label: "✓ Track picked", cls: "bg-accent-900 text-accent-400" },
        choose: { label: "◆ Choose a track", cls: "bg-accent-900 text-accent-400" },
        needs_track: { label: "● Needs a track", cls: "bg-warm-900 text-warm-400" },
      }[state];
    },

    // --- chooser ----------------------------------------------------------------
    visibleFiles() {
      return this.song.audit.files.filter((f) => f.role !== "reference_link" && (this.showDuplicates || !f.duplicate_of));
    },
    duplicateCount() { return this.song.audit.files.filter((f) => f.duplicate_of).length; },
    fileGroups() {
      const files = this.visibleFiles();
      const key = this.prettyKey(this.song.key);
      const groups = [
        [`Full mixes in ${key}`, (f) => f.role === "full_mix_candidate" && f.key_check !== "mismatch"],
        ["Full mixes in another key", (f) => f.role === "full_mix_candidate" && f.key_check === "mismatch"],
        ["Medleys", (f) => f.role === "medley"],
        ["Original recording", (f) => f.role === "original_reference"],
        ["Instrument mixes", (f) => f.role === "up_mix"],
        ["Click and guide tracks", (f) => f.role === "click_or_guide"],
      ];
      return groups.map(([heading, test]) => ({ heading, files: files.filter(test) })).filter((g) => g.files.length);
    },
    upMixInstrument(f) { return UP_MIX_INSTRUMENT[(f.mix || "").toLowerCase()] || f.mix; },
    fileDetail(f) {
      const bits = [];
      const role = {
        full_mix_candidate: "Full mix",
        medley: "Medley — runs into another song",
        original_reference: `As released${this.song.chart_key ? `, in ${this.prettyKey(this.song.chart_key)}` : ""}`,
        up_mix: `${this.upMixInstrument(f)} louder than the rest`,
        click_or_guide: "Click or spoken cues",
      }[f.role];
      bits.push(role);
      if (f.key_tag) bits.push(`key ${this.prettyKey(f.key_tag)}${f.key_check === "match" ? " ✓" : ""}`);
      if (f.file_size_mb) bits.push(`${f.file_size_mb} MB`);
      return bits.join(" · ");
    },
    fileTags(f) {
      const good = "bg-good-900 text-good-400", warn = "bg-warm-900 text-warm-400", info = "bg-ink-800 text-gray-300";
      const tags = [];
      if (this.song.audit.recommended?.attachment_id === f.attachment_id && this.song.audit.status === "full_mix_candidate") tags.push({ text: "✓ Best match", cls: good });
      if (f.role === "up_mix") {
        const mine = this.upMixInstrument(f) === this.prefs.instrument;
        tags.push(mine ? { text: "Your part", cls: good } : { text: "Not your part", cls: info });
      }
      if (f.reasons.includes("key_mismatch")) tags.push({ text: `Tagged ${this.prettyKey(f.key_tag)}`, cls: warn });
      if (f.role === "original_reference" && this.song.chart_key && this.song.chart_key !== this.song.key) tags.push({ text: `Needs moving to ${this.prettyKey(this.song.key)}`, cls: warn });
      if (f.reasons.includes("version_length_differs")) tags.push({ text: `Plan says ${this.mmss(this.song.plan_length_sec)}`, cls: warn });
      if (f.reasons.includes("dated_possibly_live")) tags.push({ text: "Dated — maybe live", cls: warn });
      if (f.reasons.includes("no_key_tag") && f.role !== "up_mix") tags.push({ text: "No key in name", cls: info });
      if (f.reasons.includes("shortened_edit")) tags.push({ text: "Shortened", cls: info });
      if (f.duplicate_of) tags.push({ text: "Duplicate", cls: info });
      if (f.reasons.includes("stream_only")) tags.push({ text: "Stream only", cls: info });
      return tags;
    },
    nextPlan() {
      const s = this.song;
      const key = this.prettyKey(s.key);
      const mine = this.prefs.mix !== "full" || !this.prefs.vocals;  // anything but the untouched track needs a copy to mix
      const find = [{ label: "Grab from YouTube", run: () => this.grab(), busyKey: `grab:${s.item_id}` },
        { label: "Find on YouTube", tab: "find" }, { label: "Upload a file", tab: "find" }];
      const own = this.mixSource(s);
      if (s.state === "ready") {
        return { title: "Your mix is ready",
          steps: [`${this.shortMix()} in ${key}.`, "Practice opens it in the player, where you can switch instruments and vocals."],
          actions: [{ label: "Practice", href: `/#${encodeURIComponent(s.local.setlist_id)}/${encodeURIComponent(s.local.song_id)}` }] };
      }
      if (own) {
        return { title: s.local?.key_ok ? `Remix for ${this.shortMix()}` : `You have a track in ${key}`,
          steps: [own.title, own.verified ? "Its key matches the church track." : "Check its key against a church track to be sure (Your tracks tab).",
                  s.local?.key_ok ? "Your practice pack was mixed for other settings; this remixes it (quick — the split is saved)."
                    : `Make my mix splits it into instrument parts (about a minute) and builds your practice tracks (${this.shortMix()}).`],
          actions: [{ label: s.local?.key_ok ? "Remix my pack" : "Make my mix", run: () => this.makeMyMix(own), busyKey: `mix:${s.item_id}` }] };
      }
      if (s.sources.length) {
        return { title: `Move your track to ${key}`,
          steps: ["Open Your tracks.", "Check its key against a church track, then transpose it in Ableton."],
          actions: [{ label: "Your tracks", tab: "mine" }] };
      }
      if (!s.choice) {
        return s.audit.files.length
          ? { title: "Pick a track on the left", steps: ["Listen to the options in Planning Center.", "Choose the one you'll practice with — or say none of them work."], actions: [] }
          : { title: "Nothing to pick from", steps: ["The church hasn't uploaded audio for this song.", `Find the ${s.arrangement || "right"} recording and we'll move it to ${key}.`], actions: find };
      }
      if (s.choice === "none") {
        const ups = s.audit.files.filter((f) => f.role === "up_mix" && !f.duplicate_of).length;
        return {
          title: "Get a track from somewhere else",
          steps: [`Search YouTube for the ${s.arrangement || s.author || "original"} recording${s.plan_length_sec ? `, about ${this.mmss(s.plan_length_sec)} long` : ""}.`, `Move it to ${key} and check it against a church track.`, "Then make your mix."],
          actions: ups >= 2 ? [...find, { label: `Rebuild from the ${ups} instrument mixes` }] : find,
        };
      }
      const f = s.audit.files.find((x) => x.attachment_id === s.choice);
      if (!f) return { title: "", steps: [], actions: [] };
      const streamOnly = f.reasons.includes("stream_only");
      if (f.role === "original_reference" && s.chart_key !== s.key) {
        return { title: `Needs moving from ${this.prettyKey(s.chart_key)} to ${key} first`,
          steps: [streamOnly ? "It's stream-only, so you'll need your own copy of the recording." : "Transpose it in Ableton (Complex Pro).", `Check the key against a church track in ${key}.`, "Then make your mix."],
          actions: find };
      }
      if (streamOnly) {
        return { title: "Practice with it in Planning Center",
          steps: ["Planning Center marks this file stream-only, so Practice Pack can't download it or build your mix from it.",
                  mine ? `For your mix (${this.shortMix()}) you need a copy you're allowed to download — find one or upload your own.` : "Play it in Planning Center as it is."],
          actions: mine ? find : [] };
      }
      return { title: "Ready to make your mix",
        steps: ["Copies this church track into Your tracks (it's marked downloadable).", "Splits it into instrument parts (about a minute).", this.mixSummary() + "."],
        actions: [{ label: "Make my mix", run: () => this.useChurchTrack(f), busyKey: `mix:${s.item_id}` }] };
    },


    activeSideJob() {
      for (const a of this.nextPlan().actions) if (a.busyKey && this.jobFor(a.busyKey)) return this.jobFor(a.busyKey);
      return null;
    },

    // --- make my mix -------------------------------------------------------------
    // The track to build from: one checked against the church track first.
    mixSource(s) {
      const inKey = s.sources.filter((x) => x.in_key);
      return inKey.find((x) => x.verified) || inKey[0] || null;
    },
    makeMyMix(src) {
      const s = this.song, plan = this.plan;
      this.startJob(`mix:${s.item_id}`, `/api/tracks/${plan.plan_id}/${s.item_id}/${src.id}/mymix`,
        { key: s.key, title: s.title, artist: s.author, service: plan.title, date: plan.date,
          position: s.position, tempo_bpm: s.bpm || null },
        () => this.flash(`Your mix for ${s.title} is ready`));
    },
    useChurchTrack(f) {
      const s = this.song, plan = this.plan;
      this.startJob(`mix:${s.item_id}`, `/api/tracks/${plan.plan_id}/${s.item_id}/church`,
        { attachment_id: f.attachment_id, service_type_id: plan.service_type_id, song_title: s.title, key: s.key },
        () => {
          const fresh = this.plan.songs.find((x) => x.item_id === s.item_id);
          const src = fresh?.sources.find((x) => x.attachment_id === f.attachment_id);
          if (src && this.song?.item_id === s.item_id) this.makeMyMix(src);
        });
    },

    // --- your tracks: find, upload, transpose, compare ---------------------------
    findHint() {
      const s = this.song;
      const who = s.arrangement && !/default/i.test(s.arrangement) ? `the ${s.arrangement} arrangement` : "the original recording";
      const len = s.plan_length_sec ? `, about ${this.mmss(s.plan_length_sec)} long` : "";
      return `Look for ${who}${len}. Any key is fine — you'll move it to ${this.prettyKey(s.key)} next. Studio audio beats live recordings.`;
    },
    async search() {
      if (!this.query.trim()) return;
      this.searching = true;
      const data = await this.api(`/api/tracks/search?q=${encodeURIComponent(this.query)}`);
      this.results = data?.results || [];
      this.searching = false;
      this.searched = true;
    },
    lengthNote(r) {
      const plan = this.song.plan_length_sec;
      if (!plan || !r.duration_sec) return { text: "" };
      const d = r.duration_sec - plan;
      if (Math.abs(d) <= 10) return { text: "Same length as the plan ✓" };
      return { text: `${this.mmss(Math.abs(d))} ${d > 0 ? "longer" : "shorter"} than the plan — maybe a different edit`, warn: true };
    },
    downloaded(r) { return this.song.sources.some((x) => (x.origin_url || "").endsWith(r.video_id) && x.kind === "youtube"); },
    jobFor(key) { return this.jobs[key] || null; },
    async startJob(key, url, body, done) {
      const opts = { method: "POST" };
      if (body instanceof File) opts.body = body;
      else if (body !== undefined) { opts.headers = { "Content-Type": "application/json" }; opts.body = JSON.stringify(body); }
      const job = await this.api(url, opts);
      if (!job) return;
      this.jobs[key] = job;
      const plan = this.current;
      while (true) {
        await new Promise((r) => setTimeout(r, 1500));
        const now = await this.api(`/api/jobs/${job.id}`);
        if (!now) { delete this.jobs[key]; return; }
        if (now.state === "running") { this.jobs[key] = now; continue; }
        delete this.jobs[key];
        await this.loadPlan(plan, false, false);
        if (now.state === "failed") this.flash(now.error, true);
        else done && done(now.result);
        return;
      }
    },
    // Pick the closest recording to the plan: near the plan length first,
    // then an official/topic channel, then whatever is closest.
    bestMatch(results, planLen) {
      const score = (r) => {
        const off = planLen && r.duration_sec ? Math.abs(r.duration_sec - planLen) : 9999;
        const official = /official|vevo| - topic$/i.test(r.channel || "") ? 0 : 1;
        return [off > 15 ? 1 : 0, official, off];
      };
      return [...results].sort((a, b) => {
        const x = score(a), y = score(b);
        return x[0] - y[0] || x[1] - y[1] || x[2] - y[2];
      })[0] || null;
    },
    goodMatch(r, planLen) {
      const off = planLen && r.duration_sec ? Math.abs(r.duration_sec - planLen) : 999;
      return off <= 20 || /official|vevo| - topic$/i.test(r.channel || "");
    },
    async grab() {
      const s = this.song, key = `grab:${s.item_id}`;
      const artist = (s.author || "").split(/,|\s+and\s+|\s+&\s+/i)[0].trim();
      const q = [s.title, artist].filter(Boolean).join(" ");
      this.tab = "find";
      this.query = q;
      this.jobs[key] = { message: "Searching YouTube…" };
      const data = await this.api(`/api/tracks/search?q=${encodeURIComponent(q)}`);
      const results = data?.results || [];
      const pick = this.bestMatch(results, s.plan_length_sec);
      delete this.jobs[key];
      // A bare title is too generic to auto-pick ("At The End Of It" matches
      // unrelated songs of the same length), so only auto-grab with an artist
      // and a convincing match; otherwise show the results and let them choose.
      if (!pick || !artist || !this.goodMatch(pick, s.plan_length_sec)) {
        this.results = results;
        this.searched = true;
        if (results.length) this.flash(artist ? "Pick the take you want below." : "No artist on this song — pick the right recording below.");
        else this.flash("No YouTube results — try different words.", true);
        return;
      }
      this.startJob(key, `/api/tracks/${this.plan.plan_id}/${s.item_id}/youtube`,
        { video_id: pick.video_id, title: pick.title, channel: pick.channel, song_title: s.title },
        () => { this.flash(`Grabbed “${pick.title}”`); if (this.song?.item_id === s.item_id) this.tab = "mine"; });
    },
    download(r) {
      const s = this.song;
      this.startJob(`yt:${r.video_id}`, `/api/tracks/${this.plan.plan_id}/${s.item_id}/youtube`,
        { video_id: r.video_id, title: r.title, channel: r.channel, song_title: s.title },
        () => { this.flash("Downloaded — it's in Your tracks"); if (this.song?.item_id === s.item_id) this.tab = "mine"; });
    },
    upload(e) {
      const file = e.target.files[0];
      e.target.value = "";
      if (!file) return;
      const s = this.song;
      const q = new URLSearchParams({ filename: file.name, song_title: s.title });
      this.startJob("upload", `/api/tracks/${this.plan.plan_id}/${s.item_id}/upload?${q}`, file,
        () => { this.flash("Uploaded — it's in Your tracks"); if (this.song?.item_id === s.item_id) this.tab = "mine"; });
    },
    kindLabel(src) { return { youtube: "YouTube", upload: "Upload", transposed: "Transposed" }[src.kind] || src.kind; },
    sourceDetail(src) {
      const bits = [src.channel, this.mmss(src.duration_sec)];
      const est = src.key_estimate;
      if (est) bits.push(`sounds like ${this.prettyKey(est.key)}${est.margin < 0.05 ? " (unsure)" : ""}`);
      if (src.kind === "transposed") bits.push(`moved ${src.shift > 0 ? "up" : "down"} ${Math.abs(src.shift)}`);
      return bits.filter(Boolean).join(" · ");
    },
    churchAudio() {
      // Full mixes in key first, then files that aren't stream-only, originals last.
      const rank = (f) => (f.role === "full_mix_candidate" && f.key_check !== "mismatch") * 4
        + !f.reasons.includes("stream_only") * 2 + (f.role !== "original_reference");
      return this.song.audit.files
        .filter((f) => ["full_mix_candidate", "medley", "up_mix", "original_reference"].includes(f.role) && !f.duplicate_of)
        .sort((a, b) => rank(b) - rank(a));
    },
    shiftFor(src) { return this.shiftOverride[src.id] ?? src.needed_shift ?? 0; },
    nudge(src, d) {
      let v = this.shiftFor(src) + d;
      if (v > 11) v = 11;
      if (v < -11) v = -11;
      this.shiftOverride[src.id] = v;
    },
    keyAfter(src, shift) {
      const names = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
      const key = this.song.key || "";
      const minor = /m$/.test(key);
      const tonic = names.indexOf(key.replace(/m$/, "").replace("C#", "Db").replace("D#", "Eb").replace("G#", "Ab").replace("A#", "Bb").replace("Gb", "F#"));
      if (tonic < 0) return "";
      const off = shift - (src.needed_shift || 0);
      return names[(tonic + off + 120) % 12] + (minor ? "m" : "");
    },
    transposeLabel(src) {
      const n = this.shiftFor(src);
      if (!n) return "No move";
      return `Move ${n > 0 ? "up" : "down"} ${Math.abs(n)} to ${this.prettyKey(this.keyAfter(src, n))}`;
    },
    keyBox(src) {
      const key = this.prettyKey(this.song.key);
      const good = "bg-good-900 border-good-400/40 text-good-400", warn = "bg-warm-900 border-warm-500/40 text-warm-400", info = "bg-ink-850 border-ink-600 text-gray-200";
      const check = src.checks[src.checks.length - 1];
      const n = src.needed_shift, dir = n > 0 ? "up" : "down", amt = Math.abs(n || 0);
      const st = `semitone${amt === 1 ? "" : "s"}`;
      if (check) {
        if (src.verified) return { cls: good, title: `✓ In ${key} — matches the church track`, text: `Lined up with “${check.filename}”.` };
        if (n === 0) return { cls: info, title: `Probably in ${key}`, text: `Matched “${check.filename}”, but not strongly. Have a listen side by side.` };
        return { cls: warn, title: `${amt} ${st} ${n > 0 ? "below" : "above"} the church track`, text: `Compared with “${check.filename}”. Move it ${dir} ${amt} to get to ${key}.` };
      }
      if (src.kind === "transposed") return { cls: info, title: `Moved to ${this.prettyKey(src.target_key)}`, text: "Check it against a church track to be sure." };
      const est = this.prettyKey(src.key_estimate?.key);
      if (n === null || n === undefined) return { cls: info, title: `Sounds like ${est}`, text: "Check it against a church track to find how far to move it." };
      if (n === 0) return { cls: info, title: `Sounds like ${est} — the service key`, text: "That's an estimate from the audio. Check against a church track to be sure." };
      return { cls: warn, title: `Sounds like ${est}; the service is in ${key}`, text: `The estimate says move it ${dir} ${amt}. Checking against a church track first is more reliable.` };
    },
    compare(src) {
      const id = this.compareWith[src.id] || this.churchAudio()[0]?.attachment_id;
      const f = this.song.audit.files.find((x) => x.attachment_id === id);
      if (!f) return;
      const streamOnly = f.reasons.includes("stream_only");
      if (streamOnly && !confirm(`“${f.filename}” is stream-only in Planning Center.\n\nChecking it streams the file once (Planning Center may count that as a play). Only a 12-number pitch summary is kept — the audio is deleted straight away.\n\nGo ahead?`)) return;
      this.startJob(`src:${src.id}`, `/api/tracks/${this.plan.plan_id}/${this.song.item_id}/${src.id}/compare`,
        { attachment_id: id, service_type_id: this.plan.service_type_id, allow_stream: streamOnly },
        (r) => this.flash(r.shift === 0 ? "Same key as the church track" : `${Math.abs(r.shift)} semitones off the church track`));
    },
    transpose(src) {
      const n = this.shiftFor(src);
      const target = this.keyAfter(src, n);
      const mins = Math.ceil((src.duration_sec || 300) / 60);
      if (!confirm(`Move “${src.title}” ${n > 0 ? "up" : "down"} ${Math.abs(n)} to ${this.prettyKey(target)} in Ableton Live?\n\nLive must be open with an empty set (File → New Live Set). It records the song in real time — about ${mins} min. Don't use Live until it's done.`)) return;
      this.startJob(`src:${src.id}`, `/api/tracks/${this.plan.plan_id}/${this.song.item_id}/${src.id}/transpose`,
        { shift: n, target_key: target },
        () => { delete this.shiftOverride[src.id]; this.flash(`Moved to ${this.prettyKey(target)} — check it against a church track`); });
    },
    async removeSource(src) {
      if (!confirm(`Remove “${src.title}”? Its audio file is deleted from your music folder.`)) return;
      const ok = await this.api(`/api/tracks/${this.plan.plan_id}/${this.song.item_id}/${src.id}`, { method: "DELETE" });
      if (ok) await this.loadPlan(this.current, false, false);
    },

    // --- formatting --------------------------------------------------------------
    prettyKey(k) { return k ? k.replace(/^([A-G])b/, "$1♭").replace(/^([A-G])#/, "$1♯") : ""; },
    mmss(sec) { if (!sec) return ""; const m = Math.floor(sec / 60), s = Math.round(sec % 60); return `${m}:${String(s).padStart(2, "0")}`; },
    shortDate(d) { return d ? new Date(d + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" }).replace(",", " ·") : ""; },
    longDate(d) { return d ? new Date(d + "T12:00:00").toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" }) : ""; },
    updateSyncedLabel() {
      if (!this.syncedAt) return;
      const sec = Math.round((Date.now() - this.syncedAt) / 1000);
      this.syncedLabel = sec < 60 ? "just now"
        : sec < 3600 ? `${Math.round(sec / 60)} min ago`
        : sec < 86400 ? `${Math.round(sec / 3600)} h ago`
        : `${Math.round(sec / 86400)} d ago`;
    },
    flash(msg, error = false) {
      this.toast = msg;
      this.toastError = error;
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => (this.toast = ""), error ? 6000 : 2500);
    },
  };
}
