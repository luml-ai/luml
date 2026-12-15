# Proposals

Every file the platform manages in an orbit's bucket is one object. The platform signs one URL, the client uploads the whole file through it, and download and delete work the same way. The platform itself never connects to the storage.

This does not fit data that arrives over time:

- A file that grows cannot be stored before it is complete. A log of long-running work is uploaded only at the end, so work that crashes leaves no log, and nothing can be read while it runs.
- A client that produces many files of its own, such as a satellite that streams telemetry, has no place in the bucket that it can fill piece by piece.

The proposal is a belt: a place in an orbit's bucket that holds many objects, called chunks, under one prefix, with one row on the platform that stands for the whole. Chunks are still written and read through signed URLs.

A package can:

- create a belt in an orbit, of one of three kinds, also inside another belt;
- get signed upload URLs for several chunks in one call;
- get signed download URLs for chunks;
- lock a belt, which ends writing, and unlock it again;
- delete a belt.

The three kinds differ in what the platform knows about the chunks:

| Kind | Who names the chunks | What the platform knows about them |
|---|---|---|
| Uncharted | the client, freely | nothing: the client keeps its own record |
| Counted | the platform hands out numbers | only the highest number: a missing chunk is accepted |
| Charted | the client, freely | every chunk |

The chunks of a deleted belt are removed by a cleanup that the owner of the bucket sets up. This spec defines its rule and adds a sample script for S3.

# Design

- A belt is a storage building block below the Registry. It is not an artifact and appears in no collection.
- Belts have a plan limit of their own, separate from the artifacts limit. It counts every row the platform keeps: one per belt, plus one per chunk of a charted belt. The default is 500, ten times the default artifacts limit. A platform admin sets a higher number for an organization, as for the other limits.
- Belts are used from code only. This spec adds no HTTP routes and no SDK methods. The package that owns a belt decides who may write and read it and offers its own routes. Nothing in this repository uses a belt yet.
- The platform never connects to the storage for a belt. It only signs URLs for put, get and delete, and a client uses them. Code on this branch that calls the storage directly is not a pattern to follow.
- Nothing relies on ETags, conditional writes or lifecycle rules of the bucket.
- A belt's folder is recognisable by its name alone: the name marks it as a belt and carries its ID, and an ID is never used again. The path above the folder names the organization and the orbit, so a person who looks into the bucket can tell whose data it is.
- Inside a belt's folder, chunks live under `chunks/`, and the URLs for chunks reach nowhere else. Next to it lies the file `index`, which marks the belt as alive for the cleanup. Everything else about a belt lives in the platform's database.
- Creating a belt returns a signed URL for the index. The client writes the index before the first chunk.
- Deleting a belt works as deleting an artifact file does today: the platform signs a delete URL for the index, the client deletes the index and confirms, and the row goes. The chunks stay behind as garbage.
- A belt can be created inside another belt, and its folder then lies inside the outer belt's folder. Every object belongs to the innermost belt folder in its path. Deleting an inner belt therefore leaves the outer belt alone. Deleting an outer belt deletes the belts inside it as well, so the client gets a delete URL for each of their indexes.
- The cleanup works on the storage alone and never asks the platform. It finds belt folders by their name, judges each by its own index, and removes everything that belongs to a belt folder without an index. The owner of the bucket sets it up, and the platform does not run it. The repository gets a sample script for S3 that applies the rule, not a supported command.
- In a counted belt a plain listing of the chunks shows them in the order of their numbers, so the data can be read without the platform.
- A locked belt gets no new upload URLs. Upload URLs are short-lived, because a URL signed before the lock still works until it expires. Unlocking allows adding chunks only.
- A counted belt keeps one fact on the platform: the highest number handed out. Numbers may stay unused. A reader is told the highest number and skips the holes.
- A charted belt keeps one row per chunk on the platform. The writer registers a chunk under a name it chooses when it asks for the upload URL, and confirms it after the upload with the size and a checksum that the writer computes. A writer can withdraw a chunk it will not upload. A reader gets the list of chunks from the platform.
- When a writer asks for a name that is already taken in a charted belt, the platform says so and says which of two cases it is. A confirmed chunk never gets a new upload URL. A chunk that was registered but not confirmed gets one only when the writer asks to take the name over, which is how a failed upload is retried.
- Locking a charted belt succeeds only when every registered chunk is confirmed or withdrawn. This check uses the platform's database alone.

# Scenarios

- A counted belt has handed out the numbers 0 to 9, and chunks 3 and 7 were never uploaded. Locking succeeds. A reader is told that 9 is the highest number and finds two holes.
- A charted belt has ten registered chunks, and two of them were never confirmed. Locking is refused until both are confirmed or withdrawn.
- A writer asks a charted belt for a name that an earlier call registered and never confirmed. It gets no URL and is told that the name is requested but not uploaded. It asks again to take the name over and gets a URL.
- An organization has reached its limit. A new belt is refused, and a charted belt registers no new chunk. A counted belt that exists keeps handing out numbers, because they add no rows.
- A belt is deleted while a writer still holds valid upload URLs. The chunks that this writer uploads afterwards are removed by a later cleanup run.
- A belt lies inside another belt, and the inner one is deleted. The cleanup removes the inner folder and leaves the outer belt's chunks alone.

# Tasks

- [x] Add uncharted belts
  A package can create a belt in an orbit or inside another belt, get signed URLs for the index and for chunk names it chooses, lock, unlock and delete the belt. Belts count against their own plan limit.
- [x] Add counted belts
- [x] Add charted belts
- [ ] Add a sample belt cleanup script for S3
  Run against a bucket, the script removes the folders of deleted belts and nothing else.
