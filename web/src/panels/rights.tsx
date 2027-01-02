// Licence badge and the sources-and-licences form used by File › Sources and licences.
import { useEffect, useState } from "preact/hooks";
import { type Rights, type Source } from "../api";
import { loadVocabulary, saveRights, vocabulary } from "../project";

export function LicenceBadge({ rights }: { rights: Rights | null }) {
  if (!rights) return <span class="badge unknown" title="No licence recorded for this source (set it in File › Sources and licences)">licence?</span>;
  const nc = rights.commercial === false;
  return <span class={`badge${nc ? " nc" : rights.licence === "unknown" ? " unknown" : ""}`}
    title={`${rights.licence}${rights.attribution ? ` · ${rights.attribution}` : ""}${nc ? " · not for commercial use" : ""}`}>{rights.licence}{nc ? " · NC" : ""}</span>;
}

export function RightsSection({ sources }: { sources: Source[] }) {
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
