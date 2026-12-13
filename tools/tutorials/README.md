# Tutorial replays (plan 09 Т.6) — maintenance tools

`tests/integration/test_p09_tutorials.py` replays the tutorial passes (`tests/integration/tutorials/<lesson>/`).
When the server changes and a lesson stops replaying, these help bring its calls up to date. They read the pass's
own records in `%TEMP%\kompas-mcp-tutorials\<lesson>\` (`protocol.jsonl`, `calls\*.out`) — kept only on the machine
that made the passes.

- `diverge.py <lesson>` — replays the lesson (own KOMPAS) and prints the first calls whose outcome differs from the
  pass (error, count, volume, created); `"<file>[i]"` arguments dump that call's whole answer.
- `annotate.py <lesson> [--write]` — marks `"pass_failed": true` the calls that failed in the pass (from the file's
  `.out`, else `protocol.jsonl` matched by tool AND note): the replay stops the file there, without the call.
- `harden.py <lesson> [--kinds edge] [--from NN] [--write]` — replaces `${X.candidates[i].topo}` (an object picked by
  its place in a select's list — the order changes with the server) by a select of that object by its geometry from
  the pass (an edge: start point + curve type + length + radius). Faces by a point proved unreliable: edges only.

Run one lesson: `KOMPAS_TUTORIAL_ALL=1 KOMPAS_MCP_LAUNCH=own KOMPAS_TUTORIAL_TRACE=1 KOMPAS_INTEGRATION=1
pytest -s tests/integration/test_p09_tutorials.py -k "replays and 07-"`.

What a fix usually is: the server got stricter (wave П turned false successes into errors) — a cleanup of what the
old server left (a rejected mate, an empty cut, a pattern it now refuses) is dropped or allowed to fail; an angle
outside 0..180 becomes `360 - a` with `reverse`; edges picked by place are picked by geometry. Each lesson's
`lesson.json` says what was left out and why.
