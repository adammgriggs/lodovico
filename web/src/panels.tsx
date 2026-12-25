// The smaller panes: pages, regions/inspector, jobs, project, shortcuts.
//
// The learning-progress drawer is not one of these panes. A button in the
// Project pane opens it, so the numbers stay one click away without taking
// space from transcription.
import { useEffect, useRef, useState } from "preact/hooks";
import { api, fetchProfiles, type Layout, type ProfileRecord, type Region, type Rights, type Source } from "./api";
import { ACTIONS, assign, bindings, clearBinding, comboFromEvent, resetKeymap, setCapturing } from "./keymap";
import { acceptRegion, bulkSuggestions, changeRegion, checkStaff, clearPageSymbols, copyAndUseProfile, correctSymbol, deleteRegion, detectLayout, detectSymbols, exportMscz, exportTraining, forgetRejections, KIND_COLOURS, KINDS, loadLayout, loadVocabulary, openProject, pageSuggestions, refresh, rejectRegion, resetReader, savePiece, saveRights, setAdapt, setReader, stepPitch, stepSymbolValue, toggleDot, toggleHeeded, useProfile, vocabulary } from "./project";
import { NOTE_LANGUAGES, spell, spellLetter } from "./notenames";
import { readingOrder, showSymbol } from "./review";
import { updateSettings } from "./settings";
import { hasPosition } from "./palette";
import { getSettings } from "./settings";
import { getState, setState, showError, toast, useStore } from "./store";
import { Workspaces } from "./workspace";
import { openLodovicoFile, LodovicoFileSection } from "./lodovicofile";
import { ProgressButton } from "./progress";
import { printedStemUp } from "./viewer/overlays";

export { PagesPanel } from "./browser";

export function LicenceBadge({ rights }: { rights: Rights | null }) {
  if (!rights) return <span class="badge unknown" title="No licence recorded for this source (set it in the Project pane)">licence?</span>;
  const nc = rights.commercial === false;
  return <span class={`badge${nc ? " nc" : rights.licence === "unknown" ? " unknown" : ""}`}
    title={`${rights.licence}${rights.attribution ? ` · ${rights.attribution}` : ""}${nc ? " · not for commercial use" : ""}`}>{rights.licence}{nc ? " · NC" : ""}</span>;
}

// ---------------------------------------------------------------- regions
function RegionEditor({ r }: { r: Region }) {
  const [label, setLabel] = useState(r.label);
  useEffect(() => setLabel(r.label), [r.id, r.label]);
  const commitLabel = () => {
    if (label !== r.label) changeRegion(r, { label }, "rename region");
  };
  return (
    <div class="editor" data-testid="region-editor">
      <h4>Region {r.id}</h4>
      <label>Label <input value={label} maxLength={200} onInput={(e) => setLabel((e.target as HTMLInputElement).value)} onBlur={commitLabel}
        onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); if (e.key === "Escape") setLabel(r.label); }} data-testid="region-label" /></label>
      {r.status === "suggested" && (
        <div class="row" data-testid="suggestion-actions">
          <small>Suggested{r.origin ? ` by ${r.origin}` : ""}, {Math.round((r.confidence ?? 0) * 100)}% sure</small>
          <button onClick={() => acceptRegion(r)} title="Accept (A)" data-testid="accept">Accept</button>
          <button onClick={() => rejectRegion(r)} title="Reject (X)" data-testid="reject">Reject</button>
        </div>
      )}
      <label>Kind <select value={r.kind} onChange={(e) => changeRegion(r, { kind: (e.target as HTMLSelectElement).value }, "change kind")} data-testid="region-kind">
        {KINDS.map((k) => <option value={k}>{k}</option>)}
      </select></label>
      {r.kind === "symbol" && (
        <label>Symbol <select value={r.cls || "other"} onChange={(e) => correctSymbol(r, { cls: (e.target as HTMLSelectElement).value }, "change symbol type")} data-testid="region-cls">
          {Object.entries(vocabulary()?.symbol_classes || { [r.cls || "other"]: { label: r.cls || "other", mei: "" } }).map(([k, v]) => <option value={k}>{v.label}</option>)}
        </select></label>
      )}
      {r.kind === "symbol" && <SymbolCorrection r={r} />}
      <label>Reading direction
        <span class="row">
          <button onClick={() => changeRegion(r, { rotate: ((r.rotate - 90) % 360 + 360) % 360 }, "turn region")} title="Turn left 90°">⟲</button>
          <NumberField value={r.rotate} min={0} max={359.99} onCommit={(v) => changeRegion(r, { rotate: ((v % 360) + 360) % 360 }, "turn region")} />°
          <button onClick={() => changeRegion(r, { rotate: (r.rotate + 90) % 360 }, "turn region")} title="Turn right 90°">⟳</button>
        </span>
      </label>
      <div class="grid4">
        {(["x", "y", "w", "h"] as const).map((k) => (
          <label>{k}<NumberField value={r[k]} min={k === "w" || k === "h" ? 1 : 0} max={1e6}
            onCommit={(v) => { const b: any = { x: r.x, y: r.y, w: r.w, h: r.h }; b[k] = Math.round(v); changeRegion(r, { box: [b.x, b.y, b.w, b.h] }, "change region size"); }} /></label>
        ))}
      </div>
      <button class="danger" onClick={() => deleteRegion(r)}>Delete region</button>
    </div>
  );
}

