import { autoRackApi, type ApiError, type AutoRackApplied, type AutoRackPreview } from '@/api/client';

export type AutoRackOutcome =
  | { status: 'applied'; applied: AutoRackApplied[] }
  /** The backend refused the plan; `preview` is the fresh one to review before confirming again. */
  | { status: 'refused'; preview: AutoRackPreview; message: string };

/** Confirm a preview with its revision. A stale revision (409) or an invalid placement (422) re-runs the
 * preview and says why, so the user never confirms a plan the rack state has moved away from. */
export async function confirmAutoRack(projectId: string, preview: AutoRackPreview, rackIds?: string[]): Promise<AutoRackOutcome> {
  try {
    return { status: 'applied', ...(await autoRackApi.confirm(projectId, preview)) };
  } catch (error) {
    const { code, message } = (error ?? {}) as Partial<ApiError>;
    const reason = code === 'stale_revision'
      ? 'The rack state changed since this preview, so nothing was placed. The preview below is up to date; review it and confirm again.'
      : code === 'invalid_placement'
        ? `A placement is no longer valid${message ? ` (${message})` : ''}, so nothing was placed. The preview below is up to date.`
        : null;
    if (!reason) throw error;
    return { status: 'refused', preview: await autoRackApi.preview(projectId, { rack_ids: rackIds }), message: reason };
  }
}
