# Apply log

- **Add inspect for local experiments and artifact files** — decided: The spec leaves source selection and list limits open. Bare experiment IDs use the previous command’s `~/.luml/experiments` store unless `--db` selects another directory, and explicit paths select artifacts. Lists default to 20 entries with an omitted count so agents can request more when needed.
- **Add inspect for local experiments and artifact files** — decided: The spec leaves binary content and non-finite numbers unspecified. The SDK and CLI label file content as UTF-8 or base64 and use strings for non-finite values so JSON stays valid and scripts can recover the data.
