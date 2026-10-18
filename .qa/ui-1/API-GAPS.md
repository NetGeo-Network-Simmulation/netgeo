# UI-1 API gaps for Claude

## Resolved by UX-BE (UI P1)

- `DeviceType` now carries typed `evidence_tier`, `lifecycle_status` and `placement`; the Device Library badges and the Indoor/Outdoor filter read them (absent on an older backend = neutral indoor / pack-Mixed / unknown) instead of deriving them from provenance notes, description text or `physical.form_factor`.
- Module compatibility for a bare device type is `GET /api/device-types/{id}/compatible-modules?slot_id=|port=`; the Device Library module tab and the hardware panel's slot overview use it, and the client-side `compatibleModules()` duplicate is gone.
