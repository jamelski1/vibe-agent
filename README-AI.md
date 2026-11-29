# README for AI agents

This file is for AI coding agents; `README.md` is the one written for people. Read this before
changing code here.

This repository keeps a map of its own architecture in `.vibe/`. It records, for every module,
what the module is responsible for, its public interface, what it depends on, what depends on it,
which tests cover it, and its recent change history. Consult it before changing code, so you start
from the shared picture instead of rebuilding one from source, and update it afterwards, so the
next session can trust it.

## Before you change anything

1. Read `.vibe/MAP.md`. It lists every module with a one-line responsibility and its dependencies.
2. Pick the modules your task touches and read their files in `.vibe/modules/<module>.md`.
3. Use what they tell you to decide which source files to open:
   - **Public interface** gives signatures, so you often do not need to open a module just to call it.
   - **Used by** lists every module that imports this one and the names it uses. If you change or
     remove a public name, those are the callers to update.
   - **Tested by** lists the test modules to run and, if behaviour changes, to update.
   - **Change history** says what changed recently and why. Check it before undoing something
     that looks odd.
   - **Notes** holds decisions and constraints that are not visible in the code.
4. Open only the source files you now know you need.

## Before you write a new function

Check whether it already exists. Run `vibe find . <words describing what it does>`, or search
`.vibe/FUNCTIONS.md`, which lists every function and method in the repository with its signature,
location and one-line description, private helpers included. The search matches words in names and
descriptions, so try a synonym or two before concluding nothing is there. If a suitable function
exists, call it or move it somewhere both callers can reach; do not write a second one.

`.vibe/DUPLICATES.md` lists functions that are already structural copies of each other. If your
task touches one of them, change every copy or, better, merge them.

If the map looks wrong or incomplete, run `vibe check .` and trust the code over the map. The map
covers Python modules only and resolves imports statically, so dynamic imports and non-Python
files are not in it.

## After you change code

1. Run `vibe update .`. It re-analyses only the files that changed, rewrites the affected map
   files and prints what it found. Read that output: an interface or dependency change you did
   not intend is a sign the edit went further than planned. A line starting `NEW DUPLICATE` means
   a function you wrote has the same structure as one that already existed; reuse that one unless
   the copy is deliberate.
2. If you learned something the code does not say (why a design was chosen, an invariant, a trap),
   add it under `## Notes` in the module's map file. If a module's `## Responsibility` is missing
   or wrong, rewrite it in one or two sentences. These two sections are kept across updates; every
   other section is generated and will be overwritten, so do not edit them.
3. Run `vibe check .` and make sure it reports no drift.
4. Commit the `.vibe/` changes together with the code change.

If the `vibe` command is not on the path, use `python -m vibeagent` with the same arguments.
