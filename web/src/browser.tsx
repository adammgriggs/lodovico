// Page browser: the whole source, grouped by print or manuscript, then by book.
import { useEffect, useRef, useState } from "preact/hooks";
import { api, type Book, type Holding, type Page, type ScorePiece } from "./api";
import { deletePages, refresh } from "./project";
import { getState, setState, showError, toast, useStore } from "./store";

const PAGE_KINDS: [string, string][] = [
  ["music", "Music"],
  ["title", "Title"],
  ["index", "Index / table"],
  ["blank", "Blank"],
  ["other", "Other"],
];

function kindLabel(kind: string | undefined): string {
  return PAGE_KINDS.find((k) => k[0] === kind)?.[1] || "Music";
}

export function PagesPanel() {
  const project = useStore((s) => s.project);
  const pageId = useStore((s) => s.pageId);
  const thumbTick = useStore((s) => s.thumbTick);
  const [bookF, setBookF] = useState("all");
  const [sourceF, setSourceF] = useState("all");
  const [pieceF, setPieceF] = useState("all");
  const [kindF, setKindF] = useState("all");
  const [workF, setWorkF] = useState<"all" | "in" | "out">("all");
  const [selected, setSelected] = useState<string[]>([]);
  const [pieceName, setPieceName] = useState("");
  const [sourceName, setSourceName] = useState("");
  const anchor = useRef<string | null>(null);

  if (!project) return <div class="empty">No project open.</div>;
  const holdings = project.holdings || [];
  const books = project.books || [];
  const pieces = project.pieces || [];
  const working = new Set(project.working || []);
  const h = project.handle;

  const visible = project.pages.filter((p) => {
    const book = books.find((b) => b.id === p.book_id);
    if (sourceF !== "all" && book?.holding_id !== sourceF) return false;
    if (bookF !== "all" && p.book_id !== bookF) return false;
    if (kindF !== "all" && (p.kind || "music") !== kindF) return false;
    if (workF === "in" && !working.has(p.id)) return false;
    if (workF === "out" && working.has(p.id)) return false;
    if (pieceF !== "all") {
      const pc = pieces.find((x) => x.id === pieceF);
      if (!pc?.pages.includes(p.id)) return false;
    }
    return true;
  });
  const visibleIds = visible.map((p) => p.id);

  function onCardClick(id: string, shift: boolean, ctrl: boolean) {
    if (shift && anchor.current && visibleIds.includes(anchor.current)) {
      const a = visibleIds.indexOf(anchor.current);
      const b = visibleIds.indexOf(id);
      const [lo, hi] = a < b ? [a, b] : [b, a];
      setSelected(visibleIds.slice(lo, hi + 1));
      return;
    }
    if (ctrl) {
      anchor.current = id;
      setSelected((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));
      return;
    }
    anchor.current = id;
    setSelected([id]);
  }

  async function removeSelected() {
    if (!selected.length) return;
    const n = selected.length;
    if (!confirm(`Remove ${n} pages? Their boxes and corrections are removed; your original files are kept. Undo history is cleared.`)) return;
    await deletePages(selected);
    setSelected([]);
  }

  useEffect(() => {
    const onRemove = () => { void removeSelected(); };
    const onKey = (e: KeyboardEvent) => {
      const host = document.querySelector("[data-testid=pages]");
      if (!host || !host.contains(document.activeElement)) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
        e.preventDefault();
        setSelected(visibleIds);
      }
    };
    window.addEventListener("lodovico-remove-pages", onRemove);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("lodovico-remove-pages", onRemove);
      window.removeEventListener("keydown", onKey);
    };
  }, [selected, visibleIds.join(",")]);

  async function call(path: string, method: string, body?: unknown, done?: string) {
    try {
      await api(method, `/api/p/${h}${path}`, body);
      await refresh();
      if (done) toast(done, "", "info");
    } catch (e) {
      showError(e);
    }
  }

  async function workOn(id: string) {
    const pc = pieces.find((p) => p.id === id);
    try {
      await api("POST", `/api/p/${h}/working`, { piece: id });
      await refresh();
      if (pc?.pages[0]) setState({ pageId: pc.pages[0], regionId: null });
      toast(pc ? `The working set is now “${pc.name}”.` : "Working set updated.",
        "Recognition and learning run on these pages only.", "info");
    } catch (e) {
      showError(e);
    }
  }

  function openPage(id: string) {
    setState({ pageId: id, regionId: null });
  }

  const groups = holdings.filter((s) => sourceF === "all" || s.id === sourceF).map((src) => ({
    src,
    books: books.filter((b) => b.holding_id === src.id).map((b) => ({
      book: b,
      pages: visible.filter((p) => p.book_id === b.id),
    })),
  }));

  return (
    <div class="browser" data-testid="pages">
      <div class="tools">
        <p class="hint">Click to select one page, Shift-click for a range, Ctrl-click to add or remove one, Ctrl+A to select all. Double-click to open. Recognition runs only on the working set.</p>
        <div class="filters">
          <select data-testid="filter-source" aria-label="Filter by source" value={sourceF} onChange={(e) => setSourceF((e.target as HTMLSelectElement).value)}>
            <option value="all">All sources</option>
            {holdings.map((s) => <option value={s.id}>{s.name}</option>)}
          </select>
          <select data-testid="filter-book" aria-label="Filter by book" value={bookF} onChange={(e) => setBookF((e.target as HTMLSelectElement).value)}>
            <option value="all">All books</option>
            {books.map((b) => <option value={b.id}>{b.name}</option>)}
          </select>
          <select data-testid="filter-piece" aria-label="Filter by piece" value={pieceF} onChange={(e) => setPieceF((e.target as HTMLSelectElement).value)}>
            <option value="all">All pieces</option>
            {pieces.map((p) => <option value={p.id}>{p.name}</option>)}
          </select>
          <select data-testid="filter-kind" aria-label="Filter by kind" value={kindF} onChange={(e) => setKindF((e.target as HTMLSelectElement).value)}>
            <option value="all">Any kind</option>
            {PAGE_KINDS.map(([k, label]) => <option value={k}>{label}</option>)}
          </select>
          <select data-testid="filter-working" aria-label="Filter by working set" value={workF} onChange={(e) => setWorkF((e.target as HTMLSelectElement).value as "all" | "in" | "out")}>
            <option value="all">All pages</option>
            <option value="in">In the working set</option>
            <option value="out">Not in the working set</option>
          </select>
        </div>
        <div class="row">
          <button data-testid="working-add" disabled={!selected.length}
            onClick={() => call("/working", "POST", { add: selected }, "Added to the working set.")}>Add to working set</button>
          <button data-testid="working-remove" disabled={!selected.length}
            onClick={() => call("/working", "POST", { remove: selected }, "Removed from the working set. Readings already made are kept.")}>Remove</button>
          <button data-testid="page-open" disabled={!selected.length} onClick={() => openPage(selected[0])}>Open</button>
        </div>
        <div class="row">
          <input data-testid="piece-name" value={pieceName} placeholder="Piece name" maxLength={200}
            onInput={(e) => setPieceName((e.target as HTMLInputElement).value)} />
          <button data-testid="piece-create" disabled={!pieceName.trim()} onClick={async () => {
            await call("/pieces", "POST", { name: pieceName.trim(), pages: selected }, `Piece “${pieceName.trim()}” created.`);
            setPieceName("");
          }}>Create piece</button>
        </div>
        {pieceF !== "all" && (
          <div class="row">
            <button data-testid="piece-work" onClick={() => workOn(pieceF)}>Work on this piece</button>
            <button onClick={() => {
              const pc = pieces.find((p) => p.id === pieceF);
              setSelected(pc ? pc.pages.filter((id) => project.pages.some((p) => p.id === id)) : []);
            }}>Select its pages</button>
            <button onClick={() => call(`/pieces/${pieceF}`, "PATCH", { add: selected })}>Add selection</button>
            <button class="danger" onClick={() => { setPieceF("all"); call(`/pieces/${pieceF}`, "DELETE"); }}>Delete piece</button>
          </div>
        )}
        <div class="row">
          <input data-testid="source-name" value={sourceName} placeholder="New source" maxLength={200}
            onInput={(e) => setSourceName((e.target as HTMLInputElement).value)} />
          <button data-testid="source-create" disabled={!sourceName.trim()} onClick={async () => {
            await call("/holdings", "POST", { name: sourceName.trim(), kind: "print" }, `Source “${sourceName.trim()}” added.`);
            setSourceName("");
          }}>Add source</button>
        </div>
        <small>{selected.length} selected · {working.size} in the working set · {project.pages.length} pages</small>
      </div>
      <div class="scroll" data-testid="page-browser">
        {!project.pages.length && <div class="empty">No pages yet. Use File › Import Pages. Each file becomes a book in the source you choose.</div>}
        {groups.map((g) => (
          <SourceGroup key={g.src.id} holding={g.src} books={g.books} pageId={pageId} selected={selected}
            thumbTick={thumbTick} handle={h} holdings={holdings}
            onCardClick={onCardClick} onOpen={openPage} />
        ))}
      </div>
      <div class="row">
        <button type="button" class="danger" data-testid="remove-pages" disabled={!selected.length} onClick={() => void removeSelected()}>Remove selected pages…</button>
      </div>
    </div>
  );
}

