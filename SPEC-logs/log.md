# Apply log

- **feat: remove the browser runtime for prompt optimization models** — decided: The spec leaves open when Runtime shows the unsupported model message. It appears on upload with Continue disabled so users can choose another file immediately.
- **feat: theme-aware native model cards** — decided: The spec leaves the SVG chart types open. The SDK provides horizontal bars for comparing feature values and multi-series lines for plotting actual and forecast values together.
- **feat: theme-aware native model cards** — decided: The API client pinned fnnx below 0.1, which prevented the SDK from resolving fnnx 0.2 with its Flow extra. The client imports neither fnnx nor pyfnx-utils, so it drops both dependencies and the SDK declares the fnnx builder extra directly.
