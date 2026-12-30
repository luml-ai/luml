# Apply log

- **Make cell code always editable with Run beside it** — decided: A deleted line has no line number left to mark. The editor marks the next surviving line, or the last line when the deletion was at the end.
- **Make cell code always editable with Run beside it** — decided: When a run requires a new lane, the other drafts follow the user to the new lane as well. This keeps them available without saving unrelated cells or sending later edits back to the old lane.
- **Make cell code always editable with Run beside it** — decided: For a step change that already asks for confirmation, the discard question comes after the move question. This preserves drafts if the user cancels the move.
- **Turn the notebook view into one document with a cell toolbar** — decided: The spec leaves selection after a rename or refresh open. Selection follows a renamed cell and clears when the refreshed lane no longer contains it, so toolbar actions always target a visible cell.
- **Turn the notebook view into one document with a cell toolbar** — decided: Stored table previews clip long strings and a full row request can start the kernel. Hovering over a clipped value fetches the full preview rows once, keeping the initial notebook load independent of the kernel.
