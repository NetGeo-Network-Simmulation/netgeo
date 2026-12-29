/**
 * useShortcuts — global keyboard shortcuts (design §17). Mounted once by
 * AppShell. Disabled while typing in a form field / CLI so it never eats input.
 *
 *   Ctrl/⌘+K  command palette      A  add device      L  link mode
 *   V  select mode                 F  fit canvas       Esc  cancel / close
 *   Ctrl/⌘+Z undo, Ctrl/⌘+Shift+Z or Ctrl+Y redo (canvas edits, F-07)
 *
 * Single-key tool shortcuts (A/L/V/F) apply only in the topology workspace.
 */
import { useEffect } from 'react';
import { useUiStore } from '@/store/uiStore';
import { useTopoUiStore } from '@/store/topoUiStore';
import { useTopologyStore } from '@/store/topologyStore';
import { useHistoryStore } from '@/store/historyStore';

function isTypingTarget(el: EventTarget | null): boolean {
  const node = el as HTMLElement | null;
  if (!node) return false;
  const tag = node.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || node.isContentEditable;
}

export function useShortcuts() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const ui = useUiStore.getState();
      const topo = useTopoUiStore.getState();

      // Command palette: works everywhere, even from a focused field. Toggles the
      // shared modal slot (opening it evicts any other modal — exclusive).
      if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault();
        if (ui.activeModal === 'command') ui.closeModal();
        else ui.openModal('command');
        return;
      }

      // Esc: the ONE modal-then-tool handler (design 12-UI §2.3). A modal always
      // wins; only when nothing is modal does Esc clear the tool/selection.
      if (e.key === 'Escape') {
        if (ui.activeModal) return ui.closeModal();
        const t = useTopologyStore.getState();
        if (topo.tool !== 'select') {
          t.select({ nodeId: null, linkId: null, annotationId: null });
          topo.setTool('select');
        } else if (t.selectedNodeIds.length > 0 || t.selectedLinkId || t.selectedAnnotationId) {
          t.select({ nodeId: null, linkId: null, annotationId: null });
        }
        if (topo.inspectorPinned) topo.togglePin();
        return;
      }

      // Undo/redo: the canvas only, never in a field or the console (their own Ctrl+Z edits text).
      const k = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && !e.altKey && (k === 'z' || k === 'y')) {
        if (isTypingTarget(e.target) || ui.activeModal || ui.viewMode !== 'topology') return;
        e.preventDefault();
        const h = useHistoryStore.getState();
        void (k === 'z' && !e.shiftKey ? h.undo() : h.redo());
        return;
      }

      // Remaining shortcuts are single-key — never fire while typing, over a modal,
      // or with a modifier (so Ctrl+A "select all" etc. still work in the browser).
      if (isTypingTarget(e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (ui.activeModal) return;
      if (ui.viewMode !== 'topology') return;

      switch (e.key) {
        case 'a':
        case 'A':
          e.preventDefault();
          topo.openPicker();
          break;
        case 'l':
        case 'L':
          topo.setTool('link');
          break;
        case 'v':
        case 'V':
          topo.setTool('select');
          break;
        case 'f':
        case 'F':
          topo.fit?.();
          break;
      }
    };

    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  // html[data-kbd] = the user is tabbing: canvas focus rings show only then, never after a mouse click (RC9 N09).
  useEffect(() => {
    const root = document.documentElement;
    const on = (e: KeyboardEvent) => { if (e.key === 'Tab') root.setAttribute('data-kbd', ''); };
    const off = () => root.removeAttribute('data-kbd');
    window.addEventListener('keydown', on);
    window.addEventListener('pointerdown', off, true);
    return () => { window.removeEventListener('keydown', on); window.removeEventListener('pointerdown', off, true); };
  }, []);
}
