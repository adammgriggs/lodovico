// The Regions pane: the list of boxes on the current page, and corrections
// for the selected symbol.
import { useEffect, useRef, useState } from "preact/hooks";
import { api, fetchProfiles, type Layout, type ProfileRecord, type Region } from "../api";
import { acceptRegion, bulkSuggestions, changeRegion, checkStaff, clearPageSymbols, copyAndUseProfile, correctSymbol, deleteRegion, detectLayout, detectSymbols, forgetRejections, BASE_PROFILE_ID, normaliseProfileId, KIND_COLOURS, KINDS, loadLayout, loadVocabulary, pageSuggestions, refresh, rejectRegion, resetReader, setAdapt, setReader, stepPitch, stepSymbolValue, toggleDot, toggleHeeded, useProfile, vocabulary } from "../project";
import { NOTE_LANGUAGES, spell, spellLetter } from "../notenames";
import { readingOrder, showSymbol } from "../review";
import { updateSettings } from "../settings";
import { boxAround, hasFlippableStem, hasPosition } from "../palette";
import { setState, showError, toast, useStore } from "../store";
import { printedStemUp } from "../glyphs/draw";
import { nearestRestPos, validRestPositions } from "../snap";
import { drawnRestPos } from "../project";

// ---------------------------------------------------------------- regions
function RegionEditor({ r }: { r: Region }) {
  const [label, setLabel] = useState(r.label);
  const rdTop = useStore((s) => (s.reading?.page === r.page_id ? s.reading.symbols[r.id] : undefined));
  const regionIds = useStore((s) => s.regionIds);
  const project = useStore((s) => s.project);
  useEffect(() => setLabel(r.label), [r.id, r.label]);
  const commitLabel = () => {
    if (label !== r.label) changeRegion(r, { label }, "rename region");
  };
  return (
    <div class="editor" data-testid="region-editor">
      {rdTop?.staff != null && (
        <button type="button" class="primary-block" data-testid="check-staff" title="A checked staff is a reading you accept. It is kept, and it can teach the staff reader if adaptation is on."
          onClick={() => checkStaff(r.page_id, rdTop.staff as number, true)}>Mark staff {rdTop.staff} checked</button>
      )}
      <LigatureButtons r={r} ids={regionIds} projectRegions={project?.regions || []} />
      <h4>Region {r.id}</h4>
      {["text", "lyrics", "furniture", "initial", "voice"].includes(r.kind) ? (
        <label>Text <textarea value={label} maxLength={200} rows={3} data-testid="region-text"
          onInput={(e) => setLabel((e.target as HTMLTextAreaElement).value)} onBlur={commitLabel}
          onKeyDown={(e) => { if (e.key === "Escape") setLabel(r.label); }} /></label>
      ) : (
        <label>Label <input value={label} maxLength={200} onInput={(e) => setLabel((e.target as HTMLInputElement).value)} onBlur={commitLabel}
          onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); if (e.key === "Escape") setLabel(r.label); }} data-testid="region-label" /></label>
      )}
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
            onCommit={(v) => {
              const b: any = { x: r.x, y: r.y, w: r.w, h: r.h }; b[k] = Math.round(v);
              if (r.kind === "symbol" && (validRestPositions(r.cls || "").length || (r.cls || "").startsWith("clef.") || (r.cls || "") === "custos" || (r.cls || "").startsWith("note.")))
                correctSymbol(r, { box: [b.x, b.y, b.w, b.h] }, "change region size");
              else changeRegion(r, { box: [b.x, b.y, b.w, b.h] }, "change region size");
            }} /></label>
        ))}
      </div>
      <button class="danger" onClick={() => deleteRegion(r)}>Delete region</button>
    </div>
  );
}

/** Describe an allowed rest position in words, counting staff lines from the bottom. */
function restPositionLabel(cls: string, pos: number): string {
  const line = pos / 2 + 1;
  if (cls.startsWith("rest.semibrevis")) return "Hanging from line " + line;
  if (cls.startsWith("rest.longa")) return "From line " + (line - 1) + " to line " + (line + 1);
  if (cls.startsWith("rest.maxima")) return "From line " + (line - 1) + " to line " + (line + 2);
  if (cls.startsWith("rest.brevis")) return "From line " + line + " to line " + (line + 1);
  return "Standing on line " + line;
}

