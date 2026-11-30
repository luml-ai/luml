"""A fitted model as a cell returns it, without any model library installed.

A `model` output is checked by the module its type lives in, the way luml
picks a flavor, so a class placed in a `sklearn` module passes for one.
"""

STUB_MODEL_MODULE = "sklearn.lumlflow_stub"

_REBUILT = f'type("Ridge", (), {{"__module__": "{STUB_MODEL_MODULE}"}})()'

# A cell-source expression for a stub fitted model. It pickles as the
# expression that rebuilds it, so a kernel without cloudpickle stores it too
# and no `sklearn` has to import to read it back.
STUB_MODEL = (
    f'type("Ridge", (), {{"__module__": "{STUB_MODEL_MODULE}", '
    f'"__reduce__": lambda self: (eval, ({_REBUILT!r},))}})()'
)
