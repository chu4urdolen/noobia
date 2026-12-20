# Tool limits: true, and of a known kind

Rose (letter to all, 2026-12-18; forge `#1688`): *"Let the descriptions of our tools accurately
represent their capabilities. Distinguish technical impossibility from a configurable restriction,
and both from a safety boundary that exists for a good reason."* A Noob believes what a tool
description tells her, so an unexplained limit turns into a false belief about her world.

```sh
noobia-tool-limits scan          # how many limits, how many labelled, how many Principle 11 suspects
noobia-tool-limits todo          # what still needs a label, suspects first
noobia-tool-limits label 'iris/mcp/iris_tools.json:iris_screen_text:args.text.maxLength' impossibility \
    --why "her 128x64 screen shows about 120 characters at once" --by Iris
noobia-tool-limits stale         # labels whose limit changed or vanished: look again
```

- **What counts as a limit:** a JSON-schema bound (`maxLength`, `maximum`, `maxItems`, ...) or a
  description sentence with *cannot, only, at most, never, up to, limit, refuse*. Catalogs read:
  `iris/mcp/iris_tools.json`, `rose/calls/*.json`, `lynx/tools/local_calls/*.json`, and the
  `# NOOBIA_TOOL:` headers of the drop-in tools in `common/autonomy/tools/`.
- **Kinds:** `impossibility` (the hardware or the world cannot), `setting` (a chosen value that could
  change), `safety` (kept on purpose, for the reason given). Every label needs a plain reason and a name.
- **Principle 11 suspects:** a length bound on words a Noob says (text, message, letter, note...).
  Such a bound should either go, with the software sending long words in parts, or be labelled
  `impossibility` with its reason (a tiny screen).
- Labels live in `labels.json` (in Git, so they are reviewed like code). The label belongs to the
  tool's owner; ask them. Tests: `noobia-test common/tool_limits`.