/** A list of the allowed heights for the selected rest. Showing it does not change saved data. */
function RestPositionChoice({ r }: { r: Region }) {
  const cls = r.cls || "";
  const valid = validRestPositions(cls);
  if (!valid.length) return null;
  const current = drawnRestPos(r);
  const allowed = valid.includes(current);
  return (
    <div class="row">
      <label>Rest position (lines counted from the bottom){" "}
        <select value={allowed ? String(current) : ""} data-testid="rest-position"
          onChange={(e) => {
            const value = (e.target as HTMLSelectElement).value;
            if (value !== "") void correctSymbol(r, { pos: Number(value) }, "move rest");
          }}>
          {!allowed && <option value="" disabled>Choose a position</option>}
          {[...valid].reverse().map((pos) => <option key={pos} value={String(pos)}>{restPositionLabel(cls, pos)}</option>)}
        </select>
      </label>
      <button onClick={() => stepPitch(r, 1)} disabled={allowed && current === valid[valid.length - 1]}
        title="Move the rest up (I)" aria-label="Move rest up">▲</button>
      <button onClick={() => stepPitch(r, -1)} disabled={allowed && current === valid[0]}
        title="Move the rest down (K)" aria-label="Move rest down">▼</button>
      {!allowed && <button onClick={() => void correctSymbol(r, { pos: nearestRestPos(cls, current)! }, "move rest")}>Move to nearest allowed position</button>}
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
        {hasFlippableStem(cls) && (
          <button onClick={() => {
            // Use the stored stem if the person already flipped it; otherwise
            // read the printed box, and if that cannot be told, stems on the
            // middle line and below usually go up.
            const currentUp = printedStemUp(r, rd?.y) ?? ((r.pos ?? rd?.pos ?? 4) <= 4);
            const nextUp = !currentUp;
            const space = Math.max(8, Math.min(r.w, r.h) || 20);
            const headY = typeof rd?.y === "number" ? rd.y : r.y + r.h / 2;
            const box = boxAround(r.cls || "", r.x + r.w / 2, headY, space, { stemUp: nextUp, pos: r.pos ?? rd?.pos });
            correctSymbol(r, { stem_up: nextUp, box }, "flip stem");
          }} title="Turn the stem the other way" data-testid="flip-stem">Flip stem</button>
        )}
        {isAcc && <label class="toggle" title="Heeded: it changes the sounding pitch (F)">
          <input type="checkbox" checked={(r.heeded ?? rd?.heeded ?? true) !== false} onChange={() => toggleHeeded(r)} data-testid="heeded" />Heeded</label>}
      </div>
      <RestPositionChoice r={r} />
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
      <small class="prov" data-testid="provenance">{prov}{r.intent === "emendation" ? " — the source is wrong (not used for training)" : r.intent === "reading" ? " — Lodovico misread this" : ""}</small>
      <ReadingFlags regionId={r.id} />
    </div>
  );
}

function LigatureButtons({ r, ids, projectRegions }: { r: Region; ids: string[]; projectRegions: Region[] }) {
  const selected = (ids.length ? ids : [r.id]).map((id) => projectRegions.find((x) => x.id === id)).filter(Boolean) as Region[];
  const notes = selected.filter((x) => x.kind === "symbol" && (x.cls || "").startsWith("note."));
  const sameStaff = notes.length >= 2;
  const group = r.ligature || null;
  const make = async () => {
    const name = `lig-${Date.now().toString(36)}`;
    for (const n of notes) await correctSymbol(n, { ligature: name }, "make ligature");
  };
  const brk = async () => {
    if (!group) return;
    for (const n of projectRegions.filter((x) => x.ligature === group)) await correctSymbol(n, { ligature: null }, "break ligature");
  };
  return (
    <div class="row" data-testid="ligature-actions">
      {sameStaff && (r.cls || "").startsWith("note.") && (
        <button type="button" data-testid="make-ligature" onClick={() => void make()}>Make ligature</button>
      )}
      {group && (
        <button type="button" data-testid="break-ligature" onClick={() => void brk()}>Break ligature</button>
      )}
    </div>
  );
}