function SourceGroup({ holding, books, pageId, selected, thumbTick, handle, holdings, onCardClick, onOpen }: {
  holding: Holding; books: { book: Book; pages: Page[] }[]; pageId: string | null; selected: string[];
  thumbTick: number; handle: string; holdings: Holding[];
  onCardClick: (id: string, shift: boolean, ctrl: boolean) => void; onOpen: (id: string) => void;
}) {
  const [name, setName] = useState(holding.name);
  const [siglum, setSiglum] = useState(holding.siglum || "");
  async function save(patch: Record<string, string>) {
    try {
      await api("PATCH", `/api/p/${handle}/holdings/${holding.id}`, patch);
      await refresh();
    } catch (e) {
      showError(e);
    }
  }
  return (
    <section class="source-group" data-source={holding.id} data-testid={`source-${holding.id}`}>
      <div class="source-head">
        <input aria-label="Source name" value={name} maxLength={200}
          onInput={(e) => setName((e.target as HTMLInputElement).value)}
          onBlur={() => { if (name.trim() && name !== holding.name) save({ name: name.trim() }); }} />
        <select aria-label="Source type" data-testid={`source-kind-${holding.id}`} value={holding.kind}
          onChange={(e) => save({ kind: (e.target as HTMLSelectElement).value })}>
          <option value="print">Print</option>
          <option value="manuscript">Manuscript</option>
        </select>
        <input aria-label="Siglum or shelfmark" placeholder="Siglum or shelfmark" value={siglum} maxLength={200}
          onInput={(e) => setSiglum((e.target as HTMLInputElement).value)}
          onBlur={() => { if (siglum !== (holding.siglum || "")) save({ siglum }); }} />
      </div>
      {books.map((g) => (
        <div key={g.book.id} data-book={g.book.id}>
          <div class="book-head">
            <b>{g.book.name}</b>
            <select aria-label={`Source for ${g.book.name}`} value={g.book.holding_id}
              onChange={(e) => {
                const id = (e.target as HTMLSelectElement).value;
                api("POST", `/api/p/${handle}/books/${g.book.id}/source`, { holding: id }).then(() => refresh()).catch(showError);
              }}>
              {holdings.map((s) => <option value={s.id}>{s.name}</option>)}
            </select>
          </div>
          <div class="thumbs">
            {g.pages.map((p) => (
              <div key={p.id} class={`thumbcard${selected.includes(p.id) ? " on" : ""}${p.id === pageId ? " open" : ""}`}
                data-page={p.id} title="Click to select. Shift-click for a range. Double-click to open."
                onClick={(e) => onCardClick(p.id, e.shiftKey, e.ctrlKey || e.metaKey)}
                onDblClick={() => onOpen(p.id)}
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter") { e.preventDefault(); onOpen(p.id); }
                  if (e.key === "ArrowRight" || e.key === "ArrowLeft" || e.key === "ArrowDown" || e.key === "ArrowUp") {
                    e.preventDefault();
                    const cards = Array.from((e.currentTarget.parentElement?.parentElement?.parentElement || document).querySelectorAll("[data-page]")) as HTMLElement[];
                    const i = cards.indexOf(e.currentTarget as HTMLElement);
                    const step = e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 1;
                    cards[Math.max(0, Math.min(cards.length - 1, i + step))]?.focus();
                  }
                }}>
                <div class="pic">
                  <img alt="" loading="lazy" src={`/api/p/${handle}/pages/${p.id}/thumb.jpg?v=${p.image_sha256.slice(0, 12)}&t=${thumbTick}`}
                    onError={(e) => { (e.target as HTMLImageElement).style.visibility = "hidden"; }} />
                </div>
                <small>{p.label || p.id}</small>
                <span class="tag">{kindLabel(p.kind)} · {workingMark(p.id)}</span>
              </div>
            ))}
          </div>
        </div>
      ))}
    </section>
  );
}

function workingMark(id: string): string {
  const working = getState().project?.working || [];
  return working.includes(id) ? "in working set" : "image only";
}
