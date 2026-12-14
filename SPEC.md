# Proposals

PrimeVue changed its license. The pilot rebuilt the evals table on lui, our own component library, and the result was clearly better than PrimeVue's DataTable. We now build the rest of lui and move every web app off PrimeVue.

Today five codebases use PrimeVue: the platform frontend, the Flow frontend, the satellite monitoring UI, and the experiments and attachments packages that the platform and Flow embed. About 630 files import it. Beyond components, the apps depend on four PrimeVue services:

- The toast and confirm services, called from about 150 places.
- The `v-tooltip` directive, used about 90 times.
- `@primevue/forms` with its zod resolver, in about 70 files.
- The theme: an Aura preset per app, plus pass-through (`pt`) overrides in about 125 files and `.p-*` selectors in about 185 style rules.

Colors, spacing and type come from `@luml/design-tokens`, which is synced from Figma and names every variable `--p-*`.

lui grows from the table to the full set of components the apps use: buttons, form controls, overlays, menus, tabs, accordion, stepper, breadcrumb, paginator, virtual list, tags, badges, avatars, messages, skeletons and progress indicators, plus the toast, confirm and tooltip services. A gallery page in the lui package shows every component in light and dark.

lui also gets five components no screen uses through PrimeVue today, because each one is hard to build well and we keep needing it in custom form:

- A drawer: a side panel over the page, for details such as traces and monitoring state.
- A tree, virtualized, for file and lineage hierarchies.
- A splitter: panes the user resizes by dragging.
- A context menu, opened by right-click, for tables and trees.
- A file drop zone with progress, for the several upload screens.

Some of our own components also move into lui. Each of them is either copied between apps or used widely, and none of them holds domain logic:

| Moves into lui as | Replaces today |
|---|---|
| The drawer | The right-side dialog, used in about 20 platform screens |
| The table's column picker | Three copies of the edit-columns dialog, in the platform, Flow and the experiments package |
| A value view: text, JSON, YAML and markdown, with copy and download | Two copies of the multi-type text view, in the platform and the experiments package |
| A code view, read-only or editable, with syntax highlighting | Flow's code editor and the attachments source preview |
| A tags input | Two copies of the tags select that have drifted apart, in the platform and Flow |
| A copyable value: an id or short text with a copy button | The platform's id and copy button components and Flow's copy block |
| The file drop zone | The platform's file input and upload areas and Flow's upload area |
| The tree | The attachments file tree |

Components tied to our data, such as trace views, model selects and API key dialogs, stay in the apps.

Forms move to vee-validate with the zod schemas we already have.

When the work is done, no package in the repository depends on `primevue` or any `@primevue/*` package.

# Design

- lui stays built on Reka UI for behavior and accessibility, and on TanStack for the table and virtual lists. It does not import PrimeVue. As with the table, Reka and TanStack types do not appear in lui's public API.
- lui offers no pass-through options. Callers customize through props, slots and a class on the root. A `pt` override or `.p-*` selector in an app becomes a lui prop when other screens need the same variant. It is dropped when lui's default already looks right, and it becomes a scoped style on the caller's own markup otherwise.
- Toast and confirm keep PrimeVue's call shape: the same option names for severity, summary, detail, life, message, header, accept and reject. The tooltip directive keeps the `v-tooltip` name and its position modifiers. Call sites then change only their imports.
- Variable names stay `--p-*`. lui reads the existing tokens, including the component-level ones such as `--p-button-*`, so lui renders with the values the Figma sync already produces. Every `--p-*` variable an app references must still be defined once PrimeVue's runtime theme is gone. Any that only the Aura preset defined move into `@luml/design-tokens`. Renaming the variables is a separate, later change.
- The look stays about 90% the same. A component may differ from its PrimeVue version only to fix a concrete problem, such as the truncation in the old table. Each such change is listed in the task's commit with a before and after screenshot. Spacing, type scale, colors and density do not change otherwise.
- Screenshot comparisons guard the look. Before any screen moves, Playwright captures baselines of key screens in every app, in light and dark, from the current PrimeVue UI. Each migration task must leave the comparisons passing. A baseline is updated only for a listed deliberate change.
- During the migration an app may run PrimeVue and lui side by side. From the first migrated package on, the platform and Flow mount lui's toast and confirm hosts next to PrimeVue's, so messages from either library show.
- The experiments and attachments packages take lui as a peer dependency, so the platform and Flow load a single copy of lui and share one toast and confirm host. Their browser-global builds keep working and no longer expect a PrimeVue global.
- The code view's editor library, CodeMirror, and the value view's markdown renderer load only on screens that show them. Apps that never show code or markdown do not download them. Markdown stays sanitized before it is shown.
- A component that moves into lui keeps the behavior its users rely on today. Where copies have drifted apart, lui keeps the union of their features, and the commit lists what each caller gains or loses.
- Each app gets a lint rule that rejects imports from `primevue` and `@primevue/*` once it is migrated, so PrimeVue cannot creep back in.

# Scenarios

- A confirm dialog opened from inside the evals view in the platform shows once, styled by lui, even while the rest of the platform still runs PrimeVue.
- A form that showed a zod validation message under a field with `@primevue/forms` shows the same message in the same place with vee-validate.
- The dark theme of every migrated screen matches its dark baseline screenshot.

# Tasks

- [x] Add screenshot baselines for every app
  Playwright captures key screens of the platform, Flow, the monitoring UI and the experiments and attachments views, in light and dark, against seeded data. The baselines come from the current PrimeVue UI and the comparisons run in CI.
- [x] Add lui buttons, form controls and display components
  lui has the buttons, inputs, selects, date picker, checkbox, switch, segmented control, tags, badges, avatars, messages, skeletons and progress indicators the apps use, and the file drop zone. Fields show vee-validate errors, and the gallery page shows each component.
- [x] Add lui overlays, navigation and services
  lui has dialog, drawer, popover, menu, context menu, split button, tabs, accordion, stepper, breadcrumb, paginator, splitter, tree and virtual list, and the toast, confirm and tooltip services. The gallery page shows each one.
- [x] Move shared app components into lui
  lui has the column picker, value view, code view, tags input and copyable value listed in Proposals, shown in the gallery page. The apps still use their own copies until their migration task replaces them.
- [x] Move the attachments and experiments packages to lui
  Both packages and their demo apps use only lui, the platform and Flow mount lui's hosts, and the screenshot comparisons pass.
- [ ] Move the monitoring UI to lui
- [ ] Move the Flow frontend to lui
- [ ] Move the platform's shared UI and app shell to lui
  The platform's shared components, its layout, navigation and global registration use lui.
- [ ] Move the platform's organization, orbit and user screens to lui
- [ ] Move the platform's registry, deployment and task screens to lui
  Collections, artifacts, tracks, lineage, deployments, satellites, runtime, express tasks, notebooks and Prisma screens use lui.
- [ ] Remove PrimeVue from the repository
  No package.json or lockfile mentions `primevue` or `@primevue/*`, the Aura presets and PrimeVue setup files are gone, and every app has the lint rule.
