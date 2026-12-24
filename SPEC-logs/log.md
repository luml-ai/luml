# Apply log

- **Replace the metric chart grid with sectioned panels** — decided: Earlier SDKs sorted new names within a buffered write, so those files can lack the original logging order. Panels use the stored metric IDs or, in older files without IDs, the first surviving row for each name. New writes and legacy conversions preserve first appearance.
- **Replace the metric chart grid with sectioned panels** — decided: The design leaves the order across experiments open. Comparisons follow the selected experiments in order and append each newly encountered name once, so shared names keep their first position.
- **Replace the metric chart grid with sectioned panels** — decided: Storage limits count the UTF-8 bytes of the key and serialized entry, with 1,024 bytes per KB and 1,024 KB per MB. The current tab defines the session for eviction and temporary storage so unsaved changes can survive a reload until the tab closes.