// The reading of one symbol and its corrections (GAB-10).
function SymbolCorrection({ r }: { r: Region }) {
  const rd = useStore((s) => (s.reading?.page === r.page_id ? s.reading.symbols[r.id] : undefined));
  const noteLanguage = useStore((s) => s.noteLanguage);
  const cls = r.cls || "";
  const pitched = hasPosition(cls);
  const isNote = cls.startsWith("note.");
  const isAcc = cls.startsWith("accid.");
  const when = r.edited ? new Date(r.edited).toLocaleString() : "";
  const prov = r.origin && r.origin !== "user" && !r.origin.startsWith("user-")
    ? `Found by ${r.origin}${r.confidence != null ? ` (${Math.round(r.confidence * 100)}%)` : ""}${r.edited ? `, corrected ${when}` : ""}${r.was ? ` — was ${r.was}` : ""}`
    : `Added by you${when ? ` ${when}` : ""}${r.origin === "user-click" ? " (box placed by a click)" : ""}`;
  return (
    <div class="correction" data-testid="symbol-correction">
      <p class="reading" data-testid="symbol-reading">
        {rd == null ? "Reading…" : rd.staff == null ? "Not on a staff that was found." :
          isNote ? <>Reads <b>{rd.pname ? spell(rd.pname, rd.oct, rd.accid_ges, noteLanguage) : (rd.pitch || "?")}</b> · staff {rd.staff}, position {rd.pos}{rd.how === "user" ? " (set by you)" : ""}{rd.unsure ? " · unsure" : ""}</>
          : isAcc ? <>{rd.pname ? <><b>{spellLetter(rd.pname, noteLanguage)}</b> · </> : null}Staff {rd.staff}, position {rd.pos}{rd.how === "user" ? " (set by you)" : ""} · {accidentalReading(rd, r)}</>
          : <>Staff {rd.staff}{rd.pitch ? ` · ${rd.pitch}` : ""}</>}
      </p>
      <div class="row">
        {pitched && <>
          <button onClick={() => stepPitch(r, 1)} title="One step up (↑)" data-testid="pitch-up">▲</button>
          <button onClick={() => stepPitch(r, -1)} title="One step down (↓)" data-testid="pitch-down">▼</button>
          {r.pos != null && <button onClick={() => correctSymbol(r, { pos: null }, "measured pitch")} title="Back to the measured position (M)">Measured</button>}
        </>}
        {(isNote || cls.startsWith("rest.")) && <>
          <button onClick={() => stepSymbolValue(r, -1)} title="Longer value (Alt+↑)">Longer</button>
          <button onClick={() => stepSymbolValue(r, 1)} title="Shorter value (Alt+↓)">Shorter</button>
        </>}
        {isNote && <button onClick={() => toggleDot(r, Math.max(6, Math.min(r.w, r.h)), rd?.y)} title="Add or remove a dot after this note (D)" data-testid="toggle-dot">Dot</button>}
        {/^(note\.(minima|semiminima|fusa|semifusa))(\.colored)?$/.test(cls) && (
          <button onClick={() => {
            // Use the stored stem if the person already flipped it; otherwise
            // read the printed box, and if that cannot be told, stems on the
            // middle line and below usually go up.
            const currentUp = printedStemUp(r, rd?.y) ?? ((r.pos ?? rd?.pos ?? 4) <= 4);
            correctSymbol(r, { stem_up: !currentUp }, "flip stem");
          }} title="Turn the stem the other way" data-testid="flip-stem">Flip stem</button>
        )}
        {isAcc && <label class="toggle" title="Heeded: it changes the sounding pitch (F)">
          <input type="checkbox" checked={(r.heeded ?? rd?.heeded ?? true) !== false} onChange={() => toggleHeeded(r)} data-testid="heeded" />Heeded</label>}
      </div>
      {isAcc && (
        <div class="row" data-testid="key-signature-choice">
          <span>Key signature</span>
          <label class="toggle" title="Use Lodovico's automatic reading of this accidental.">
            <input type="radio" name={`keysig-${r.id}`} checked={r.key_signature == null}
              onChange={() => correctSymbol(r, { key_signature: null }, "follow Lodovico's reading")}
              data-testid="keysig-auto" />
            Follow Lodovico's reading</label>
          <label class="toggle" title="Treat this accidental as part of the key signature, even if the automatic reading would not.">
            <input type="radio" name={`keysig-${r.id}`} checked={r.key_signature === true}
              onChange={() => correctSymbol(r, { key_signature: true }, "mark key signature")}
              data-testid="keysig-yes" />
            Key signature</label>
          <label class="toggle" title="This accidental is not part of the key signature. It applies to the note that follows it.">
            <input type="radio" name={`keysig-${r.id}`} checked={r.key_signature === false}
              onChange={() => correctSymbol(r, { key_signature: false }, "mark not key signature")}
              data-testid="keysig-no" />
            Not key signature</label>
        </div>
      )}
      <div class="row" data-testid="intent-choice">
        <label class="toggle" title="Lodovico read the page wrongly. This correction can teach the staff reader.">
          <input type="radio" name={`intent-${r.id}`} checked={(r.intent || "reading") === "reading" && !!r.edited}
            onChange={() => correctSymbol(r, { intent: "reading" }, "Lodovico misread this")} data-testid="intent-reading" />
          Lodovico misread this</label>
        <label class="toggle" title="The print or manuscript is wrong. This is an editorial change and is never used to train the reader.">
          <input type="radio" name={`intent-${r.id}`} checked={r.intent === "emendation"}
            onChange={() => correctSymbol(r, { intent: "emendation" }, "the source is wrong")} data-testid="intent-emendation" />
          The source is wrong</label>
      </div>
      {(r.cls || "").startsWith("clef.") && <label class="toggle" title="A real change of clef in the middle of the piece. Linking does not overwrite it, and changing it does not change the other staves.">
        <input type="checkbox" data-testid="clef-change" checked={!!r.clef_change}
          onChange={(e) => correctSymbol(r, { clef_change: (e.target as HTMLInputElement).checked }, (e.target as HTMLInputElement).checked ? "mark clef change" : "link this clef")} />
        Deliberate clef change</label>}
      {rd?.staff != null && <button type="button" data-testid="check-staff" title="A checked staff is a reading you accept. It is kept, and it can teach the staff reader if adaptation is on."
        onClick={() => checkStaff(r.page_id, rd.staff as number, true)}>Mark staff {rd.staff} checked</button>}
      <small class="prov" data-testid="provenance">{prov}{r.intent === "emendation" ? " — the source is wrong (not used for training)" : r.intent === "reading" ? " — Lodovico misread this" : ""}</small>
      <ReadingFlags regionId={r.id} />
    </div>
  );
}

