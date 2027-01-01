// Shared open/close state for a small pop-up window.
//
// Each dialog keeps its own keyboard rules. This helper only remembers
// whether the window is open and tells the screens when that changes.

export function makePopup() {
  let openFlag = false;
  const listeners: Array<() => void> = [];

  function notify() {
    for (const fn of listeners) fn();
  }

  return {
    isOpen() {
      return openFlag;
    },
    open() {
      openFlag = true;
      notify();
    },
    close() {
      openFlag = false;
      notify();
    },
    set(open: boolean) {
      openFlag = open;
      notify();
    },
    subscribe(fn: () => void) {
      listeners.push(fn);
      return () => {
        const i = listeners.indexOf(fn);
        if (i >= 0) listeners.splice(i, 1);
      };
    },
  };
}