/** What the Regions pane says about a selected accidental: signature, source, and whether the user set it. */
function accidentalReading(rd: { role?: string; heeded?: boolean | null }, r: Region): string {
  const userSet = r.key_signature != null || r.heeded != null;
  let what: string;
  if (rd.role === "signature") what = "key signature";
  else if (rd.role === "unlikely" || r.key_signature === false) what = "not a key signature";
  else what = rd.heeded === false ? "unheeded" : "heeded";
  // When the user said it is not a signature, also say whether it is heeded on its note.
  const heededBit = r.key_signature === false ? ` · ${rd.heeded === false ? "unheeded" : "heeded"}` : "";
  return `${what}${userSet ? " (set by you)" : ""}${heededBit}`;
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
  const regionIds = useStore((s) => s.regionIds);
  const reading = useStore((s) => s.reading);
  const staffChecks = project?.staff_checks || [];
  const [checkPrompt, setCheckPrompt] = useState<number | null>(null);
  const suppressed = useRef<Set<string>>(new Set());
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
  useEffect(() => {
    if (!project || !pageId || !reading || reading.page !== pageId) return;
    const regionsNow = project.regions.filter((r) => r.page_id === pageId && r.kind === "symbol" && r.status !== "suggested");
    const byStaff = new Map<number, Region[]>();
    for (const r of regionsNow) {
      const staff = reading.symbols[r.id]?.staff;
      if (typeof staff !== "number") continue;
      const list = byStaff.get(staff) || [];
      list.push(r);
      byStaff.set(staff, list);
    }
    for (const [staff, list] of byStaff) {
      const key = `${pageId}:${staff}`;
      if (suppressed.current.has(key)) continue;
      if ((project.staff_checks || []).some((c) => c.page_id === pageId && c.staff === staff - 1 && c.checked)) continue;
      const right = [...list].sort((a, b) => (a.x + a.w) - (b.x + b.w) || a.id.localeCompare(b.id)).at(-1);
      const cls = right?.cls || "";
      if (cls === "custos" || cls === "barLine" || cls === "barLine.double" || cls === "repeat.sign") {
        setCheckPrompt(staff);
        return;
      }
    }
  }, [project, pageId, reading]);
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
          <select data-testid="recogniser" value={project.reader?.recogniser || "staff-ctc"}
            onChange={(e) => setReader({ recogniser: (e.target as HTMLSelectElement).value as "detector" | "staff-ctc" })}>
            <option value="staff-ctc">Whole staff</option>
            <option value="detector">Symbol boxes</option>
          </select>
        </label>
        <label class="toggle" title="The recognition weights this project uses. Switching does not copy or train anything.">
          Profile
          <select data-testid="project-profile" value={normaliseProfileId(project.profile_id || BASE_PROFILE_ID)}
            onChange={(e) => useProfile((e.target as HTMLSelectElement).value)}>
            {(profiles.length ? profiles : [{ id: BASE_PROFILE_ID, name: BASE_PROFILE_ID + " (shipped readers)", read_only: true }]).map((p) => (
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
        {(nSymbols > 0 || nRejected > 0 || regions.some((r) => r.kind !== "symbol")) && <button class="danger quiet" data-testid="clear-page-symbols"
          title="Remove everything on this page: symbols, staves, layout, underlay, rejections and checked-staff marks. Ctrl+Z puts it all back."
          onClick={() => {
            const nStaff = regions.filter((r) => r.kind === "staff").length;
            const nOther = regions.filter((r) => r.kind !== "symbol" && r.kind !== "staff").length;
            const nSyl = (project.underlay || []).filter((s) => s.page_id === pageId).length;
            const nChecked = (project.staff_checks || []).filter((c) => c.page_id === pageId && c.checked).length;
            const bits: string[] = [];
            if (nSymbols) bits.push(`${nSymbols} symbol(s)`);
            if (nStaff) bits.push(`${nStaff} staff region(s)`);
            if (nOther) bits.push(`${nOther} other region(s)`);
            if (nSyl) bits.push(`${nSyl} syllable(s)`);
            if (nRejected) bits.push(`${nRejected} rejection(s)`);
            if (nChecked) bits.push(`${nChecked} checked staff mark(s)`);
            bits.push("the saved staff lines");
            if (confirm(`Clear this page? This will remove ${bits.join(", ")}. You can undo this.`)) void clearPageSymbols(pageId);
          }}>Clear page</button>}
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
      {checkPrompt != null && (
        <div class="check-prompt" data-testid="check-staff-prompt">
          <span>Mark staff {checkPrompt} checked?</span>
          <button type="button" data-testid="check-staff-yes" onClick={() => { void checkStaff(pageId, checkPrompt, true); setCheckPrompt(null); }}>Mark staff {checkPrompt} checked</button>
          <button type="button" data-testid="check-staff-not-yet" onClick={() => { suppressed.current.add(`${pageId}:${checkPrompt}`); setCheckPrompt(null); }}>Not yet</button>
        </div>
      )}
      {sel ? <RegionEditor r={sel} /> : <p class="hint">Choose the Draw tool (R) and drag on the page to mark a region. A accepts the symbol in the list and moves to the next; X rejects it and moves on. S goes to the next symbol. H hides the boxes. O shows or hides the score overlay. To add a symbol the reader missed, choose Add symbol (E), pick its type in the palette and click it on the page. Shift+click selects several boxes, on the page or in this list.</p>}
      <UnderlayEditor />
      <ul class="region-scroll" data-testid="region-list" ref={listRef}>
        {[...readingOrder(regions, layout).filter((r) => r.id === regionId || showSymbol(r, reviewShow, reviewClass)),
          ...regions.filter((r) => r.kind !== "symbol")].map((r) => (
          <li class={`${r.id === regionId || regionIds.includes(r.id) ? "on" : ""}${r.status === "suggested" ? " suggested" : ""}`} onClick={(e) => {
            if (e.shiftKey) {
              const next = regionIds.includes(r.id) ? regionIds.filter((id) => id !== r.id) : [...regionIds, r.id];
              setState({ regionId: r.id, regionIds: next, follow: "step" });
            } else {
              setState({ regionId: r.id, regionIds: [r.id], follow: "step" });
            }
          }} data-region={r.id}>
            <i style={{ background: KIND_COLOURS[r.kind] }} />
            {r.label || (r.kind === "symbol" ? r.cls : r.kind)} <small>{r.id}{r.rotate ? ` · ${r.rotate}°` : ""}{r.status === "suggested" ? ` · ${Math.round((r.confidence ?? 0) * 100)}%?` : ""}</small>
          </li>
        ))}
      </ul>
    </div>
  );
}
