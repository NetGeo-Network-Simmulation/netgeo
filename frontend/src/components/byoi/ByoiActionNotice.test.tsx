import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it } from 'vitest';
import { useUiStore } from '@/store/uiStore';
import { ByoiActionNotice } from './ByoiActionNotice';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('ByoiActionNotice', () => {
  const container = document.createElement('div');
  const root = createRoot(container);

  afterEach(() => {
    useUiStore.setState({ activeModal: null, settingsSection: 'general' });
  });

  it('turns a blocked lab action into a message that opens My images', async () => {
    await act(async () => { root.render(<ByoiActionNotice />); });
    await act(async () => {
      window.dispatchEvent(new CustomEvent('netgeo:byoi-required', { detail: 'BYOI_ACK_REQUIRED' }));
    });

    expect(container.textContent).toContain('needs EULA acknowledgment');
    await act(async () => {
      (container.querySelector('button') as HTMLButtonElement).click();
    });
    expect(useUiStore.getState()).toMatchObject({ activeModal: 'settings', settingsSection: 'nos' });
  });
});