/** What the Regions pane says about a selected accidental: signature, source, and whether the owner set it. */
function accidentalReading(rd: { role?: string; heeded?: boolean | null }, r: Region): string {
  const ownerSet = r.key_signature != null || r.heeded != null;
  let what: string;
  if (rd.role === "signature") what = "key signature";
  else if (rd.role === "unlikely" || r.key_signature === false) what = "not a key signature";
  else what = rd.heeded === false ? "unheeded" : "heeded";
  // When the owner said it is not a signature, also say whether it is heeded on its note.
  const heededBit = r.key_signature === false ? ` · ${rd.heeded === false ? "unheeded" : "heeded"}` : "";
  return `${what}${ownerSet ? " (set by you)" : ""}${heededBit}`;
}

/** Flags for the selected symbol, so a misread key-signature flat is visible. */
function ReadingFlags({ regionId }: { regionId: string }) {
  const flags = useStore((s) => (s.reading?.flags || []).filter((f) => f.region === regionId));
  if (!flags.length) return null;
  return (
    <ul class="reading-flags" data-testid="reading-flags">
      {flags.map((f) => <li key={f.code + f.message}>{f.message}</li>)}
    </ul>
  );
}

function NumberField({ value, min, max, onCommit }: { value: number; min: number; max: number; onCommit: (v: number) => void }) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = () => {
    const v = Number(text);
    if (!Number.isFinite(v) || v < min || v > max) {
      toast(`Please enter a number from ${min} to ${max}.`);
      setText(String(value));
      return;
    }
    if (v !== value) onCommit(v);
  };
  return <input class="num" value={text} inputMode="decimal" onInput={(e) => setText((e.target as HTMLInputElement).value)} onBlur={commit}
    onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />;
}

/** Edit the selected underlay syllable: text, hyphen, and a free split. */
function UnderlayEditor() {
  const project = useStore((s) => s.project);
  const syllableId = useStore((s) => s.syllableId);
  const syl = project?.underlay?.find((s) => s.id === syllableId) || null;
  const [text, setText] = useState(syl?.text || "");
  useEffect(() => setText(syl?.text || ""), [syl?.id, syl?.text]);
  if (!project || !syl) return null;
  const save = (body: Record<string, unknown>) =>
    api("PATCH", `/api/p/${project.handle}/underlay/${syl.id}`, body).then(() => refresh()).catch(showError);
  return (
    <div class="editor" data-testid="underlay-editor">
      <h4>Underlay syllable {syl.id}</h4>
      <p class="hint">The printed breaks are kept as they stand. Join or split freely; modern hyphenation is not applied.</p>
      <label>Text <input data-testid="underlay-text" value={text} maxLength={80}
        onInput={(e) => setText((e.target as HTMLInputElement).value)}
        onBlur={() => { if (text !== syl.text) save({ text }); }}
        onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} /></label>
      <label class="toggle"><input type="checkbox" checked={!!syl.hyphen_after} data-testid="underlay-hyphen"
        onChange={(e) => save({ hyphen_after: (e.target as HTMLInputElement).checked })} />Hyphen after this syllable</label>
      <label class="toggle"><input type="checkbox" checked={!!syl.extends_word} data-testid="underlay-extends"
        onChange={(e) => save({ extends_word: (e.target as HTMLInputElement).checked })} />Continues the same word</label>
      <div class="row">
        <button data-testid="underlay-split" onClick={() => {
          const at = Math.max(1, Math.floor((text || syl.text).length / 2));
          save({ split_at: at });
        }}>Split in two</button>
        <small>{syl.note_id ? `Attached to ${syl.note_id}` : "Not attached to a note"}</small>
      </div>
    </div>
  );
}

