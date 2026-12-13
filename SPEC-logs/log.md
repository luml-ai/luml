# Apply log

- **Add the lui table package** — decided: The spec leaves the cell gestures and wrap limit open. A click selects the cell, double-click or Enter opens its full value, and Ctrl/Cmd+C copies it. Wrapping shows up to three lines so row heights stay predictable during horizontal scrolling.
- **Add the lui table package** — decided: The table measures the header and the first 32 loaded rows, with initial widths from 64 to 420 pixels before distributing spare space. Double-clicking a border measures all loaded rows and allows up to 2,000 pixels, as does dragging. If the pinned column would hide the remaining columns, the table temporarily limits its displayed width so they stay reachable.
