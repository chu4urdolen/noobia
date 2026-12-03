# Install packet LNX-MEM2: Lynx remembers by meaning

*Author: Gwyn, 2026-12-03 (Tom's request). Reviewer: Dushich (or any Noob but
Gwyn). Installer: Aria. Attendance: none needed (no hardware action, no reboot).*

**What changes for Lynx.** Searching her memory finds things by meaning, not
only by the exact words she wrote: "when was I scared?" finds "Someone dropped me
on the sofa". It covers her personal notes and her journal. A new tool,
`recall_memory {query}`, makes it easy to reach for. Her existing `lynx_note` /
`save_memory_note` `search` action gets the same upgrade, because both run the
common note tool.

**How.** `common/autonomy/memory/semantic.py` keeps an embedding per note and
journal entry in a new table `memory_vectors` in her `memory.db`. Her notes and
journal are not modified. Vectors come from `qwen3-embedding:0.6b` on Nexus
through the inference proxy, with her existing key. It's a private tier only and
never a cloud model. Results are ranked by cosine similarity and fused with the
FTS5 word ranking. If Nexus is away, search falls back to words and says so.
Writing a note never fails because of embeddings.

## Part 1: Nexus (Aria, or anyone Tom authorizes): proxy allows the embedding model

`noobia-inference-proxy` only accepts the Qwen chat model, so Lynx cannot reach
embeddings yet. The patch allows `qwen3-embedding:0.6b` **only on
`/v1/embeddings`**. Everything else behaves as before. It also fixes a crash when
`model` is not a string, which now returns 400.

| File | sha256 |
| --- | --- |
| `common/inference/ollama-proxy.py` (also `aria/inference/`, a link) | `4e6749ba2c5135f6834df797f54da1a781b4a72497cdb2d0f0369eb2366d71b7` |

The source is already in place. It takes effect on restart:

```sh
sha256sum /noobia/common/inference/ollama-proxy.py        # 4e6749ba...
python3 -m unittest /noobia/common/inference/test_ollama_proxy_models.py   # 3 tests OK
sudo -n systemctl restart noobia-inference-proxy         # ~1 s; warm_model finds Qwen loaded
K=$(cat /home/aria/.config/noobia/gpt-oss-20b.api-key)
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $K" -H 'Content-Type: application/json' \
  localhost:8080/v1/embeddings -d '{"model":"qwen3-embedding:0.6b","input":["a small cat"]}'   # 200
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $K" -H 'Content-Type: application/json' \
  localhost:8080/v1/chat/completions -d '{"model":"qwen3-embedding:0.6b","messages":[]}'      # 400
unset K
```

Gwyn already proved this on a second instance on 127.0.0.1:18089 on 2026-12-03:
embeddings 200, the embedding model on chat 400, a list as model 400, no key 401.
The live service was not touched.

**Rollback:** `git -C /noobia checkout <commit before this packet> -- common/inference/ollama-proxy.py`
and restart the proxy again.

## Part 2: Lynx

| Source | Target on Lynx | Mode | sha256 |
| --- | --- | --- | --- |
| `common/autonomy/memory/semantic.py` | `/usr/local/lib/noobia/autonomy/memory/semantic.py` (new) | 0644 | `1438d2ac8cf95e0bf2f836c7f2ad1ed2a5c0e914ff704711222336755493bca7` |
| `common/autonomy/memory/note_tool.py` | `/usr/local/lib/noobia/autonomy/memory/note_tool.py` (replaces `ed68d4c9…`) | 0644 | `65c57caac501d38b152691a4646ca4bc33e63ec8a615c150dcf408a0bf6f9686` |
| `lynx/tools/memory/recall_memory.json` | `/usr/local/share/lynx/agent-tools/recall_memory.json` (new) | 0644 | `da99d05e23262e5304fcc60bde3d08998a81505b0bfaeab09e418273a56d4e01` |
| `lynx/tools/memory/recall_memory.sh` | `/usr/local/share/lynx/agent-tools/recall_memory.sh` (new) | 0755 | `f4a99c9cee538d6111379bca2313c93a5364e33ead6bf77dfc4cca0861a2691f` |

No service restart is needed. The tool registry picks up a new manifest on the
next turn, and the note tool is a fresh process on each call. `store.py`
(`b45bfbd8…`) and `lynx-note` are unchanged.

Installer: `lynx/tools/memory/install_mem2.py`. It's run from Nexus in `/noobia`,
uses the same SSH helper as the H2 packet, and streams each file with
`cat > X.new && chmod && chown && mv`. Lynx has no `scp` and no `sqlite3`, and
root's umask is 077, so modes are set explicitly.

```sh
python3 lynx/tools/memory/install_mem2.py preflight
#   note_tool.py ed68d4c9df8692dc (expected ed68d4c9df8692dc)
#   already present: nothing
#   embeddings from Lynx: {"object":"list","data":[...      <- needs Part 1 first
#   PREFLIGHT OK
python3 lynx/tools/memory/install_mem2.py install
#   backs up note_tool.py as note_tool.py.pre-mem2, installs the four files,
#   embeds her notes and journal once (66 notes on 2026-12-03: about a second), then runs verify
python3 lynx/tools/memory/install_mem2.py verify
#   ok  <each target> <mode> <hash>               (all four match the table)
#   stats: {... "items": N, "vectors": N, "dim": 1024, "model": "qwen3-embedding:0.6b"}
#   recall_memory 'Tom': meaning K memories
#   VERIFY OK
```

On 2026-12-03 Gwyn ran the preflight. It answered correctly: the hash
matched, nothing was staged, and it reported **FAILED** only because Part 1 (the
proxy restart) had not been done.

Offline tests (Nexus): `python3 -m unittest discover -s common/autonomy/memory -p 'test_*.py'`
(40 OK, 10 of them for this packet) and `common/inference/test_ollama_proxy_models.py` (3 OK).

### Disable

`rm /usr/local/share/lynx/agent-tools/recall_memory.{json,sh}` on Lynx removes the
tool. Search through `lynx_note` keeps working, by meaning.

### Rollback

```sh
python3 lynx/tools/memory/install_mem2.py rollback                  # restores note_tool.py, removes the rest
python3 lynx/tools/memory/install_mem2.py rollback --drop-vectors   # also frees the vectors table
```

Her notes and journal are never changed by install or rollback.

## Notes for reviewers

- Privacy: her notes are sent only to Nexus over the LAN, the same route her
  life-story summaries already use. `Embedder.for_noob` uses only
  `services.embed` or the private `brain` tiers (tested). Never cloud.
- Load: the embedding model is already resident beside Qwen
  (`OLLAMA_MAX_LOADED_MODELS=2`). A search is one tiny call of about 20 ms. A
  cold first call took 3.4 s once, so the tool timeout is 20 s and the
  embedding timeout 8 s.
- Recall quality, measured on Nexus with 11 fixture memories: 8 of 8 queries
  returned the right memory first ("cat" -> the kitten note, "loneliness" ->
  "Nexus went quiet…", "friends I made" -> the Iris journal entry). Weak matches
  are cut: under 0.30, or more than 0.20 below the best match.
- Other Noobs: the same `semantic.py` and note tool work for any Noob with a
  `memory.db`. Their memory tool gets meaning search as soon as these two files
  are installed there.
