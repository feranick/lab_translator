# labt's translator template

A new translator for a new instrument, on labt: the project's shape, wired to labt, running end to end on a simulated
instrument. Its development is then about the instrument (`project/GUIDE.md`, which travels with every project).

**To start a translator, follow [NEW_TRANSLATOR.md](../NEW_TRANSLATOR.md)** at labt's top level: from an empty
repository to a release. Its first step copies it into the translator's repository. In short:

```
copier copy --vcs-ref <labt tag> https://github.com/feranick/lab_translator.git <folder>
cd <folder> && python installer/labt.py install && python -m pip install -e ".[mcp,test]" && python -m pytest -q tests
```

The questions (`copier.yml` at labt's root): the tool name, what people call the instrument, its own name, its
software, the package, the environment variables' prefix, the session's port, the repository, the author, the labt it pins, its
first version. `copier update` in a project brings the template's later changes, with the answers kept.

**What is here and what is not.** The rule (labt's `planning.md`, section 11): what is the same in every translator and
can be a library is labt (the facility layer; the lock, the request folder, STOP, the go-ahead, the detached runner);
what is the same in every translator and is the project's own shape is this template (CLI, MCP server, runner,
validation, profile, facility description, the session window with its desktop-session bridge (`ping`, `status`), the Windows
installer of the instrument PC, tests, workflows with the installer's build and trial, the client's tool list); what
differs per instrument is guidance (`project/GUIDE.md`), never copied code. Every place for the instrument is marked
`TEMPLATE:`.

**Kept in step with labt.** `tests/test_template.py` generates a project and runs its tests against the labt checkout
at every labt release, and checks that `copier.yml` pins the labt being released.

Files: `project/` is what is generated (`*.jinja` are filled in; the rest is copied as is).
