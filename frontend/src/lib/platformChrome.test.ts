import { describe, expect, it } from 'vitest';
import { commandPaletteHint, isLocalNativeAccount } from './platformChrome';

describe('platform-aware local chrome (UI-17)', () => {
  it('shows Ctrl+K off macOS and hides sign-out for the native local account', () => {
    expect(commandPaletteHint('Win32')).toBe('Ctrl+K');
    expect(commandPaletteHint('Linux x86_64')).toBe('Ctrl+K');
    expect(commandPaletteHint('MacIntel')).toBe('⌘K');
    expect(isLocalNativeAccount(true, 'Local desktop')).toBe(true);
    expect(isLocalNativeAccount(false, 'Local desktop')).toBe(false);
    expect(isLocalNativeAccount(true, 'operator')).toBe(false);
  });
});