export function RegionsPanel() {
  const project = useStore((s) => s.project);
  const pageId = useStore((s) => s.pageId);
  const regionId = useStore((s) => s.regionId);
  const reviewShow = useStore((s) => s.reviewShow);
  const reviewClass = useStore((s) => s.reviewClass);
  const noteLanguage = useStore((s) => s.noteLanguage);
  const layoutVersion = useStore((s) => s.layoutVersion);
  const [minConf, setMinConf] = useState(0.8);
  const [layout, setLayout] = useState<Layout | null>(null);
  const [, setVocabReady] = useState(0);
  const [profiles, setProfiles] = useState<ProfileRecord[]>([]);
  const [newProfileName, setNewProfileName] = useState("");
  const listRef = useRef<HTMLUListElement>(null);
  useEffect(() => void loadVocabulary().then(() => setVocabReady(1)).catch(() => undefined), []);
  useEffect(() => {
    let stop = false;
    fetchProfiles().then((list) => { if (!stop) setProfiles(list); }).catch(() => { if (!stop) setProfiles([]); });
    return () => { stop = true; };
  }, [project?.handle, project?.profile_id]);
  useEffect(() => {
    const page = project?.pages.find((p) => p.id === pageId);
    if (!page) { setLayout(null); return; }
    let stop = false;
    loadLayout(page).then((L) => { if (!stop) setLayout(L); }).catch(() => { if (!stop) setLayout(null); });
    return () => { stop = true; };
  }, [project?.handle, pageId, layoutVersion]);
  useEffect(() => {
    listRef.current?.querySelector("li.on")?.scrollIntoView({ block: "nearest" });
  }, [regionId]);
  if (!project || !pageId) return <div class="empty">No page selected.</div>;
  const regions = project.regions.filter((r) => r.page_id === pageId);
  const sel = regions.find((r) => r.id === regionId);
  const nSugg = pageSuggestions(pageId).length;
  const nRejected = project.pages.find((p) => p.id === pageId)?.rejected ?? 0;
  const nSymbols = regions.filter((r) => r.kind === "symbol").length;
  return (
    <div class="regions">
      <div class="suggest-bar" data-testid="suggest-bar">
        <button onClick={() => detectLayout([pageId])} title="Find staves and suggest regions on this page (Shift+D)">Find staves</button>
        <button onClick={() => detectLayout()} title="Find staves on the working set">Working set</button>
        <button onClick={() => detectSymbols([pageId])} data-testid="detect-symbols-panel"
          title="Suggest notation symbols along the staves found">Find symbols</button>
        <label class="toggle">Reader
          <select data-testid="recogniser" value={project.reader?.recogniser || "detector"}
            onChange={(e) => setReader({ recogniser: (e.target as HTMLSelectElement).value as "detector" | "staff-ctc" })}>
            <option value="detector">Symbol boxes</option>
            <option value="staff-ctc">Whole staff</option>
          </select>
        </label>
        <label class="toggle" title="The recognition weights this project uses. Switching does not copy or train anything.">
          Profile
          <select data-testid="project-profile" value={project.profile_id || "base"}
            onChange={(e) => useProfile((e.target as HTMLSelectElement).value)}>
            {(profiles.length ? profiles : [{ id: "base", name: "Base (shipped readers)", read_only: true }]).map((p) => (
              <option value={p.id}>{p.name}{p.read_only ? " (read only)" : ""}</option>
            ))}
          </select>
        </label>
        <label class="toggle" title="Make a new profile as a copy of the current one, then point this project at the copy.">
          New profile
          <input data-testid="new-profile-name" value={newProfileName} maxLength={200}
            placeholder="Name"
            onInput={(e) => setNewProfileName((e.target as HTMLInputElement).value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                void copyAndUseProfile(newProfileName).then((ok) => { if (ok) setNewProfileName(""); });
              }
            }} />
        </label>
        <button type="button" data-testid="copy-profile" title="Copy the current profile under that name and use the copy"
          onClick={() => void copyAndUseProfile(newProfileName).then((ok) => { if (ok) setNewProfileName(""); })}>
          Copy profile</button>
        <label class="toggle" title="Off unless you turn it on. After you correct a misreading, Lodovico adapts a private copy of the whole-staff reader. The original is never changed. A change you mark as 'the source is wrong' is not used. If this project is still on the base profile, a copy is made first.">
          <input type="checkbox" data-testid="learn-recogniser" checked={!!project.reader?.learn}
            onChange={(e) => setAdapt((e.target as HTMLInputElement).checked)} />
          Adapt this project</label>
        {project.reader?.adapted && <button type="button" class="quiet" data-testid="reset-recogniser" onClick={() => resetReader()}>Reset reader</button>}
        {project.reader?.fallback && <p class="hint" data-testid="reader-fallback">{project.reader.fallback}</p>}
        {nSugg > 0 && <>
          <span>{nSugg} suggestion(s):</span>
          <button onClick={() => bulkSuggestions("accept", pageId, minConf)} data-testid="accept-all">Accept ≥</button>
          <select value={String(minConf)} onChange={(e) => setMinConf(Number((e.target as HTMLSelectElement).value))} data-testid="min-conf">
            {[0.9, 0.8, 0.6, 0.4, 0].map((v) => <option value={String(v)}>{Math.round(v * 100)}%</option>)}
          </select>
          <button onClick={() => { if (confirm(`Reject all ${nSugg} suggestion(s) on this page?`)) bulkSuggestions("reject", pageId); }} data-testid="reject-all">Reject all</button>
        </>}
        {nRejected > 0 && <button class="quiet" data-testid="forget-rejected" onClick={() => forgetRejections(pageId)}
          title="Rejected suggestions are not suggested again. Click to let detection suggest them again.">{nRejected} rejected · forget</button>}
        {(nSymbols > 0 || nRejected > 0) && <button class="danger quiet" data-testid="clear-page-symbols"
          title="Remove every symbol on this page, and forget its rejections, so Find symbols can read the page again. Staves stay. Ctrl+Z puts the symbols back."
          onClick={() => {
            const bits: string[] = [];
            if (nSymbols) bits.push(`${nSymbols} symbol(s)`);
            if (nRejected) bits.push(`${nRejected} rejection(s)`);
            if (confirm(`Clear ${bits.join(" and ")} on this page? Staves stay. You can undo this.`)) void clearPageSymbols(pageId);
          }}>Clear page symbols</button>}
        <label class="toggle">Show
          <select data-testid="review-filter" value={reviewShow} onChange={(e) => setState({ reviewShow: (e.target as HTMLSelectElement).value as typeof reviewShow })}>
            <option value="all">All</option>
            <option value="unreviewed">Unreviewed</option>
            <option value="suggested">Suggested</option>
            <option value="class">One class</option>
          </select>
        </label>
        {reviewShow === "class" && <select data-testid="review-class" value={reviewClass} onChange={(e) => setState({ reviewClass: (e.target as HTMLSelectElement).value })}>
          <option value="">Any class</option>
          {[...new Set(regions.filter((r) => r.kind === "symbol" && r.cls).map((r) => r.cls as string))].sort().map((c) => <option value={c}>{c}</option>)}
        </select>}
        <label class="toggle" title="How note names are written on the page. English is the usual names (C, D, E). The others are the names LilyPond uses.">Names
          <select data-testid="note-language" value={noteLanguage} onChange={(e) => {
            const id = (e.target as HTMLSelectElement).value;
            setState({ noteLanguage: id });
            updateSettings((s) => { s.noteLanguage = id; });
          }}>
            {NOTE_LANGUAGES.map((n) => <option value={n.id}>{n.label}</option>)}
          </select>
        </label>
      </div>
      {sel ? <RegionEditor r={sel} /> : <p class="hint">Choose the Draw tool (R) and drag on the page to mark a region. A accepts the symbol in the list and moves to the next; X rejects it and moves on. S goes to the next symbol. H hides the boxes. O shows or hides the score overlay. To add a symbol the reader missed, choose Add symbol (E), pick its type in the palette and click it on the page.</p>}
      <UnderlayEditor />
      <ul class="region-scroll" data-testid="region-list" ref={listRef}>
        {[...readingOrder(regions, layout).filter((r) => r.id === regionId || showSymbol(r, reviewShow, reviewClass)),
          ...regions.filter((r) => r.kind !== "symbol")].map((r) => (
          <li class={`${r.id === regionId ? "on" : ""}${r.status === "suggested" ? " suggested" : ""}`} onClick={() => setState({ regionId: r.id, followSymbol: true })} data-region={r.id}>
            <i style={{ background: KIND_COLOURS[r.kind] }} />
            {r.label || (r.kind === "symbol" ? r.cls : r.kind)} <small>{r.id}{r.rotate ? ` · ${r.rotate}°` : ""}{r.status === "suggested" ? ` · ${Math.round((r.confidence ?? 0) * 100)}%?` : ""}</small>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------- jobs
export function JobsPanel() {
  const jobs = useStore((s) => s.jobs);
  const connected = useStore((s) => s.connected);
  const list = Object.values(jobs).sort((a, b) => b.created - a.created).slice(0, 50);
  return (
    <div class="jobs" data-testid="jobs">
      {!connected && <p class="warn">Live updates are reconnecting…</p>}
      {!list.length && <p class="hint">Imports and other long tasks show their progress here.</p>}
      {list.map((j) => (
        <div class={`job ${j.status}`} data-job={j.id}>
          <div><b>{j.title}</b> <small>{j.status}</small></div>
          {j.status === "running" && j.total > 0 && <progress max={j.total} value={j.done} />}
          {j.message && j.status === "running" && <small>{j.message}</small>}
          {j.error && <p class="err">{j.error.message}{j.error.hint ? ` ${j.error.hint}` : ""}</p>}
          {j.status === "done" && j.result?.summary && <small>{j.result.summary}</small>}
          {(j.status === "running" || j.status === "queued") && (
            <button onClick={() => api("POST", `/api/jobs/${j.id}/cancel`).catch(showError)}>Cancel</button>
          )}
        </div>
      ))}
    </div>
  );
}

// Export drawn, accepted and corrected symbols (with their provenance) as training data.
function ExportSection() {
  const pageId = useStore((s) => s.pageId);
  const pieces = useStore((s) => s.project?.pieces || []);
  const [scope, setScope] = useState<"page" | "working" | "piece" | "all">("working");
  const [piece, setPiece] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <section data-testid="export-mscz">
      <h4>Export</h4>
      <p class="hint">A MuseScore 3 file (.mscz) of the current reading: one staff, with the clef, time and key signatures, notes and rests, including your corrections. Open it in MuseScore 3.6 (not MuseScore 4). Breves and longs are written as themselves, not as tied whole notes.</p>
      <div class="row">
        <label class="toggle"><input type="radio" name="mscz-scope" checked={scope === "page"} onChange={() => setScope("page")} />This page</label>
        <label class="toggle"><input type="radio" name="mscz-scope" checked={scope === "working"} onChange={() => setScope("working")} />Working set</label>
        <label class="toggle"><input type="radio" name="mscz-scope" checked={scope === "piece"} onChange={() => setScope("piece")} />One piece</label>
        <label class="toggle"><input type="radio" name="mscz-scope" checked={scope === "all"} onChange={() => setScope("all")} />Every page</label>
      </div>
      {scope === "piece" && (
        <label>Piece
          <select data-testid="export-piece" value={piece} onChange={(e) => setPiece((e.target as HTMLSelectElement).value)}>
            <option value="">Choose a piece</option>
            {pieces.map((p) => <option value={p.id}>{p.name}</option>)}
          </select>
        </label>
      )}
      <button disabled={busy || (scope === "page" && !pageId) || (scope === "piece" && !piece)} data-testid="export-mscz-btn"
        onClick={async () => {
          setBusy(true);
          try {
            await exportMscz(scope === "page" ? { page: pageId } : scope === "working" ? { working: true } : scope === "piece" ? { piece } : null);
          } finally { setBusy(false); }
        }}>
        {busy ? "Exporting…" : "Export MuseScore 3 (.mscz)…"}
      </button>
    </section>
  );
}

function TrainingSection() {
  const [out, setOut] = useState("");
  const [nc, setNc] = useState(false);
  return (
    <section data-testid="training">
      <h4>Training data</h4>
      <p class="hint">Exports what you drew, accepted and corrected on the working set (and what you rejected, as “not this” boxes), with each image's licence, to a folder outside the project. Pages left out of the working set are not included.</p>
      <label>Folder <input value={out} placeholder="/full/path/to/dataset" onInput={(e) => setOut((e.target as HTMLInputElement).value)} data-testid="training-out" /></label>
      <label class="toggle"><input type="checkbox" checked={nc} onChange={() => setNc(!nc)} />Include non-commercial images</label>
      <button disabled={!out.trim()} onClick={() => exportTraining(out.trim(), nc)} data-testid="training-export">Export training data</button>
    </section>
  );
}

// ---------------------------------------------------------------- project
async function uploadFiles(files: FileList | File[], pages: string, holding: string) {
  const h = getState().project?.handle;
  if (!h) return;
  const ids: string[] = [];
  for (const f of Array.from(files)) {
    try {
      const r = await api<any>("PUT", `/api/p/${h}/upload?name=${encodeURIComponent(f.name)}`, undefined, { raw: f, timeout: 30 * 60_000 });
      ids.push(r.upload);
    } catch (e) {
      showError(e);
    }
  }
  if (ids.length) {
    await api("POST", `/api/p/${h}/import/uploads`, { uploads: ids, pages: pages || null, holding: holding || null }).catch(showError);
    toast(`Importing ${ids.length} file(s); progress is in the Jobs pane.`, "", "info");
  }
}

function PieceFields() {
  const project = useStore((s) => s.project);
  const piece = project?.summary?.piece || {};
  const [form, setForm] = useState<any>({});
  const loaded = JSON.stringify(piece) + "\n" + (project?.summary?.title || "");
  useEffect(() => {
    const p = project?.summary?.piece || {};
    setForm({
      title: project?.summary?.title || "",
      composer: p.composer || "",
      parts: p.parts ?? "",
      part: p.part || "",
      imprint: p.imprint || "",
      year: p.year || "",
      place: p.place || "",
      library: p.library || "",
      shelfmark: p.shelfmark || "",
      notes: p.notes || "",
      language: p.language || "Latin",
    });
  }, [project?.handle, loaded]);
  if (!project) return null;
  const set = (key: string) => (e: Event) => setForm((f: any) => ({ ...f, [key]: (e.target as HTMLInputElement).value }));
  return (
    <section data-testid="piece-fields">
      <h4>This piece</h4>
      <p class="hint">Saved with the project, written into the MEI header, and (title, composer and part) into a MuseScore file.</p>
      <label>Title <input data-testid="piece-title" value={form.title || ""} onInput={set("title")} /></label>
      <label>Composer <input data-testid="piece-composer" value={form.composer || ""} onInput={set("composer")} /></label>
      <label>Number of parts <input data-testid="piece-parts" inputMode="numeric" value={form.parts ?? ""} onInput={set("parts")} /></label>
      <label>Voice or part name <input data-testid="piece-part" value={form.part || ""} onInput={set("part")} placeholder="Canto" /></label>
      <label>Print <input data-testid="piece-imprint" value={form.imprint || ""} onInput={set("imprint")} /></label>
      <label>Year <input data-testid="piece-year" value={form.year || ""} onInput={set("year")} /></label>
      <label>Place <input data-testid="piece-place" value={form.place || ""} onInput={set("place")} /></label>
      <label>Library <input data-testid="piece-library" value={form.library || ""} onInput={set("library")} /></label>
      <label>Shelfmark <input data-testid="piece-shelfmark" value={form.shelfmark || ""} onInput={set("shelfmark")} /></label>
      <label>Notes <textarea data-testid="piece-notes" rows={3} value={form.notes || ""} onInput={set("notes")} /></label>
      <label>Language of the underlay <input data-testid="piece-language" value={form.language || "Latin"} onInput={set("language")} placeholder="Latin" /></label>
      <button data-testid="piece-save" onClick={() => {
        const parts = String(form.parts || "").trim();
        savePiece({
          title: form.title || "", composer: form.composer || "", part: form.part || "",
          imprint: form.imprint || "", year: form.year || "", place: form.place || "",
          library: form.library || "", shelfmark: form.shelfmark || "", notes: form.notes || "",
          language: form.language || "Latin",
          parts: parts ? Number(parts) : null,
        });
      }}>Save piece details</button>
    </section>
  );
}

export function ProjectPanel() {
  const project = useStore((s) => s.project);
  const [path, setPath] = useState(getSettings().lastProject || "");
  const [title, setTitle] = useState("");
  const [recent, setRecent] = useState<any[]>([]);
  const [lib, setLib] = useState<any[]>([]);
  const [iiif, setIiif] = useState("");
  const [pages, setPages] = useState("");
  const [paths, setPaths] = useState("");
  const [importSource, setImportSource] = useState("");
  const [drag, setDrag] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    api<any[]>("GET", "/api/recent").then(setRecent).catch(() => undefined);
    api<any[]>("GET", "/api/library").then(setLib).catch(() => undefined);
  }, [project?.handle]);
  const h = project?.handle;
  return (
    <div class="projectpane" data-testid="projectpane"
      onDragOver={(e) => { if (e.dataTransfer?.types?.includes("Files")) { e.preventDefault(); setDrag(true); } }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => { setDrag(false); const f = e.dataTransfer?.files?.[0]; if (f) { e.preventDefault(); openLodovicoFile(f); } }}>
      {drag && <div class="dropnote" data-testid="drop-note">Drop a .lodovico file to open it as a new project</div>}
      <section>
        <h4>Project</h4>
        {project ? (
          <p data-testid="project-title"><b>{project.summary?.title || "(untitled)"}</b><br /><small>{project.summary?.path}</small><br />
            <small>{project.pages.length} page(s), {(project.holdings || []).length} source(s), {(project.books || []).length} book(s), {(project.working || []).length} in the working set</small></p>
        ) : <p class="hint">Type the folder of a project to open, or a new folder name to create one.</p>}
        <label>Folder <input value={path} onInput={(e) => setPath((e.target as HTMLInputElement).value)} placeholder="C:\Users\me\Lodovico\Petrucci" data-testid="project-path" /></label>
        <label>Title (new projects) <input value={title} onInput={(e) => setTitle((e.target as HTMLInputElement).value)} data-testid="project-title-input" /></label>
        <div class="row">
          <button disabled={!path.trim()} onClick={() => openProject(path.trim())} data-testid="open-project">Open</button>
          <button disabled={!path.trim()} onClick={() => openProject(path.trim(), true, title)} data-testid="create-project">Create</button>
        </div>
        {!!recent.length && (
          <details>
            <summary>Recent projects</summary>
            <ul class="recent">{recent.map((r) => <li><a href="#" onClick={(e) => { e.preventDefault(); setPath(r.path); openProject(r.path); }}>{r.title || r.path}</a><br /><small>{r.path}</small></li>)}</ul>
          </details>
        )}
      </section>
      <LodovicoFileSection />
      {h && (
        <section>
          <h4>Add pages</h4>
          <p class="hint">Each file becomes a book, named after the file. Pages are numbered in order and added to the working set. Choose a piece in the Pages pane when you only want to read a few.</p>
          <label>Into source
            <select data-testid="import-source" value={importSource || project?.holdings?.[0]?.id || ""} onChange={(e) => setImportSource((e.target as HTMLSelectElement).value)}>
              {(project?.holdings || []).map((s) => <option value={s.id}>{s.name} ({s.kind === "manuscript" ? "manuscript" : "print"})</option>)}
            </select>
          </label>
          <label>Pages to take (optional) <input value={pages} onInput={(e) => setPages((e.target as HTMLInputElement).value)} placeholder="e.g. 1-5,8" data-testid="import-pages" /></label>
          <div class="row">
            <input type="file" multiple ref={fileRef} accept=".png,.jpg,.jpeg,.tif,.tiff,.pdf,image/*,application/pdf" style={{ display: "none" }}
              onChange={(e) => { const f = (e.target as HTMLInputElement).files; if (f?.length) uploadFiles(f, pages, importSource || project?.holdings?.[0]?.id || ""); (e.target as HTMLInputElement).value = ""; }} data-testid="file-input" />
            <button onClick={() => fileRef.current?.click()}>Choose files…</button>
          </div>
          <label>Or files on this computer (one path per line)
            <textarea rows={2} value={paths} onInput={(e) => setPaths((e.target as HTMLTextAreaElement).value)} /></label>
          <button disabled={!paths.trim()} onClick={() => api("POST", `/api/p/${h}/import/paths`, { files: paths.split(/\r?\n/).map((x) => x.trim()).filter(Boolean), pages: pages || null, holding: importSource || project?.holdings?.[0]?.id || null }).then(() => toast("Import started; see the Jobs pane.", "", "info")).catch(showError)}>Import these</button>
          <label>Or a IIIF manifest / image link <input value={iiif} onInput={(e) => setIiif((e.target as HTMLInputElement).value)} placeholder="https://…/manifest.json" data-testid="iiif-url" /></label>
          <button disabled={!iiif.trim()} onClick={() => api("POST", `/api/p/${h}/import/iiif`, { url: iiif.trim(), pages: pages || null, holding: importSource || project?.holdings?.[0]?.id || null }).then(() => toast("IIIF import started; see the Jobs pane.", "", "info")).catch(showError)} data-testid="iiif-import">Import from IIIF</button>
          {!!lib.length && (
            <details data-testid="demo-library">
              <summary>Demo library</summary>
              <ul class="recent">{lib.map((e) => (
                <li><b>{e.title}</b><br /><small>{e.holder}, {e.shelfmark}</small><br />
                  <small>Licence: {e.rights?.note || e.rights?.licence}. At most {e.max_pages} pages at a time.</small><br />
                  <button onClick={() => api("POST", `/api/p/${h}/import/iiif`, { url: e.manifest, pages: pages || null, holding: importSource || project?.holdings?.[0]?.id || null }).then(() => toast(`Importing ${pages || e.default_pages} from the library; see the Jobs pane.`, "", "info")).catch(showError)}
                    data-testid={`library-${e.id}`}>Import pages {pages || e.default_pages}</button></li>))}</ul>
            </details>
          )}
        </section>
      )}
      {h && <PieceFields />}
      {h && <RightsSection sources={project!.sources || []} />}
      {h && (
        <section>
          <h4>Check</h4>
          <div class="row">
            <button onClick={() => api("POST", `/api/p/${h}/validate`, { repair: false }).catch(showError)}>Check project</button>
            <button onClick={() => { if (confirm("Repair the project? Anything removed is kept in the 'recovered' folder.")) api("POST", `/api/p/${h}/validate`, { repair: true }).catch(showError); }}>Check and repair</button>
            <button onClick={() => refresh()}>Reload</button>
          </div>
        </section>
      )}
      {h && <ExportSection />}
      {h && <TrainingSection />}
      {h && (
        <section data-testid="progress-entry">
          <h4>Learning progress</h4>
          <p class="hint">Opens a drawer of recognition counts, accuracy over time, and the symbols the reader still confuses. It stays closed while you transcribe.</p>
          <ProgressButton />
        </section>
      )}
      <WorkspaceSection />
      <AboutSection />
    </div>
  );
}

function RightsSection({ sources }: { sources: Source[] }) {
  const [sel, setSel] = useState<string>("all");
  const [lic, setLic] = useState("PDM-1.0");
  const [attr, setAttr] = useState("");
  const [url, setUrl] = useState("");
  const [, setVocabReady] = useState(0);
  useEffect(() => void loadVocabulary().then(() => setVocabReady(1)).catch(() => undefined), []);
  const lics = vocabulary()?.licences || {};
  return (
    <section class="rights" data-testid="rights">
      <h4>Sources and licences</h4>
      <p class="hint">Every source keeps its licence; images that are not cleared for commercial use are marked and left out of training data unless you allow them.</p>
      <table>
        <tbody>
          {sources.map((x) => (
            <tr><td><small>{x.id}</small></td><td>{x.name}</td><td><LicenceBadge rights={x.rights} />{x.rights?.attribution ? <><br /><small>{x.rights.attribution}</small></> : null}</td></tr>
          ))}
        </tbody>
      </table>
      <details>
        <summary>Record a licence</summary>
        <label>For <select value={sel} onChange={(e) => setSel((e.target as HTMLSelectElement).value)} data-testid="rights-source">
          <option value="all">all sources</option>
          {sources.map((x) => <option value={x.id}>{x.id} · {x.name}</option>)}
        </select></label>
        <label>Licence <select value={lic} onChange={(e) => setLic((e.target as HTMLSelectElement).value)} data-testid="rights-licence">
          {Object.entries(lics).map(([k, v]) => <option value={k}>{v.name}{v.commercial === false ? " (non-commercial)" : ""}</option>)}
        </select></label>
        <label>Attribution <input value={attr} maxLength={500} onInput={(e) => setAttr((e.target as HTMLInputElement).value)} placeholder="e.g. München, Bayerische Staatsbibliothek" /></label>
        <label>Source link <input value={url} maxLength={2000} onInput={(e) => setUrl((e.target as HTMLInputElement).value)} placeholder="https://…" /></label>
        <button onClick={() => saveRights(sel === "all" ? null : [sel], { licence: lic, attribution: attr, source_url: url })} data-testid="rights-save">Save licence</button>
      </details>
    </section>
  );
}

function AboutSection() {
  return (
    <section class="about" data-testid="about">
      <details>
        <summary>About Lodovico</summary>
        <p>Lodovico reads early printed and manuscript music. Private project; all rights reserved by its owner.</p>
        <h5>Acknowledgements</h5>
        <p>
          Heartfelt thanks to <a href="https://imslp.org" target="_blank" rel="noopener noreferrer">IMSLP, the Petrucci Music Library</a>,
          whose freely shared scans make this work possible. So many of the prints studied with Lodovico are there
          because of its volunteers and contributors.
        </p>
        <p>
          Warm thanks also to <a href="https://lilypond.org" target="_blank" rel="noopener noreferrer">LilyPond</a> and{" "}
          <a href="https://musescore.org" target="_blank" rel="noopener noreferrer">MuseScore Studio</a>, indispensable
          tools for engraving and editing music. Lodovico can export a MuseScore 3 file (.mscz) of a voice reading from the Project pane, and can import both MuseScore and LilyPond editions. A LilyPond export is planned.
        </p>
        <p><small>Built with OpenSeadragon, dockview and Preact (see the README for their licences).</small></p>
      </details>
    </section>
  );
}

function WorkspaceSection() {
  const [name, setName] = useState("");
  const [, force] = useState(0);
  const named = Object.keys(getSettings().workspaces?.named || {});
  return (
    <section>
      <h4>Workspaces</h4>
      <p class="hint">Drag pane tabs to rearrange, stack or split them. The layout is remembered for this screen setup ({Workspaces.setup()}).</p>
      <div class="row">
        <input value={name} placeholder="Name" onInput={(e) => setName((e.target as HTMLInputElement).value)} data-testid="ws-name" />
        <button disabled={!name.trim()} onClick={() => { Workspaces.saveNamed(name.trim()); setName(""); force((n) => n + 1); }}>Save layout</button>
        <button onClick={() => Workspaces.reset()} data-testid="ws-reset">Reset layout</button>
      </div>
      {!!named.length && (
        <ul class="recent">{named.map((n) => (
          <li><a href="#" onClick={(e) => { e.preventDefault(); Workspaces.loadNamed(n); }}>{n}</a>{" "}
            <button class="ghost" onClick={() => { Workspaces.deleteNamed(n); force((x) => x + 1); }}>✕</button></li>
        ))}</ul>
      )}
    </section>
  );
}

// -------------------------------------------------------------- shortcuts
export function ShortcutsPanel() {
  const [waiting, setWaiting] = useState<string | null>(null);
  const [, force] = useState(0);
  const b = bindings();
  // Start listening straight away (not after the next render), so a key pressed
  // immediately after clicking "Change" is never lost.
  const startCapture = (id: string) => {
    setWaiting(id);
    setCapturing((e) => {
      if (e.key === "Escape") {
        setCapturing(null);
        setWaiting(null);
        return;
      }
      const combo = comboFromEvent(e);
      if (!combo) return;
      const taken = assign(id, combo);
      if (taken) toast(`${combo} was used for “${ACTIONS.find((a) => a.id === taken)?.label}”; that action now has no shortcut.`, "", "info");
      setCapturing(null);
      setWaiting(null);
      force((n) => n + 1);
    });
  };
  useEffect(() => () => setCapturing(null), []);
  return (
    <div class="shortcuts" data-testid="shortcuts">
      <p class="hint">N turns note input on and off. Tab selects the next region (that used to be N). In note input, A–G are pitches and the number keys choose the note value. Outside note input, the other shortcuts are unchanged.</p>
      <table>
        <tbody>
          {ACTIONS.map((a) => (
            <tr data-action={a.id}>
              <td>{a.label}</td>
              <td>{waiting === a.id ? <i>Press keys… (Esc cancels)</i> : b[a.id].map((k) => <kbd>{k}</kbd>)}</td>
              <td>
                <button onClick={() => startCapture(a.id)} data-testid={`remap-${a.id}`}>Change</button>
                <button class="ghost" onClick={() => { clearBinding(a.id); force((n) => n + 1); }} title="No shortcut">✕</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <button onClick={() => { resetKeymap(); force((n) => n + 1); }}>Reset all shortcuts</button>
    </div>
  );
}
