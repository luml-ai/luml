# Apply log

- **Add transitions to lui components** — changed earlier work: Deleting a message immediately unmounted its toast, leaving nothing to animate. The lifetime and hover timer still determine when the toast closes, but the closed toast stays inert until its exit animation finishes. With reduced motion it unmounts immediately.
- **Fix lui type sizes and dark-mode colors** — decided: The design sets text sizes without specifying how small and large controls should differ. Both variants keep their own padding and use the same 14px button and 16px input text as the default size. Buttons use a 20px line height so labels and icons fit even inside compact containers.
