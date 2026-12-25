// The Shortcuts pane: see and change the keyboard bindings.
import { useEffect, useState } from "preact/hooks";
import { ACTIONS, assign, bindings, clearBinding, comboFromEvent, resetKeymap, setCapturing } from "../keymap";
import { toast } from "../store";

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
