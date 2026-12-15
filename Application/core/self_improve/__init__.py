"""Self Improve: AURON changes its own code from a plain-language request.

    agent.py       plans the change with the coding model, validates it, builds a diff
    journal.py     applies an approved change, backs up every touched file, logs it,
                   and can undo it
    panel.py       the Self Improve chat panel that sits beside the Activity Log
    heal.py        turns a Python traceback into a small, reviewable fix: AST-scoped
                   context, resilient find/replace, post-write py_compile verification
    directives.py  show, add and manage the standing rules the user has taught AURON
                   (storage lives in core.learned_rules)

Nothing is written to disk until the person presses Apply on the diff, except
for `heal`, which applies after showing the diff and rolls back on a compile
failure.
"""
