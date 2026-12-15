# Apply log

- **Stop the platform from connecting to the storage** — decided: The design calls for short-lived restore and agent artifact URLs without specifying a duration. These URLs expire after 15 minutes, which gives the client time to start transfers while limiting access after a work or pairing change. Other transfers keep the existing 12-hour lifetime.
- **Stop the platform from connecting to the storage** — decided: The design leaves partial deletion of a skill or an agent with several files open. A failed file keeps the skill or agent and its assignments available for retry, with already absent files counting as successfully deleted. When the client selects individual versions, it can confirm the successful ones independently.
- **Stop the platform from connecting to the storage** — decided: MinIO can query the bucket for its region when the configured region is empty. Signing uses `us-east-1` in that case so it works offline with S3-compatible stores that omit the region.
