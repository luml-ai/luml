# Proposals

Every app now runs on lui instead of PrimeVue. Using the production build of the platform showed that lui looks and feels worse than PrimeVue in many small ways. The screenshot comparisons did not catch them, because most of these problems only show on interaction, in dark mode, or over time.

What was found, with the cause where the code shows it:

- Tooltips are large and appear when they should not. They open on any focus, so a tooltip shows when a dialog moves focus to a button or returns focus after closing. Their size comes from form-field padding instead of PrimeVue's tooltip sizes, and the app's old 14px tooltip text size was dropped with the PrimeVue overrides.
- Almost nothing animates. Only the drawer has a transition. Dialogs, popovers, menus, selects, toasts and accordions appear and disappear in one frame. The active tab indicator jumps instead of sliding. Buttons and inputs change color on hover and focus without easing.
- Forms flicker with errors. Fields validate on every value change from the start, so an error appears, disappears and moves the layout while the user is still typing.
- The markdown view sometimes shows nothing. Its renderer loads lazily and there is no loading or error state, so an empty box is shown while it loads or when the load fails.
- Toasts sometimes stay until closed by hand. In isolation the timer works. In the platform it does not reliably run out, and the toast library also pauses timers whenever the window loses focus.
- Text does not fit buttons in places. Buttons inherit the surrounding line height and clip their content. The app-wide size rules for buttons, inputs and tooltips were dropped together with the PrimeVue overrides.
- Dark mode leaves light surfaces. No theme sets `color-scheme`, so native controls stay light in dark mode. One example is the zoom percentage input in lineage, which shows light text on a white field. The code view uses a fixed light palette, and the tabs use a literal `white`.
- Buttons are hard to click. Their label text is selectable, so pressing and moving the mouse slightly starts a text drag instead of a click.

Also found:

- The comparison table's group stripes are invisible. They mix two colors that are both white in the light theme.
- The table's wrap switch is a bare native checkbox.
- The model name column in the comparison table is still too narrow for names such as `rag-v3-rerank`.

The fix makes lui behave and look like the PrimeVue UI it replaced, within the existing rule of about 90% the same look.

# Design

- Tooltips show only on pointer hover and on keyboard focus. Focus set by code or by a mouse click does not open them. A tooltip closes on click, pointer down and scroll. Its padding, text size and maximum width come from the tooltip tokens, with 14px text as before.
- lui's transitions follow PrimeVue's: the same kinds of motion on the same components, with the same durations. Overlays fade and scale in and out, accordions expand, the tab indicator slides, and controls ease between hover, focus and checked states. With `prefers-reduced-motion`, motion is removed and state still changes.
- A field shows its error once the field has been left or the form has been submitted. After that the error updates as the user types. Showing or clearing an error does not move other content abruptly.
- The markdown view always ends with either the rendered content or a visible error. While the renderer loads it shows a loading state.
- A toast with a lifetime closes when the lifetime ends. Its timer pauses only while the pointer is over it, as in PrimeVue. Losing window focus does not pause it.
- lui styles use only `--p-*` tokens. They contain no literal colors, and a test fails on any. The code view takes its syntax colors from tokens, light and dark. The dark theme sets `color-scheme: dark`, so native controls in the apps follow it as well.
- lui sets the type rules the app-wide PrimeVue overrides used to set: buttons at 14px with weight 500, inputs at 16px and tooltips at 14px. Buttons set their own line height, so labels and icons fit without clipping.
- Buttons, tabs, menu items, toggles and table headers do not allow text selection. A short pointer movement during a press still counts as a click.
- Every fixed item gets a browser test of the behavior, as well as a screenshot where the look changed. The screenshot baselines gain dark-mode captures of lineage and of the comparison table.

# Scenarios

- Opening a dialog whose first button has a tooltip shows no tooltip until the pointer hovers that button.
- A success toast with a 3-second lifetime is gone after 3 seconds, also when the user switched to another browser tab while it was shown.
- Typing an invalid email into the sign-in form shows no error until the field loses focus.
- In dark mode, the lineage zoom percentage is light text on a dark field.
- In the comparison table, the rows of one eval share a background that is visibly different from the next eval's rows, in light and dark.

# Tasks

- [x] Fix lui tooltips, toasts and button presses
  Tooltips open, close and size as in Design, toasts close on time, and buttons and other pressable controls no longer start text drags.
- [x] Add transitions to lui components
  Overlays, accordion, tabs, toasts and controls animate as in Design, and reduced motion is respected.
- [ ] Fix lui type sizes and dark-mode colors
  Buttons, inputs and tooltips use the old type sizes. Dark mode has no light surfaces from lui or from native controls. The code view and tabs use tokens, and the literal-color test passes. Table stripes are visible, the wrap switch uses lui's switch, and model names fit their column.
- [ ] Fix form error timing and the markdown view
  Field errors follow the timing in Design across all apps, and the markdown view never shows an empty box.
