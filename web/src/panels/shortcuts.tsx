// The Shortcuts pane: see and change the keyboard bindings.
import { useEffect, useState } from "preact/hooks";
import { ACTIONS, assign, bindings, BROWSER_KEYS, clearBinding, comboFromEvent, commandWithKey, PANE_ACTIONS, resetKeymap, restorePaneKey, setCapturing, setPaneKey } from "../keymap";
import { toast } from "../store";

export function ShortcutsPanel() {
  const [waiting, setWaiting] = useState<string | null>(null);
  const [prompt, setPrompt] = useState<{ id: string; combo: string; other: string; browser: boolean } | null>(null);
  const [, force] = useState(0);
  const b = bindings();
  const finish = () => {
    setCapturing(null);
    setWaiting(null);
    force((n) => n + 1);
  };
  const apply = (id: string, combo: string, take: boolean) => {
    const pane = (PANE_ACTIONS as readonly string[]).includes(id);
    if (pane) {
      if (take) {
        const other = commandWithKey(combo, id);
        if (other) clearBinding(other.id);
        setPaneKey(id, combo);
      } else {
        setPaneKey(id, combo);
      }
    } else {
      const taken = assign(id, combo);
      if (taken) toast(`${combo} was used for “${ACTIONS.find((a) => a.id === taken)?.label}”; that action now has no shortcut.`, "", "info");
    }
    setPrompt(null);
    finish();
  };
  const startCapture = (id: string) => {
    setWaiting(id);
    setPrompt(null);
    setCapturing((e) => {
      if (e.key === "Escape") {
        finish();
        return;
      }
      const combo = comboFromEvent(e);
      if (!combo) return;
      const pane = (PANE_ACTIONS as readonly string[]).includes(id);
      const other = commandWithKey(combo, id);
      const browser = BROWSER_KEYS.has(combo);
      if (pane && (other || browser)) {
        setCapturing(null);
        setWaiting(null);
        setPrompt({ id, combo, other: other?.label || "", browser });
        return;
      }
      apply(id, combo, false);
    });
  };
  useEffect(() => () => setCapturing(null), []);
  return (
    <div class="shortcuts" data-testid="shortcuts">
      <p class="hint">N turns note input on and off. Tab selects the next region (that used to be N). In note input, A–G are pitches and the number keys choose the note value. Outside note input, the other shortcuts are unchanged. Pane keys can be changed here too.</p>
      {prompt && (
        <div class="check-prompt" data-testid="key-clash">
          {prompt.other && <span>{prompt.combo} is used for “{prompt.other}”.</span>}
          {prompt.browser && <span>The browser may take {prompt.combo} for itself.</span>}
          {prompt.other ? (
            <>
              <button type="button" onClick={() => apply(prompt.id, prompt.combo, true)}>Move it here</button>
              <button type="button" class="ghost" onClick={() => { setPrompt(null); finish(); }}>Cancel</button>
            </>
          ) : (
            <>
              <button type="button" onClick={() => apply(prompt.id, prompt.combo, false)}>Use it anyway</button>
              <button type="button" class="ghost" onClick={() => { setPrompt(null); finish(); }}>Cancel</button>
            </>
          )}
        </div>
      )}
      <table>
        <tbody>
          {ACTIONS.map((a) => (
            <tr data-action={a.id}>
              <td>{a.label}</td>
              <td>{waiting === a.id ? <i>Press keys… (Esc cancels)</i> : b[a.id].map((k) => <kbd>{k}</kbd>)}</td>
              <td>
                <button onClick={() => startCapture(a.id)} data-testid={`remap-${a.id}`}>Change</button>
                {(PANE_ACTIONS as readonly string[]).includes(a.id) && (
                  <button class="ghost" onClick={() => { restorePaneKey(a.id); force((n) => n + 1); }}>Restore default</button>
                )}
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
