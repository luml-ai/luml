# Apply log

- **Add transitions to lui components** — changed earlier work: Deleting a message immediately unmounted its toast, leaving nothing to animate. The lifetime and hover timer still determine when the toast closes, but the closed toast stays inert until its exit animation finishes. With reduced motion it unmounts immediately.
