/** User-facing modifier key for the command palette. */
export function commandPaletteHint(platform = typeof navigator === 'undefined' ? '' : navigator.platform): string {
  return /Mac|iPhone|iPad|iPod/i.test(platform) ? '⌘K' : 'Ctrl+K';
}

/** The launcher's native-offline identity is device-managed, so offering "Sign out" strands the user at login. */
export function isLocalNativeAccount(nativeSessionReady: boolean, username: string | null): boolean {
  return nativeSessionReady && username === 'Local desktop';
}
